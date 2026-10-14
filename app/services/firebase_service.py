"""Firebase Admin initialization used by authenticated API routes."""
from __future__ import annotations

import logging
from pathlib import Path

from app.config import settings

logger = logging.getLogger(__name__)


def initialize_firebase_admin() -> bool:
    """Initialize exactly once from an explicitly configured service account."""
    credential_path = settings.FIREBASE_ADMIN_CREDENTIALS.strip()
    if not credential_path:
        if settings.is_production:
            logger.error("Firebase Admin credentials are required in production")
        return False
    try:
        import firebase_admin
        from firebase_admin import credentials
        if firebase_admin._apps:
            return True
        if not Path(credential_path).is_file():
            logger.error("Configured Firebase Admin credential file is unavailable")
            return False
        firebase_admin.initialize_app(credentials.Certificate(credential_path))
        logger.info("Firebase Admin initialized")
        return True
    except Exception as exc:
        logger.error("Firebase Admin initialization failed: %s", type(exc).__name__)
        return False
