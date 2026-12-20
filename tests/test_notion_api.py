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
