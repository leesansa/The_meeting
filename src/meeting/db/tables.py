"""테이블 정의 (설계 5.3). 실제 생성은 Alembic 마이그레이션이 한다."""
from sqlalchemy import (
    JSON, BigInteger, Boolean, Column, Date, Enum, ForeignKey, MetaData, String,
    Table, Text, UniqueConstraint, Index,
)
from sqlalchemy.dialects.mysql import DATETIME, MEDIUMTEXT

metadata = MetaData()

PLATFORM = Enum("slack", "discord", "notion", name="platform")
DT = DATETIME(fsp=6)

people = Table(
    "people", metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("email", String(255), nullable=False, unique=True),
    Column("name", String(100), nullable=False),
    Column("team", String(100)),
    Column("is_active", Boolean, nullable=False, server_default="1"),
    Column("role", Enum("none", "viewer", "admin", name="role"), nullable=False, server_default="none"),
)

identities = Table(
    "identities", metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("platform", PLATFORM, nullable=False),
    Column("external_id", String(100), nullable=False),
    Column("display_name", String(100)),
    Column("person_id", BigInteger, ForeignKey("people.id"), nullable=True),
    # 관리자가 직접 연결하거나 푼 계정: 이메일 기준 자동 연결이 덮어쓰지 않는다.
    Column("linked_manually", Boolean, nullable=False, server_default="0"),
    UniqueConstraint("platform", "external_id", name="uq_identity"),
)

channels = Table(
    "channels", metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("platform", PLATFORM, nullable=False),
    Column("external_id", String(100), nullable=False),
    Column("name", String(200), nullable=False),
    Column("enabled", Boolean, nullable=False, server_default="0"),
    UniqueConstraint("platform", "external_id", name="uq_channel"),
)

messages = Table(
    "messages", metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("platform", PLATFORM, nullable=False),
    Column("source_id", String(150), nullable=False),
    Column("channel_id", BigInteger, ForeignKey("channels.id"), nullable=False),
    Column("identity_id", BigInteger, ForeignKey("identities.id"), nullable=False),
    Column("thread_key", String(150)),
    Column("kind", Enum("message", "reply", "comment", "page_edit", name="kind"), nullable=False),
    Column("body", MEDIUMTEXT, nullable=False),
    Column("permalink", String(500), nullable=False),
    Column("raw", JSON),
    Column("created_at", DT, nullable=False),
    Column("edited_at", DT),
    Column("deleted", Boolean, nullable=False, server_default="0"),
    UniqueConstraint("platform", "source_id", name="uq_source"),
    Index("ix_identity_time", "identity_id", "created_at"),
    Index("ix_channel_time", "channel_id", "created_at"),
    Index("ix_messages_created_at", "created_at"),  # 보관 기간 정리 (0005)
)

collection_state = Table(
    "collection_state", metadata,
    Column("channel_id", BigInteger, ForeignKey("channels.id"), primary_key=True),
    Column("cursor_value", String(200)),
    Column("last_run_at", DT),
    Column("last_error", Text),
)

access_log = Table(
    "access_log", metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("person_id", BigInteger, ForeignKey("people.id"), nullable=False),
    Column("action", String(50), nullable=False),
    Column("params", JSON),
    Column("created_at", DT, nullable=False),
)

digests = Table(
    "digests", metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("week_start", Date, nullable=False, unique=True),
    Column("period_end", DT, nullable=False),
    Column("content_md", MEDIUMTEXT, nullable=False),
    Column("model", String(200), nullable=False),
    Column("notion_page_id", String(100)),
    Column("created_at", DT, nullable=False),
    Column("updated_at", DT, nullable=False),
)

job_runs = Table(
    "job_runs", metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("job", String(32), nullable=False),
    Column("started_at", DT, nullable=False),
    Column("finished_at", DT),
    Column("status", Enum("running", "ok", "warning", "deferred", "failed", name="job_status"), nullable=False),
    Column("summary", String(2000), nullable=False, server_default=""),
    Index("ix_job_started", "job", "started_at"),
)
