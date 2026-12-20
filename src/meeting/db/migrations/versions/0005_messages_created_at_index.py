"""messages.created_at 인덱스: 보관 기간 정리가 테이블 전체를 훑지 않게 (미뤄둔 문제 정리 M)

Revision ID: 0005
Revises: 0004
"""
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE INDEX ix_messages_created_at ON messages (created_at)")


def downgrade() -> None:
    op.execute("DROP INDEX ix_messages_created_at ON messages")
