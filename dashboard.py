"""쿠팡 셀러 현금흐름 대시보드 (Streamlit, 멀티유저 SaaS).

실행: streamlit run dashboard.py

- 로그인/회원가입 게이트 → 유저별 데이터 완전 격리(유저 전용 finance.db)
- 각 셀러가 자기 API 키(쿠팡/Gemini)를 암호화 저장하고, 자기 데이터만 본다.
"""
from __future__ import annotations

import os
import tempfile

import plotly.graph_objects as go
import streamlit as st

import agent
import analytics
import auth
import cashflow
import db
import hometax

st.set_page_config(page_title="쿠팡 현금흐름 대시보드", page_icon="💰", layout="wide")


def _won(x: float) -> str:
    return f"₩{x:,.0f}"


# ============================================================================
# 1) 인증 게이트
# ============================================================================
if "user" not in st.session_state:
    st.title("💰 쿠팡 셀러 재무 대시보드")
    st.caption("쿠팡 정산·홈택스 세금계산서를 모아 '지금 묶인 현금'과 '실질가용'을 보여줍니다.")
    tab_login, tab_signup = st.tabs(["로그인", "회원가입"])
    with tab_login:
        with st.form("login"):
            e = st.text_input("이메일")
            p = st.text_input("비밀번호", type="password")
            if st.form_submit_button("로그인"):
                u = auth.login(e, p)
                if u:
                    st.session_state["user"] = u
                    st.rerun()
                else:
                    st.error("이메일 또는 비밀번호가 올바르지 않습니다.")
    with tab_signup:
        with st.form("signup"):
            e2 = st.text_input("이메일", key="su_e")
            p2 = st.text_input("비밀번호 (8자 이상)", type="password", key="su_p")
            if st.form_submit_button("회원가입"):
                ok, msg = auth.signup(e2, p2)
                (st.success if ok else st.error)(msg)
    st.stop()

# 로그인 완료 — 유저 컨텍스트 확정
USER = st.session_state["user"]
UID = USER["id"]                            # 멀티테넌트: 모든 데이터는 user_id 로 격리
db.init_db()
SECRETS = auth.get_secrets(UID)
GKEY = SECRETS.get("gemini_key") or None

st.title("💰 쿠팡 셀러 재무 대시보드")

