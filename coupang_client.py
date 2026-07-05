"""쿠팡 OpenAPI 클라이언트.

핵심은 HMAC-SHA256 서명을 만들어 Authorization 헤더를 조립하는 것이다.
쿠팡은 다음 형식을 요구한다:

    Authorization: CEA algorithm=HmacSHA256, access-key={ACCESS_KEY},
                   signed-date={DATESTR}, signature={SIGNATURE}

- signed-date : GMT 기준 "yyMMdd'T'HHmmss'Z'" (예: 260705T091530Z)
- message     : signed-date + method + path + query   (문자열 단순 연결)
- signature   : HMAC_SHA256(secret_key, message) 를 hex 로 인코딩
- query 는 '?' 를 제외한 쿼리스트링만 사용한다.
"""
from __future__ import annotations

import hashlib
import hmac
import time
from typing import Any, Optional
from urllib.parse import urlencode

import requests

import config


def _signed_date(epoch: Optional[float] = None) -> str:
    """GMT 기준 yyMMdd'T'HHmmss'Z' 포맷 문자열 생성."""
    t = time.gmtime(epoch) if epoch is not None else time.gmtime()
    return time.strftime("%y%m%dT%H%M%SZ", t)


def generate_signature(
    method: str,
    path: str,
    query: str,
    secret_key: str,
    access_key: str,
    datetime_str: Optional[str] = None,
) -> tuple[str, str]:
    """(authorization_header, signed_date) 를 반환.

    query 는 '?' 없이 key=value&... 형태이거나 빈 문자열이어야 한다.
    datetime_str 를 넘기면(테스트용) 고정 서명을 만들 수 있다.
    """
    datetime_str = datetime_str or _signed_date()
    message = datetime_str + method.upper() + path + query
    signature = hmac.new(
        secret_key.encode("utf-8"),
        message.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    authorization = (
        "CEA algorithm=HmacSHA256, "
        f"access-key={access_key}, "
        f"signed-date={datetime_str}, "
        f"signature={signature}"
    )
    return authorization, datetime_str


class CoupangClient:
    """쿠팡 OpenAPI GET 요청 래퍼."""

    def __init__(
        self,
        access_key: str = config.ACCESS_KEY,
        secret_key: str = config.SECRET_KEY,
        vendor_id: str = config.VENDOR_ID,
        host: str = config.API_HOST,
        timeout: int = 30,
        max_retries: int = 4,
    ) -> None:
        self.access_key = access_key
        self.secret_key = secret_key
        self.vendor_id = vendor_id
        self.host = host.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self._session = requests.Session()

    def get(self, path: str, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        """서명된 GET 요청을 보내고 JSON(dict)을 반환한다.

        쿠팡 서명은 query 파라미터 순서에 민감하므로, urlencode 로 만든
        문자열을 서명과 실제 요청에 동일하게 사용한다.
        """
        params = params or {}
        # 쿠팡 서명 규격: query 는 정렬하지 않고 전달 순서를 그대로 사용한다.
        query = urlencode(params, doseq=True)

        authorization, _ = generate_signature(
            method="GET",
            path=path,
            query=query,
            secret_key=self.secret_key,
            access_key=self.access_key,
        )

        url = f"{self.host}{path}"
        if query:
            url = f"{url}?{query}"

        headers = {
            "Authorization": authorization,
            "X-Requested-By": self.vendor_id,
            "Content-Type": "application/json;charset=UTF-8",
        }

        # 429(호출 빈도 제한) 발생 시 지수 백오프로 재시도한다.
        backoff = 2.0
        for attempt in range(self.max_retries + 1):
            resp = self._session.get(url, headers=headers, timeout=self.timeout)
            if resp.status_code == 429 and attempt < self.max_retries:
                time.sleep(backoff)
                backoff *= 2
                continue
            break

        if resp.status_code != 200:
            raise CoupangAPIError(
                f"쿠팡 API 오류 {resp.status_code} ({path}): {resp.text[:500]}"
            )
        return resp.json()


class CoupangAPIError(RuntimeError):
    """쿠팡 API 가 200 이 아닌 응답을 반환했을 때."""
