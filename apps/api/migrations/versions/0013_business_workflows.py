"""Track verification milestones and support repeat asset handoffs."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("verification_requests") as table:
        table.add_column(sa.Column("merchant_purpose", sa.String(12)))
        table.add_column(sa.Column("inventory_ref", sa.String(60)))
        table.add_column(sa.Column("opened_at", sa.DateTime(timezone=True)))
        table.add_column(sa.Column("shared_at", sa.DateTime(timezone=True)))
        table.add_column(sa.Column("buyer_outcome", sa.String(16)))
        table.add_column(
            sa.Column("summary_allowed", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        table.add_column(
            sa.Column("summary_published", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        table.create_check_constraint(
            "ck_verification_merchant_fields", "(merchant_purpose IS NULL) = (inventory_ref IS NULL)"
        )

    op.execute("""
        UPDATE verification_requests AS request
        SET opened_at = milestone.opened_at, shared_at = milestone.shared_at
        FROM (
            SELECT verification_id,
                min(created_at) FILTER (WHERE event = 'SELLER_OPENED') AS opened_at,
                min(created_at) FILTER (WHERE event = 'SHARED') AS shared_at
            FROM notifications
            WHERE verification_id IS NOT NULL AND event IN ('SELLER_OPENED', 'SHARED')
            GROUP BY verification_id
        ) AS milestone
        WHERE request.id = milestone.verification_id
    """)
    op.create_index("ix_verification_requests_created_at", "verification_requests", ["created_at"])
    op.create_index("ix_verification_requests_shared_at", "verification_requests", ["shared_at"])

    op.add_column("handoffs", sa.Column("issued_at", sa.DateTime(timezone=True)))
    op.add_column("handoffs", sa.Column("due_at", sa.DateTime(timezone=True)))
    op.add_column(
        "handoffs", sa.Column("accessories", postgresql.JSONB(), nullable=False, server_default="[]")
    )
    op.add_column("handoff_checkpoints", sa.Column("returned_accessories", postgresql.JSONB()))
    op.drop_constraint("handoffs_asset_id_key", "handoffs", type_="unique")
    op.create_index(
        "uq_handoffs_open_asset",
        "handoffs",
        ["asset_id"],
        unique=True,
        postgresql_where=sa.text("status <> 'CLOSED'"),
    )
    op.create_index("ix_handoffs_asset_id", "handoffs", ["asset_id"])
    op.create_index("ix_handoffs_created_at", "handoffs", ["created_at"])
    op.create_index("ix_comparison_results_created_at", "comparison_results", ["created_at"])


def downgrade() -> None:
    # Restoring the old constraint fails if an asset already has multiple cycles.
    op.create_unique_constraint("handoffs_asset_id_key", "handoffs", ["asset_id"])
    op.drop_index("ix_comparison_results_created_at", table_name="comparison_results")
    for index in ("ix_handoffs_created_at", "ix_handoffs_asset_id", "uq_handoffs_open_asset"):
        op.drop_index(index, table_name="handoffs")
    op.drop_column("handoff_checkpoints", "returned_accessories")
    for name in ("accessories", "due_at", "issued_at"):
        op.drop_column("handoffs", name)
    for index in ("ix_verification_requests_shared_at", "ix_verification_requests_created_at"):
        op.drop_index(index, table_name="verification_requests")
    op.drop_constraint("ck_verification_merchant_fields", "verification_requests", type_="check")
    for name in (
        "summary_published",
        "summary_allowed",
        "buyer_outcome",
        "shared_at",
        "opened_at",
        "inventory_ref",
        "merchant_purpose",
    ):
        op.drop_column("verification_requests", name)
