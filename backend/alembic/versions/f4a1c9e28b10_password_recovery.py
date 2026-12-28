from alembic import op
import sqlalchemy as sa

revision = 'f4a1c9e28b10'
down_revision = 'e8d907df0005'


def upgrade():
    op.create_table(
        'password_recovery_code',
        sa.Column('id', sa.BigInteger(), primary_key=True),
        sa.Column('user_id', sa.BigInteger(), sa.ForeignKey('app_user.id', ondelete='CASCADE'), nullable=False),
        sa.Column('code_hash', sa.String(64), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('used_at', sa.DateTime(timezone=True)),
        sa.Column('attempts', sa.Integer(), server_default='0', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index('ix_password_recovery_code_user_id', 'password_recovery_code', ['user_id'])


def downgrade():
    op.drop_index('ix_password_recovery_code_user_id', table_name='password_recovery_code')
    op.drop_table('password_recovery_code')
