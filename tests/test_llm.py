from types import SimpleNamespace

import httpx
import httpx2
import openai
import pytest

from meeting.llm import LLMUnavailable, OpenAICompatibleClient, assert_internal_llm_url


class FakeOpenAISDK:
    def __init__(self, content="", error=None):
        self.content, self.error, self.last_kwargs = content, error, None
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))
        self.models = SimpleNamespace(list=self._list)

    def _create(self, **kw):
        self.last_kwargs = kw
        if self.error:
            raise self.error
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=self.content))])

    def _list(self):
        if self.error:
            raise self.error
        return []


@pytest.mark.parametrize("url", ["https://api.openai.com/v1", "https://API.Anthropic.com",
                                 "https://x.openai.azure.com/v1", "https://openrouter.ai/api/v1"])
def test_external_llm_urls_are_rejected(url):
    with pytest.raises(ValueError, match="사내 모델만"):
        assert_internal_llm_url(url)


@pytest.mark.parametrize("url", ["http://localhost:8000/v1", "http://10.0.3.7:8000/v1"])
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


@pytest.mark.parametrize("url", ["https://api.openai.com./v1", "https://api.upstage.ai/v1",
                                 "https://8.8.8.8/v1", "http://llm.corp.internal/v1"])
def test_hosts_outside_the_allowlist_are_rejected(url):
    with pytest.raises(ValueError, match="사내 모델만"):
        assert_internal_llm_url(url)


@pytest.mark.parametrize("url", ["http://localhost:8000/v1", "http://127.0.0.1:8000/v1",
                                 "http://10.0.3.7:8000/v1", "http://192.168.1.5/v1",
                                 "http://llm.corp.internal/v1", "http://gpu1.corp.internal./v1"])
def test_loopback_private_ip_and_configured_internal_domains_are_allowed(url):
    assert_internal_llm_url(url, allowed_domains=("corp.internal",))


def test_external_domain_is_rejected_even_if_allowlisted():
    with pytest.raises(ValueError, match="사내 모델만"):
        assert_internal_llm_url("https://api.openai.com/v1", allowed_domains=("openai.com",))


def _status_error(cls, code):
    req = httpx.Request("POST", "http://x")
    return cls("err", response=httpx.Response(code, request=req), body=None)


def test_server_errors_become_llm_unavailable():
    err = _status_error(openai.InternalServerError, 503)
    c = OpenAICompatibleClient("http://localhost:8000/v1", "m", client=FakeOpenAISDK(error=err))
    with pytest.raises(LLMUnavailable):
        c.complete("s", "u")
    with pytest.raises(LLMUnavailable):
        c.check()


def test_bad_request_becomes_llm_request_error():
    from meeting.llm import LLMRequestError
    err = _status_error(openai.BadRequestError, 400)
    c = OpenAICompatibleClient("http://localhost:8000/v1", "m", client=FakeOpenAISDK(error=err))
    with pytest.raises(LLMRequestError):
        c.complete("s", "u")


@pytest.mark.parametrize("method", ["check", "complete"])
def test_redirect_is_not_followed(monkeypatch, method):
    hosts = []

    def respond(request):
        hosts.append(request.url.host)
        if len(hosts) > 1:
            return httpx2.Response(403)
        return httpx2.Response(307, headers={"Location": "https://other.example/v1"})

    transport = httpx2.MockTransport(respond)
    monkeypatch.setattr(openai.DefaultHttpxClient, "_transport_for_url", lambda self, url: transport)
    client = OpenAICompatibleClient("http://localhost/v1", "model")
    with pytest.raises(LLMUnavailable) as error:
        if method == "check":
            client.check()
        else:
            client.complete("system", "user")
    assert hosts == ["localhost"]
    assert isinstance(error.value.__cause__, openai.APIStatusError)
    assert error.value.__cause__.status_code == 307
