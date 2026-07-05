"""재무 에이전트 — 계산된 지표를 해석하고 조언한다 (Google Gemini, 무료 등급).

[수집·정규화] → DB → cashflow(계산) → **이 계층에서 Gemini 가 해석**.

계산은 cashflow.py 가 결정론적으로 수행하고(숫자는 코드가 책임진다),
Gemini 는 그 숫자를 받아 "지금 자금 상태가 어떤지, 무엇을 주의해야 하는지"를 해석한다.
사용자의 자유질문에도 DB 요약을 근거로 답한다.

GEMINI_API_KEY 가 없으면 규칙 기반 요약으로 우아하게 대체(fallback)한다.
키 발급(무료): https://aistudio.google.com/apikey
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

import analytics
import cashflow
import config

# 무료 등급에서 쓸 수 있는 빠른 모델. 필요시 .env 의 GEMINI_MODEL 로 교체.
MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

SYSTEM = """당신은 쿠팡 셀러의 재무 참모다. 사용자는 소상공인 판매자이며,
'지금 현금이 얼마나 묶여 있는지, 통장에 실제로 얼마를 쓸 수 있는지'를 알고 싶어 한다.

원칙:
- 주어진 숫자(JSON)만 근거로 판단한다. 없는 데이터를 지어내지 않는다.
- 회계 용어를 풀어서, 사장님이 바로 이해할 수 있게 설명한다.
- 한국 원화 기준, 금액은 '₩1,234,567' 형식으로 쓴다.
- 리스크(자금경색 가능성, 회수 지연 미수금, 임박한 지급)를 먼저 짚고, 실행 조언을 준다.
- 3~6문장으로 간결하게. 마지막에 '핵심 한 줄'을 덧붙인다."""


def _snapshot(user_id: int) -> dict:
    """LLM 에게 넘길 재무 스냅샷(JSON 직렬화 가능한 dict)."""
    wc = cashflow.summary(user_id)
    net = analytics.net_deposit_summary(user_id)
    arap = analytics.ar_ap_summary(user_id)
    # 회수 지연 미수금 상위 (경과일 큰 순)
    ar_partners = analytics.receivables_by_partner(user_id, "매출")
    top_overdue = []
    if not ar_partners.empty:
        for _, r in ar_partners.sort_values("최장경과일", ascending=False).head(3).iterrows():
            top_overdue.append(
                {"거래처": r["partner_name"], "미수금액": float(r["total_amount"]),
                 "최장경과일": int(r["최장경과일"])}
            )
    return {
        "운전자본": {k: round(v) for k, v in wc.items()},
        "누적_매출_수수료_정산": {k: round(v) for k, v in net.items()},
        "미수미지급_건수": {"미수금건수": arap["receivable_cnt"], "미지급건수": arap["payable_cnt"]},
        "회수지연_미수금_상위": top_overdue,
    }


def _client(api_key: Optional[str] = None):
    """Gemini 클라이언트. 유저 키(api_key) 우선, 없으면 환경변수. 둘 다 없으면 None."""
    key = api_key or os.getenv("GEMINI_API_KEY")
    if not key:
        return None
    try:
        from google import genai
    except ImportError:
        return None
    try:
        return genai.Client(api_key=key)
    except Exception:
        return None


def _generate(client, prompt: str) -> str:
    """Gemini 호출 공통부. SYSTEM 지시 + 프롬프트로 텍스트 생성."""
    from google.genai import types

    resp = client.models.generate_content(
        model=MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM,
            max_output_tokens=1500,
            temperature=0.3,
        ),
    )
    return (resp.text or "").strip()


def interpret(user_id: int, api_key: Optional[str] = None) -> str:
    """현재 재무 상태에 대한 Gemini 의 해석(자연어)을 반환."""
    snap = _snapshot(user_id)
    client = _client(api_key)
    if client is None:
        return _fallback(snap)

    prompt = (
        "다음은 이 쿠팡 셀러의 현재 재무 스냅샷(JSON)이다. 자금 상태를 해석해줘.\n\n"
        + json.dumps(snap, ensure_ascii=False, indent=2)
    )
    try:
        return _generate(client, prompt) or _fallback(snap)
    except Exception as e:  # noqa: BLE001
        return f"(Gemini 호출 실패 → 규칙 기반 요약으로 대체)\n\n{_fallback(snap)}\n\n[오류: {e}]"


def ask(question: str, user_id: int, api_key: Optional[str] = None) -> str:
    """사용자의 자유질문에 재무 스냅샷을 근거로 답한다."""
    snap = _snapshot(user_id)
    client = _client(api_key)
    if client is None:
        return (
            "GEMINI_API_KEY 가 없어 자유질문 답변은 비활성 상태입니다. "
            ".env 에 키를 넣으면 활성화됩니다.\n\n" + _fallback(snap)
        )
    prompt = (
        f"재무 스냅샷:\n{json.dumps(snap, ensure_ascii=False, indent=2)}\n\n"
        f"사장님 질문: {question}\n\n이 데이터를 근거로만 답해줘."
    )
    try:
        return _generate(client, prompt)
    except Exception as e:  # noqa: BLE001
        return f"Gemini 호출 실패: {e}"


def _fallback(snap: dict) -> str:
    """API 키가 없을 때의 규칙 기반 요약."""
    wc = snap["운전자본"]

    def won(x):
        return f"₩{x:,.0f}"

    lines = [
        f"• 가용현금(통장 잔액): {won(wc['available_cash'])}",
        f"• 미수금(받을 돈): {won(wc['receivable'])}  /  미지급(줄 돈): {won(wc['payable'])}",
        f"• 지금 묶인 현금(미수금−미지급): {won(wc['tied_cash'])}",
        f"• {int(wc['horizon_days'])}일 내 실질가용: {won(wc['real_available'])}",
    ]
    tip = (
        "실질가용이 음수면 단기 자금경색 위험이 있으니 미수금 회수를 서두르세요."
        if wc["real_available"] < 0
        else "실질가용이 양수라 단기 유동성은 여유가 있습니다."
    )
    overdue = snap.get("회수지연_미수금_상위") or []
    if overdue:
        top = overdue[0]
        tip += f" 특히 '{top['거래처']}'({top['최장경과일']}일 경과, {won(top['미수금액'])}) 회수를 우선하세요."
    return "\n".join(lines) + "\n\n" + tip


if __name__ == "__main__":
    import sys
    print(interpret(int(sys.argv[1]) if len(sys.argv) > 1 else 1))
