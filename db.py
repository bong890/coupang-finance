"""데이터 적재 API (멀티테넌트). 실제 저장은 store.py(SQLAlchemy)가 담당.

모든 upsert 는 user_id 로 격리된다. 기존 호출부와의 호환을 위해 함수명은 유지하되,
두 번째 인자를 db_path → user_id 로 바꿨다.
"""
from __future__ import annotations

from typing import Any, Iterable

import store


def init_db(_=None) -> None:
    """스키마 생성. 인자는 하위호환용(무시)."""
    store.init_db()


def upsert_sales(rows: Iterable[dict[str, Any]], user_id: int) -> int:
    return store.upsert("sales", rows, user_id)


def upsert_settlements(rows: Iterable[dict[str, Any]], user_id: int) -> int:
    return store.upsert("settlements", rows, user_id)


def upsert_ad_costs(rows: Iterable[dict[str, Any]], user_id: int) -> int:
    return store.upsert("ad_costs", rows, user_id)


def upsert_tax_invoices(rows: Iterable[dict[str, Any]], user_id: int) -> int:
    return store.upsert("tax_invoices", rows, user_id)


def upsert_bank_balances(rows: Iterable[dict[str, Any]], user_id: int) -> int:
    return store.upsert("bank_balances", rows, user_id)


def upsert_scheduled_payments(rows: Iterable[dict[str, Any]], user_id: int) -> int:
    return store.upsert("scheduled_payments", rows, user_id)


if __name__ == "__main__":
    init_db()
    print("DB 초기화 완료:", store._database_url())
