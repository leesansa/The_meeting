"""사내 LLM 클라이언트 (설계 5.4.1). 외부 LLM API는 쓰지 않는다."""
import ipaddress
from typing import Protocol
from urllib.parse import urlparse

EXTERNAL_LLM_DOMAINS = (
    "openai.com", "openai.azure.com", "anthropic.com", "googleapis.com", "mistral.ai",
    "cohere.ai", "cohere.com", "groq.com", "together.xyz", "together.ai", "openrouter.ai",
    "deepseek.com", "x.ai",
)


class LLMUnavailable(RuntimeError):
    """사내 LLM 서버에 닿지 않음. 외부 API로 대신 보내지 않는다."""


class LLMRequestError(RuntimeError):
    """서버가 이 요청만 거절함(예: 입력이 모델 한도를 넘음). 해당 스레드만 실패로 센다."""


class LLMClient(Protocol):
    model: str

    def complete(self, system: str, user: str) -> str: ...

    def check(self) -> None: ...


def _under(host: str, domain: str) -> bool:
    domain = domain.strip().strip(".").lower()
    return bool(domain) and (host == domain or host.endswith("." + domain))


def assert_internal_llm_url(url: str, allowed_domains: tuple[str, ...] = ()) -> None:
    """허용 목록 방식: localhost, 사설·루프백 IP, 설정한 사내 도메인만 통과한다."""
    host = (urlparse(url).hostname or "").lower().rstrip(".")
    if any(_under(host, d) for d in EXTERNAL_LLM_DOMAINS):
        raise ValueError(f"외부 LLM 주소는 사용할 수 없습니다 (사내 모델만 사용): {host}")
    if host == "localhost":
        return
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None and (ip.is_private or ip.is_loopback) and not ip.is_global:
        return
    if ip is None and any(_under(host, d) for d in allowed_domains):
        return
    raise ValueError(
        f"사내 LLM 주소로 확인되지 않습니다 (사내 모델만 사용): {host}. "
        "localhost, 사설 IP, 또는 MEETING_LLM_ALLOWED_DOMAINS에 등록한 사내 도메인만 쓸 수 있습니다.")


class OpenAICompatibleClient:
    """vLLM 등 OpenAI 호환 서버(/v1/chat/completions)를 부른다."""

    def __init__(self, base_url: str, model: str, api_key: str = "EMPTY",
                 timeout_s: float = 300, client=None, allowed_domains: tuple[str, ...] = ()):
        assert_internal_llm_url(base_url, allowed_domains)
        self.base_url = base_url
        self.model = model
        if client is None:
            import openai
            client = openai.OpenAI(base_url=base_url, api_key=api_key, timeout=timeout_s, max_retries=1,
                                   http_client=openai.DefaultHttpxClient(follow_redirects=False))
        self._client = client

    @classmethod
    def from_settings(cls, s) -> "OpenAICompatibleClient":
        return cls(s.llm_base_url, s.llm_model, s.llm_api_key, s.llm_timeout_s,
                   allowed_domains=s.llm_allowed_domain_list)

    def _unavailable(self, e: Exception) -> LLMUnavailable:
        return LLMUnavailable(f"사내 LLM 서버에 연결할 수 없습니다 ({self.base_url}): {e}")

    def check(self) -> None:
        import openai
        if not self.model:
            raise ValueError("MEETING_LLM_MODEL을 설정하세요")
        try:
            self._client.models.list()
        except (openai.APIConnectionError, openai.APITimeoutError, openai.InternalServerError) as e:
            raise self._unavailable(e) from e
        except openai.APIStatusError as e:
            if 300 <= e.status_code < 400:
                raise self._unavailable(e) from e
            raise

    def complete(self, system: str, user: str) -> str:
        import openai
        try:
            resp = self._client.chat.completions.create(
                model=self.model, temperature=0,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            )
        except (openai.APIConnectionError, openai.APITimeoutError, openai.InternalServerError) as e:
            raise self._unavailable(e) from e
        except (openai.BadRequestError, openai.UnprocessableEntityError) as e:
            raise LLMRequestError(str(e)) from e
        except openai.APIStatusError as e:
            if 300 <= e.status_code < 400:
                raise self._unavailable(e) from e
            raise
        return resp.choices[0].message.content or ""
