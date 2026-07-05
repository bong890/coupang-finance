"""은행(사업자 통장) 연동 계층 — '가용현금'의 원천.

오픈뱅킹(금융결제원)은 핀테크 이용기관 등록이 필요해 소상공인이 바로 쓰기 어렵고,
실무에서는 CODEF '기업 수시입출 거래내역/빠른조회' 같은 스크래핑 API 로 잔액·거래내역을 가져온다.

이 파일은 두 가지를 제공한다:
1. _map_balance() / _map_transaction(): CODEF 응답 1건 -> DB 행 (유연 매핑)
2. collect_balances_codef(): CODEF 실연동 스켈레톤 (API 키/커넥티드ID 준비 시 활성화)

현재 단계에서는 seed_sample.py 가 동일 매핑을 통해 샘플을 적재하므로,
나중에 실연동으로 갈아끼우기 쉽다.
"""
from __future__ import annotations

from typing import Any, Optional

from collectors import _pick, _to_float


def _map_balance(it: dict[str, Any]) -> dict[str, Any]:
    """계좌 잔액 1건(raw) -> bank_balances 행."""
    bank = _pick(it, "bank", "은행", "resBankName", "organization", default="")
    acct_no = str(_pick(it, "accountNo", "계좌번호", "resAccount", default=""))
    as_of = _pick(it, "asOfDate", "기준일", "date", default="")
    return {
        "id": f"{bank}:{acct_no}",
        "as_of_date": str(as_of)[:10],
        "bank": str(bank),
        "account_name": str(_pick(it, "accountName", "별칭", "resAccountName", default="")),
        "account_no": acct_no,
        "balance": _to_float(_pick(it, "balance", "잔액", "resAccountBalance", default=0)),
        "raw": it,
    }


def _map_transaction(it: dict[str, Any]) -> dict[str, Any]:
    """거래내역 1건(raw) -> (미수/미지급 매칭용) 표준 dict. 현재는 참고용."""
    return {
        "date": str(_pick(it, "date", "거래일", "resAccountTrDate", default=""))[:10],
        "amount_in": _to_float(_pick(it, "deposit", "입금", "resAccountIn", default=0)),
        "amount_out": _to_float(_pick(it, "withdraw", "출금", "resAccountOut", default=0)),
        "desc": str(_pick(it, "desc", "적요", "resAccountDesc", default="")),
        "raw": it,
    }


# --- CODEF 실연동 스켈레톤 ---------------------------------------------------
def collect_balances_codef(codef_client: Optional[Any] = None) -> int:
    """CODEF 기업 빠른조회로 계좌 잔액을 수집해 적재.

    실사용에 필요한 것:
      - CODEF 계정/클라이언트ID·시크릿 (OAuth2 토큰)
      - 사용자 은행 계정 연결(커넥티드ID) 또는 공동인증서
    응답을 _map_balance() 로 변환 후 db.upsert_bank_balances() 로 적재한다.
    """
    raise NotImplementedError(
        "CODEF 은행 실연동은 API 키와 커넥티드ID가 필요합니다. 준비되면 이 함수에 "
        "CODEF 요청 로직을 채우고 _map_balance()로 변환해 적재하세요. "
        "그 전까지는 seed_sample.py 로 테스트하세요."
    )
