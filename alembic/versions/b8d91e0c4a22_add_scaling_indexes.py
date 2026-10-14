"""add safe query indexes for identity, feeds, and location history

Revision ID: b8d91e0c4a22
Revises: 4267899ba75b
Create Date: 2026-10-14

These are additive, non-unique indexes. Phone uniqueness is intentionally not
enforced here: legacy data must first be normalized and duplicate conflicts
reviewed before a unique constraint can safely be added.
"""
from alembic import op

revision = "b8d91e0c4a22"
down_revision = "4267899ba75b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_users_phone_number_lookup", "users", ["phone_number"], unique=False)
    op.execute("CREATE INDEX ix_users_username_lower ON users (lower(username))")
    op.create_index("ix_location_history_user_timestamp", "location_history", ["user_id", "timestamp"], unique=False)
    op.create_index("ix_community_posts_feed", "community_posts", ["city_id", "status", "created_at"], unique=False)
    op.create_index("ix_evidence_user_created", "evidence", ["user_id", "created_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_evidence_user_created", table_name="evidence")
    op.drop_index("ix_community_posts_feed", table_name="community_posts")
    op.drop_index("ix_location_history_user_timestamp", table_name="location_history")
    op.drop_index("ix_users_username_lower", table_name="users")
    op.drop_index("ix_users_phone_number_lookup", table_name="users")
