"""Keep pending choices separate from graph evidence."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = 'c37a1db926fa'
down_revision = 'b8f2d4e6c1a9'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('message', sa.Column('clarification', JSONB(none_as_null=True), nullable=True))


def downgrade():
    op.drop_column('message', 'clarification')
