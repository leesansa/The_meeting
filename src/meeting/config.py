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

    # 2단계: 사내 LLM (외부 LLM 주소는 거부됨)
    llm_base_url: str = "http://localhost:8000/v1"
    llm_model: str = ""
    llm_api_key: str = "EMPTY"
    llm_timeout_s: float = 300
    digest_max_chars: int = 6000
    # 2단계: Notion 게시
    notion_token: str = ""
    notion_digest_database_id: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
