"""쿠팡 API/CSV 에서 데이터를 수집해 DB 에 적재하는 계층.

쿠팡 응답의 실제 필드명은 계정/버전에 따라 다를 수 있으므로,
_pick() 헬퍼로 여러 후보 키 중 존재하는 값을 유연하게 뽑아 매핑한다.
매핑 실패 시에도 raw JSON 은 그대로 저장되어 나중에 재파싱할 수 있다.
"""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Any, Optional

import config
import db
from coupang_client import CoupangClient


def _pick(d: dict[str, Any], *keys: str, default: Any = None) -> Any:
    """d 에서 keys 후보 중 처음으로 존재하는(None 아닌) 값을 반환."""
    for k in keys:
        if k in d and d[k] is not None:
            return d[k]
    return default


def _to_float(v: Any) -> float:
    try:
        return float(str(v).replace(",", "")) if v not in (None, "") else 0.0
    except (ValueError, TypeError):
        return 0.0


# --- 매출내역 수집 -----------------------------------------------------------
def collect_sales(
    date_from: str,
    date_to: str,
    user_id: int,
    client: Optional[CoupangClient] = None,
) -> int:
    """[date_from, date_to] 구간 매출내역을 수집해 sales 에 적재(user_id 격리). 건수 반환.

    client 를 직접 넘기면(유저 키) 환경변수 검증을 건너뛴다.
    """
    if client is None:
        config.require_credentials()
        client = CoupangClient()
    db.init_db()

    # 매출내역 API 는 조회 기간이 1개월 미만이어야 하므로 월 단위로 쪼개 호출한다.
    total = 0
    for m_from, m_to in _month_ranges(date_from, date_to):
        next_token: str = ""  # 첫 호출부터 token 파라미터가 필수(빈 값 허용)
        while True:
            params: dict[str, Any] = {
                "vendorId": config.VENDOR_ID,
                "recognitionDateFrom": m_from,
                "recognitionDateTo": m_to,
                "token": next_token,
                "maxPerPage": 100,
            }

            payload = client.get(config.REVENUE_HISTORY_PATH, params)
            items = _extract_items(payload)
            rows = [_map_sale(it) for it in items]
            total += db.upsert_sales(rows, user_id)

            next_token = payload.get("nextToken") if isinstance(payload, dict) else ""
            if not next_token or not items:
                break
    return total


def _month_ranges(date_from: str, date_to: str) -> list[tuple[str, str]]:
    """[date_from, date_to] 를 달력 월 경계로 잘라 (시작일, 종료일) 목록으로 반환.

    각 구간은 해당 월 안에서 요청 범위로 클리핑되어 항상 1개월 미만이다.
    표준 라이브러리만으로 계산(외부 의존성 없음).
    """
    from datetime import date, timedelta

    y1, m1, d1 = int(date_from[:4]), int(date_from[5:7]), int(date_from[8:10])
    start = date(y1, m1, d1)
    y2, m2, d2 = int(date_to[:4]), int(date_to[5:7]), int(date_to[8:10])
    end = date(y2, m2, d2)

    ranges: list[tuple[str, str]] = []
    cur = start
    while cur <= end:
        # 이번 달 말일
        if cur.month == 12:
            month_end = date(cur.year, 12, 31)
        else:
            month_end = date(cur.year, cur.month + 1, 1) - timedelta(days=1)
        seg_end = min(month_end, end)
        ranges.append((cur.isoformat(), seg_end.isoformat()))
        cur = seg_end + timedelta(days=1)
    return ranges


def _extract_items(payload: Any) -> list[dict[str, Any]]:
    """쿠팡 응답에서 항목 리스트를 유연하게 추출.

    응답은 (a) {code, data:[...]} 형태이거나 (b) 최상위가 곧 배열([...])일 수 있다.
    """
    if isinstance(payload, list):
        return payload
    if not isinstance(payload, dict):
        return []
    data = payload.get("data")
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        # 일부 응답은 data 안에 리스트를 중첩한다
        for v in data.values():
            if isinstance(v, list):
                return v
    if isinstance(payload.get("content"), list):
        return payload["content"]
    return []


