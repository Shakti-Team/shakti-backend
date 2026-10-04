"""create safety core tables

Revision ID: 4267899ba75b
Revises: 
Create Date: 2026-10-04 20:11:12.794165

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '4267899ba75b'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. location_points
    op.create_table(
        'location_points',
        sa.Column('id', sa.String(length=64), primary_key=True),
        sa.Column('user_id', sa.String(length=128), nullable=False),
        sa.Column('lat', sa.Float(), nullable=False),
        sa.Column('lng', sa.Float(), nullable=False),
        sa.Column('accuracy', sa.Float(), server_default='0.0', nullable=True),
        sa.Column('speed', sa.Float(), server_default='0.0', nullable=True),
        sa.Column('heading', sa.Float(), server_default='0.0', nullable=True),
        sa.Column('battery', sa.Integer(), server_default='100', nullable=True),
        sa.Column('network_type', sa.String(length=32), server_default='unknown', nullable=True),
        sa.Column('activity', sa.String(length=32), server_default='unknown', nullable=True),
        sa.Column('client_ts', sa.BigInteger(), nullable=False),
        sa.Column('address_short', sa.String(length=255), nullable=True),
        sa.Column('place_label', sa.String(length=64), nullable=True),
        sa.Column('sequence', sa.BigInteger(), server_default='0', nullable=True),
        sa.Column('tracking_session_id', sa.String(length=128), nullable=True),
        sa.Column('is_mock', sa.Boolean(), server_default='0', nullable=True),
        sa.Column('server_received_at', sa.DateTime(), server_default=sa.func.now(), nullable=True),
        sa.Column('recorded_date', sa.String(length=32), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now(), nullable=True),
    )
    op.create_index('ix_location_points_user_id', 'location_points', ['user_id'])
    op.create_index('ix_location_points_client_ts', 'location_points', ['client_ts'])
    op.create_index('ix_location_points_server_received_at', 'location_points', ['server_received_at'])
    op.create_index('ix_location_points_recorded_date', 'location_points', ['recorded_date'])

    # 2. zones
    op.create_table(
        'zones',
        sa.Column('id', sa.String(length=64), primary_key=True),
        sa.Column('child_user_id', sa.String(length=128), nullable=False),
        sa.Column('parent_user_id', sa.String(length=128), nullable=False),
        sa.Column('name', sa.String(length=128), nullable=False),
        sa.Column('place_label', sa.String(length=64), server_default='Safe Zone', nullable=True),
        sa.Column('latitude', sa.Float(), nullable=False),
        sa.Column('longitude', sa.Float(), nullable=False),
        sa.Column('radius_meters', sa.Float(), server_default='100.0', nullable=True),
        sa.Column('zone_type', sa.String(length=32), server_default='safe', nullable=True),
        sa.Column('notify_on_enter', sa.Boolean(), server_default='1', nullable=True),
        sa.Column('notify_on_exit', sa.Boolean(), server_default='1', nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.func.now(), nullable=True),
    )
    op.create_index('ix_zones_child_user_id', 'zones', ['child_user_id'])
    op.create_index('ix_zones_parent_user_id', 'zones', ['parent_user_id'])

    # 3. zone_state
    op.create_table(
        'zone_state',
        sa.Column('id', sa.String(length=64), primary_key=True),
        sa.Column('zone_id', sa.String(length=64), nullable=False),
        sa.Column('child_user_id', sa.String(length=128), nullable=False),
        sa.Column('state', sa.String(length=32), server_default='UNKNOWN', nullable=True),
        sa.Column('consecutive_inside_count', sa.Integer(), server_default='0', nullable=True),
        sa.Column('consecutive_outside_count', sa.Integer(), server_default='0', nullable=True),
        sa.Column('last_transition_at', sa.DateTime(), nullable=True),
        sa.Column('last_evaluated_at', sa.DateTime(), server_default=sa.func.now(), nullable=True),
        sa.Column('last_lat', sa.Float(), nullable=True),
        sa.Column('last_lng', sa.Float(), nullable=True),
        sa.Column('last_accuracy', sa.Float(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.func.now(), nullable=True),
    )
    op.create_index('ix_zone_state_zone_id', 'zone_state', ['zone_id'])
    op.create_index('ix_zone_state_child_user_id', 'zone_state', ['child_user_id'])

    # 4. events
    op.create_table(
        'events',
        sa.Column('id', sa.String(length=64), primary_key=True),
        sa.Column('event_type', sa.String(length=64), nullable=False),
        sa.Column('child_user_id', sa.String(length=128), nullable=False),
        sa.Column('parent_user_id', sa.String(length=128), nullable=True),
        sa.Column('title', sa.String(length=255), nullable=False),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('latitude', sa.Float(), nullable=True),
        sa.Column('longitude', sa.Float(), nullable=True),
        sa.Column('accuracy', sa.Float(), nullable=True),
        sa.Column('metadata_json', sa.JSON(), nullable=True),
        sa.Column('fcm_sent', sa.Boolean(), server_default='0', nullable=True),
        sa.Column('fcm_message_id', sa.String(length=128), nullable=True),
        sa.Column('delivery_status', sa.String(length=32), server_default='sent', nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now(), nullable=True),
    )
    op.create_index('ix_events_event_type', 'events', ['event_type'])
    op.create_index('ix_events_child_user_id', 'events', ['child_user_id'])
    op.create_index('ix_events_parent_user_id', 'events', ['parent_user_id'])
    op.create_index('ix_events_created_at', 'events', ['created_at'])

    # 5. notification_prefs
    op.create_table(
        'notification_prefs',
        sa.Column('id', sa.String(length=64), primary_key=True),
        sa.Column('parent_user_id', sa.String(length=128), nullable=False),
        sa.Column('child_user_id', sa.String(length=128), nullable=False),
        sa.Column('disabled_types', sa.JSON(), nullable=True),
        sa.Column('sos_alerts_enabled', sa.Boolean(), server_default='1', nullable=True),
        sa.Column('battery_alerts_enabled', sa.Boolean(), server_default='1', nullable=True),
        sa.Column('zone_alerts_enabled', sa.Boolean(), server_default='1', nullable=True),
        sa.Column('deviation_alerts_enabled', sa.Boolean(), server_default='1', nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.func.now(), nullable=True),
    )
    op.create_index('ix_notification_prefs_parent_user_id', 'notification_prefs', ['parent_user_id'])
    op.create_index('ix_notification_prefs_child_user_id', 'notification_prefs', ['child_user_id'])

    # 6. device_tokens
    op.create_table(
        'device_tokens',
        sa.Column('id', sa.String(length=64), primary_key=True),
        sa.Column('user_id', sa.String(length=128), nullable=False),
        sa.Column('token', sa.String(length=512), nullable=False),
        sa.Column('platform', sa.String(length=32), server_default='android', nullable=True),
        sa.Column('is_active', sa.Boolean(), server_default='1', nullable=True),
        sa.Column('device_model', sa.String(length=128), server_default='', nullable=True),
        sa.Column('app_version', sa.String(length=64), server_default='', nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.func.now(), nullable=True),
    )
    op.create_index('ix_device_tokens_user_id', 'device_tokens', ['user_id'])
    op.create_index('ix_device_tokens_token', 'device_tokens', ['token'], unique=True)

    # 7. consent_records
    op.create_table(
        'consent_records',
        sa.Column('id', sa.String(length=64), primary_key=True),
        sa.Column('child_user_id', sa.String(length=128), nullable=False),
        sa.Column('parent_user_id', sa.String(length=128), nullable=False),
        sa.Column('consent_type', sa.String(length=64), server_default='parental_live_location', nullable=True),
        sa.Column('is_minor', sa.Boolean(), server_default='1', nullable=True),
        sa.Column('parent_verified', sa.Boolean(), server_default='1', nullable=True),
        sa.Column('consented_at', sa.DateTime(), server_default=sa.func.now(), nullable=True),
        sa.Column('expires_at', sa.DateTime(), nullable=True),
        sa.Column('revoked_at', sa.DateTime(), nullable=True),
        sa.Column('revoked_by', sa.String(length=128), nullable=True),
        sa.Column('status', sa.String(length=32), server_default='active', nullable=True),
        sa.Column('metadata_json', sa.JSON(), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.func.now(), nullable=True),
    )
    op.create_index('ix_consent_records_child_user_id', 'consent_records', ['child_user_id'])
    op.create_index('ix_consent_records_parent_user_id', 'consent_records', ['parent_user_id'])

    # 8. Add additive columns to live_locations if missing
    for col_name, col_type in [
        ('heading', sa.Float()),
        ('network_type', sa.String(length=32)),
        ('activity', sa.String(length=32)),
        ('client_ts', sa.BigInteger()),
        ('address_short', sa.String(length=255)),
        ('place_label', sa.String(length=64)),
    ]:
        try:
            op.add_column('live_locations', sa.Column(col_name, col_type, nullable=True))
        except Exception:
            pass


def downgrade() -> None:
    op.drop_table('consent_records')
    op.drop_table('device_tokens')
    op.drop_table('notification_prefs')
    op.drop_table('events')
    op.drop_table('zone_state')
    op.drop_table('zones')
    op.drop_table('location_points')
