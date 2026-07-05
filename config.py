"""프로젝트 전역 설정 및 상수.

.env 파일에서 쿠팡 OpenAPI 인증 정보를 읽어오고,
API 엔드포인트 경로와 DB 위치 같은 상수를 한곳에 모아둔다.
"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

# 프로젝트 루트 (이 파일이 있는 폴더)
BASE_DIR = Path(__file__).resolve().parent

# .env 로딩
load_dotenv(BASE_DIR / ".env")

# --- 쿠팡 OpenAPI 인증 정보 -------------------------------------------------
ACCESS_KEY = os.getenv("COUPANG_ACCESS_KEY", "")
SECRET_KEY = os.getenv("COUPANG_SECRET_KEY", "")
VENDOR_ID = os.getenv("COUPANG_VENDOR_ID", "")
API_HOST = os.getenv("COUPANG_API_HOST", "https://api-gateway.coupang.com")

# --- API 엔드포인트 경로 ----------------------------------------------------
# 실제 필드/경로 세부는 최초 실호출 응답으로 확정한다(계획서 참고).
# 매출내역 조회 (매출 인식 기준 일별 판매 상세)
REVENUE_HISTORY_PATH = (
    "/v2/providers/openapi/apis/api/v1/revenue-history"
)
# 정산내역 조회 (판매 인식 월 기준 정산/예정정산 상세)
SETTLEMENT_HISTORY_PATH = (
    "/v2/providers/marketplace_openapi/apis/api/v1/settlement-histories"
)

# --- 저장소 -----------------------------------------------------------------
DB_PATH = BASE_DIR / "coupang_finance.db"
DATA_DIR = BASE_DIR / "data"          # 광고비 CSV 등 원본 업로드 위치
DATA_DIR.mkdir(exist_ok=True)


def secret(name: str, default: str = "") -> str:
    """배포 공용 시크릿 리졸버: 환경변수 → Streamlit secrets 순으로 조회.

    로컬은 .env(환경변수), Streamlit Cloud 는 st.secrets 를 쓴다.
    """
    val = os.getenv(name)
    if val:
        return val
    try:
        import streamlit as st  # 배포 환경에서만 존재
        if name in st.secrets:
            return str(st.secrets[name])
    except Exception:
        pass
    return default


def require_credentials() -> None:
    """인증 정보가 비어 있으면 친절한 오류를 발생시킨다."""
    missing = [
        name
        for name, val in (
            ("COUPANG_ACCESS_KEY", ACCESS_KEY),
            ("COUPANG_SECRET_KEY", SECRET_KEY),
            ("COUPANG_VENDOR_ID", VENDOR_ID),
        )
        if not val
    ]
    if missing:
        raise RuntimeError(
            "쿠팡 API 인증 정보가 없습니다. .env.example 을 .env 로 복사한 뒤 "
            f"다음 값을 채워주세요: {', '.join(missing)}"
        )
