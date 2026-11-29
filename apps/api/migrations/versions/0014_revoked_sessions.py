"""Keep a record of revoked access tokens until they expire."""

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "revoked_sessions",
        sa.Column("token_digest", sa.String(64), primary_key=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_revoked_sessions_expires_at", "revoked_sessions", ["expires_at"])
    op.execute("ALTER TABLE revoked_sessions ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON TABLE revoked_sessions FROM PUBLIC")
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                REVOKE ALL ON TABLE revoked_sessions FROM anon;
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                REVOKE ALL ON TABLE revoked_sessions FROM authenticated;
            END IF;
        END $$;
    """)


def downgrade() -> None:
    op.drop_table("revoked_sessions")
