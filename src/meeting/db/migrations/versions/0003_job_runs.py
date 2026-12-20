"""job_runs table (설계 5.6, 5단계)

Revision ID: 0003
Revises: 0002
"""
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

TABLE_OPTS = "ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci"


def upgrade() -> None:
    op.execute(f"""
    CREATE TABLE job_runs (
      id          BIGINT AUTO_INCREMENT PRIMARY KEY,
      job         VARCHAR(32) NOT NULL,
      started_at  DATETIME(6) NOT NULL,
      finished_at DATETIME(6) NULL,
      status      ENUM('running','ok','warning','deferred','failed') NOT NULL,
      summary     VARCHAR(2000) NOT NULL DEFAULT '',
      KEY ix_job_started (job, started_at)
    ) {TABLE_OPTS}""")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS job_runs")
