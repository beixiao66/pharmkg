"""Persist recipient read time for one-to-one consultations."""

import sqlalchemy as sa
from alembic import op

revision = '91cf7b63ad40'
down_revision = '7ac31f0a11de'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('consultation_message', sa.Column('read_at', sa.DateTime(timezone=True)))
    op.execute("""UPDATE consultation_message SET read_at = now()
                  WHERE consultation_id IN (SELECT id FROM consultation WHERE status = 'closed')""")


def downgrade():
    op.drop_column('consultation_message', 'read_at')
