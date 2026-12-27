from alembic import op
import sqlalchemy as sa

revision = 'b5a6d4af0002'
down_revision = 'a14dc605c021'


def upgrade():
    op.add_column('app_user', sa.Column('doctor_status', sa.String(16)))
    op.add_column('app_user', sa.Column('review_reason', sa.String(300)))
    op.add_column('app_user', sa.Column('reviewed_at', sa.DateTime(timezone=True)))
    op.add_column('app_user', sa.Column('reviewed_by', sa.BigInteger()))
    op.execute("UPDATE app_user SET doctor_status='approved', review_reason='历史演示账号，沿用原接诊权限' WHERE role='doctor'")


def downgrade():
    for field in ('reviewed_by', 'reviewed_at', 'review_reason', 'doctor_status'):
        op.drop_column('app_user', field)
