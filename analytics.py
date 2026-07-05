"""pandas 기반 집계 로직.

대시보드에서 쓰는 세 가지 관점을 계산한다:
1. 기간별 손익/추세    -> sales_trend()
2. 매출 대비 실입금     -> net_deposit_summary(), settlement_trend()
3. 광고비·비용 흐름     -> cost_flow()

모든 함수는 DB 를 읽어 pandas.DataFrame 을 반환한다(부작용 없음).
"""
from __future__ import annotations

import pandas as pd

import store

# 기간 리샘플 규칙 매핑
_FREQ = {"일": "D", "주": "W-MON", "월": "MS"}

# 숫자로 강제할 컬럼(Postgres Numeric 은 Decimal 로 오므로 float 로 통일)
_NUM_COLS = (
    "sale_amount", "commission", "discount", "refund", "settlement_amount",
    "ad_cost", "supply_amount", "tax_amount", "total_amount", "balance",
    "amount", "quantity", "settled", "paid",
)


def _read_table(table: str, user_id: int) -> pd.DataFrame:
    df = store.read_df(table, user_id)
    if df.empty:
        return df
    for c in _NUM_COLS:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0.0)
    return df


def load_sales(user_id: int) -> pd.DataFrame:
    df = _read_table("sales", user_id)
    if df.empty:
        return df
    df["recognition_date"] = pd.to_datetime(df["recognition_date"], errors="coerce")
    return df.dropna(subset=["recognition_date"])


def load_settlements(user_id: int) -> pd.DataFrame:
    df = _read_table("settlements", user_id)
    if df.empty:
        return df
    df["settlement_date"] = pd.to_datetime(df["settlement_date"], errors="coerce")
    return df


def load_ad_costs(user_id: int) -> pd.DataFrame:
    df = _read_table("ad_costs", user_id)
    if df.empty:
        return df
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    return df.dropna(subset=["date"])


def load_tax_invoices(user_id: int) -> pd.DataFrame:
    df = _read_table("tax_invoices", user_id)
    if df.empty:
        return df
    df["issue_date"] = pd.to_datetime(df["issue_date"], errors="coerce")
    return df.dropna(subset=["issue_date"])


# --- 1) 기간별 손익/추세 ----------------------------------------------------
def sales_trend(user_id: int, freq: str = "일") -> pd.DataFrame:
    """기간(일/주/월)별 매출액·수수료·순매출(매출-수수료) 추세."""
    df = load_sales(user_id)
    if df.empty:
        return pd.DataFrame(columns=["period", "sale_amount", "commission", "net_sales"])
    rule = _FREQ.get(freq, "D")
    g = (
        df.set_index("recognition_date")
        .resample(rule)[["sale_amount", "commission"]]
        .sum()
        .reset_index()
        .rename(columns={"recognition_date": "period"})
    )
    g["net_sales"] = g["sale_amount"] - g["commission"]
    return g


# --- 2) 매출 대비 실입금 ----------------------------------------------------
def settlement_trend(user_id: int, freq: str = "월") -> pd.DataFrame:
    """정산일 기준 기간별 매출액 vs 실정산(순입금)액 추세."""
    df = load_settlements(user_id)
    if df.empty:
        return pd.DataFrame(columns=["period", "sale_amount", "settlement_amount"])
    df = df.dropna(subset=["settlement_date"])
    if df.empty:
        return pd.DataFrame(columns=["period", "sale_amount", "settlement_amount"])
    rule = _FREQ.get(freq, "MS")
    g = (
        df.set_index("settlement_date")
        .resample(rule)[["sale_amount", "commission", "discount", "refund", "settlement_amount"]]
        .sum()
        .reset_index()
        .rename(columns={"settlement_date": "period"})
    )
    return g


def net_deposit_summary(user_id: int) -> dict[str, float]:
    """전체 기간 요약: 총매출, 총수수료, 총정산(순입금), 실입금율(%)."""
    df = load_settlements(user_id)
    if df.empty:
        return {"sale_amount": 0.0, "commission": 0.0, "settlement_amount": 0.0, "net_rate": 0.0}
    sale = float(df["sale_amount"].sum())
    commission = float(df["commission"].sum())
    settle = float(df["settlement_amount"].sum())
    rate = (settle / sale * 100) if sale else 0.0
    return {
        "sale_amount": sale,
        "commission": commission,
        "settlement_amount": settle,
        "net_rate": rate,
    }


