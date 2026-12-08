"""Add project_id, runtime, and nullable run_id to execution_logs.

Revision ID: 0002_phase2_execution_history
Revises: 0001_initial_schema
Create Date: 2026-12-04 13:40:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision: str = "0002_phase2_execution_history"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    with op.batch_alter_table("execution_logs", schema=None) as batch_op:
        batch_op.add_column(sa.Column("project_id", sa.String(length=36), nullable=False))
        batch_op.add_column(
            sa.Column(
                "runtime",
                sa.String(length=64),
                nullable=False,
                server_default="python-3.11",
            )
        )
        batch_op.alter_column(
            "run_id",
            existing_type=sa.String(length=36),
            nullable=True,
        )
        batch_op.create_foreign_key(
            op.f("fk_execution_logs_project_id_projects"),
            "projects",
            ["project_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch_op.create_index(
            op.f("ix_execution_logs_project_id"),
            ["project_id"],
            unique=False,
        )


def downgrade() -> None:
    with op.batch_alter_table("execution_logs", schema=None) as batch_op:
        batch_op.drop_index(op.f("ix_execution_logs_project_id"))
        batch_op.drop_constraint(
            op.f("fk_execution_logs_project_id_projects"),
            type_="foreignkey",
        )
        batch_op.alter_column(
            "run_id",
            existing_type=sa.String(length=36),
            nullable=False,
        )
        batch_op.drop_column("runtime")
        batch_op.drop_column("project_id")
