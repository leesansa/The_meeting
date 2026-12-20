from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MEETING_", env_file=".env", extra="ignore")

    database_url: str
    slack_bot_token: str = ""
    slack_workspace_domain: str = ""
    slack_team_id: str = ""  # 로그인 허용 워크스페이스 (T로 시작)
    admin_emails: frozenset[str] = frozenset()
    env: Literal["dev", "prod"] = "prod"
    dev_login_email: str | None = None
    rescan_days: int = 7
    initial_backfill_days: int = 30
    thread_followup_days: int = 30
    # 3단계: Discord (봇 토큰, 서버 ID)
    discord_bot_token: str = ""
    discord_guild_id: str = ""

    # 2단계: 사내 LLM (외부 LLM 주소는 거부됨)
    llm_base_url: str = "http://localhost:8000/v1"
    llm_model: str = ""
    llm_api_key: str = "EMPTY"
    llm_timeout_s: float = 300
    llm_allowed_domains: str = ""  # 사내 LLM 도메인 (쉼표로 구분, 예: corp.internal)
    digest_max_chars: int = 6000
    # 2단계: Notion 게시
    notion_token: str = ""
    notion_digest_database_id: str = ""
    # 4단계: Notion 수집용 연동(읽기 전용, 게시용과 따로)
    notion_reader_token: str = ""

    @property
    def llm_allowed_domain_list(self) -> tuple[str, ...]:
        return tuple(d.strip() for d in self.llm_allowed_domains.split(",") if d.strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()
