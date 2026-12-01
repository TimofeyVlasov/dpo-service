"""Create enrollment table."""

import sqlalchemy as sa
from alembic import op

revision = "e71b4c28a603"
down_revision = "c5a8d49dfaec"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "enrollment",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.Column("recommendation_id", sa.Integer(), nullable=False),
        sa.Column("course_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["recommendation_id"], ["recommendation.id"]),
        sa.ForeignKeyConstraint(["course_id"], ["course.id"]),
        sa.UniqueConstraint("user_id", "course_id", name="uq_enrollment_user_course"),
        sa.CheckConstraint(
            "status IN ('enrolled', 'in_progress', 'completed')",
            name="ck_enrollment_status",
        ),
    )


def downgrade() -> None:
    op.drop_table("enrollment")