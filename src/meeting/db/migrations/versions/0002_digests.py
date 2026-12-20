"""digests table (설계 5.3, 2단계)

Revision ID: 0002
Revises: 0001
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TABLE_OPTS = "ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci"


def upgrade() -> None:
    op.execute(f"""
    CREATE TABLE digests (
      id             BIGINT AUTO_INCREMENT PRIMARY KEY,
      week_start     DATE NOT NULL,
      period_end     DATETIME(6) NOT NULL,
      content_md     MEDIUMTEXT NOT NULL,
      model          VARCHAR(200) NOT NULL,
      notion_page_id VARCHAR(100) NULL,
      created_at     DATETIME(6) NOT NULL,
      updated_at     DATETIME(6) NOT NULL,
      UNIQUE KEY uq_week (week_start)
    ) {TABLE_OPTS}""")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS digests")
