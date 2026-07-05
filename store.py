"""데이터 계층 추상화 (SQLAlchemy) — SQLite(로컬)와 Postgres(배포) 공용.

- DATABASE_URL 환경변수로 백엔드 선택. 없으면 로컬 SQLite(app.db).
    · 로컬:  (미설정) → sqlite:///<프로젝트>/app.db
    · 배포:  postgresql+psycopg2://USER:PW@HOST/DB   (Neon/Supabase 등)
- 멀티테넌트: 모든 데이터 테이블에 user_id 컬럼. 자연키는 (user_id, id) 복합.
- upsert 는 SQLite/Postgres 양쪽 dialect 의 ON CONFLICT 를 사용.

기존 코드가 넘기던 db_path 대신 user_id 로 격리한다.
"""
from __future__ import annotations

import json
import os
from typing import Any, Iterable

import pandas as pd
from sqlalchemy import (
    JSON, Column, Integer, MetaData, Numeric, String, Table, Text, create_engine, text,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

import config


def _database_url() -> str:
    url = config.secret("DATABASE_URL", "").strip()
    if not url:
        return f"sqlite:///{config.BASE_DIR / 'app.db'}"
    # Neon/Heroku 스타일 'postgres://' → SQLAlchemy 'postgresql+psycopg2://'
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql+psycopg2://", 1)
    elif url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg2://", 1)
    return url


_ENGINE = None


def engine():
    global _ENGINE
    if _ENGINE is None:
        url = _database_url()
        kwargs = {"future": True, "pool_pre_ping": True}
        if url.startswith("sqlite"):
            kwargs["connect_args"] = {"check_same_thread": False}
        _ENGINE = create_engine(url, **kwargs)
    return _ENGINE


# --- 스키마 (user_id 포함) ---------------------------------------------------
metadata = MetaData()

users = Table(
    "users", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("email", String(255), unique=True, nullable=False),
    Column("password_hash", Text, nullable=False),
    Column("salt", String(64), nullable=False),
    Column("created_at", String(40), nullable=False),
)

user_secrets = Table(
    "user_secrets", metadata,
    Column("user_id", Integer, primary_key=True),
    Column("name", String(40), primary_key=True),
    Column("value", Text, nullable=False),
)


def _data_table(name: str, *cols: Column) -> Table:
    """user_id + id 복합 PK 를 가진 데이터 테이블 정의 헬퍼."""
    return Table(
        name, metadata,
        Column("user_id", Integer, primary_key=True),
        Column("id", String(255), primary_key=True),
        *cols,
        Column("raw", Text),
    )


sales = _data_table(
    "sales",
    Column("recognition_date", String(10)), Column("order_id", String(128)),
    Column("product_name", Text), Column("quantity", Integer),
    Column("sale_amount", Numeric), Column("commission", Numeric),
)
settlements = _data_table(
    "settlements",
    Column("settlement_date", String(10)), Column("recognition_month", String(7)),
    Column("sale_amount", Numeric), Column("commission", Numeric),
    Column("discount", Numeric), Column("refund", Numeric),
    Column("settlement_amount", Numeric), Column("status", String(40)),
)
ad_costs = _data_table(
    "ad_costs",
    Column("date", String(10)), Column("campaign", Text), Column("ad_cost", Numeric),
)
tax_invoices = _data_table(
    "tax_invoices",
    Column("issue_date", String(10)), Column("invoice_type", String(10)),
    Column("partner_name", Text), Column("partner_biz_no", String(40)),
    Column("supply_amount", Numeric), Column("tax_amount", Numeric),
    Column("total_amount", Numeric), Column("due_date", String(10)),
    Column("paid_date", String(10)), Column("settled", Integer),
)
bank_balances = _data_table(
    "bank_balances",
    Column("as_of_date", String(10)), Column("bank", String(40)),
    Column("account_name", Text), Column("account_no", String(40)),
    Column("balance", Numeric),
)
scheduled_payments = _data_table(
    "scheduled_payments",
    Column("due_date", String(10)), Column("payee", Text),
    Column("pay_type", String(10)), Column("amount", Numeric), Column("paid", Integer),
)

DATA_TABLES = {
    "sales": sales, "settlements": settlements, "ad_costs": ad_costs,
    "tax_invoices": tax_invoices, "bank_balances": bank_balances,
    "scheduled_payments": scheduled_payments,
}


def init_db() -> None:
    """모든 테이블 생성 (idempotent)."""
    metadata.create_all(engine())


# --- 공통 연산 --------------------------------------------------------------
def upsert(table_name: str, rows: Iterable[dict[str, Any]], user_id: int) -> int:
    """rows 에 user_id 를 주입해 (user_id, id) 기준 upsert. 삽입/갱신 건수 반환."""
    tbl = DATA_TABLES[table_name]
    rows = list(rows)
    if not rows:
        return 0
    norm = []
    for r in rows:
        r = dict(r)
        r["user_id"] = user_id
        if isinstance(r.get("raw"), (dict, list)):
            r["raw"] = json.dumps(r["raw"], ensure_ascii=False)
        norm.append(r)

    dialect = engine().dialect.name
    ins = pg_insert(tbl) if dialect == "postgresql" else sqlite_insert(tbl)
    stmt = ins.values(norm)
    update_cols = {
        c.name: getattr(stmt.excluded, c.name)
        for c in tbl.columns if c.name not in ("user_id", "id")
    }
    stmt = stmt.on_conflict_do_update(index_elements=["user_id", "id"], set_=update_cols)
    with engine().begin() as conn:
        conn.execute(stmt)
    return len(norm)


def read_df(table_name: str, user_id: int) -> pd.DataFrame:
    """해당 유저의 테이블 전체를 DataFrame 으로. 테이블 없으면 빈 DF."""
    try:
        return pd.read_sql(
            text(f"SELECT * FROM {table_name} WHERE user_id = :uid"),
            engine(), params={"uid": user_id},
        )
    except Exception:
        return pd.DataFrame()


def clear_user(user_id: int) -> None:
    """해당 유저의 모든 데이터 삭제 (초기화)."""
    with engine().begin() as conn:
        for name in DATA_TABLES:
            conn.execute(text(f"DELETE FROM {name} WHERE user_id = :uid"), {"uid": user_id})
