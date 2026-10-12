"""
Social Service (PostgreSQL)
Handles user queries, friends list, guardian links, and emergency contacts.
"""
import logging
from datetime import datetime
from typing import Optional, List, Dict, Any

from sqlalchemy import select, update, delete, and_, or_
from app.database import get_db_context
from app.models.sql_models import User, Connection, ConnectionRequest, Guardian

logger = logging.getLogger(__name__)

class SocialService:
    async def get_user_by_id(self, user_id: str) -> Optional[Dict[str, Any]]:
        async with get_db_context() as session:
            stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
            res = await session.execute(stmt)
            u = res.scalars().first()
            return u.to_dict() if u else None

    async def get_friends(self, user_id: str) -> List[Dict[str, Any]]:
        async with get_db_context() as session:
            stmt = select(Connection).where(
                or_(Connection.user_id_1 == user_id, Connection.user_id_2 == user_id)
            )
            res = await session.execute(stmt)
            conns = res.scalars().all()
            friends = []
            for c in conns:
                other_id = c.user_id_2 if c.user_id_1 == user_id else c.user_id_1
                if other_id == user_id:
                    continue
                u_stmt = select(User).where(or_(User.firebase_uid == other_id, User.id == other_id))
                u_res = await session.execute(u_stmt)
                u = u_res.scalars().first()
                if u:
                    if u.firebase_uid == user_id or u.id == user_id:
                        continue
                    friends.append({
                        "friend_id": other_id,
                        "name": u.name or f"{u.first_name} {u.last_name}".strip(),
                        "username": u.username,
                        "profile_picture_url": u.profile_picture_url,
                        "connection_type": c.connection_type,
                        "connection_id": c.id
                    })
            return friends

    async def get_guardians(self, child_id: str) -> List[Dict[str, Any]]:
        async with get_db_context() as session:
            stmt = select(Guardian).where(Guardian.child_id == child_id)
            res = await session.execute(stmt)
            guardians = []
            for g in res.scalars().all():
                if g.guardian_id == child_id:
                    continue
                u_stmt = select(User).where(or_(User.firebase_uid == g.guardian_id, User.id == g.guardian_id))
                u_res = await session.execute(u_stmt)
                u = u_res.scalars().first()
                if u:
                    if u.firebase_uid == child_id or u.id == child_id:
                        continue
                    guardians.append({
                        "guardian_id": g.guardian_id,
                        "name": u.name or f"{u.first_name} {u.last_name}".strip(),
                        "profile_picture_url": u.profile_picture_url,
                    })
            return guardians

social_service = SocialService()
