from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = 'e8d907df0005'
down_revision = 'd7c8f6cf0004'


def upgrade():
    op.add_column('ingredient_review', sa.Column('components', JSONB(), nullable=False, server_default='[]'))
    op.add_column('ingredient_review', sa.Column('revision', sa.Integer(), nullable=False, server_default='1'))
    op.add_column('ingredient_review', sa.Column('complete', sa.Boolean(), nullable=False, server_default='false'))
    op.execute('''UPDATE ingredient_review SET components = jsonb_build_array(jsonb_build_object(
        'ingredient', ingredient, 'english', english, 'ddinter_id', ddinter_id))
        WHERE ingredient IS NOT NULL OR english IS NOT NULL OR ddinter_id IS NOT NULL''')


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM ingredient_review WHERE status='draft' OR jsonb_array_length(components)>1)")):
        raise RuntimeError('存在复方或草稿记录，不能无损降级')
    for field in ('complete', 'revision', 'components'):
        op.drop_column('ingredient_review', field)
