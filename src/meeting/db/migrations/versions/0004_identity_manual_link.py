"""identities.linked_manually: 관리자가 직접 연결한 계정 표시 (미뤄둔 문제 정리 H)

Revision ID: 0004
Revises: 0003
"""
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE identities ADD COLUMN linked_manually BOOLEAN NOT NULL DEFAULT 0")
    # 지금까지 관리자가 연결·해제한 계정은 조회 기록에 남아 있다.
    op.execute("""
    UPDATE identities SET linked_manually = 1
    WHERE id IN (
      SELECT identity_id FROM (
        SELECT DISTINCT CAST(JSON_EXTRACT(params, '$.identity_id') AS UNSIGNED) AS identity_id
        FROM access_log WHERE action = 'link_identity'
      ) AS linked
    )""")


def downgrade() -> None:
    op.execute("ALTER TABLE identities DROP COLUMN linked_manually")
