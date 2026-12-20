import httpx
import openai
import pytest

from meeting.llm import LLMUnavailable, OpenAICompatibleClient, assert_internal_llm_url


class _Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class FakeOpenAISDK:
    def __init__(self, content="", error=None):
        self.content, self.error, self.last_kwargs = content, error, None
        self.chat = _Obj(completions=_Obj(create=self._create))
        self.models = _Obj(list=self._list)

    def _create(self, **kw):
        self.last_kwargs = kw
        if self.error:
            raise self.error
        return _Obj(choices=[_Obj(message=_Obj(content=self.content))])

    def _list(self):
        if self.error:
            raise self.error
        return []


@pytest.mark.parametrize("url", ["https://api.openai.com/v1", "https://API.Anthropic.com",
                                 "https://x.openai.azure.com/v1", "https://openrouter.ai/api/v1"])
def test_external_llm_urls_are_rejected(url):
    with pytest.raises(ValueError, match="사내 모델만"):
        assert_internal_llm_url(url)


@pytest.mark.parametrize("url", ["http://localhost:8000/v1", "http://10.0.3.7:8000/v1",
                                 "http://llm.corp.internal/v1"])
def test_internal_urls_are_allowed(url):
    assert_internal_llm_url(url)


def test_complete_returns_first_choice_with_temperature_zero():
    fake_sdk = FakeOpenAISDK(content="요약")
    c = OpenAICompatibleClient("http://localhost:8000/v1", "m", client=fake_sdk)
    assert c.complete("sys", "user") == "요약"
    assert fake_sdk.last_kwargs["temperature"] == 0
    assert [m["role"] for m in fake_sdk.last_kwargs["messages"]] == ["system", "user"]


def test_connection_error_becomes_llm_unavailable():
    err = openai.APIConnectionError(request=httpx.Request("POST", "http://x"))
    c = OpenAICompatibleClient("http://localhost:8000/v1", "m", client=FakeOpenAISDK(error=err))
    with pytest.raises(LLMUnavailable):
        c.complete("s", "u")
    with pytest.raises(LLMUnavailable):
        c.check()


def test_digests_table_exists(engine):
    with engine.connect() as c:
        ddl = c.exec_driver_sql("SHOW CREATE TABLE digests").one()[1]
    assert "UNIQUE KEY" in ddl and "week_start" in ddl
