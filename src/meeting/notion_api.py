"""Notion API 공용 호출 규칙: 초당 약 3건, 일시 오류는 1·2·4초 기다리며 최대 3번 재시도."""
import time

from notion_client import APIResponseError

RETRY_CODES = {"rate_limited", "internal_server_error", "service_unavailable", "gateway_timeout"}
RETRY_WAITS = (1, 2, 4)


def is_not_found(e: Exception) -> bool:
    return isinstance(e, APIResponseError) and str(e.code) in {"object_not_found", "restricted_resource"}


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
            except APIResponseError as e:
                retryable = str(e.code) in RETRY_CODES or (e.status or 0) >= 500
                if not retryable or attempt == len(RETRY_WAITS):
                    raise
                self._sleep(RETRY_WAITS[attempt])
