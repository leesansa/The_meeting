import pytest

from meeting.notion_api import NotionCaller
from tests.fakes import notion_error


def scripted(*outcomes):
    items = list(outcomes)

    def fn(**kw):
        r = items.pop(0)
        if isinstance(r, Exception):
            raise r
        return r
    return fn


def test_caller_waits_between_calls_and_retries_rate_limited():
    slept = []
    c = NotionCaller(sleep=slept.append, min_interval_s=0.35)
    assert c.call(scripted(notion_error("rate_limited", 429), "ok")) == "ok"
    assert 1 in slept
    slept.clear()
    c.call(scripted("a"))
    c.call(scripted("b"))
    assert slept and all(0 < s <= 0.35 for s in slept)


def test_caller_gives_up_after_three_retries_and_does_not_retry_validation_errors():
    c = NotionCaller(sleep=lambda s: None)
    with pytest.raises(Exception):
        c.call(scripted(*[notion_error("rate_limited", 429)] * 4))
    fn = scripted(notion_error("validation_error", 400), "never")
    with pytest.raises(Exception):
        c.call(fn)


# --- 미뤄둔 문제 정리: 재시도 한 곳으로 ---
def _rate_limited(retry_after):
    import httpx
    from notion_client.errors import APIErrorCode, APIResponseError
    return APIResponseError(APIErrorCode.RateLimited, 429, "slow down", httpx.Headers({"Retry-After": retry_after}), "")


def test_from_settings_disables_library_retry():
    from meeting.collectors.notion import NotionCollector
    from meeting.config import Settings
    from meeting.digest.notion import NotionPublisher
    s = Settings(database_url="x", _env_file=None, notion_reader_token="r", notion_token="t",
                 notion_digest_database_id="d")
    assert NotionCollector.from_settings(s)._client.options.retry is False
    assert NotionPublisher.from_settings(s)._client.options.retry is False


def test_rate_limit_waits_retry_after_seconds():
    slept = []
    c = NotionCaller(sleep=slept.append, min_interval_s=0)
    assert c.call(scripted(_rate_limited("7"), "ok")) == "ok"
    assert 7 in slept


def test_retry_after_is_capped_and_parsed_safely():
    slept = []
    c = NotionCaller(sleep=slept.append, min_interval_s=0)
    c.call(scripted(_rate_limited("3600"), _rate_limited("soon"), "ok"))
    assert slept == [60, 2]


def test_timeouts_and_unknown_5xx_are_retried():
    from notion_client.errors import RequestTimeoutError, UnknownHTTPResponseError
    calls = []
    outcomes = [RequestTimeoutError(), UnknownHTTPResponseError(502), "ok"]

    def fn(**kw):
        calls.append(1)
        r = outcomes.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    assert NotionCaller(sleep=lambda s: None, min_interval_s=0).call(fn) == "ok"
    assert len(calls) == 3


def test_unknown_4xx_is_not_retried():
    from notion_client.errors import UnknownHTTPResponseError
    with pytest.raises(UnknownHTTPResponseError):
        NotionCaller(sleep=lambda s: None, min_interval_s=0).call(
            scripted(UnknownHTTPResponseError(418), "never"))


# --- 최종 검토 수정 ---
def test_non_idempotent_calls_retry_only_rate_limits():
    """페이지 만들기·블록 붙이기는 시간 초과나 5xx 뒤에 이미 반영됐을 수 있어 다시 보내지 않는다."""
    from notion_client.errors import RequestTimeoutError
    c = NotionCaller(sleep=lambda s: None, min_interval_s=0)
    with pytest.raises(RequestTimeoutError):
        c.call(scripted(RequestTimeoutError(), "dup"), idempotent=False)
    with pytest.raises(Exception):
        c.call(scripted(notion_error("internal_server_error", 500), "dup"), idempotent=False)
    assert c.call(scripted(_rate_limited("1"), "ok"), idempotent=False) == "ok"


def test_negative_or_nan_retry_after_uses_default_wait():
    slept = []
    c = NotionCaller(sleep=slept.append, min_interval_s=0)
    assert c.call(scripted(_rate_limited("-5"), _rate_limited("nan"), "ok")) == "ok"
    assert slept == [1, 2]


def test_publisher_does_not_resend_page_create_after_timeout():
    from datetime import date

    from notion_client.errors import RequestTimeoutError

    from meeting.digest.notion import NotionPublisher

    class Pages:
        def __init__(self):
            self.creates = 0

        def create(self, **kw):
            self.creates += 1
            raise RequestTimeoutError()

    class Client:
        pages = Pages()

    client = Client()
    pub = NotionPublisher(client, "db", sleep=lambda s: None, min_interval_s=0)
    with pytest.raises(RequestTimeoutError):
        pub.publish("제목", date(2026, 12, 14), [], None)
    assert client.pages.creates == 1
