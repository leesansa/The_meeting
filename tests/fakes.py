"""테스트용 가짜 LLM과 가짜 Notion."""
from meeting.llm import LLMUnavailable


class FakeLLM:
    def __init__(self, responses, model="fake", unavailable=False):
        self.responses = list(responses)
        self.model = model
        self.unavailable = unavailable
        self.calls: list[tuple[str, str]] = []

    def check(self) -> None:
        if self.unavailable:
            raise LLMUnavailable("fake llm is down")

    def complete(self, system: str, user: str) -> str:
        if self.unavailable:
            raise LLMUnavailable("fake llm is down")
        self.calls.append((system, user))
        if not self.responses:
            raise AssertionError("FakeLLM: no more scripted responses")
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r
