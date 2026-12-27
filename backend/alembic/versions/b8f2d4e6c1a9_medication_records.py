"""Add personal medication records."""

import sqlalchemy as sa
from alembic import op

revision = 'b8f2d4e6c1a9'
down_revision = '91cf7b63ad40'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'medication_record',
        sa.Column('id', sa.BigInteger(), nullable=False),
        sa.Column('user_id', sa.BigInteger(), nullable=False),
        sa.Column('drug_id', sa.String(length=160), nullable=False),
        sa.Column('drug_name_snapshot', sa.String(length=160), nullable=False),
        sa.Column('taken_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('dosage', sa.String(length=120), nullable=True),
        sa.Column('note', sa.String(length=500), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True),
                  server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['app_user.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_medication_record_user_taken', 'medication_record',
                    ['user_id', 'taken_at'])


def downgrade():
    op.drop_index('ix_medication_record_user_taken', table_name='medication_record')
    op.drop_table('medication_record')
