"""Notion API 공용 호출 규칙: 초당 약 3건, 일시 오류는 최대 3번 재시도.

재시도는 여기 한 곳에서만 한다(클라이언트는 retry=False로 만든다).
429는 Notion이 알려준 Retry-After 초(최대 60초)만큼, 그 밖의 일시 오류는 1·2·4초 기다린다.
"""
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


def _wait_for(e: Exception, attempt: int) -> float:
    if isinstance(e, APIResponseError) and e.status == 429:
        value = (e.headers or {}).get("retry-after")
        try:
            return min(float(value), MAX_RETRY_AFTER_S)
        except (TypeError, ValueError):
            pass
    return RETRY_WAITS[attempt]


class NotionCaller:
    def __init__(self, sleep=time.sleep, min_interval_s: float = 0.35):
        self._sleep = sleep
        self._min_interval = min_interval_s
        self._last_call = 0.0

    def call(self, fn, **kwargs):
        for attempt in range(len(RETRY_WAITS) + 1):
            wait = self._min_interval - (time.monotonic() - self._last_call)
            if wait > 0:
                self._sleep(wait)
            self._last_call = time.monotonic()
            try:
                return fn(**kwargs)
            except Exception as e:
                if not _retryable(e) or attempt == len(RETRY_WAITS):
                    raise
                self._sleep(_wait_for(e, attempt))
