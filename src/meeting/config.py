import re
from functools import lru_cache
from typing import Literal

from pydantic import Field, ValidationInfo, field_validator, model_validator
from sqlalchemy.engine import URL, make_url
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MEETING_", env_file=".env", extra="ignore")

    # DB 접속: 주소 하나(database_url) 또는 항목별(db_*). 항목별이면 비밀번호에 기호가 있어도 된다.
    database_url: str = ""
    db_host: str = ""
    db_port: int = 3306
    db_user: str = ""
    db_password: str = ""
    db_name: str = "meeting"
    # 서버가 암호화를 지원하지 않으면 접속하지 않는다. CA 파일을 주면 서버 인증서도 검증한다.
    db_require_tls: bool = False
    db_ssl_ca: str = ""
    backup_dir: str = ""  # 매일 작업이 백업이 끊겼는지 확인할 폴더 (비우면 확인하지 않음)
    slack_bot_token: str = ""
    slack_workspace_domain: str = ""
    slack_team_id: str = ""  # 로그인 허용 워크스페이스 (T로 시작)
    slack_client_id: str = ""
    slack_client_secret: str = ""
    session_secret: str = ""
    public_url: str = ""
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
    schedule_digest_cron: str = "0 16 * * fri"  # 비우면 주간 자료를 만들지 않음
    retention_days: int = Field(365, ge=31)
    ops_slack_channel: str = ""  # 실패 알림을 보낼 Slack 채널 ID (비우면 로그에만 남김)
    digest_retry_minutes: int = 60
    digest_max_retries: int = 3

    @field_validator("public_url")
    @classmethod
    def _strip_public_url(cls, v: str) -> str:
        return v.strip().rstrip("/")

    @field_validator("slack_team_id")
    @classmethod
    def _check_team_id(cls, v: str) -> str:
        v = v.strip()
        # 브라우저 주소(client/T.../C...)에서 채널 ID까지 복사하면 아무도 로그인할 수 없게 된다.
        if v and not re.fullmatch(r"T[0-9A-Z]+", v):
            raise ValueError(f"T로 시작하는 워크스페이스 ID만 넣으세요 ('/'와 채널 ID는 빼고): {v!r}")
        return v

    @field_validator("schedule_collect_cron", "schedule_digest_cron")
    @classmethod
    def _check_cron(cls, v: str, info: ValidationInfo) -> str:
        if not v.strip() and info.field_name == "schedule_digest_cron":
            return ""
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

    @model_validator(mode="after")
    def _build_database_url(self) -> "Settings":
        if not self.database_url:
            if not self.db_host:
                raise ValueError("MEETING_DATABASE_URL 또는 MEETING_DB_HOST를 설정하세요")
            self.database_url = URL.create(
                "mysql+pymysql", username=self.db_user or None, password=self.db_password or None,
                host=self.db_host, port=self.db_port, database=self.db_name,
                query={"charset": "utf8mb4"},
            ).render_as_string(hide_password=False)
        # 접속 주소에 합쳐야 앱, 명령어, Alembic이 모두 같은 규칙을 따른다 (make_engine이 해석)
        tls = {}
        if self.db_require_tls:
            tls["require_tls"] = "1"
        if self.db_ssl_ca:
            tls["ssl_ca"] = self.db_ssl_ca
            # 사설 IP로 접속하므로 인증서의 이름은 맞지 않는다. 발급한 CA만 확인한다.
            tls["ssl_check_hostname"] = "false"
        if tls:
            self.database_url = make_url(self.database_url).update_query_dict(tls).render_as_string(
                hide_password=False)
        return self

    @property
    def discord_member_role_id_list(self) -> tuple[str, ...]:
        return tuple(r.strip() for r in self.discord_member_role_ids.split(",") if r.strip())

    @property
    def llm_allowed_domain_list(self) -> tuple[str, ...]:
        return tuple(d.strip() for d in self.llm_allowed_domains.split(",") if d.strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()
