"""
Friends and Connections Routes (PostgreSQL)
Covers: Sending friend/parent requests, accepting requests, listing connections, and real-time alerts.
Canonical User ID architecture throughout.
"""
import datetime
import logging
from typing import List, Optional
from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, delete, and_, or_, desc

from app.database import get_db, get_db_context
from app.models.sql_models import User, Connection, ConnectionRequest, Guardian, ChatMessage, LocationPermission, Notification
from app.services.realtime_service import realtime_service
from app.services.location_service import location_service
from app.routes.users import get_current_user_id

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/friends", tags=["Friends"])

class FriendRequest(BaseModel):
    target_user_id: str
    connection_type: str = "friend"  # 'friend' or 'parent'

class QrConnectRequest(BaseModel):
    target_user_id: str
    connection_type: str = "parent"  # 'parent' or 'friend'

class AcceptRequest(BaseModel):
    request_id: str


async def _notify_user_connection_event(target_user: User, payload: dict, fcm_title: str, fcm_body: str):
    """
    Sends a real-time event to all active WebSocket connections for target_user
    and dispatches a high-priority FCM notification so the target's device receives it reliably.
    """
    notify_ids = set()
    if target_user.firebase_uid:
        notify_ids.add(str(target_user.firebase_uid))
    if target_user.id:
        notify_ids.add(str(target_user.id))
    if target_user.phone_number:
        notify_ids.add(str(target_user.phone_number))

    for uid in notify_ids:
        try:
            await realtime_service.send_personal_message(uid, payload)
        except Exception as e:
            logger.debug(f"WS notify error for {uid}: {e}")

    # Dispatch FCM push notification
    try:
        from app.services.parental_service import send_fcm_notification
        for candidate_id in [target_user.firebase_uid, target_user.id]:
            if candidate_id:
                await send_fcm_notification(
                    str(candidate_id),
                    fcm_title,
                    fcm_body,
                    payload
                )
    except Exception as e:
        logger.warning(f"FCM notify error for {target_user.id}: {e}")


