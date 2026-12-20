"""initial schema (설계 5.3)

Revision ID: 0001
"""
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

TABLE_OPTS = "ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci"


def upgrade() -> None:
    op.execute(f"""
    CREATE TABLE people (
      id          BIGINT AUTO_INCREMENT PRIMARY KEY,
      email       VARCHAR(255) NOT NULL UNIQUE,
      name        VARCHAR(100) NOT NULL,
      team        VARCHAR(100),
      is_active   BOOLEAN NOT NULL DEFAULT TRUE,
      role        ENUM('none','viewer','admin') NOT NULL DEFAULT 'none'
    ) {TABLE_OPTS}""")
    op.execute(f"""
    CREATE TABLE identities (
      id           BIGINT AUTO_INCREMENT PRIMARY KEY,
      platform     ENUM('slack','discord','notion') NOT NULL,
      external_id  VARCHAR(100) NOT NULL,
      display_name VARCHAR(100),
      person_id    BIGINT NULL,
      UNIQUE KEY uq_identity (platform, external_id),
      CONSTRAINT fk_identity_person FOREIGN KEY (person_id) REFERENCES people(id)
    ) {TABLE_OPTS}""")
    op.execute(f"""
    CREATE TABLE channels (
      id           BIGINT AUTO_INCREMENT PRIMARY KEY,
      platform     ENUM('slack','discord','notion') NOT NULL,
      external_id  VARCHAR(100) NOT NULL,
      name         VARCHAR(200) NOT NULL,
      enabled      BOOLEAN NOT NULL DEFAULT FALSE,
      UNIQUE KEY uq_channel (platform, external_id)
    ) {TABLE_OPTS}""")
    op.execute(f"""
    CREATE TABLE messages (
      id            BIGINT AUTO_INCREMENT PRIMARY KEY,
      platform      ENUM('slack','discord','notion') NOT NULL,
      source_id     VARCHAR(150) NOT NULL,
      channel_id    BIGINT NOT NULL,
      identity_id   BIGINT NOT NULL,
      thread_key    VARCHAR(150) NULL,
      kind          ENUM('message','reply','comment','page_edit') NOT NULL,
      body          MEDIUMTEXT NOT NULL,
      permalink     VARCHAR(500) NOT NULL,
      raw           JSON,
      created_at    DATETIME(6) NOT NULL,
      edited_at     DATETIME(6) NULL,
      deleted       BOOLEAN NOT NULL DEFAULT FALSE,
      UNIQUE KEY uq_source (platform, source_id),
      KEY ix_identity_time (identity_id, created_at),
      KEY ix_channel_time (channel_id, created_at),
      KEY ix_thread (channel_id, thread_key),
      FULLTEXT KEY ft_body (body) WITH PARSER ngram,
      CONSTRAINT fk_msg_channel FOREIGN KEY (channel_id) REFERENCES channels(id),
      CONSTRAINT fk_msg_identity FOREIGN KEY (identity_id) REFERENCES identities(id)
    ) {TABLE_OPTS}""")
    op.execute(f"""
    CREATE TABLE collection_state (
      channel_id   BIGINT PRIMARY KEY,
      cursor_value VARCHAR(200),
      last_run_at  DATETIME(6),
      last_error   TEXT,
      CONSTRAINT fk_state_channel FOREIGN KEY (channel_id) REFERENCES channels(id)
    ) {TABLE_OPTS}""")
    op.execute(f"""
    CREATE TABLE access_log (
      id          BIGINT AUTO_INCREMENT PRIMARY KEY,
      person_id   BIGINT NOT NULL,
      action      VARCHAR(50) NOT NULL,
      params      JSON,
      created_at  DATETIME(6) NOT NULL,
      KEY ix_access_time (created_at),
      CONSTRAINT fk_access_person FOREIGN KEY (person_id) REFERENCES people(id)
    ) {TABLE_OPTS}""")


def downgrade() -> None:
    for t in ("access_log", "collection_state", "messages", "channels", "identities", "people"):
        op.execute(f"DROP TABLE IF EXISTS {t}")
