"""사내 LLM 클라이언트 (설계 5.4.1). 외부 LLM API는 쓰지 않는다."""
from typing import Protocol
from urllib.parse import urlparse

EXTERNAL_LLM_DOMAINS = (
    "openai.com", "openai.azure.com", "anthropic.com", "googleapis.com", "mistral.ai",
    "cohere.ai", "cohere.com", "groq.com", "together.xyz", "together.ai", "openrouter.ai",
    "deepseek.com", "x.ai",
)


class LLMUnavailable(RuntimeError):
    """사내 LLM 서버에 닿지 않음. 외부 API로 대신 보내지 않는다."""


class LLMClient(Protocol):
    model: str

    def complete(self, system: str, user: str) -> str: ...

    def check(self) -> None: ...


def assert_internal_llm_url(url: str) -> None:
    host = (urlparse(url).hostname or "").lower()
    for domain in EXTERNAL_LLM_DOMAINS:
        if host == domain or host.endswith("." + domain):
            raise ValueError(f"외부 LLM 주소는 사용할 수 없습니다 (사내 모델만 사용): {host}")


class OpenAICompatibleClient:
    """vLLM 등 OpenAI 호환 서버(/v1/chat/completions)를 부른다."""

    def __init__(self, base_url: str, model: str, api_key: str = "EMPTY",
                 timeout_s: float = 300, client=None):
        assert_internal_llm_url(base_url)
        self.base_url = base_url
        self.model = model
        if client is None:
            import openai
            client = openai.OpenAI(base_url=base_url, api_key=api_key, timeout=timeout_s, max_retries=1)
        self._client = client

    @classmethod
    def from_settings(cls, s) -> "OpenAICompatibleClient":
        return cls(s.llm_base_url, s.llm_model, s.llm_api_key, s.llm_timeout_s)

    def _unavailable(self, e: Exception) -> LLMUnavailable:
        return LLMUnavailable(f"사내 LLM 서버에 연결할 수 없습니다 ({self.base_url}): {e}")

    def check(self) -> None:
        import openai
        if not self.model:
            raise ValueError("MEETING_LLM_MODEL을 설정하세요")
        try:
            self._client.models.list()
        except (openai.APIConnectionError, openai.APITimeoutError) as e:
            raise self._unavailable(e) from e

    def complete(self, system: str, user: str) -> str:
        import openai
        try:
            resp = self._client.chat.completions.create(
                model=self.model, temperature=0,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            )
        except (openai.APIConnectionError, openai.APITimeoutError) as e:
            raise self._unavailable(e) from e
        return resp.choices[0].message.content or ""