# ============================================================================
# 2) 사이드바 — 계정 / 설정 / 업로드
# ============================================================================
with st.sidebar:
    st.write(f"👤 **{USER['email']}**")
    if st.button("로그아웃"):
        for k in ("user",):
            st.session_state.pop(k, None)
        st.session_state.pop("interp_text", None)
        st.rerun()
    st.divider()

    freq = st.radio("집계 단위", ["일", "주", "월"], index=2, horizontal=True)
    horizon = st.slider("'곧' 기준 (일)", 7, 90, 30, step=1,
                        help="며칠 이내 만기를 '곧 들어올/나갈'로 볼지")
    if st.button("🔄 새로고침"):
        st.rerun()

    # --- 내 API 키 설정 -----------------------------------------------------
    with st.expander("🔑 내 API 키 설정"):
        st.caption("키는 암호화되어 저장되며, 사장님만 사용합니다.")
        with st.form("keys"):
            g = st.text_input("Gemini API 키 (해석용)", value=SECRETS.get("gemini_key", ""),
                              type="password")
            ca = st.text_input("쿠팡 Access Key", value=SECRETS.get("coupang_access", ""))
            cs = st.text_input("쿠팡 Secret Key", value=SECRETS.get("coupang_secret", ""),
                               type="password")
            cv = st.text_input("쿠팡 업체코드(Vendor ID)", value=SECRETS.get("coupang_vendor", ""))
            if st.form_submit_button("저장"):
                auth.set_secret(UID, "gemini_key", g)
                auth.set_secret(UID, "coupang_access", ca)
                auth.set_secret(UID, "coupang_secret", cs)
                auth.set_secret(UID, "coupang_vendor", cv)
                st.success("저장 완료. 새로고침하면 반영됩니다.")

    # --- 쿠팡 데이터 수집 ---------------------------------------------------
    with st.expander("🛒 쿠팡 데이터 수집"):
        if not (SECRETS.get("coupang_access") and SECRETS.get("coupang_secret")
                and SECRETS.get("coupang_vendor")):
            st.caption("먼저 '내 API 키 설정'에서 쿠팡 키를 저장하세요.")
        else:
            d1 = st.text_input("시작일 (YYYY-MM-DD)", "2026-06-01")
            d2 = st.text_input("종료일 (YYYY-MM-DD)", "2026-06-30")
            if st.button("수집 실행"):
                from coupang_client import CoupangClient
                import collectors
                cli = CoupangClient(SECRETS["coupang_access"], SECRETS["coupang_secret"],
                                    SECRETS["coupang_vendor"])
                try:
                    n1 = collectors.collect_sales(d1, d2, UID, client=cli)
                    n2 = collectors.collect_settlements(d1, d2, UID, client=cli)
                    st.success(f"매출 {n1}건 / 정산 {n2}건 수집 완료")
                    st.session_state.pop("interp_text", None)
                except Exception as ex:  # noqa: BLE001
                    st.error(f"수집 실패: {ex}")

    # --- 홈택스 세금계산서 업로드 -------------------------------------------
    st.divider()
    st.subheader("📄 홈택스 세금계산서 업로드")
    st.caption("홈택스 → 전자세금계산서 → 목록조회 → **엑셀 내려받기**. 매출/매입 각각.")
    ht_type = st.radio("종류", ["매출", "매입"], horizontal=True, key="ht_type")
    paid_before = st.text_input("이 날짜 이전은 결제완료 처리 (YYYY-MM-DD, 선택)", key="paid_before")
    up = st.file_uploader("엑셀/CSV 파일", type=["xlsx", "xls", "csv"], key="ht_file")
    if up is not None and st.button("업로드 적재", key="ht_upload"):
        suffix = os.path.splitext(up.name)[1]
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tf:
            tf.write(up.getbuffer())
            tmp_path = tf.name
        try:
            n = hometax.import_invoices_file(tmp_path, ht_type, UID, paid_before or None)
            st.success(f"{ht_type} 세금계산서 {n}건 적재 완료!")
            st.session_state.pop("interp_text", None)
        except Exception as e:  # noqa: BLE001
            st.error(f"업로드 실패: {e}")
        finally:
            os.unlink(tmp_path)

    with st.popover("🗑️ 내 데이터 초기화"):
        st.caption("내 데이터를 모두 지웁니다. 되돌릴 수 없습니다.")
        if st.checkbox("정말 초기화할게요", key="confirm_reset") and st.button("초기화 실행"):
            import store
            store.clear_user(UID)
            st.session_state.pop("interp_text", None)
            st.success("초기화 완료.")
            st.rerun()


# ============================================================================
# 3) 실시간 운전자본 · 실질가용
# ============================================================================
wc = cashflow.summary(UID, horizon_days=horizon)
st.subheader("💵 지금 묶여있는 현금 · 실질가용")
w1, w2, w3, w4, w5 = st.columns(5)
w1.metric("가용현금 (통장 잔액)", _won(wc["available_cash"]))
w2.metric("미수금 (받을 돈)", _won(wc["receivable"]), help="쿠팡 지급예정 + 미입금 매출 세금계산서")
w3.metric("미지급 (줄 돈)", _won(wc["payable"]), delta_color="inverse",
          help="미결제 매입 세금계산서 + 카드/외상 지급예정")
w4.metric("🔒 묶인 현금", _won(wc["tied_cash"]), help="미수금 − 미지급")
w5.metric(f"💳 실질가용 ({horizon}일)", _won(wc["real_available"]),
          help="가용현금 + 곧 들어올 미수금 − 곧 나갈 미지급")
if wc["real_available"] < 0:
    st.warning(f"⚠️ {horizon}일 내 실질가용이 **음수**입니다. 단기 자금경색 위험 — 미수금 회수를 서두르세요.")

# --- AI 재무 해석 -----------------------------------------------------------
with st.expander("🤖 AI 재무 해석 (Gemini)", expanded=True):
    if not GKEY:
        st.info("Gemini 키가 없어 규칙 기반 요약으로 표시됩니다. '내 API 키 설정'에서 키를 넣으면 AI 해석이 켜집니다.")
    if st.button("해석 생성 / 새로고침", key="interp"):
        st.session_state.pop("interp_text", None)
    if "interp_text" not in st.session_state:
        with st.spinner("자금 상태를 분석 중…"):
            st.session_state["interp_text"] = agent.interpret(UID, api_key=GKEY)
    st.markdown(st.session_state["interp_text"])
    q = st.text_input("사장님 질문 (예: 이번 달 카드값 내도 괜찮을까?)", key="ask_q")
    if q:
        with st.spinner("답변 중…"):
            st.markdown(agent.ask(q, UID, api_key=GKEY))

