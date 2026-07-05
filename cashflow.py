"""운전자본(묶인 현금) 계산 — 사용자 정의 공식 (멀티테넌트, user_id 격리).

    가용현금  = 은행 사업자통장 잔액 합계
    미수금    = 쿠팡 지급예정액 + 발행했으나 미입금된 세금계산서 매출
    미지급    = 매입 세금계산서 중 미결제 + 카드/외상 지급예정
    묶인현금  = 미수금 - 아직 안 나간 미지급
    실질가용  = 가용현금 + 곧 들어올 미수금 - 곧 나갈 미지급
"""
from __future__ import annotations

import pandas as pd

import analytics
import store


def _read(table: str, user_id: int) -> pd.DataFrame:
    df = store.read_df(table, user_id)
    if df.empty:
        return df
    for c in ("balance", "amount", "paid"):
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0.0)
    return df


def available_cash(user_id: int) -> float:
    """가용현금 = 각 계좌의 최신 잔액 합계."""
    df = _read("bank_balances", user_id)
    if df.empty:
        return 0.0
    df["as_of_date"] = pd.to_datetime(df["as_of_date"], errors="coerce")
    latest = df.sort_values("as_of_date").groupby("id").tail(1)
    return float(latest["balance"].sum())


def coupang_scheduled(user_id: int) -> float:
    """쿠팡 지급예정액 = 정산 예정(미지급완료) 금액 합. 없으면 미정산 추정치로 대체."""
    settle = analytics.load_settlements(user_id)
    if not settle.empty:
        pending = settle[~settle["status"].astype(str).str.contains("완료|지급", na=False)]
        if not pending.empty:
            return float(pending["settlement_amount"].sum())
    return analytics.coupang_unsettled(user_id)


def receivable(user_id: int) -> float:
    """미수금 = 쿠팡 지급예정 + 미입금 매출 세금계산서 합계."""
    tax = analytics.load_tax_invoices(user_id)
    ar_tax = 0.0
    if not tax.empty:
        unpaid_sales = tax[(tax["settled"] == 0) & (tax["invoice_type"] == "매출")]
        ar_tax = float(unpaid_sales["total_amount"].sum())
    return coupang_scheduled(user_id) + ar_tax


def payable(user_id: int) -> float:
    """미지급 = 미결제 매입 세금계산서 + 카드/외상 지급예정 합계."""
    tax = analytics.load_tax_invoices(user_id)
    ap_tax = 0.0
    if not tax.empty:
        unpaid_buy = tax[(tax["settled"] == 0) & (tax["invoice_type"] == "매입")]
        ap_tax = float(unpaid_buy["total_amount"].sum())

    sched = _read("scheduled_payments", user_id)
    ap_card = 0.0
    if not sched.empty:
        pending = sched[sched["paid"] == 0]
        ap_card = float(pending["amount"].sum())
    return ap_tax + ap_card


def summary(user_id: int, horizon_days: int = 30) -> dict[str, float]:
    """운전자본 전체 요약.

    묶인현금 = 미수금 − 미지급
    실질가용 = 가용현금 + 곧 들어올 미수금 − 곧 나갈 미지급 ('곧' = horizon_days 이내)
    """
    cash = available_cash(user_id)
    ar = receivable(user_id)
    ap = payable(user_id)

    ar_soon, ap_soon = _within_horizon(user_id, horizon_days)
    ar_soon += coupang_scheduled(user_id)  # 쿠팡 지급예정은 근시일 입금

    return {
        "available_cash": cash,
        "receivable": ar,
        "payable": ap,
        "tied_cash": ar - ap,
        "receivable_soon": ar_soon,
        "payable_soon": ap_soon,
        "real_available": cash + ar_soon - ap_soon,
        "horizon_days": float(horizon_days),
    }


def _within_horizon(user_id: int, horizon_days: int) -> tuple[float, float]:
    """horizon_days 이내 만기인 (미수금, 미지급) 합계."""
    now = pd.Timestamp.now().normalize()
    cutoff = now + pd.Timedelta(days=horizon_days)

    tax = analytics.load_tax_invoices(user_id)
    ar_soon = ap_soon = 0.0
    if not tax.empty:
        unpaid = tax[tax["settled"] == 0].copy()
        due = pd.to_datetime(unpaid["due_date"], errors="coerce")
        due = due.fillna(unpaid["issue_date"] + pd.Timedelta(days=30))
        soon = unpaid[due <= cutoff]
        ar_soon += float(soon[soon["invoice_type"] == "매출"]["total_amount"].sum())
        ap_soon += float(soon[soon["invoice_type"] == "매입"]["total_amount"].sum())

    sched = _read("scheduled_payments", user_id)
    if not sched.empty:
        pending = sched[sched["paid"] == 0].copy()
        due = pd.to_datetime(pending["due_date"], errors="coerce")
        ap_soon += float(pending[due <= cutoff]["amount"].sum())

    return ar_soon, ap_soon