def _map_sale(it: dict[str, Any]) -> dict[str, Any]:
    recog = _pick(it, "recognitionDate", "saleDate", "date", default="")
    order_id = _pick(it, "orderId", "orderItemId", default="")
    natural_id = f"{order_id}:{recog}:{_pick(it, 'productName', 'sellerProductName', default='')}"
    return {
        "id": natural_id,
        "recognition_date": str(recog)[:10],
        "order_id": str(order_id),
        "product_name": _pick(it, "productName", "sellerProductName", default=""),
        "quantity": int(_to_float(_pick(it, "quantity", "saleQuantity", default=0))),
        "sale_amount": _to_float(_pick(it, "saleAmount", "salePrice", "amount", default=0)),
        "commission": _to_float(_pick(it, "commission", "serviceFee", "saleCommission", default=0)),
        "raw": it,
    }


# --- 정산내역 수집 -----------------------------------------------------------
def _months_between(date_from: str, date_to: str) -> list[str]:
    """['YYYY-MM', ...] 목록 반환 (date_from~date_to 가 걸친 모든 월)."""
    y1, m1 = int(date_from[:4]), int(date_from[5:7])
    y2, m2 = int(date_to[:4]), int(date_to[5:7])
    out = []
    y, m = y1, m1
    while (y, m) <= (y2, m2):
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            m = 1
            y += 1
    return out


def collect_settlements(
    date_from: str,
    date_to: str,
    user_id: int,
    client: Optional[CoupangClient] = None,
) -> int:
    """구간이 걸친 각 매출인식월의 정산내역을 수집해 적재(user_id 격리).

    정산 API 는 '매출 인식 월(YYYY-MM)' 단위. client 를 넘기면 환경변수 검증을 건너뛴다.
    """
    if client is None:
        config.require_credentials()
        client = CoupangClient()
    db.init_db()

    total = 0
    for ym in _months_between(date_from, date_to):
        next_token: str = ""
        while True:
            params: dict[str, Any] = {
                "revenueRecognitionYearMonth": ym,
                "token": next_token,
                "maxPerPage": 100,
            }
            payload = client.get(config.SETTLEMENT_HISTORY_PATH, params)
            items = _extract_items(payload)
            rows = [_map_settlement(it, ym) for it in items]
            total += db.upsert_settlements(rows, user_id)

            next_token = payload.get("nextToken") if isinstance(payload, dict) else ""
            if not next_token or not items:
                break
    return total


def _map_settlement(it: dict[str, Any], ym: str = "") -> dict[str, Any]:
    settle_date = _pick(it, "settlementDate", "paymentDate", "finalPaymentDate", default="")
    recog_month = str(_pick(it, "revenueRecognitionYearMonth", "recognitionMonth", default=ym))[:7]
    settle_type = str(_pick(it, "settlementType", "status", "settlementStatus", default=""))
    natural_id = (
        f"{_pick(it, 'settlementId', 'orderId', 'id', default='')}:"
        f"{settle_date}:{settle_type}:{recog_month}"
    )
    return {
        "id": natural_id,
        "settlement_date": str(settle_date)[:10],
        "recognition_month": recog_month,
        "sale_amount": _to_float(_pick(it, "totalSale", "saleAmount", "salesAmount", default=0)),
        "commission": _to_float(_pick(it, "serviceFee", "commission", "saleCommission", default=0)),
        "discount": _to_float(_pick(it, "discount", "sellerDiscount", "couponDiscount", default=0)),
        "refund": _to_float(_pick(it, "refund", "returnAmount", "cancelAmount", default=0)),
        "settlement_amount": _to_float(
            _pick(it, "settlementAmount", "settlementTargetAmount", "finalAmount", default=0)
        ),
        "status": settle_type,
        "raw": it,
    }


# --- 광고비 CSV 병합 (API 미지원 폴백) --------------------------------------
def import_ad_costs_csv(csv_path: Path | str, user_id: int) -> int:
    """광고비 CSV 를 읽어 ad_costs 테이블에 적재(user_id 격리).

    기대 컬럼(유연 매핑): date/날짜, campaign/캠페인, ad_cost/광고비/집행금액
    """
    csv_path = Path(csv_path)
    db.init_db()
    rows: list[dict[str, Any]] = []
    with csv_path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for r in reader:
            lower = {(k or "").strip().lower(): v for k, v in r.items()}
            date = _pick(lower, "date", "날짜", "집행일", default="")
            campaign = _pick(lower, "campaign", "캠페인", "캠페인명", default="")
            cost = _to_float(_pick(lower, "ad_cost", "광고비", "집행금액", "비용", default=0))
            if not date:
                continue
            rows.append(
                {
                    "id": f"{str(date)[:10]}:{campaign}",
                    "date": str(date)[:10],
                    "campaign": str(campaign),
                    "ad_cost": cost,
                    "raw": dict(r),
                }
            )
    return db.upsert_ad_costs(rows, user_id)