st.divider()

# ============================================================================
# 4) 매출/수수료/정산 KPI + 차트
# ============================================================================
summary = analytics.net_deposit_summary(UID)
c1, c2, c3, c4 = st.columns(4)
c1.metric("총 매출액", _won(summary["sale_amount"]))
c2.metric("총 판매수수료", _won(summary["commission"]))
c3.metric("총 실정산(순입금)", _won(summary["settlement_amount"]))
c4.metric("실입금율", f"{summary['net_rate']:.1f}%")

has_any = (summary["sale_amount"] > 0 or not analytics.load_sales(UID).empty
           or not analytics.load_tax_invoices(UID).empty)
if not has_any:
    st.info("아직 데이터가 없습니다. 왼쪽에서 쿠팡 데이터를 수집하거나 홈택스 엑셀을 올려주세요.")
    st.stop()

st.divider()

# --- 1) 기간별 손익/추세 ----------------------------------------------------
st.subheader("① 기간별 손익 / 추세")
trend = analytics.sales_trend(UID, freq)
if trend.empty:
    st.caption("매출 데이터 없음")
else:
    fig = go.Figure()
    fig.add_bar(x=trend["period"], y=trend["sale_amount"], name="매출액")
    fig.add_trace(go.Scatter(x=trend["period"], y=trend["net_sales"],
                             name="순매출(매출-수수료)", mode="lines+markers"))
    fig.update_layout(barmode="group", height=380, legend_orientation="h", margin=dict(t=20))
    st.plotly_chart(fig, use_container_width=True)

# --- 2) 매출 대비 실입금 ----------------------------------------------------
st.subheader("② 매출 대비 실입금 (정산일 기준)")
settle = analytics.settlement_trend(UID, freq)
if settle.empty:
    st.caption("정산 데이터 없음 — 정산내역이 수집되면 표시됩니다.")
else:
    fig2 = go.Figure()
    fig2.add_bar(x=settle["period"], y=settle["sale_amount"], name="매출액")
    fig2.add_bar(x=settle["period"], y=settle["settlement_amount"], name="실정산(순입금)")
    fig2.update_layout(barmode="group", height=380, legend_orientation="h", margin=dict(t=20))
    st.plotly_chart(fig2, use_container_width=True)

# --- 3) 광고비·비용 흐름 ----------------------------------------------------
st.subheader("③ 광고비 · 비용 흐름")
costs = analytics.cost_flow(UID, freq)
if costs.empty or costs["total_cost"].sum() == 0:
    st.caption("비용 데이터 없음.")
else:
    fig3 = go.Figure()
    for col, label in [("commission", "수수료"), ("discount", "할인부담"),
                       ("refund", "반품/차감"), ("ad_cost", "광고비")]:
        if col in costs.columns:
            fig3.add_bar(x=costs["period"], y=costs[col], name=label)
    fig3.update_layout(barmode="stack", height=380, legend_orientation="h", margin=dict(t=20))
    st.plotly_chart(fig3, use_container_width=True)

# --- 4) 미수금 / 미지급 상세 ------------------------------------------------
st.divider()
st.subheader("④ 미수금 · 미지급 상세 (홈택스 세금계산서)")
if analytics.load_tax_invoices(UID).empty:
    st.caption("세금계산서 데이터 없음. 왼쪽에서 홈택스 엑셀을 올려주세요.")
else:
    colA, colB = st.columns(2)
    with colA:
        st.markdown("**받을 돈 (미수금) · 거래처별**")
        ar = analytics.receivables_by_partner(UID, "매출")
        if ar.empty:
            st.caption("미수금 없음 ✅")
        else:
            st.dataframe(ar.rename(columns={"partner_name": "거래처", "total_amount": "미수금액"}),
                         use_container_width=True, hide_index=True,
                         column_config={"미수금액": st.column_config.NumberColumn(format="₩%,d")})
    with colB:
        st.markdown("**줄 돈 (미지급) · 거래처별**")
        ap = analytics.receivables_by_partner(UID, "매입")
        if ap.empty:
            st.caption("미지급 없음 ✅")
        else:
            st.dataframe(ap.rename(columns={"partner_name": "거래처", "total_amount": "미지급액"}),
                         use_container_width=True, hide_index=True,
                         column_config={"미지급액": st.column_config.NumberColumn(format="₩%,d")})
    st.caption("경과일이 큰 미수금은 회수 우선순위가 높습니다.")
