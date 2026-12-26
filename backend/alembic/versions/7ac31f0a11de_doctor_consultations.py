"""Add doctor accounts and patient consultations."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "7ac31f0a11de"
down_revision: Union[str, None] = "c9388c46f642"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("app_user", sa.Column(
        "role", sa.String(length=16), server_default="user", nullable=False))
    op.add_column("app_user", sa.Column("hospital", sa.String(length=160), nullable=True))
    op.create_table(
        "consultation",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("doctor_id", sa.BigInteger(), nullable=True),
        sa.Column("subject", sa.String(length=120), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="open", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["app_user.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["doctor_id"], ["app_user.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_consultation_status_updated", "consultation",
                    ["status", "updated_at"])
    op.create_index("ix_consultation_user_updated", "consultation",
                    ["user_id", "updated_at"])
    op.create_index("ix_consultation_doctor_updated", "consultation",
                    ["doctor_id", "updated_at"])
    op.create_table(
        "consultation_message",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("consultation_id", sa.BigInteger(), nullable=False),
        sa.Column("sender_id", sa.BigInteger(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["consultation_id"], ["consultation.id"],
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["sender_id"], ["app_user.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_consultation_message_order", "consultation_message",
                    ["consultation_id", "id"])


def downgrade() -> None:
    op.drop_index("ix_consultation_message_order", table_name="consultation_message")
    op.drop_table("consultation_message")
    op.drop_index("ix_consultation_doctor_updated", table_name="consultation")
    op.drop_index("ix_consultation_user_updated", table_name="consultation")
    op.drop_index("ix_consultation_status_updated", table_name="consultation")
    op.drop_table("consultation")
    op.drop_column("app_user", "hospital")
    op.drop_column("app_user", "role")
