"""add friend_groups, group_members, conversation_read_states and chat_messages composite index

Revision ID: c1a93e8f4d11
Revises: b8d91e0c4a22
Create Date: 2026-10-19

"""
from alembic import op
import sqlalchemy as sa

revision = "c1a93e8f4d11"
down_revision = "b8d91e0c4a22"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. friend_groups table
    op.create_table(
        "friend_groups",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("description", sa.Text(), server_default="", nullable=True),
        sa.Column("avatar_url", sa.Text(), server_default="", nullable=True),
        sa.Column("creator_id", sa.String(length=128), nullable=False),
        sa.Column("member_count", sa.Integer(), server_default="1", nullable=True),
        sa.Column("status", sa.String(length=32), server_default="active", nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_friend_groups_creator_id", "friend_groups", ["creator_id"], unique=False)

    # 2. group_members table
    op.create_table(
        "group_members",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("group_id", sa.String(length=64), sa.ForeignKey("friend_groups.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(length=128), nullable=False),
        sa.Column("user_name", sa.String(length=128), server_default="", nullable=True),
        sa.Column("user_avatar", sa.Text(), server_default="", nullable=True),
        sa.Column("role", sa.String(length=32), server_default="member", nullable=True),
        sa.Column("joined_at", sa.DateTime(), nullable=True),
        sa.Column("muted_until", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_group_members_group_id", "group_members", ["group_id"], unique=False)
    op.create_index("ix_group_members_user_id", "group_members", ["user_id"], unique=False)
    op.create_index("ix_group_members_group_user", "group_members", ["group_id", "user_id"], unique=True)

    # 3. conversation_read_states table
    op.create_table(
        "conversation_read_states",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("room_id", sa.String(length=128), nullable=False),
        sa.Column("user_id", sa.String(length=128), nullable=False),
        sa.Column("last_read_message_id", sa.String(length=64), nullable=True),
        sa.Column("last_read_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_conversation_read_states_room_id", "conversation_read_states", ["room_id"], unique=False)
    op.create_index("ix_conversation_read_states_user_id", "conversation_read_states", ["user_id"], unique=False)
    op.create_index("ix_conv_read_room_user", "conversation_read_states", ["room_id", "user_id"], unique=True)

    # 4. Composite index on chat_messages
    try:
        op.create_index("ix_chat_messages_room_created_desc", "chat_messages", ["room_id", "created_at"], unique=False)
    except Exception:
        pass


def downgrade() -> None:
    try:
        op.drop_index("ix_chat_messages_room_created_desc", table_name="chat_messages")
    except Exception:
        pass
    op.drop_table("conversation_read_states")
    op.drop_table("group_members")
    op.drop_table("friend_groups")
