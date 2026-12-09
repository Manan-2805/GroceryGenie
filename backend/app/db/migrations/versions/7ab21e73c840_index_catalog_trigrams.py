"""Index active catalog names and brands for trigram fallback."""

import sqlalchemy as sa
from alembic import op

revision = "7ab21e73c840"
down_revision = "42045bef3db3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "persistent_facts", sa.Column("shopping_filter", sa.JSON(), nullable=True)
    )
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute(
        """
        CREATE INDEX ix_products_name_brand_trgm
        ON products USING gist (lower((brand::text || ' '::text) || name::text) gist_trgm_ops)
        WHERE is_active IS true
        """
    )


def downgrade() -> None:
    op.drop_column("persistent_facts", "shopping_filter")
    op.drop_index("ix_products_name_brand_trgm", table_name="products")
