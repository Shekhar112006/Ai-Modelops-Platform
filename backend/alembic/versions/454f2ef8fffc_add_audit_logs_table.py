"""add audit logs table

Revision ID: 454f2ef8fffc
Revises: 9a475177376c
Create Date: 2026-12-07 13:18:33.043756

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "454f2ef8fffc"
down_revision: Union[str, Sequence[str], None] = "9a475177376c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create audit logs table."""

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column("actor_email", sa.String(length=320), nullable=True),
        sa.Column("action", sa.String(length=100), nullable=False),
        sa.Column("resource_type", sa.String(length=50), nullable=True),
        sa.Column("resource_id", sa.String(length=100), nullable=True),
        sa.Column("outcome", sa.String(length=20), nullable=False),
        sa.Column("details", sa.JSON(), nullable=True),
        sa.Column("ip_address", sa.String(length=45), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "outcome IN ('success', 'failure')",
            name="ck_audit_logs_outcome",
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["users.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index(
        "ix_audit_logs_actor_created_at",
        "audit_logs",
        ["actor_id", "created_at"],
    )

    op.create_index(
        "ix_audit_logs_action_created_at",
        "audit_logs",
        ["action", "created_at"],
    )

    op.create_index(
        "ix_audit_logs_resource",
        "audit_logs",
        ["resource_type", "resource_id"],
    )


def downgrade() -> None:
    """Drop audit logs table."""

    op.drop_index(
        "ix_audit_logs_resource",
        table_name="audit_logs",
    )
    op.drop_index(
        "ix_audit_logs_action_created_at",
        table_name="audit_logs",
    )
    op.drop_index(
        "ix_audit_logs_actor_created_at",
        table_name="audit_logs",
    )
    op.drop_table("audit_logs")