# --- 3) 광고비·비용 흐름 ----------------------------------------------------
def cost_flow(user_id: int, freq: str = "월") -> pd.DataFrame:
    """기간별 비용 흐름: 수수료(정산) + 광고비 를 합쳐 비용 추이 구성."""
    settle = load_settlements(user_id)
    ads = load_ad_costs(user_id)
    rule = _FREQ.get(freq, "MS")

    frames = []
    if not settle.empty and settle["settlement_date"].notna().any():
        s = (
            settle.dropna(subset=["settlement_date"])
            .set_index("settlement_date")
            .resample(rule)[["commission", "discount", "refund"]]
            .sum()
            .reset_index()
            .rename(columns={"settlement_date": "period"})
        )
        frames.append(s)
    if not ads.empty:
        a = (
            ads.set_index("date")
            .resample(rule)[["ad_cost"]]
            .sum()
            .reset_index()
            .rename(columns={"date": "period"})
        )
        frames.append(a)

    if not frames:
        return pd.DataFrame(columns=["period", "commission", "discount", "refund", "ad_cost"])

    out = frames[0]
    for f in frames[1:]:
        out = out.merge(f, on="period", how="outer")
    out = out.sort_values("period").fillna(0.0).reset_index(drop=True)
    for col in ["commission", "discount", "refund", "ad_cost"]:
        if col not in out.columns:
            out[col] = 0.0
    out["total_cost"] = out[["commission", "discount", "refund", "ad_cost"]].sum(axis=1)
    return out


# --- 4) 미수금 / 미지급 / 운전자본 (홈택스 세금계산서 기반) ------------------
def coupang_unsettled(user_id: int) -> float:
    """쿠팡 미정산(정산 예정) 추정액.

    아직 정산 완료로 잡히지 않은 매출의 순매출(매출-수수료) 근사치.
    = 전체 순매출(sales) - 이미 정산완료된 금액(settlements.settlement_amount).
    음수면 0 으로 클리핑한다.
    """
    sales = load_sales(user_id)
    settle = load_settlements(user_id)
    net_sales = float((sales["sale_amount"] - sales["commission"]).sum()) if not sales.empty else 0.0
    settled = 0.0
    if not settle.empty:
        done = settle[settle["status"].astype(str).str.contains("완료", na=False)]
        settled = float(done["settlement_amount"].sum()) if not done.empty else float(
            settle["settlement_amount"].sum()
        )
    return max(net_sales - settled, 0.0)


def ar_ap_summary(user_id: int) -> dict[str, float]:
    """미수금(매출 미입금) / 미지급(매입 미지급) 합계와 건수."""
    df = load_tax_invoices(user_id)
    if df.empty:
        return {"receivable": 0.0, "payable": 0.0, "receivable_cnt": 0, "payable_cnt": 0}
    unpaid = df[df["settled"] == 0]
    ar = unpaid[unpaid["invoice_type"] == "매출"]
    ap = unpaid[unpaid["invoice_type"] == "매입"]
    return {
        "receivable": float(ar["total_amount"].sum()),
        "payable": float(ap["total_amount"].sum()),
        "receivable_cnt": int(len(ar)),
        "payable_cnt": int(len(ap)),
    }


def working_capital(user_id: int) -> dict[str, float]:
    """지금 묶여있는 현금(운전자본) 요약.

    묶인현금 = 쿠팡 미정산 + 미수금 − 미지급
    (통장 실잔액 연동 전까지 '가용현금'은 제외한 순수 채권/채무 관점)
    """
    arap = ar_ap_summary(db_path)
    coupang = coupang_unsettled(db_path)
    tied = coupang + arap["receivable"] - arap["payable"]
    return {
        "coupang_unsettled": coupang,
        "receivable": arap["receivable"],
        "payable": arap["payable"],
        "tied_cash": tied,
    }


def receivables_by_partner(
    user_id: int, invoice_type: str = "매출"
) -> pd.DataFrame:
    """미결제 세금계산서를 거래처별로 집계 + 경과일수(가장 오래된 건 기준).

    invoice_type='매출' -> 미수금, '매입' -> 미지급.
    """
    df = load_tax_invoices(user_id)
    cols = ["partner_name", "total_amount", "건수", "최장경과일"]
    if df.empty:
        return pd.DataFrame(columns=cols)
    unpaid = df[(df["settled"] == 0) & (df["invoice_type"] == invoice_type)].copy()
    if unpaid.empty:
        return pd.DataFrame(columns=cols)
    now = pd.Timestamp.now().normalize()
    unpaid["경과일"] = (now - unpaid["issue_date"]).dt.days
    g = (
        unpaid.groupby("partner_name")
        .agg(total_amount=("total_amount", "sum"),
             건수=("total_amount", "size"),
             최장경과일=("경과일", "max"))
        .reset_index()
        .sort_values("total_amount", ascending=False)
    )
    return g