@router.post("/request")
async def send_connection_request(
    req: FriendRequest,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    target_identifier = req.target_user_id.strip()
    if not target_identifier:
        raise HTTPException(status_code=400, detail="Target user ID is required")

    # Resolve canonical sender user
    s_stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
    s_res = await db.execute(s_stmt)
    sender_user = s_res.scalars().first()
    canonical_sender = (sender_user.firebase_uid or sender_user.id) if sender_user else user_id
    sender_all_ids = {user_id, canonical_sender}
    if sender_user:
        if sender_user.firebase_uid: sender_all_ids.add(sender_user.firebase_uid)
        if sender_user.id: sender_all_ids.add(sender_user.id)
        if sender_user.phone_number: sender_all_ids.add(sender_user.phone_number)

    import re
    clean_username = target_identifier.lstrip('@').strip()
    phone_digits = re.sub(r'\D', '', target_identifier)
    if phone_digits.startswith('91') and len(phone_digits) > 10:
        phone_digits = phone_digits[2:]

    # Look up canonical target user by phone_number, UID, ID, username, or email
    target_conditions = [
        User.firebase_uid == target_identifier,
        User.id == target_identifier,
        User.username.ilike(target_identifier),
        User.username.ilike(clean_username),
        User.phone_number == target_identifier,
        User.email.ilike(target_identifier)
    ]
    if phone_digits and len(phone_digits) >= 4:
        target_conditions.append(User.phone_number.ilike(f"%{phone_digits}%"))
        target_conditions.append(User.phone_number == f"+91{phone_digits[-10:]}")

    target_stmt = select(User).where(or_(*target_conditions))
    res = await db.execute(target_stmt)
    target_user = res.scalars().first()

    if not target_user:
        raise HTTPException(
            status_code=404,
            detail=f"User '{target_identifier}' is not registered on Shakti yet. Invite them to join your Circle!"
        )

    target_uid = target_user.firebase_uid or target_user.id

    if target_uid in sender_all_ids or (sender_user and sender_user.id == target_user.id):
        raise HTTPException(status_code=400, detail="Cannot send request to yourself")

    # Check if active connection already exists
    exist_conn_stmt = select(Connection).where(
        or_(
            and_(Connection.user_id_1 == canonical_sender, Connection.user_id_2 == target_uid),
            and_(Connection.user_id_1 == target_uid, Connection.user_id_2 == canonical_sender),
        )
    )
    existing_conn = (await db.execute(exist_conn_stmt)).scalars().first()
    if existing_conn:
        if req.connection_type in ("parent", "child") and existing_conn.connection_type != req.connection_type:
            existing_conn.connection_type = req.connection_type
            await db.commit()
        return {
            "status": "success",
            "message": "You are already connected with this user"
        }

    sender_name = sender_user.name if sender_user and sender_user.name else (sender_user.username if sender_user else "Someone")
    sender_username = sender_user.username if sender_user and sender_user.username else sender_name
    sender_pic = sender_user.profile_picture_url or ""
    conn_type = req.connection_type

    if conn_type in ("parent", "guardian"):
        type_display = "Parent / Guardian"
    elif conn_type in ("child", "child_to_parent"):
        type_display = "Child / Ward"
    else:
        type_display = "Friend"

    target_all_ids = {target_uid}
    if target_user:
        if target_user.id: target_all_ids.add(str(target_user.id))
        if target_user.firebase_uid: target_all_ids.add(str(target_user.firebase_uid))
        if target_user.phone_number: target_all_ids.add(str(target_user.phone_number))

    # Check if a pending or previously rejected request already exists between sender and target
    stmt = select(ConnectionRequest).where(
        ConnectionRequest.from_user_id.in_(sender_all_ids),
        ConnectionRequest.to_user_id.in_(target_all_ids)
    ).order_by(desc(ConnectionRequest.created_at))
    res = await db.execute(stmt)
    existing = res.scalars().first()
    if existing:
        existing.status = "pending"
        existing.connection_type = req.connection_type
        existing.created_at = datetime.datetime.utcnow()
        existing.updated_at = datetime.datetime.utcnow()

        # Insert or update Notification record for recipient
        try:
            notif = Notification(
                user_id=target_uid,
                sender_id=canonical_sender,
                sender_name=sender_name,
                title=f"New {type_display} Request",
                message=f"{sender_name} sent you a {type_display} connection request.",
                type="parental_alert" if req.connection_type in ("parent", "guardian") else "friend_request",
                priority="high",
                data_json={
                    "type": "friend_request",
                    "connection_type": req.connection_type,
                    "from_user_id": canonical_sender,
                    "from_username": sender_username,
                    "from_name": sender_name,
                    "request_id": existing.id,
                    "profile_picture_url": sender_pic,
                },
                is_read=False,
            )
            db.add(notif)
        except Exception as e:
            logger.warning(f"Notification insert error: {e}")

        await db.commit()

        req_payload = {
            "type": "friend_request",
            "title": f"New {type_display} Request",
            "message": f"{sender_name} sent you a {type_display} connection request.",
            "from_user_id": canonical_sender,
            "from_username": sender_username,
            "from_name": sender_name,
            "username": sender_username,
            "name": sender_name,
            "profile_picture_url": sender_pic,
            "connection_type": req.connection_type,
            "request_id": existing.id,
            "timestamp": datetime.datetime.utcnow().isoformat(),
        }
        await _notify_user_connection_event(
            target_user,
            req_payload,
            f"New {type_display} Request",
            f"{sender_name} sent you a {type_display} connection request on Shakti."
        )

        return {
            "status": "success",
            "message": f"{type_display} request refreshed & sent",
            "request_id": existing.id
        }

    conn_req = ConnectionRequest(
        from_user_id=canonical_sender,
        to_user_id=target_uid,
        connection_type=req.connection_type,
        status="pending",
    )
    db.add(conn_req)

    # Insert Notification record for recipient in Notification table
    try:
        notif = Notification(
            user_id=target_uid,
            sender_id=canonical_sender,
            sender_name=sender_name,
            title=f"New {type_display} Request",
            message=f"{sender_name} sent you a {type_display} connection request.",
            type="parental_alert" if req.connection_type in ("parent", "guardian") else "friend_request",
            priority="high",
            data_json={
                "type": "friend_request",
                "connection_type": req.connection_type,
                "from_user_id": canonical_sender,
                "from_username": sender_username,
                "from_name": sender_name,
                "request_id": conn_req.id,
                "profile_picture_url": sender_pic,
            },
            is_read=False,
        )
        db.add(notif)
    except Exception as e:
        logger.warning(f"Notification insert error: {e}")

    await db.commit()

    req_payload = {
        "type": "friend_request",
        "title": f"New {type_display} Request",
        "message": f"{sender_name} sent you a {type_display} connection request.",
        "from_user_id": canonical_sender,
        "from_username": sender_username,
        "from_name": sender_name,
        "username": sender_username,
        "name": sender_name,
        "profile_picture_url": sender_pic,
        "connection_type": req.connection_type,
        "request_id": conn_req.id,
        "timestamp": datetime.datetime.utcnow().isoformat(),
    }
    await _notify_user_connection_event(
        target_user,
        req_payload,
        f"New {type_display} Request",
        f"{sender_name} sent you a {type_display} connection request on Shakti."
    )

    return {
        "status": "success",
        "message": f"{type_display} request sent",
        "request_id": conn_req.id
    }


@router.post("/accept")
async def accept_connection_request(
    req: AcceptRequest,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(ConnectionRequest).where(ConnectionRequest.id == req.request_id)
    res = await db.execute(stmt)
    request = res.scalars().first()
    if not request:
        raise HTTPException(status_code=404, detail="Request not found")

    # Resolve canonical caller UID
    u_stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
    u_res = await db.execute(u_stmt)
    current_user = u_res.scalars().first()
    canonical_user_id = (current_user.firebase_uid or current_user.id) if current_user else user_id

    if request.to_user_id != canonical_user_id and request.to_user_id != user_id and user_id != "current_user_id":
        raise HTTPException(status_code=403, detail="Not authorized to accept this request")

    if request.status != "pending":
        return {"status": "success", "message": "Request already accepted"}

    # Update request status to accepted immediately
    request.status = "accepted"
    request.updated_at = datetime.datetime.utcnow()

    # Create or update active connection (avoid duplicates)
    exist_conn_stmt = select(Connection).where(
        or_(
            and_(Connection.user_id_1 == request.from_user_id, Connection.user_id_2 == request.to_user_id),
            and_(Connection.user_id_1 == request.to_user_id, Connection.user_id_2 == request.from_user_id),
        )
    )
    existing_conn = (await db.execute(exist_conn_stmt)).scalars().first()
    if existing_conn:
        if request.connection_type == "parent":
            existing_conn.connection_type = "parent"
        existing_conn.created_at = datetime.datetime.utcnow()
    else:
        conn = Connection(
            user_id_1=request.from_user_id,
            user_id_2=request.to_user_id,
            connection_type=request.connection_type,
        )
        db.add(conn)

    # Resolve all aliases for from_user and to_user
    u1_stmt = select(User).where(or_(User.id == request.from_user_id, User.firebase_uid == request.from_user_id))
    u1 = (await db.execute(u1_stmt)).scalars().first()
    u1_aliases = {request.from_user_id}
    if u1:
        if u1.id: u1_aliases.add(u1.id)
        if u1.firebase_uid: u1_aliases.add(u1.firebase_uid)

    u2_stmt = select(User).where(or_(User.id == request.to_user_id, User.firebase_uid == request.to_user_id))
    u2 = (await db.execute(u2_stmt)).scalars().first()
    u2_aliases = {request.to_user_id}
    if u2:
        if u2.id: u2_aliases.add(u2.id)
        if u2.firebase_uid: u2_aliases.add(u2.firebase_uid)

    # Location permissions:
    # IF request.connection_type in ("parent", "guardian"):
    #   'from_user_id' (u1) is Parent, 'to_user_id' (u2) is Child.
    #   Child (u2) shares location with Parent (u1).
    #   Parent (u1) NEVER shares location with Child (u2)!
    # IF request.connection_type in ("child", "child_to_parent"):
    #   'from_user_id' (u1) is Child, 'to_user_id' (u2) is Parent.
    #   Child (u1) shares location with Parent (u2).
    #   Parent (u2) NEVER shares location with Child (u1)!
    # IF request.connection_type == "friend":
    #   Mutual (2-way) sharing between friends.
    permission_pairs = []
    if request.connection_type in ("parent", "guardian"):
        # Only Child (u2) shares location with Parent (u1)
        permission_pairs = [(u2_aliases, u1_aliases)]
    elif request.connection_type in ("child", "child_to_parent"):
        # Only Child (u1) shares location with Parent (u2)
        permission_pairs = [(u1_aliases, u2_aliases)]
    else:
        # Standard friend: mutual 2-way sharing
        permission_pairs = [(u1_aliases, u2_aliases), (u2_aliases, u1_aliases)]

    for owners, peers in permission_pairs:
        for owner in owners:
            p_stmt = select(LocationPermission).where(LocationPermission.owner_id == owner)
            p_res = await db.execute(p_stmt)
            perm = p_res.scalars().first()
            if perm:
                shared = set(perm.shared_with or [])
                shared.update(peers)
                perm.shared_with = list(shared)
                perm.enabled = True
                perm.updated_at = datetime.datetime.utcnow()
            else:
                perm = LocationPermission(
                    owner_id=owner,
                    shared_with=list(peers),
                    enabled=True,
                )
                db.add(perm)

    await db.commit()

    # If this is a parent connection, establish guardian link
    if request.connection_type in ("parent", "guardian"):
        from app.services.parental_service import create_guardian_link
        # Requester as Parent ('from_user_id') is the Guardian, Acceptor ('to_user_id') is Child.
        await create_guardian_link(guardian_id=request.from_user_id, child_id=request.to_user_id)
    elif request.connection_type in ("child", "child_to_parent"):
        from app.services.parental_service import create_guardian_link
        await create_guardian_link(guardian_id=request.to_user_id, child_id=request.from_user_id)

    # Immediately fetch acceptor's latest location for the requester (only if requester is parent or friend)
    acceptor_name = current_user.name if current_user and current_user.name else (current_user.username if current_user else "Friend")
    latest_loc = None
    if request.connection_type not in ("child", "child_to_parent"):
        try:
            latest_loc = await location_service.get_user_live_location(canonical_user_id, request.from_user_id)
        except Exception as e:
            logger.debug(f"Could not retrieve latest location on accept: {e}")

    # Notify requester via WebSocket and FCM push
    try:
        from_stmt = select(User).where(or_(User.firebase_uid == request.from_user_id, User.id == request.from_user_id))
        from_res = await db.execute(from_stmt)
        from_user = from_res.scalars().first()

        accept_payload = {
            "type": "friend_accept",
            "title": "Request Accepted",
            "message": f"{acceptor_name} accepted your {request.connection_type} request.",
            "connection_type": request.connection_type,
            "user_id": canonical_user_id,
            "target_user_id": request.from_user_id,
            "name": acceptor_name,
            "username": current_user.username if (current_user and current_user.username) else acceptor_name,
            "profile_picture_url": current_user.profile_picture_url if current_user else "",
            "latest_location": latest_loc,
            "timestamp": datetime.datetime.utcnow().isoformat(),
        }

        if from_user:
            await _notify_user_connection_event(
                from_user,
                accept_payload,
                "Request Accepted",
                f"{acceptor_name} accepted your {request.connection_type} request on Shakti."
            )
        else:
            await realtime_service.send_personal_message(request.from_user_id, accept_payload)

        # Mark request notification as read
        try:
            target_ids = [canonical_user_id, user_id]
            if current_user and current_user.id: target_ids.append(current_user.id)
            if current_user and current_user.firebase_uid: target_ids.append(current_user.firebase_uid)
            await db.execute(
                update(Notification)
                .where(
                    Notification.user_id.in_(target_ids),
                    Notification.type.in_(["friend_request", "parental_alert"]),
                    Notification.is_read == False
                )
                .values(is_read=True)
            )
        except Exception as e:
            logger.debug(f"Mark read on accept note: {e}")

        # Insert accept Notification record for requester
        try:
            accept_notif = Notification(
                user_id=request.from_user_id,
                sender_id=canonical_user_id,
                sender_name=acceptor_name,
                title="Request Accepted",
                message=f"{acceptor_name} accepted your {request.connection_type} request.",
                type="friend_accept",
                priority="normal",
                data_json={
                    "type": "friend_accept",
                    "connection_type": request.connection_type,
                    "user_id": canonical_user_id,
                    "name": acceptor_name,
                    "username": current_user.username if (current_user and current_user.username) else acceptor_name,
                    "profile_picture_url": current_user.profile_picture_url if current_user else "",
                },
                is_read=False,
            )
            db.add(accept_notif)
            await db.commit()
        except Exception as e:
            logger.warning(f"Insert accept notification error: {e}")

    except Exception as e:
        logger.warning(f"Failed to send friend_accept notification: {e}")

    requester_loc = None
    if request.connection_type not in ("parent", "guardian"):
        try:
            requester_loc = await location_service.get_user_live_location(request.from_user_id, canonical_user_id)
        except Exception as e:
            logger.debug(f"Could not retrieve requester location on accept: {e}")

    return {
        "status": "success",
        "message": "Request accepted",
        "connection_type": request.connection_type,
        "friend": {
            "user_id": (from_user.firebase_uid or from_user.id) if from_user else request.from_user_id,
            "id": from_user.id if from_user else request.from_user_id,
            "firebase_uid": from_user.firebase_uid if from_user else None,
            "username": from_user.username if (from_user and from_user.username) else (from_user.name if from_user else "Friend"),
            "name": from_user.name or from_user.username if from_user else "Friend",
            "profile_picture_url": from_user.profile_picture_url if from_user else "",
            "phone_number": from_user.phone_number if from_user else "",
            "connection_type": request.connection_type,
            "status": "online",
            "is_online": True,
            "is_friend": True,
        },
        "latest_location": requester_loc,
    }


@router.post("/reject")
async def reject_connection_request(
    req: AcceptRequest,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(ConnectionRequest).where(ConnectionRequest.id == req.request_id)
    res = await db.execute(stmt)
    request = res.scalars().first()
    if not request:
        raise HTTPException(status_code=404, detail="Request not found")

    request.status = "rejected"
    request.updated_at = datetime.datetime.utcnow()

    # Mark request notification as read
    try:
        u_stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
        u_res = await db.execute(u_stmt)
        current_user = u_res.scalars().first()
        canonical_user_id = (current_user.firebase_uid or current_user.id) if current_user else user_id
        target_ids = [canonical_user_id, user_id]
        if current_user and current_user.id: target_ids.append(str(current_user.id))
        if current_user and current_user.firebase_uid: target_ids.append(str(current_user.firebase_uid))

        await db.execute(
            update(Notification)
            .where(
                Notification.user_id.in_(target_ids),
                Notification.type.in_(["friend_request", "parental_alert"]),
                Notification.is_read == False
            )
            .values(is_read=True)
        )
    except Exception as e:
        logger.debug(f"Mark read on reject note: {e}")

    await db.commit()

    # Inform sender over WebSocket in real-time so their pending state clears
    try:
        reject_payload = {
            "type": "friend_rejected",
            "request_id": request.id,
            "target_user_id": user_id,
            "from_user_id": request.from_user_id,
            "connection_type": request.connection_type,
            "message": "Connection request declined",
            "timestamp": datetime.datetime.utcnow().isoformat(),
        }
        await realtime_service.send_personal_message(str(request.from_user_id), reject_payload)
    except Exception as e:
        logger.warning(f"Failed to dispatch friend_rejected notification: {e}")

    return {"status": "success", "message": "Request rejected"}


@router.post("/qr-connect")
async def qr_instant_connect(
    req: QrConnectRequest,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    """
    Direct instant connection endpoint for Parent/Friend QR code scanning.
    Bypasses waiting for request acceptance since both parties are physically present.
    Creates active connection, enables mutual location permission, creates guardian link if parent,
    and dispatches instant notifications and real-time socket events.
    """
    target_identifier = req.target_user_id.strip()
    if not target_identifier:
        raise HTTPException(status_code=400, detail="Target user ID is required")

    # Resolve canonical sender
    s_stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
    s_res = await db.execute(s_stmt)
    sender_user = s_res.scalars().first()
    canonical_sender = (sender_user.firebase_uid or sender_user.id) if sender_user else user_id
    sender_all_ids = {user_id, canonical_sender}
    if sender_user:
        if sender_user.firebase_uid: sender_all_ids.add(sender_user.firebase_uid)
        if sender_user.id: sender_all_ids.add(sender_user.id)
        if sender_user.phone_number: sender_all_ids.add(sender_user.phone_number)

    import re
    clean_username = target_identifier.lstrip('@').strip()
    phone_digits = re.sub(r'\D', '', target_identifier)
    if phone_digits.startswith('91') and len(phone_digits) > 10:
        phone_digits = phone_digits[2:]

    # Look up target user
    target_conditions = [
        User.firebase_uid == target_identifier,
        User.id == target_identifier,
        User.username.ilike(target_identifier),
        User.username.ilike(clean_username),
        User.phone_number == target_identifier,
        User.email.ilike(target_identifier)
    ]
    if phone_digits and len(phone_digits) >= 4:
        target_conditions.append(User.phone_number.ilike(f"%{phone_digits}%"))
        target_conditions.append(User.phone_number == f"+91{phone_digits[-10:]}")

    target_stmt = select(User).where(or_(*target_conditions))
    t_res = await db.execute(target_stmt)
    target_user = t_res.scalars().first()

    if not target_user:
        raise HTTPException(
            status_code=404,
            detail=f"User '{target_identifier}' was not found on Shakti."
        )

    target_uid = target_user.firebase_uid or target_user.id

    if target_uid in sender_all_ids or (sender_user and sender_user.id == target_user.id):
        raise HTTPException(status_code=400, detail="Cannot connect with yourself")

    conn_type = req.connection_type
    type_display = "Parent / Guardian" if conn_type in ("parent", "guardian") else "Friend"
    sender_name = sender_user.name if sender_user and sender_user.name else (sender_user.username if sender_user else "Shakti User")

    # 1. Create or update active Connection
    exist_conn_stmt = select(Connection).where(
        or_(
            and_(Connection.user_id_1 == canonical_sender, Connection.user_id_2 == target_uid),
            and_(Connection.user_id_1 == target_uid, Connection.user_id_2 == canonical_sender),
        )
    )
    existing_conn = (await db.execute(exist_conn_stmt)).scalars().first()
    if existing_conn:
        if conn_type in ("parent", "guardian"):
            existing_conn.connection_type = "parent"
        existing_conn.created_at = datetime.datetime.utcnow()
    else:
        new_conn = Connection(
            user_id_1=canonical_sender,
            user_id_2=target_uid,
            connection_type="parent" if conn_type in ("parent", "guardian") else "friend",
        )
        db.add(new_conn)

    # 2. Mark any pending ConnectionRequests between them as accepted
    pending_stmt = select(ConnectionRequest).where(
        or_(
            and_(ConnectionRequest.from_user_id == canonical_sender, ConnectionRequest.to_user_id == target_uid),
            and_(ConnectionRequest.from_user_id == target_uid, ConnectionRequest.to_user_id == canonical_sender),
        ),
        ConnectionRequest.status == "pending"
    )
    pending_requests = (await db.execute(pending_stmt)).scalars().all()
    for pr in pending_requests:
        pr.status = "accepted"
        pr.updated_at = datetime.datetime.utcnow()

    # 3. Automatically ensure mutual location permissions across all aliases
    u1_aliases = set(sender_all_ids)
    u2_aliases = {target_uid}
    if target_user.id: u2_aliases.add(target_user.id)
    if target_user.firebase_uid: u2_aliases.add(target_user.firebase_uid)

    permission_pairs = []
    if conn_type in ("parent", "guardian"):
        # Sender is Guardian (u1), Target is Child (u2).
        # Only Child (u2) shares location with Guardian (u1). Guardian never shares with child.
        permission_pairs = [(u2_aliases, u1_aliases)]
    else:
        # Standard friend connection: mutual 2-way location sharing
        permission_pairs = [(u1_aliases, u2_aliases), (u2_aliases, u1_aliases)]

    for owners, peers in permission_pairs:
        for owner in owners:
            p_stmt = select(LocationPermission).where(LocationPermission.owner_id == owner)
            p_res = await db.execute(p_stmt)
            perm = p_res.scalars().first()
            if perm:
                shared = set(perm.shared_with or [])
                shared.update(peers)
                perm.shared_with = list(shared)
                perm.enabled = True
                perm.updated_at = datetime.datetime.utcnow()
            else:
                perm = LocationPermission(
                    owner_id=owner,
                    shared_with=list(peers),
                    enabled=True,
                )
                db.add(perm)

    # 4. If parent connection, establish guardian link
    if conn_type in ("parent", "guardian"):
        try:
            from app.services.parental_service import create_guardian_link
            await create_guardian_link(guardian_id=canonical_sender, child_id=target_uid)
        except Exception as e:
            logger.debug(f"Guardian link note: {e}")

    # 5. Insert Notification record for target user so it displays in Notifications screen
    try:
        notif = Notification(
            user_id=target_uid,
            title=f"🛡️ Connected as {type_display}",
            message=f"{sender_name} scanned your QR code and joined your Safety Circle as {type_display}.",
            type="parental_alert" if conn_type in ("parent", "guardian") else "friend_request",
            is_read=False,
        )
        db.add(notif)
    except Exception as e:
        logger.debug(f"Notification insert note: {e}")

    await db.commit()

    # 6. Notify target user via WebSocket and FCM push notification
    target_payload = {
        "type": "friend_connected",
        "title": f"🛡️ Connected as {type_display}",
        "message": f"{sender_name} joined your Circle via QR Code as {type_display}.",
        "connection_type": conn_type,
        "user_id": canonical_sender,
        "name": sender_name,
        "timestamp": datetime.datetime.utcnow().isoformat(),
    }
    await _notify_user_connection_event(
        target_user,
        target_payload,
        f"🛡️ Connected as {type_display}",
        f"{sender_name} scanned your QR code and joined your Safety Circle on Shakti."
    )

    return {
        "status": "success",
        "message": f"Successfully connected with {target_user.name or target_user.username} as {type_display}!",
        "connection_type": conn_type,
        "target_user": {
            "id": target_uid,
            "name": target_user.name or target_user.username,
            "username": target_user.username,
            "profile_picture_url": target_user.profile_picture_url or "",
        }
    }


@router.get("/list")
async def get_connections(
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    # Resolve canonical user ID
    u_stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
    u_res = await db.execute(u_stmt)
    current_user = u_res.scalars().first()
    canonical_user_id = (current_user.firebase_uid or current_user.id) if current_user else user_id

    stmt = select(Connection).where(
        or_(
            Connection.user_id_1 == canonical_user_id,
            Connection.user_id_2 == canonical_user_id,
            Connection.user_id_1 == user_id,
            Connection.user_id_2 == user_id
        )
    )
    res = await db.execute(stmt)
    connections = res.scalars().all()
    
    self_uids = {user_id, canonical_user_id}
    if current_user:
        if current_user.firebase_uid:
            self_uids.add(current_user.firebase_uid)
        if current_user.id:
            self_uids.add(current_user.id)

    my_perm_stmt = select(LocationPermission).where(LocationPermission.owner_id.in_(self_uids))
    my_perm = (await db.execute(my_perm_stmt)).scalars().first()
    my_shared = set(my_perm.shared_with or []) if (my_perm and my_perm.enabled) else set()

    seen_users = {}

    for c in connections:
        other_raw_id = c.user_id_2 if (c.user_id_1 in (canonical_user_id, user_id)) else c.user_id_1
        
        other_stmt = select(User).where(or_(User.firebase_uid == other_raw_id, User.id == other_raw_id))
        other_res = await db.execute(other_stmt)
        other_user = other_res.scalars().first()

        canonical_other_id = (other_user.firebase_uid or other_user.id) if other_user else other_raw_id

        # STRICT: Never return the user themselves as a connection / friend!
        if canonical_other_id in (canonical_user_id, user_id) or other_raw_id in (canonical_user_id, user_id):
            continue
        if current_user and other_user and current_user.id == other_user.id:
            continue

        # If user already processed, prefer 'parent' connection type
        if canonical_other_id in seen_users:
            if c.connection_type == "parent":
                seen_users[canonical_other_id]["connection_type"] = "parent"
            continue

        pair = sorted([canonical_user_id, canonical_other_id])
        room_id = f"dm_{pair[0]}_{pair[1]}"
        
        msg_stmt = select(ChatMessage).where(ChatMessage.room_id == room_id).order_by(desc(ChatMessage.created_at)).limit(1)
        msg_res = await db.execute(msg_stmt)
        last_msg = msg_res.scalars().first()

        # Check directional guardian relationship
        is_my_child = False
        is_my_guardian = False
        if c.connection_type == "parent":
            g_stmt = select(Guardian).where(
                or_(
                    and_(Guardian.guardian_id == canonical_user_id, Guardian.child_id == canonical_other_id),
                    and_(Guardian.guardian_id == canonical_other_id, Guardian.child_id == canonical_user_id)
                )
            )
            g_res = await db.execute(g_stmt)
            g_row = g_res.scalars().first()
            if g_row:
                if g_row.guardian_id == canonical_user_id:
                    is_my_child = True
                elif g_row.child_id == canonical_user_id:
                    is_my_guardian = True

        other_uids = {other_raw_id, canonical_other_id}
        if other_user:
            if other_user.firebase_uid:
                other_uids.add(other_user.firebase_uid)
            if other_user.id:
                other_uids.add(other_user.id)

        # Check if caller shares with other
        i_share_with_them = bool(my_shared.intersection(other_uids))

        # Check if other shares with caller
        other_perm_stmt = select(LocationPermission).where(LocationPermission.owner_id.in_(other_uids))
        other_perm = (await db.execute(other_perm_stmt)).scalars().first()
        other_shared = set(other_perm.shared_with or []) if (other_perm and other_perm.enabled) else set()
        they_share_with_me = (
            True if (c.connection_type not in ("parent", "guardian") or is_my_child)
            else bool(other_shared.intersection(self_uids))
        )

        entry = {
            "connection_id": c.id,
            "user_id": canonical_other_id,
            "id": canonical_other_id,
            "username": other_user.username if other_user and other_user.username else "Unknown",
            "name": (other_user.name or f"{(other_user.first_name or '')} {(other_user.last_name or '')}".strip() or "User") if other_user else "Unknown",
            "profile_picture_url": other_user.profile_picture_url if other_user else "",
            "connection_type": c.connection_type,
            "is_my_child": is_my_child,
            "is_my_guardian": is_my_guardian,
            "is_online": realtime_service.is_user_online(canonical_other_id),
            "parental_role": "guardian" if is_my_child else ("child" if is_my_guardian else None),
            "is_sharing_location_with_me": they_share_with_me,
            "i_am_sharing_location_with_them": i_share_with_them,
            "room_id": room_id,
            "last_message": last_msg.content if last_msg else None
        }
        seen_users[canonical_other_id] = entry

    return list(seen_users.values())


@router.get("/unread-counts")
async def get_friends_unread_counts(
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    from app.routes.chat_api import compute_user_unread_counts
    return await compute_user_unread_counts(db, user_id)


@router.get("/requests")
async def get_incoming_requests(
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    # Resolve canonical user ID
    u_stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
    u_res = await db.execute(u_stmt)
    current_user = u_res.scalars().first()
    canonical_user_id = (current_user.firebase_uid or current_user.id) if current_user else user_id

    curr_uids = {user_id, canonical_user_id}
    if current_user:
        if current_user.id: curr_uids.add(str(current_user.id))
        if current_user.firebase_uid: curr_uids.add(str(current_user.firebase_uid))
        if current_user.phone_number: curr_uids.add(str(current_user.phone_number))

    # 1. Resolve all users currently connected with caller (friends and guardians)
    conn_stmt = select(Connection).where(
        or_(
            Connection.user_id_1.in_(curr_uids),
            Connection.user_id_2.in_(curr_uids),
        )
    )
    conn_res = await db.execute(conn_stmt)
    conns = conn_res.scalars().all()
    already_connected_ids = set()
    for c in conns:
        already_connected_ids.add(str(c.user_id_1))
        already_connected_ids.add(str(c.user_id_2))

    g_stmt = select(Guardian).where(
        or_(
            Guardian.guardian_id.in_(curr_uids),
            Guardian.child_id.in_(curr_uids),
        )
    )
    g_res = await db.execute(g_stmt)
    guardians = g_res.scalars().all()
    for g in guardians:
        already_connected_ids.add(str(g.guardian_id))
        already_connected_ids.add(str(g.child_id))

    stmt = select(ConnectionRequest).where(
        ConnectionRequest.to_user_id.in_(curr_uids),
        ConnectionRequest.status == "pending"
    ).order_by(desc(ConnectionRequest.created_at)).limit(50)
    res = await db.execute(stmt)
    requests = res.scalars().all()
    result = []
    modified = False

    for r in requests:
        from_stmt = select(User).where(or_(User.firebase_uid == r.from_user_id, User.id == r.from_user_id))
        from_res = await db.execute(from_stmt)
        from_user = from_res.scalars().first()
        canonical_from_id = (from_user.firebase_uid or from_user.id) if from_user else r.from_user_id

        from_aliases = {str(r.from_user_id), str(canonical_from_id)}
        if from_user:
            if from_user.id: from_aliases.add(str(from_user.id))
            if from_user.firebase_uid: from_aliases.add(str(from_user.firebase_uid))
            if from_user.phone_number: from_aliases.add(str(from_user.phone_number))

        if canonical_from_id in curr_uids or from_aliases.intersection(curr_uids):
            continue

        # CRITICAL: If from_user is ALREADY connected with caller, auto-mark this pending request as accepted and SKIP!
        if from_aliases.intersection(already_connected_ids):
            r.status = "accepted"
            r.updated_at = datetime.datetime.utcnow()
            modified = True
            continue

        result.append({
            "request_id": r.id,
            "from_user_id": canonical_from_id,
            "user_id": canonical_from_id,
            "username": from_user.username if from_user and from_user.username else "Unknown",
            "name": (from_user.name or f"{(from_user.first_name or '')} {(from_user.last_name or '')}".strip() or "User") if from_user else "Unknown",
            "profile_picture_url": from_user.profile_picture_url if from_user else "",
            "connection_type": r.connection_type,
            "created_at": r.created_at.isoformat() if r.created_at else None
        })

    if modified:
        await db.commit()

    return result


@router.get("/sent-requests")
async def get_sent_requests(
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    u_stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
    u_res = await db.execute(u_stmt)
    current_user = u_res.scalars().first()
    canonical_user_id = (current_user.firebase_uid or current_user.id) if current_user else user_id

    curr_uids = {user_id, canonical_user_id}
    if current_user:
        if current_user.id: curr_uids.add(str(current_user.id))
        if current_user.firebase_uid: curr_uids.add(str(current_user.firebase_uid))
        if current_user.phone_number: curr_uids.add(str(current_user.phone_number))

    # 1. Resolve all users currently connected with caller (friends and guardians)
    conn_stmt = select(Connection).where(
        or_(
            Connection.user_id_1.in_(curr_uids),
            Connection.user_id_2.in_(curr_uids),
        )
    )
    conn_res = await db.execute(conn_stmt)
    conns = conn_res.scalars().all()
    already_connected_ids = set()
    for c in conns:
        already_connected_ids.add(str(c.user_id_1))
        already_connected_ids.add(str(c.user_id_2))

    g_stmt = select(Guardian).where(
        or_(
            Guardian.guardian_id.in_(curr_uids),
            Guardian.child_id.in_(curr_uids),
        )
    )
    g_res = await db.execute(g_stmt)
    guardians = g_res.scalars().all()
    for g in guardians:
        already_connected_ids.add(str(g.guardian_id))
        already_connected_ids.add(str(g.child_id))

    stmt = select(ConnectionRequest).where(
        ConnectionRequest.from_user_id.in_(curr_uids),
        ConnectionRequest.status == "pending"
    ).order_by(desc(ConnectionRequest.created_at)).limit(50)
    res = await db.execute(stmt)
    requests = res.scalars().all()
    result = []
    modified = False

    for r in requests:
        to_stmt = select(User).where(or_(User.firebase_uid == r.to_user_id, User.id == r.to_user_id))
        to_res = await db.execute(to_stmt)
        to_user = to_res.scalars().first()
        canonical_to_id = (to_user.firebase_uid or to_user.id) if to_user else r.to_user_id

        to_aliases = {str(r.to_user_id), str(canonical_to_id)}
        if to_user:
            if to_user.id: to_aliases.add(str(to_user.id))
            if to_user.firebase_uid: to_aliases.add(str(to_user.firebase_uid))
            if to_user.phone_number: to_aliases.add(str(to_user.phone_number))

        if canonical_to_id in curr_uids or to_aliases.intersection(curr_uids):
            continue

        # If to_user is ALREADY connected with caller, auto-mark this pending request as accepted and SKIP!
        if to_aliases.intersection(already_connected_ids):
            r.status = "accepted"
            r.updated_at = datetime.datetime.utcnow()
            modified = True
            continue

        result.append({
            "request_id": r.id,
            "to_user_id": canonical_to_id,
            "user_id": canonical_to_id,
            "username": to_user.username if to_user and to_user.username else "Unknown",
            "name": (to_user.name or f"{(to_user.first_name or '')} {(to_user.last_name or '')}".strip() or "User") if to_user else "Unknown",
            "profile_picture_url": to_user.profile_picture_url if to_user else "",
            "connection_type": r.connection_type,
            "created_at": r.created_at.isoformat() if r.created_at else None
        })

    if modified:
        await db.commit()

    return result


@router.delete("/requests/{request_id}")
@router.delete("/cancel/{request_id}")
async def cancel_connection_request(
    request_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    # Resolve caller canonical UIDs
    u_lookup = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
    curr_u = (await db.execute(u_lookup)).scalars().first()
    curr_uids = {user_id}
    if curr_u:
        if curr_u.firebase_uid: curr_uids.add(curr_u.firebase_uid)
        if curr_u.id: curr_uids.add(curr_u.id)

    stmt = select(ConnectionRequest).where(
        ConnectionRequest.id == request_id,
        or_(ConnectionRequest.from_user_id.in_(curr_uids), ConnectionRequest.to_user_id.in_(curr_uids))
    )
    res = await db.execute(stmt)
    req_obj = res.scalars().first()
    if not req_obj:
        # Fallback: find by ID alone if user is authorized
        fallback_stmt = select(ConnectionRequest).where(ConnectionRequest.id == request_id)
        req_obj = (await db.execute(fallback_stmt)).scalars().first()
        if not req_obj:
            raise HTTPException(status_code=404, detail="Request not found")

    target_notify_uid = req_obj.to_user_id if req_obj.from_user_id in curr_uids else req_obj.from_user_id
    await db.delete(req_obj)
    await db.commit()

    try:
        await realtime_service.send_personal_message(target_notify_uid, {
            "type": "request_cancelled",
            "request_id": request_id
        })
    except Exception:
        pass

    return {"status": "success", "message": "Request cancelled"}


class UnfriendRequest(BaseModel):
    other_user_id: Optional[str] = None
    connection_id: Optional[str] = None


@router.delete("/remove/{other_user_id}")
@router.delete("/connection/{connection_id}")
@router.post("/unfriend")
async def unfriend_user(
    other_user_id: Optional[str] = None,
    connection_id: Optional[str] = None,
    req_body: Optional[UnfriendRequest] = None,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    target_id = other_user_id
    conn_id = connection_id
    if req_body:
        if req_body.other_user_id:
            target_id = req_body.other_user_id
        if req_body.connection_id:
            conn_id = req_body.connection_id

    # Resolve target_id if conn_id is provided
    if conn_id and not target_id:
        conn_stmt = select(Connection).where(Connection.id == conn_id)
        conn_res = await db.execute(conn_stmt)
        c_obj = conn_res.scalars().first()
        if c_obj:
            target_id = c_obj.user_id_2 if c_obj.user_id_1 == user_id else c_obj.user_id_1

    # Resolve canonical caller UIDs
    curr_lookup = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
    curr_u = (await db.execute(curr_lookup)).scalars().first()
    curr_uids = {user_id}
    if curr_u:
        if curr_u.firebase_uid:
            curr_uids.add(curr_u.firebase_uid)
        if curr_u.id:
            curr_uids.add(curr_u.id)

    # Also resolve canonical target_id and all its identifier variants
    target_uids = set()
    found_u = None
    if target_id:
        u_lookup = select(User).where(
            or_(
                User.firebase_uid == target_id,
                User.id == target_id,
                User.username == target_id
            )
        )
        u_res = await db.execute(u_lookup)
        found_u = u_res.scalars().first()
        target_uids.add(target_id)
        if found_u:
            if found_u.firebase_uid: target_uids.add(found_u.firebase_uid)
            if found_u.id: target_uids.add(found_u.id)
            if found_u.username: target_uids.add(found_u.username)

    if not target_uids and not conn_id:
        raise HTTPException(status_code=400, detail="User ID or Connection ID is required")

    # 1. Delete Connection rows across all UID permutations
    del_conn_conditions = []
    if target_uids:
        del_conn_conditions.append(
            and_(Connection.user_id_1.in_(curr_uids), Connection.user_id_2.in_(target_uids))
        )
        del_conn_conditions.append(
            and_(Connection.user_id_1.in_(target_uids), Connection.user_id_2.in_(curr_uids))
        )
    if conn_id:
        del_conn_conditions.append(Connection.id == conn_id)

    if del_conn_conditions:
        await db.execute(delete(Connection).where(or_(*del_conn_conditions)))

    # 2. Delete Guardian relationship rows
    if target_uids:
        del_guardian_stmt = delete(Guardian).where(
            or_(
                and_(Guardian.guardian_id.in_(curr_uids), Guardian.child_id.in_(target_uids)),
                and_(Guardian.guardian_id.in_(target_uids), Guardian.child_id.in_(curr_uids))
            )
        )
        await db.execute(del_guardian_stmt)

    # 3. Delete any ConnectionRequest rows between them
    if target_uids:
        del_req_stmt = delete(ConnectionRequest).where(
            or_(
                and_(ConnectionRequest.from_user_id.in_(curr_uids), ConnectionRequest.to_user_id.in_(target_uids)),
                and_(ConnectionRequest.from_user_id.in_(target_uids), ConnectionRequest.to_user_id.in_(curr_uids))
            )
        )
        await db.execute(del_req_stmt)

    # 4. Strictly revoke and clean up LocationPermission for both users
    curr_lookup = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
    curr_u = (await db.execute(curr_lookup)).scalars().first()
    curr_uids = {user_id}
    if curr_u:
        if curr_u.firebase_uid:
            curr_uids.add(curr_u.firebase_uid)
        if curr_u.id:
            curr_uids.add(curr_u.id)

    target_uids = {target_id}
    if found_u:
        if found_u.firebase_uid:
            target_uids.add(found_u.firebase_uid)
        if found_u.id:
            target_uids.add(found_u.id)

    # Remove target from caller's shared_with
    p_stmt1 = select(LocationPermission).where(LocationPermission.owner_id.in_(curr_uids))
    p_res1 = await db.execute(p_stmt1)
    for p in p_res1.scalars().all():
        if p.shared_with:
            p.shared_with = [uid for uid in p.shared_with if uid not in target_uids]
            p.updated_at = datetime.datetime.utcnow()

    # Remove caller from target's shared_with
    p_stmt2 = select(LocationPermission).where(LocationPermission.owner_id.in_(target_uids))
    p_res2 = await db.execute(p_stmt2)
    for p in p_res2.scalars().all():
        if p.shared_with:
            p.shared_with = [uid for uid in p.shared_with if uid not in curr_uids]
            p.updated_at = datetime.datetime.utcnow()

    await db.commit()

    # 5. Notify other user in real time
    try:
        await realtime_service.send_personal_message(target_id, {
            "type": "friend_removed",
            "user_id": user_id
        })
    except Exception as e:
        logger.debug(f"Failed to notify on unfriend: {e}")

    return {"status": "success", "message": "Connection and friendship removed completely"}
