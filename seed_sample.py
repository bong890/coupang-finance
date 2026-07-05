"""테스트용 샘플 데이터 생성기.

매출이 없는 계정에서도 대시보드 전체 흐름을 확인할 수 있도록,
실제 쿠팡 API 응답과 동일한 구조의 가짜 데이터를 DB 에 적재한다.
실데이터 수집기(collectors)와 같은 매핑 함수를 통과시켜, 실제와 동일한 경로로 저장한다.

실행: python seed_sample.py            (기본 2026-04 ~ 2026-06, 3개월)
정리: python seed_sample.py --clear    (샘플/실데이터 DB 삭제)
"""
from __future__ import annotations

import argparse
from datetime import date, timedelta

import collectors
import config
import db
import hometax
import bank

# 결정론적 유사난수(random 모듈 미사용) — 상품/일자별로 값이 흔들리게만 함
_PRODUCTS = [
    ("무선 블루투스 이어폰", 29900, 0.108),
    ("스테인리스 텀블러 500ml", 15900, 0.105),
    ("USB-C 고속충전 케이블 2m", 8900, 0.112),
    ("차량용 휴대폰 거치대", 12900, 0.108),
    ("접이식 노트북 받침대", 22900, 0.106),
]


def _pseudo(n: int, lo: int, hi: int) -> int:
    """씨앗 n 으로 [lo, hi] 범위의 재현 가능한 값 생성."""
    return lo + (n * 2654435761 % (hi - lo + 1))


def _daterange(start: date, end: date):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def build_sales(start: date, end: date) -> list[dict]:
    """실제 revenue-history 항목 형태(raw)로 매출 데이터 생성 후 매핑."""
    raw_items = []
    seed = 0
    for d in _daterange(start, end):
        # 주말엔 주문이 조금 더 많게
        n_orders = 3 + (2 if d.weekday() >= 5 else 0)
        for i in range(n_orders):
            seed += 1
            name, price, comm_rate = _PRODUCTS[_pseudo(seed, 0, len(_PRODUCTS) - 1)]
            qty = _pseudo(seed + 7, 1, 3)
            amount = price * qty
            raw_items.append(
                {
                    "orderId": f"T{d.strftime('%Y%m%d')}{i:02d}",
                    "recognitionDate": d.isoformat(),
                    "productName": name,
                    "quantity": qty,
                    "saleAmount": amount,
                    "serviceFee": round(amount * comm_rate),
                }
            )
    return [collectors._map_sale(it) for it in raw_items]


def build_settlements(months: list[str]) -> list[dict]:
    """실제 settlement-histories 항목 형태(raw)로 정산 데이터 생성 후 매핑."""
    raw_items = []
    for idx, ym in enumerate(months):
        y, m = int(ym[:4]), int(ym[5:7])
        # 매출 인식 월의 총매출을 대략 집계값으로, 정산일은 익월 15일 가정(주정산 단순화)
        total_sale = _pseudo(idx + 1, 3_000_000, 6_000_000)
        service_fee = round(total_sale * 0.108)
        discount = round(total_sale * 0.02)
        refund = round(total_sale * 0.015)
        settle_amt = total_sale - service_fee - discount - refund
        pay_month = m + 1
        pay_year = y
        if pay_month > 12:
            pay_month, pay_year = 1, y + 1
        raw_items.append(
            {
                "settlementId": f"S{ym.replace('-', '')}",
                "revenueRecognitionYearMonth": ym,
                "settlementType": "지급완료",
                "settlementDate": date(pay_year, pay_month, 15).isoformat(),
                "totalSale": total_sale,
                "serviceFee": service_fee,
                "discount": discount,
                "refund": refund,
                "settlementAmount": settle_amt,
            }
        )
    return [collectors._map_settlement(it, it["revenueRecognitionYearMonth"]) for it in raw_items]


_CUSTOMERS = ["(주)마켓드림", "온라인유통 A", "리셀러 B상사", "도매파트너 C", "행사대행 D"]
_SUPPLIERS = ["OEM제조 가", "포장자재 나", "물류센터 다", "광고대행 라", "부자재 마"]


