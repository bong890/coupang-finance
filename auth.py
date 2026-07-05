"""인증 · 멀티테넌트 (SQLAlchemy 기반, SQLite/Postgres 공용).

- users / user_secrets 테이블은 store.py 에 정의(같은 DB).
- 비밀번호: PBKDF2-HMAC-SHA256(솔트).
- API 키: Fernet 대칭 암호화 저장. 마스터키는 APP_SECRET_KEY 환경변수 우선,
  없으면 로컬 .app_secret 파일(개발용).
- 데이터 격리: 유저마다 user_id 로 구분(별도 DB 파일 아님).
"""
from __future__ import annotations

import hashlib
import os
import secrets
from datetime import datetime, timezone
from typing import Optional

from cryptography.fernet import Fernet
from sqlalchemy import text

import config
import store

_SECRET_FILE = config.BASE_DIR / ".app_secret"
_KEY_NAMES = ("coupang_access", "coupang_secret", "coupang_vendor", "gemini_key")


# --- 마스터 암호화 키 --------------------------------------------------------
def _fernet() -> Fernet:
    key = config.secret("APP_SECRET_KEY")
    if not key:
        if _SECRET_FILE.exists():
            key = _SECRET_FILE.read_text().strip()
        else:
            key = Fernet.generate_key().decode()
            _SECRET_FILE.write_text(key)
    return Fernet(key.encode() if isinstance(key, str) else key)


def init_app_db() -> None:
    store.init_db()


# --- 비밀번호 ----------------------------------------------------------------
def _hash_pw(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000).hex()


# --- 회원가입 / 로그인 -------------------------------------------------------
def signup(email: str, password: str) -> tuple[bool, str]:
    email = (email or "").strip().lower()
    if "@" not in email or len(password or "") < 8:
        return False, "이메일 형식과 8자 이상 비밀번호가 필요합니다."
    init_app_db()
    salt = secrets.token_hex(16)
    try:
        with store.engine().begin() as c:
            c.execute(
                text("INSERT INTO users(email, password_hash, salt, created_at) "
                     "VALUES(:e,:h,:s,:t)"),
                {"e": email, "h": _hash_pw(password, salt), "s": salt,
                 "t": datetime.now(timezone.utc).isoformat()},
            )
        return True, "가입 완료. 로그인하세요."
    except Exception as ex:  # noqa: BLE001
        if "unique" in str(ex).lower() or "duplicate" in str(ex).lower():
            return False, "이미 가입된 이메일입니다."
        return False, f"가입 실패: {ex}"


def login(email: str, password: str) -> Optional[dict]:
    email = (email or "").strip().lower()
    init_app_db()
    with store.engine().connect() as c:
        row = c.execute(text("SELECT * FROM users WHERE email=:e"), {"e": email}).mappings().first()
    if not row:
        return None
    if _hash_pw(password, row["salt"]) != row["password_hash"]:
        return None
    return {"id": row["id"], "email": row["email"]}


# --- 유저별 API 키 (암호화) --------------------------------------------------
def set_secret(user_id: int, name: str, value: str) -> None:
    if name not in _KEY_NAMES:
        raise ValueError(f"알 수 없는 키: {name}")
    init_app_db()
    enc = _fernet().encrypt((value or "").encode()).decode()
    dialect = store.engine().dialect.name
    with store.engine().begin() as c:
        if dialect == "postgresql":
            c.execute(
                text("INSERT INTO user_secrets(user_id,name,value) VALUES(:u,:n,:v) "
                     "ON CONFLICT(user_id,name) DO UPDATE SET value=EXCLUDED.value"),
                {"u": user_id, "n": name, "v": enc},
            )
        else:
            c.execute(
                text("INSERT INTO user_secrets(user_id,name,value) VALUES(:u,:n,:v) "
                     "ON CONFLICT(user_id,name) DO UPDATE SET value=excluded.value"),
                {"u": user_id, "n": name, "v": enc},
            )


def get_secret(user_id: int, name: str) -> str:
    with store.engine().connect() as c:
        row = c.execute(
            text("SELECT value FROM user_secrets WHERE user_id=:u AND name=:n"),
            {"u": user_id, "n": name},
        ).first()
    if not row:
        return ""
    try:
        return _fernet().decrypt(row[0].encode()).decode()
    except Exception:
        return ""


def get_secrets(user_id: int) -> dict[str, str]:
    return {name: get_secret(user_id, name) for name in _KEY_NAMES}
