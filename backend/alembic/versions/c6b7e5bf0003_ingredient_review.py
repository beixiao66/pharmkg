from alembic import op
import sqlalchemy as sa

revision = 'c6b7e5bf0003'
down_revision = 'b5a6d4af0002'


def upgrade():
    op.create_table('ingredient_review',
        sa.Column('id', sa.BigInteger(), primary_key=True),
        sa.Column('drug', sa.String(200), nullable=False, unique=True),
        sa.Column('ingredient', sa.String(120)), sa.Column('english', sa.String(200)),
        sa.Column('ddinter_id', sa.String(32)), sa.Column('source', sa.String(500)),
        sa.Column('status', sa.String(16), nullable=False, server_default='pending'),
        sa.Column('proposed_by', sa.BigInteger()), sa.Column('reason', sa.String(300)),
        sa.Column('reviewed_by', sa.BigInteger()), sa.Column('reviewed_at', sa.DateTime(timezone=True)),
        sa.Column('sync_status', sa.String(16), nullable=False, server_default='not_synced'),
        sa.Column('synced_at', sa.DateTime(timezone=True)), sa.Column('sync_error', sa.String(300)),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))
    op.execute("INSERT INTO ingredient_review (drug, status) VALUES ('复方乙酰水杨酸片', 'pending')")


def downgrade():
    op.drop_table('ingredient_review')
