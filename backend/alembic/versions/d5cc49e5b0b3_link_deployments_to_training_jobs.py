"""link deployments to training jobs

Revision ID: d5cc49e5b0b3
Revises: 6dd3c3ffb1d7
Create Date: 2026-12-10 14:30:35.978044

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd5cc49e5b0b3'
down_revision: Union[str, Sequence[str], None] = '6dd3c3ffb1d7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "deployments",
        sa.Column(
            "training_job_id",
            sa.Uuid(),
            nullable=True,
        ),
    )

    op.create_foreign_key(
        "fk_deployments_training_job_id",
        "deployments",
        "training_jobs",
        ["training_job_id"],
        ["id"],
    )


    op.create_unique_constraint(
        "uq_deployments_training_job_id",
        "deployments",
        ["training_job_id"],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(
        "uq_deployments_training_job_id",
        "deployments",
        type_="unique",
    )



    op.drop_constraint(
        "fk_deployments_training_job_id",
        "deployments",
        type_="foreignkey",
    )

    op.drop_column("deployments", "training_job_id")
