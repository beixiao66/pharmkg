from alembic import op
import sqlalchemy as sa

revision = 'a14dc605c021'
down_revision = 'c37a1db926fa'
branch_labels = depends_on = None


def upgrade():
    op.add_column('app_user', sa.Column('is_active', sa.Boolean(), server_default='true', nullable=False))
    op.add_column('app_user', sa.Column('auth_version', sa.Integer(), server_default='0', nullable=False))
    op.create_table('admin_audit',
                    sa.Column('id', sa.BigInteger(), primary_key=True),
                    sa.Column('actor_id', sa.BigInteger(), nullable=False),
                    sa.Column('action', sa.String(48), nullable=False),
                    sa.Column('target', sa.String(200), nullable=False),
                    sa.Column('reason', sa.String(300), nullable=False),
                    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))


def downgrade():
    op.drop_table('admin_audit')
    op.drop_column('app_user', 'auth_version')
    op.drop_column('app_user', 'is_active')
