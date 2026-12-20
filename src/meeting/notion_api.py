"""Notion API 공용 호출 규칙: 초당 약 3건, 일시 오류는 최대 3번 재시도.

재시도는 여기 한 곳에서만 한다(클라이언트는 retry=False로 만든다).
429는 Notion이 알려준 Retry-After 초(최대 60초)만큼, 그 밖의 일시 오류는 1·2·4초 기다린다.
"""
import math
import time

import httpx
from notion_client import APIResponseError
from notion_client.errors import RequestTimeoutError, UnknownHTTPResponseError

RETRY_CODES = {"rate_limited", "internal_server_error", "service_unavailable", "gateway_timeout"}
RETRY_WAITS = (1, 2, 4)
MAX_RETRY_AFTER_S = 60


def is_not_found(e: Exception) -> bool:
    return isinstance(e, APIResponseError) and str(e.code) in {"object_not_found", "restricted_resource"}


def make_client(token: str):
    from notion_client import Client
    return Client(auth=token, retry=False)


def _retryable(e: Exception) -> bool:
    if isinstance(e, APIResponseError):
        return str(e.code) in RETRY_CODES or (e.status or 0) >= 500
    if isinstance(e, UnknownHTTPResponseError):
        return (e.status or 0) >= 500
    return isinstance(e, (RequestTimeoutError, httpx.TransportError))


def _rate_limited(e: Exception) -> bool:
    return isinstance(e, APIResponseError) and (e.status == 429 or str(e.code) == "rate_limited")


def _wait_for(e: Exception, attempt: int) -> float:
    if isinstance(e, APIResponseError) and e.status == 429:
        value = (e.headers or {}).get("retry-after")
        try:
            seconds = float(value)
        except (TypeError, ValueError):
            seconds = math.nan
        if math.isfinite(seconds) and seconds >= 0:
            return min(seconds, MAX_RETRY_AFTER_S)
    return RETRY_WAITS[attempt]


class NotionCaller:
    def __init__(self, sleep=time.sleep, min_interval_s: float = 0.35):
        self._sleep = sleep
        self._min_interval = min_interval_s
        self._last_call = 0.0

    def call(self, fn, *, idempotent: bool = True, **kwargs):
        """idempotent=False(페이지 만들기, 블록 붙이기): 시간 초과·5xx 뒤에는 이미 반영됐을 수 있으므로
        요청 제한(429)만 다시 보낸다. 다시 보내면 같은 페이지나 블록이 두 번 생긴다."""
        for attempt in range(len(RETRY_WAITS) + 1):
            wait = self._min_interval - (time.monotonic() - self._last_call)
            if wait > 0:
                self._sleep(wait)
            self._last_call = time.monotonic()
            try:
                return fn(**kwargs)
            except Exception as e:
                retry = _retryable(e) if idempotent else _rate_limited(e)
                if not retry or attempt == len(RETRY_WAITS):
                    raise
                self._sleep(_wait_for(e, attempt))
