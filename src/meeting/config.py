from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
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
    discord_member_role_ids: str = ""  # 역할로 채널을 여는 서버의 '전 직원' 역할 ID (쉼표로 구분)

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
    # 5단계: 운영 자동화 (스케줄은 한국 시간 cron)
    schedule_collect_cron: str = "0 3 * * *"
    schedule_digest_cron: str = "0 16 * * fri"
    retention_days: int = Field(365, ge=31)
    ops_slack_channel: str = ""  # 실패 알림을 보낼 Slack 채널 ID (비우면 로그에만 남김)
    digest_retry_minutes: int = 60
    digest_max_retries: int = 3

    @field_validator("schedule_collect_cron", "schedule_digest_cron")
    @classmethod
    def _check_cron(cls, v: str) -> str:
        from apscheduler.triggers.cron import CronTrigger
        fields = v.split()
        # APScheduler는 숫자 요일을 0=월요일로 읽어 일반 cron(0=일요일)과 하루 어긋난다.
        if len(fields) == 5 and any(ch.isdigit() for ch in fields[4]):
            raise ValueError(f"요일은 숫자 대신 mon, tue, wed, thu, fri, sat, sun 이름으로 쓰세요: {v!r}")
        try:
            CronTrigger.from_crontab(v)
        except ValueError as e:
            raise ValueError(f"cron 형식(분 시 일 월 요일)이 아닙니다: {v!r} ({e})") from e
        return v

    @property
    def discord_member_role_id_list(self) -> tuple[str, ...]:
        return tuple(r.strip() for r in self.discord_member_role_ids.split(",") if r.strip())

    @property
    def llm_allowed_domain_list(self) -> tuple[str, ...]:
        return tuple(d.strip() for d in self.llm_allowed_domains.split(",") if d.strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()
