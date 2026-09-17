"""
Notifications Route & Management (PostgreSQL)
Handles real-time emergency SOS alerts, low-battery notifications,
chat notifications, friend requests, and notification history.
"""
import logging
from datetime import datetime
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select, update, delete, and_, or_, desc, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db, get_db_context
from app.models.sql_models import (
    User,
    Guardian,
    Connection,
    ConnectionRequest,
    Notification,
    ChatMessage,
    LiveLocation
)
from app.services.realtime_service import realtime_service
from app.services.chat_socket import sio, connected_users

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/notifications", tags=["Notifications"])


# ─────────────────────────────────────────────────────────────────────────────
# Request / Response Schemas
# ─────────────────────────────────────────────────────────────────────────────

class SosAlertRequest(BaseModel):
    user_id: str
    sender_name: Optional[str] = "Shakti User"
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    reason: Optional[str] = "Emergency SOS button was activated"
    maps_link: Optional[str] = None


class BatteryAlertRequest(BaseModel):
    user_id: str
    battery: int
    sender_name: Optional[str] = "Shakti User"
    latitude: Optional[float] = None
    longitude: Optional[float] = None


class CustomNotificationRequest(BaseModel):
    user_id: str
    sender_id: Optional[str] = None
    sender_name: Optional[str] = "Shakti"
    title: str
    message: str
    type: Optional[str] = "general"
    priority: Optional[str] = "normal"
    data: Optional[Dict[str, Any]] = None


class BroadcastNotificationRequest(BaseModel):
    title: str
    message: str
    sender_name: Optional[str] = "🛡️ Shakti Safety Network"
    type: Optional[str] = "campaign"  # 'campaign', 'sos', 'system', 'general'
    priority: Optional[str] = "high"  # 'high', 'normal'
    target_user_ids: Optional[List[str]] = None  # None or empty = all registered users
    data: Optional[Dict[str, Any]] = None



# ─────────────────────────────────────────────────────────────────────────────
# Helper Functions
# ─────────────────────────────────────────────────────────────────────────────

async def _send_fcm(user_id: str, title: str, body: str, data: Optional[dict] = None):
    try:
        from app.services.parental_service import send_fcm_notification
        await send_fcm_notification(user_id, title, body, data)
    except Exception as e:
        logger.warning(f"FCM delivery error for {user_id}: {e}")


async def get_all_safety_recipients(user_id: str, db: AsyncSession) -> List[str]:
    """
    Find all users connected to `user_id`:
    1. Guardians where user is child or guardian (Guardian table)
    2. Friends and parent connections (Connection table)
    3. Accepted connection requests (ConnectionRequest table)
    4. Emergency contact users
    """
    recipients = set()

    # 1. Guardian table (directional and bidirectional)
    g_stmt = select(Guardian).where(or_(Guardian.child_id == user_id, Guardian.guardian_id == user_id))
    g_res = await db.execute(g_stmt)
    for g in g_res.scalars().all():
        other = g.guardian_id if g.child_id == user_id else g.child_id
        if other and other != user_id:
            recipients.add(other)

    # 2. Connection table (Friends and Parent connections)
    c_stmt = select(Connection).where(or_(Connection.user_id_1 == user_id, Connection.user_id_2 == user_id))
    c_res = await db.execute(c_stmt)
    for c in c_res.scalars().all():
        other = c.user_id_2 if c.user_id_1 == user_id else c.user_id_1
        if other and other != user_id:
            recipients.add(other)

    # 3. Accepted connection requests
    cr_stmt = select(ConnectionRequest).where(
        or_(ConnectionRequest.from_user_id == user_id, ConnectionRequest.to_user_id == user_id),
        ConnectionRequest.status == "accepted"
    )
    cr_res = await db.execute(cr_stmt)
    for cr in cr_res.scalars().all():
        other = cr.to_user_id if cr.from_user_id == user_id else cr.from_user_id
        if other and other != user_id:
            recipients.add(other)

    # 4. Emergency Contacts matching phone numbers
    try:
        user_res = await db.execute(select(User.emergency_contacts).where(or_(User.firebase_uid == user_id, User.id == user_id)))
        e_contacts = user_res.scalar() or []
        if e_contacts:
            contact_phones = set()
            for c in e_contacts:
                if isinstance(c, dict) and c.get("phone"):
                    raw_phone = str(c["phone"])
                    digits = "".join(filter(str.isdigit, raw_phone))
                    if len(digits) >= 4:
                        contact_phones.add(digits[-10:])

            if contact_phones:
                all_u_res = await db.execute(select(User.id, User.firebase_uid, User.username, User.emergency_contacts))
                all_rows = all_u_res.all()

                for row_id, row_fb_uid, row_username, row_contacts in all_rows:
                    other_id = row_fb_uid or row_id
                    if not other_id or other_id == user_id or other_id in recipients:
                        continue

                    row_uname_digits = "".join(filter(str.isdigit, str(row_username or "")))
                    row_contact_digits = set()
                    if row_contacts and isinstance(row_contacts, list):
                        for rc in row_contacts:
                            if isinstance(rc, dict) and rc.get("phone"):
                                d = "".join(filter(str.isdigit, str(rc["phone"])))
                                if len(d) >= 4:
                                    row_contact_digits.add(d[-10:])

                    for cp in contact_phones:
                        if (row_uname_digits and (cp in row_uname_digits or row_uname_digits in cp)) or \
                           any((cp in rcd or rcd in cp) for rcd in row_contact_digits):
                            recipients.add(other_id)
                            break
    except Exception as e:
        logger.warning(f"Error matching emergency contact phone numbers: {e}")

    return list(recipients)