def build_tax_invoices(start: date, end: date, today: date) -> list[dict]:
    """매출/매입 세금계산서 생성. 최근 발행분 일부는 미수/미지급 상태로 둔다.

    실제 CODEF/홈택스 응답과 유사한 raw 를 만들고 hometax._map_invoice() 로 변환한다.
    규칙: 발행 45일 경과분은 입금/지급 완료, 그 이내는 아직 미결제(미수/미지급).
    """
    raw = []
    seed = 500
    # 대략 3일마다 매출 1건, 4일마다 매입 1건 발행
    for d in _daterange(start, end):
        for kind, partners, step, base_lo, base_hi in [
            ("매출", _CUSTOMERS, 3, 400_000, 1_500_000),
            ("매입", _SUPPLIERS, 4, 200_000, 900_000),
        ]:
            if (d - start).days % step != 0:
                continue
            seed += 1
            partner = partners[_pseudo(seed, 0, len(partners) - 1)]
            supply = _pseudo(seed + 11, base_lo, base_hi)
            tax = round(supply * 0.1)
            paid = (today - d).days >= 45  # 45일 지나면 결제 완료로 간주
            raw.append(
                {
                    "approvalNo": f"{kind[0]}{d.strftime('%Y%m%d')}{seed % 100:02d}",
                    "issueDate": d.isoformat(),
                    "invoiceType": kind,
                    "partnerName": partner,
                    "partnerBizNo": f"{_pseudo(seed, 100, 999)}-{_pseudo(seed+1, 10, 99)}-{_pseudo(seed+2, 10000, 99999)}",
                    "supplyAmount": supply,
                    "taxAmount": tax,
                    "totalAmount": supply + tax,
                    "dueDate": (d + timedelta(days=30)).isoformat(),
                    "paidDate": (d + timedelta(days=30)).isoformat() if paid else "",
                }
            )
    return [hometax._map_invoice(it) for it in raw]


def build_ad_costs(start: date, end: date) -> list[dict]:
    rows = []
    seed = 100
    campaigns = ["여름 프로모션", "신상품 런칭", "베스트셀러 부스팅"]
    for d in _daterange(start, end):
        seed += 1
        camp = campaigns[_pseudo(seed, 0, len(campaigns) - 1)]
        cost = _pseudo(seed + 3, 8000, 45000)
        rows.append(
            {
                "id": f"{d.isoformat()}:{camp}",
                "date": d.isoformat(),
                "campaign": camp,
                "ad_cost": float(cost),
                "raw": {"synthetic": True},
            }
        )
    return rows


def build_bank_balances(today: date) -> list[dict]:
    """사업자 통장 2개 계좌의 최신 잔액(가용현금) 샘플."""
    raw = [
        {"bank": "국민은행", "accountName": "메인 사업자통장", "accountNo": "1234-56-****",
         "asOfDate": today.isoformat(), "balance": _pseudo(1, 3_000_000, 8_000_000)},
        {"bank": "기업은행", "accountName": "정산 수령통장", "accountNo": "9876-54-****",
         "asOfDate": today.isoformat(), "balance": _pseudo(2, 1_000_000, 4_000_000)},
    ]
    return [bank._map_balance(it) for it in raw]


def build_scheduled_payments(today: date) -> list[dict]:
    """카드/외상 지급예정 샘플. 미래 만기 = 미지급(예정)."""
    rows = []
    seed = 700
    plans = [
        ("카드", "신한카드 대금", 15),
        ("카드", "삼성카드 대금", 25),
        ("외상", "포장자재 나 외상", 10),
        ("외상", "물류센터 다 외상", 20),
    ]
    for ptype, payee, offset in plans:
        seed += 1
        due = today + timedelta(days=offset)
        rows.append(
            {
                "id": f"{payee}:{due.isoformat()}",
                "due_date": due.isoformat(),
                "payee": payee,
                "pay_type": ptype,
                "amount": float(_pseudo(seed, 300_000, 1_800_000)),
                "paid": 0,
                "raw": {"synthetic": True},
            }
        )
    return rows


def main() -> None:
    p = argparse.ArgumentParser(description="테스트용 샘플 데이터 적재 (멀티테넌트)")
    p.add_argument("--from", dest="date_from", default="2026-04-01")
    p.add_argument("--to", dest="date_to", default="2026-06-30")
    p.add_argument("--user", type=int, default=1, help="대상 user_id (기본 1)")
    p.add_argument("--clear", action="store_true", help="해당 유저 데이터만 삭제 후 종료")
    args = p.parse_args()

    import store
    db.init_db()

    if args.clear:
        store.clear_user(args.user)
        print(f"유저 {args.user} 데이터 삭제 완료")
        return

    uid = args.user
    start = date.fromisoformat(args.date_from)
    end = date.fromisoformat(args.date_to)
    today = date.today()
    months = collectors._months_between(args.date_from, args.date_to)

    ns = db.upsert_sales(build_sales(start, end), uid)
    nt = db.upsert_settlements(build_settlements(months), uid)
    na = db.upsert_ad_costs(build_ad_costs(start, end), uid)
    ni = db.upsert_tax_invoices(build_tax_invoices(start, end, today), uid)
    nb = db.upsert_bank_balances(build_bank_balances(today), uid)
    nc = db.upsert_scheduled_payments(build_scheduled_payments(today), uid)
    print(f"[유저 {uid} 샘플] 매출 {ns} / 정산 {nt} / 광고비 {na} / 세금계산서 {ni} "
          f"/ 은행 {nb} / 카드·외상 {nc}")


if __name__ == "__main__":
    main()
