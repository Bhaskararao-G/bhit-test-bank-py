"""Allow individual partners to omit their business name."""
from alembic import op
import sqlalchemy as sa

revision = "ea8f42074a91"
down_revision = "f3125b117dd8"


def upgrade():
    with op.batch_alter_table("partner_profiles") as batch:
        batch.alter_column("business_name", existing_type=sa.String(160), nullable=True)


def downgrade():
    op.execute("UPDATE partner_profiles SET business_name = '' WHERE business_name IS NULL")
    with op.batch_alter_table("partner_profiles") as batch:
        batch.alter_column("business_name", existing_type=sa.String(160), nullable=False)