# ─────────────────────────────────────────────────────────────────────────────
# Endpoints
# ─────────────────────────────────────────────────────────────────────────────

@router.get("")
async def get_notifications(
    user_id: str = Query(..., description="Firebase UID or User ID"),
    type: Optional[str] = Query(None, description="Filter by type: sos, low_battery, chat, request, geofence"),
    limit: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    """Fetch notifications for a user, sorted newest first."""
    try:
        query = select(Notification).where(Notification.user_id == user_id)
        if type and type.lower() != "all":
            query = query.where(Notification.type == type.lower())
        
        query = query.order_by(desc(Notification.created_at)).limit(limit)
        res = await db.execute(query)
        notifications = res.scalars().all()

        # Count unread
        unread_stmt = select(func.count(Notification.id)).where(
            Notification.user_id == user_id,
            Notification.is_read == False
        )
        unread_res = await db.execute(unread_stmt)
        unread_count = unread_res.scalar() or 0

        return {
            "status": "success",
            "notifications": [n.to_dict() for n in notifications],
            "unread_count": unread_count,
            "total": len(notifications),
        }
    except Exception as e:
        logger.error(f"Error fetching notifications for {user_id}: {e}")
        return {"status": "error", "message": str(e), "notifications": [], "unread_count": 0}


@router.post("/sos")
async def trigger_sos_alert(
    payload: SosAlertRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Trigger emergency SOS alert:
    1. Finds ALL linked friends, parents, and guardians.
    2. Inserts emergency Notification for each friend/guardian.
    3. Emits high-priority WebSocket & Socket.IO emergency event.
    4. Sends automated emergency ChatMessage into every friend's chat room.
    5. Sends FCM push notification.
    """
    user_id = payload.user_id
    user_res = await db.execute(select(User).where(or_(User.firebase_uid == user_id, User.id == user_id)))
    user_doc = user_res.scalars().first()
    sender_name = payload.sender_name or (user_doc.name if user_doc and user_doc.name else "Your contact")

    lat = payload.latitude
    lng = payload.longitude
    maps_link = payload.maps_link or (f"https://maps.google.com/?q={lat},{lng}" if lat and lng else "Location unavailable")
    reason = payload.reason or "Emergency SOS Triggered"

    # Find ALL connected friends, parents, and guardians
    recipient_ids = await get_all_safety_recipients(user_id, db)

    sos_title = f"🚨 EMERGENCY SOS: {sender_name}"
    sos_body = f"🚨 {sender_name} triggered Emergency SOS!\nReason: {reason}\n📍 Live Location: {maps_link}"

    notif_data = {
        "latitude": lat,
        "longitude": lng,
        "maps_link": maps_link,
        "reason": reason,
        "child_id": user_id,
        "sender_id": user_id,
        "sender_name": sender_name,
        "event_type": "sos",
    }

    notified_count = 0

    for target_uid in recipient_ids:
        # 1. Persist notification in DB for this recipient
        notif = Notification(
            user_id=target_uid,
            sender_id=user_id,
            sender_name=sender_name,
            title=sos_title,
            message=sos_body,
            type="sos",
            priority="high",
            data_json=notif_data,
            is_read=False,
        )
        db.add(notif)
        notified_count += 1

        # 2. Automated emergency ChatMessage in DM room
        pair = sorted([user_id, target_uid])
        room_id = f"dm_{pair[0]}_{pair[1]}"
        alert_content = f"🚨 [EMERGENCY SOS ALERT]\n{reason}\n📍 Live GPS Location:\n{maps_link}"
        
        chat_msg = ChatMessage(
            room_id=room_id,
            sender_id=user_id,
            recipient_id=target_uid,
            content=alert_content,
            message_type="system_emergency",
        )
        db.add(chat_msg)
        await db.flush()  # ensure chat_msg.id is populated

        msg_payload = {
            "id": chat_msg.id,
            "message_id": chat_msg.id,
            "room_id": room_id,
            "sender_id": user_id,
            "sender_name": sender_name,
            "sender_username": sender_name,
            "recipient_id": target_uid,
            "receiver_id": target_uid,
            "content": alert_content,
            "message": alert_content,
            "message_type": "system_emergency",
            "created_at": datetime.utcnow().isoformat(),
            "timestamp": datetime.utcnow().isoformat(),
            "status": "sent"
        }

        # 3. Realtime Socket.IO: Emit chat message into room and direct to recipient
        try:
            await sio.emit("receive_message", msg_payload, room=room_id)
            target_sid = connected_users.get(target_uid)
            if target_sid:
                await sio.emit("receive_message", msg_payload, to=target_sid)
                await sio.emit("chat_notification", {
                    "type": "chat_notification",
                    "room_id": room_id,
                    "sender_id": user_id,
                    "sender_name": sender_name,
                    "message": alert_content,
                    "message_id": chat_msg.id,
                }, to=target_sid)
                await sio.emit("emergency_sos", {
                    "type": "emergency_sos",
                    "title": sos_title,
                    "body": sos_body,
                    "child_id": user_id,
                    "sender_name": sender_name,
                    "latitude": lat,
                    "longitude": lng,
                    "maps_link": maps_link,
                    "reason": reason,
                    "timestamp": datetime.utcnow().isoformat(),
                }, to=target_sid)
        except Exception as sio_err:
            logger.warning(f"Socket.IO SOS emit error for {target_uid}: {sio_err}")

        # 4. Realtime WebSocket: Emit chat and emergency alert
        try:
            await realtime_service.send_personal_message(target_uid, {
                "type": "chat",
                "room_id": room_id,
                "sender_id": user_id,
                "sender_name": sender_name,
                "content": alert_content,
                "msg_type": "system_emergency",
                "message_type": "system_emergency",
                "id": chat_msg.id,
                "timestamp": datetime.utcnow().isoformat(),
            })
            await realtime_service.send_personal_message(target_uid, {
                "type": "emergency_sos",
                "title": sos_title,
                "body": sos_body,
                "message": sos_body,
                "child_id": user_id,
                "sender_name": sender_name,
                "latitude": lat,
                "longitude": lng,
                "maps_link": maps_link,
                "reason": reason,
                "timestamp": datetime.utcnow().isoformat(),
            })
        except Exception as ws_err:
            logger.warning(f"WebSocket SOS emit error for {target_uid}: {ws_err}")

        # 5. FCM Remote Push
        await _send_fcm(target_uid, sos_title, sos_body, notif_data)

    # Persist confirmation self-record for the user
    self_notif = Notification(
        user_id=user_id,
        sender_id=user_id,
        sender_name=sender_name,
        title="Emergency SOS Dispatched",
        message=f"SOS alert broadcasted with your live location to {notified_count} emergency contacts and guardians.",
        type="sos",
        priority="high",
        data_json=notif_data,
        is_read=True,
    )
    db.add(self_notif)
    await db.commit()

    logger.info(f"🚨 Emergency SOS for {user_id} ({sender_name}) dispatched to {notified_count} contacts.")
    return {
        "status": "success",
        "message": f"SOS alert sent to {notified_count} contacts.",
        "guardians_notified": notified_count,
        "maps_link": maps_link,
    }


@router.post("/battery")
async def trigger_battery_alert(
    payload: BatteryAlertRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Trigger low battery alert when battery < 15%:
    1. Finds ALL linked friends and guardians.
    2. Inserts low_battery Notification.
    3. Emits WebSocket & Socket.IO low_battery alert.
    4. Sends automated warning ChatMessage in DM room.
    5. Sends FCM push notification.
    """
    user_id = payload.user_id
    battery = payload.battery
    user_res = await db.execute(select(User).where(or_(User.firebase_uid == user_id, User.id == user_id)))
    user_doc = user_res.scalars().first()
    sender_name = payload.sender_name or (user_doc.name if user_doc and user_doc.name else "Your child")

    lat = payload.latitude
    lng = payload.longitude
    maps_link = f"https://maps.google.com/?q={lat},{lng}" if lat and lng else None

    # Find ALL connected friends, parents, and guardians
    recipient_ids = await get_all_safety_recipients(user_id, db)

    is_critical = battery <= 10
    alert_title = f"⚠️ Critical Battery Alert: {sender_name}" if is_critical else f"🔋 Low Battery Alert: {sender_name}"
    alert_body = (
        f"⚠️ {sender_name}'s phone battery is critically low at {battery}%. Live location sharing may stop soon."
        if is_critical else
        f"🔋 {sender_name}'s phone battery has dropped to {battery}%. Please check on them."
    )

    notif_data = {
        "battery": battery,
        "child_id": user_id,
        "sender_id": user_id,
        "sender_name": sender_name,
        "latitude": lat,
        "longitude": lng,
        "maps_link": maps_link,
        "event_type": "low_battery",
    }

    notified_count = 0

    for target_uid in recipient_ids:
        # 1. Persist notification
        notif = Notification(
            user_id=target_uid,
            sender_id=user_id,
            sender_name=sender_name,
            title=alert_title,
            message=alert_body,
            type="low_battery",
            priority="high" if is_critical else "normal",
            data_json=notif_data,
            is_read=False,
        )
        db.add(notif)
        notified_count += 1

        # 2. Automated battery warning ChatMessage
        pair = sorted([user_id, target_uid])
        room_id = f"dm_{pair[0]}_{pair[1]}"
        loc_str = f"\n📍 Last known location: {maps_link}" if maps_link else ""
        alert_content = f"🔋 [Battery Warning]\n{sender_name}'s phone battery is at {battery}%.{loc_str}"
        
        chat_msg = ChatMessage(
            room_id=room_id,
            sender_id=user_id,
            recipient_id=target_uid,
            content=alert_content,
            message_type="system_alert",
        )
        db.add(chat_msg)
        await db.flush()

        msg_payload = {
            "id": chat_msg.id,
            "message_id": chat_msg.id,
            "room_id": room_id,
            "sender_id": user_id,
            "sender_name": sender_name,
            "sender_username": sender_name,
            "recipient_id": target_uid,
            "receiver_id": target_uid,
            "content": alert_content,
            "message": alert_content,
            "message_type": "system_alert",
            "created_at": datetime.utcnow().isoformat(),
            "timestamp": datetime.utcnow().isoformat(),
            "status": "sent"
        }

        # 3. Realtime Socket.IO
        try:
            await sio.emit("receive_message", msg_payload, room=room_id)
            target_sid = connected_users.get(target_uid)
            if target_sid:
                await sio.emit("receive_message", msg_payload, to=target_sid)
                await sio.emit("parental_alert", {
                    "event_type": "battery_critical" if is_critical else "battery_low",
                    "title": alert_title,
                    "body": alert_body,
                    "child_id": user_id,
                    "battery": battery,
                    "latitude": lat,
                    "longitude": lng,
                    "timestamp": datetime.utcnow().isoformat(),
                }, to=target_sid)
        except Exception as sio_err:
            logger.warning(f"Socket.IO battery emit error for {target_uid}: {sio_err}")

        # 4. Realtime WebSocket
        try:
            await realtime_service.send_personal_message(target_uid, {
                "type": "chat",
                "room_id": room_id,
                "sender_id": user_id,
                "sender_name": sender_name,
                "content": alert_content,
                "msg_type": "system_alert",
                "message_type": "system_alert",
                "id": chat_msg.id,
                "timestamp": datetime.utcnow().isoformat(),
            })
            await realtime_service.send_personal_message(target_uid, {
                "type": "parental_alert",
                "event_type": "battery_critical" if is_critical else "battery_low",
                "title": alert_title,
                "body": alert_body,
                "child_id": user_id,
                "battery": battery,
                "latitude": lat,
                "longitude": lng,
                "timestamp": datetime.utcnow().isoformat(),
            })
        except Exception as ws_err:
            logger.warning(f"WebSocket battery emit error for {target_uid}: {ws_err}")

        # 5. FCM Remote Push
        await _send_fcm(target_uid, alert_title, alert_body, notif_data)

    await db.commit()
    logger.info(f"🔋 Battery alert ({battery}%) for {user_id} dispatched to {notified_count} contacts.")
    return {
        "status": "success",
        "battery": battery,
        "guardians_notified": notified_count,
    }


@router.post("/send")
async def send_custom_notification(
    payload: CustomNotificationRequest,
    db: AsyncSession = Depends(get_db),
):
    """Send a custom in-app/push notification to any user."""
    notif = Notification(
        user_id=payload.user_id,
        sender_id=payload.sender_id,
        sender_name=payload.sender_name or "Shakti",
        title=payload.title,
        message=payload.message,
        type=payload.type or "general",
        priority=payload.priority or "normal",
        data_json=payload.data or {},
        is_read=False,
    )
    db.add(notif)
    await db.commit()

    # Realtime notification
    await realtime_service.send_personal_message(payload.user_id, {
        "type": "custom_notification",
        "title": payload.title,
        "message": payload.message,
        "sender_name": payload.sender_name,
        "data": payload.data or {},
        "id": notif.id,
        "timestamp": datetime.utcnow().isoformat(),
    })

    # FCM
    await _send_fcm(payload.user_id, payload.title, payload.message, payload.data)

    return {"status": "success", "notification": notif.to_dict()}


@router.post("/broadcast")
async def broadcast_notification(
    payload: BroadcastNotificationRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Broadcast a safety campaign / announcement / system alert to:
    - ALL registered users in the database (or a specified list of user_ids).
    - Persists the Notification in PostgreSQL for each user.
    - Emits real-time WebSocket & Socket.IO events to all active client devices.
    - Sends FCM push notifications.
    """
    target_ids = payload.target_user_ids or []
    if not target_ids:
        # Fetch all registered users from DB
        users_res = await db.execute(select(User))
        all_users = users_res.scalars().all()
        target_ids = [u.firebase_uid or u.id for u in all_users if (u.firebase_uid or u.id)]

    if not target_ids:
        return {"status": "error", "message": "No target users found in database."}

    created_notifs = []
    sender_name = payload.sender_name or "🛡️ Shakti Safety Network"
    notif_data = payload.data or {}

    for uid in target_ids:
        notif = Notification(
            user_id=uid,
            sender_id="system_broadcast",
            sender_name=sender_name,
            title=payload.title,
            message=payload.message,
            type=payload.type or "campaign",
            priority=payload.priority or "high",
            data_json=notif_data,
            is_read=False,
        )
        db.add(notif)
        created_notifs.append((uid, notif))

        # Real-time WebSocket personal message
        try:
            await realtime_service.send_personal_message(uid, {
                "type": "custom_notification",
                "title": payload.title,
                "message": payload.message,
                "sender_name": sender_name,
                "data": notif_data,
                "timestamp": datetime.utcnow().isoformat(),
            })
        except Exception as ws_err:
            logger.warning(f"WebSocket broadcast error for {uid}: {ws_err}")

        # Real-time Socket.IO emit
        try:
            sid = connected_users.get(uid)
            if sid:
                await sio.emit("chat_notification", {
                    "type": "chat_notification",
                    "sender_name": sender_name,
                    "message": f"[{payload.title}] {payload.message}",
                }, to=sid)
        except Exception as sio_err:
            logger.warning(f"Socket.IO broadcast error for {uid}: {sio_err}")

        # FCM Push
        await _send_fcm(uid, payload.title, payload.message, notif_data)

    await db.commit()
    logger.info(f"📢 Broadcasted '{payload.title}' to {len(target_ids)} users.")

    return {
        "status": "success",
        "message": f"Broadcast successfully sent to {len(target_ids)} users.",
        "recipients_count": len(target_ids),
        "title": payload.title,
    }



@router.put("/{notification_id}/read")
async def mark_notification_read(
    notification_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Mark a single notification as read."""
    stmt = update(Notification).where(Notification.id == notification_id).values(is_read=True)
    await db.execute(stmt)
    await db.commit()
    return {"status": "success", "id": notification_id, "is_read": True}


@router.put("/read-all")
async def mark_all_read(
    user_id: str = Query(..., description="Firebase UID or User ID"),
    db: AsyncSession = Depends(get_db),
):
    """Mark all notifications for user as read."""
    stmt = update(Notification).where(Notification.user_id == user_id).values(is_read=True)
    await db.execute(stmt)
    await db.commit()
    return {"status": "success", "message": "All notifications marked as read"}


@router.delete("/{notification_id}")
async def delete_notification(
    notification_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Delete a specific notification."""
    stmt = delete(Notification).where(Notification.id == notification_id)
    await db.execute(stmt)
    await db.commit()
    return {"status": "success", "id": notification_id}


@router.delete("/clear")
async def clear_all_notifications(
    user_id: str = Query(..., description="Firebase UID or User ID"),
    db: AsyncSession = Depends(get_db),
):
    """Clear all notifications for a user."""
    stmt = delete(Notification).where(Notification.user_id == user_id)
    await db.execute(stmt)
    await db.commit()
    return {"status": "success", "message": "All notifications cleared"}
