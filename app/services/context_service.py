"""
Shakti AI Context Service
Builds rich, token-efficient conversational context, user profiles,
safety data, and relationship metadata on the backend.
"""
import logging
from typing import Dict, Any, List, Optional
from sqlalchemy import select, or_
from app.database import get_db_context
from app.models.sql_models import User
from app.services.tool_service import tool_service

logger = logging.getLogger(__name__)


class ContextService:

    async def build_assistant_context(
        self,
        user_id: str,
        user_message: str,
        mode: str = "assistant",
        conversation_history: Optional[List[Dict[str, str]]] = None,
    ) -> Dict[str, Any]:
        """
        Builds full backend context including user profile, active child status
        (if user is asking about child/location/battery), and safety contacts.
        """
        user_profile = await self._get_user_profile(user_id)
        msg_lower = user_message.lower()

        # Check if query warrants tool data
        live_data_context = ""
        action_intent = None

        # 1. Child Location / Battery / Safety Status Intent
        if any(w in msg_lower for w in ["child", "daughter", "son", "kid", "beti", "beta", "kahaan", "kuthe", "battery", "location", "safe", "pahunchi", "surakshit"]):
            status = await tool_service.get_child_status(user_id)
            if status.get("found"):
                child_name = status.get("child_name", "Child")
                batt = status.get("battery")
                batt_str = f"{batt}% battery" if batt is not None else "battery status unavailable"
                speed_str = f"moving at {status.get('speed_kmh', 0)} km/h" if status.get("speed_kmh", 0) > 2 else "stationary"
                zone = status.get("status", "Safe Zone")
                live_data_context += (
                    f"\n[LIVE SYSTEM DATA: {child_name} is currently {zone}, {batt_str}, {speed_str}, "
                    f"last seen at {status.get('last_seen')} (Lat: {status.get('latitude')}, Lng: {status.get('longitude')})]"
                )

        # 2. Emergency Contacts Intent
        if any(w in msg_lower for w in ["contact", "emergency contact", "police", "number", "helpline", "madad"]):
            contacts = await tool_service.get_emergency_contacts(user_id)
            if contacts:
                contact_summary = ", ".join([f"{c['name']} ({c['relation']}: {c['phone']})" for c in contacts[:3]])
                live_data_context += f"\n[CONFIGURED EMERGENCY CONTACTS: {contact_summary}]"

        # 3. Emergency SOS Trigger Intent
        if any(w in msg_lower for w in ["emergency", "bachao", "help me", "activate shakti", "madat kara", "sos"]):
            action_intent = {
                "type": "ACTIVATE_EMERGENCY",
                "requires_confirmation": False
            }

        # 4. Device Camera Intent
        elif any(w in msg_lower for w in ["open camera", "camera chalu", "camera kholo", "take photo", "photo khincho", "कॅमेरा"]):
            action_intent = {
                "type": "OPEN_CAMERA",
                "requires_confirmation": False
            }

        # 5. Device Map / Navigation Intent
        elif any(w in msg_lower for w in ["open map", "safe map", "map kholo", "navigation", "rasta dikhao", "मार्ग"]):
            action_intent = {
                "type": "OPEN_MAP",
                "requires_confirmation": False
            }

        return {
            "user_name": user_profile.get("name", "Friend"),
            "user_role": user_profile.get("role", "user"),
            "live_data_context": live_data_context,
            "action_intent": action_intent,
            "conversation_history": conversation_history or []
        }

    async def _get_user_profile(self, user_id: str) -> Dict[str, Any]:
        """Fetches basic user info from PostgreSQL."""
        if not user_id or user_id == "anonymous":
            return {"name": "User", "role": "user"}
        try:
            async with get_db_context() as db:
                stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
                res = await db.execute(stmt)
                u = res.scalars().first()
                if u:
                    return {
                        "name": u.name or u.username or "User",
                        "username": u.username or "",
                        "role": u.role or "user"
                    }
        except Exception as e:
            logger.warning(f"Error fetching user profile for context: {e}")
        return {"name": "User", "role": "user"}


context_service = ContextService()
