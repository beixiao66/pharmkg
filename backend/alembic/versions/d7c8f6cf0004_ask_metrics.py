from alembic import op
import sqlalchemy as sa

revision = 'd7c8f6cf0004'
down_revision = 'c6b7e5bf0003'


def upgrade():
    op.create_table('ask_metric',
        sa.Column('id', sa.BigInteger(), primary_key=True),
        sa.Column('outcome', sa.String(16), nullable=False),
        sa.Column('failed_stage', sa.String(24)),
        sa.Column('duration_ms', sa.Integer(), nullable=False),
        sa.Column('llm_calls', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))
    op.create_index('ix_ask_metric_created_at', 'ask_metric', ['created_at'])


def downgrade():
    op.drop_table('ask_metric')
