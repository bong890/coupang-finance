"""HMAC 서명 로직 단위 검증.

실행: python test_client.py
쿠팡 API 키 없이도 서명 문자열이 규격대로 만들어지는지 확인한다.
"""
import hashlib
import hmac

from coupang_client import generate_signature


def test_signature_deterministic():
    """고정 입력 → 예상되는 HMAC hex 및 헤더 형식 검증."""
    method = "GET"
    path = "/v2/providers/openapi/apis/api/v1/revenue-history"
    query = "vendorId=A00000000&recognitionDateFrom=2026-06-01&recognitionDateTo=2026-06-30"
    secret = "test-secret-key"
    access = "test-access-key"
    fixed_date = "260705T091530Z"

    # 기대 서명 직접 계산
    message = fixed_date + method + path + query
    expected_sig = hmac.new(
        secret.encode(), message.encode(), hashlib.sha256
    ).hexdigest()

    auth, date = generate_signature(
        method, path, query, secret, access, datetime_str=fixed_date
    )

    assert date == fixed_date
    assert f"signature={expected_sig}" in auth
    assert "algorithm=HmacSHA256" in auth
    assert f"access-key={access}" in auth
    assert f"signed-date={fixed_date}" in auth
    print("OK: 서명 형식 및 HMAC 값 일치")
    print("  ", auth)


def test_empty_query():
    """쿼리가 비어도 서명이 생성되는지."""
    auth, _ = generate_signature(
        "GET", "/some/path", "", "s", "a", datetime_str="260101T000000Z"
    )
    assert "signature=" in auth
    print("OK: 빈 쿼리 서명 생성")


if __name__ == "__main__":
    test_signature_deterministic()
    test_empty_query()
    print("\n전체 통과")
