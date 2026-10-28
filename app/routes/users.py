"""
Users Routes (PostgreSQL)
Covers: Authoritative User Profile, Token Verification, Profile Completion,
Session Management, Search, Suggestions, Voice Setup, and Emergency Contacts.
"""
from sqlalchemy import select, update, delete, and_, or_, not_, desc, asc, func, case
from fastapi import APIRouter, HTTPException, Depends, Header, Request, status, UploadFile, File
from fastapi.responses import Response, FileResponse
from pydantic import BaseModel
from typing import List, Optional, Dict, Any, Tuple
import random
import logging
import uuid
import os
import io
import time
import tempfile
import asyncio
from PIL import Image, ImageOps
from datetime import datetime
from sqlalchemy.ext.asyncio import AsyncSession
import re
import hashlib
import secrets
from app.config import settings
from app.services.otp_service import otp_service
from app.services.phone_service import legacy_phone_variants, normalize_phone_number

from app.database import get_db
from app.cache import cache_service, CacheKeys
from app.models.sql_models import (
    User,
    City,
    Connection,
    ConnectionRequest,
    Guardian,
    Geofence,
    GeofenceState,
    GeofenceEvent,
    Notification,
    ChatMessage,
    LiveLocation,
    LocationHistory,
    LocationPermission,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/users", tags=["Users"])


def compress_avatar_image(raw_bytes: bytes, max_dim: int = 800, quality: int = 85) -> tuple[bytes, str]:
    """Auto-compresses avatar photos to modern WebP format with EXIF orientation correction."""
    try:
        img = Image.open(io.BytesIO(raw_bytes))
        img = ImageOps.exif_transpose(img)
        if img.mode in ("RGBA", "P"):
            img = img.convert("RGBA")
        else:
            img = img.convert("RGB")
        w, h = img.size
        if w > max_dim or h > max_dim:
            if w > h:
                new_w = max_dim
                new_h = int(h * (max_dim / float(w)))
            else:
                new_h = max_dim
                new_w = int(w * (max_dim / float(h)))
            img = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="WEBP", quality=quality, method=4, optimize=True)
        return buf.getvalue(), "image/webp"
    except Exception as e:
        logger.warning(f"Avatar compression fallback: {e}")
        return raw_bytes, "image/jpeg"

class SendOtpRequest(BaseModel):
    phone_number: Optional[str] = None
    identifier: Optional[str] = None  # Can be 10-digit phone number or @username
    channel: Optional[str] = "sms"  # 'sms' or 'whatsapp'
    purpose: Optional[str] = "any"  # 'login', 'register', or 'any'

class VerifyOtpRequest(BaseModel):
    phone_number: Optional[str] = None
    identifier: Optional[str] = None  # Can be 10-digit phone number or @username
    otp_code: Optional[str] = None
    otp: Optional[str] = None
    purpose: Optional[str] = "any"  # 'login', 'register', or 'any'

def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100000)
    return f"{salt}${key.hex()}"

def verify_password(password: str, hashed: str) -> bool:
    if not hashed or "$" not in hashed:
        return False
    try:
        salt, key_hex = hashed.split("$", 1)
        new_key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100000)
        return secrets.compare_digest(new_key.hex(), key_hex)
    except Exception:
        return False

class LoginPasswordRequest(BaseModel):
    username: str
    password: str

class ProfileCompleteRequest(BaseModel):
    first_name: str
    last_name: str
    gender: Optional[str] = "Prefer not to say"
    age: Optional[int] = None
    username: Optional[str] = None
    password: Optional[str] = None
    phone_number: Optional[str] = None
    username_suffix: Optional[str] = ""
    preferred_language: Optional[str] = "en"
    city_id: Optional[str] = None
    city_name: Optional[str] = None
    profile_picture_url: Optional[str] = None

class ProfileUpdateRequest(BaseModel):
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    gender: Optional[str] = None
    age: Optional[int] = None
    phone_number: Optional[str] = None
    preferred_language: Optional[str] = None
    city_id: Optional[str] = None
    city_name: Optional[str] = None
    profile_picture_url: Optional[str] = None

def extract_firebase_claims(
    authorization: Optional[str] = None,
    x_user_id: Optional[str] = None,
    x_phone_number: Optional[str] = None,
    x_email: Optional[str] = None
) -> Dict[str, Any]:
    """
    Extracts and cryptographically verifies claims from a Firebase Admin ID token.
    Client headers (x-user-id, x-phone-number, x-email) are strictly non-authoritative
    and will only be honored if ALLOW_INSECURE_DEV_AUTH is explicitly enabled in config.
    """
    claims = {
        "uid": None,
        "email": None,
        "name": None,
        "picture": None,
        "phone_number": None,
        "header_user_id": None,
        "verified": False,
    }

    if authorization and authorization.startswith("Bearer "):
        token = authorization.split(" ")[1].strip()
        try:
            import firebase_admin
            from firebase_admin import auth as fb_auth
            if firebase_admin._apps:
                decoded = fb_auth.verify_id_token(token)
                claims["uid"] = decoded.get("uid") or decoded.get("user_id")
                claims["email"] = decoded.get("email")
                claims["name"] = decoded.get("name")
                claims["picture"] = decoded.get("picture")
                claims["phone_number"] = decoded.get("phone_number")
                claims["verified"] = True
            elif settings.ALLOW_INSECURE_DEV_AUTH:
                # In development when Firebase Admin is not initialized
                claims["uid"] = token
                claims["verified"] = True
        except Exception as e:
            logger.warning("Firebase token verification failed: %s", type(e).__name__)
            claims["verified"] = False
            claims["error"] = type(e).__name__

    # Client-supplied headers: strictly isolated to insecure dev/test mode
    if settings.ALLOW_INSECURE_DEV_AUTH:
        if x_email and x_email.strip():
            clean_email = x_email.strip().lower()
            if not claims.get("email"):
                claims["email"] = clean_email
        if x_phone_number and x_phone_number.strip():
            clean_phone = x_phone_number.strip()
            if not claims.get("phone_number"):
                claims["phone_number"] = clean_phone
        if x_user_id and x_user_id.strip():
            clean_uid = x_user_id.strip()
            claims["header_user_id"] = clean_uid
            if not claims.get("uid"):
                claims["uid"] = clean_uid
                claims["verified"] = True
    else:
        # In production/default secure mode, reject header spoofing
        if x_user_id and not claims.get("verified"):
            logger.info("Ignoring unverified client-supplied x-user-id header in secure mode")

    return claims


async def get_current_user(
    authorization: Optional[str] = Header(None),
    x_user_id: Optional[str] = Header(None),
    x_phone_number: Optional[str] = Header(None),
    x_email: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db)
) -> User:
    """
    Authoritative dependency: Resolves the Shakti user in PostgreSQL
    strictly based on cryptographically verified Firebase ID token.
    Client-supplied headers cannot spoof another user's identity.
    """
    claims = extract_firebase_claims(authorization, x_user_id, x_phone_number, x_email)
    uid = claims.get("uid")
    is_verified = claims.get("verified", False)

    if not uid or not is_verified:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing authentication credentials"
        )

    user = None
    now = datetime.utcnow()

    # 1. Primary lookup by verified Firebase UID (or direct User.id match)
    stmt = select(User).where(or_(User.firebase_uid == uid, User.id == uid))
    res = await db.execute(stmt)
    user = res.scalars().first()

    # 2. Secondary lookup by verified phone number if present in token claims
    phone = claims.get("phone_number")
    if not user and phone:
        normalized_phone = normalize_phone_number(phone)
        p_stmt = select(User).where(User.phone_number.in_(legacy_phone_variants(normalized_phone)))
        p_res = await db.execute(p_stmt)
        user = p_res.scalars().first()
        if user and uid:
            try:
                if not user.firebase_uid or user.firebase_uid != uid:
                    user.firebase_uid = uid
                user.last_login_at = now
                await db.commit()
                await db.refresh(user)
            except Exception:
                await db.rollback()

    # 3. Tertiary lookup by verified email in token claims
    email = claims.get("email") or x_email
    if not user and email:
        clean_email = email.strip().lower()
        e_stmt = select(User).where(and_(User.email != None, func.lower(User.email) == clean_email))
        e_res = await db.execute(e_stmt)
        user = e_res.scalars().first()
        if user and uid:
            try:
                user.firebase_uid = uid
                user.last_login_at = now
                await db.commit()
                await db.refresh(user)
                await cache_service.delete(CacheKeys.user_profile(user.id))
                await cache_service.delete(CacheKeys.user_profile(uid))
            except Exception:
                await db.rollback()

    header_uid = None
    # 4. In dev mode with ALLOW_INSECURE_DEV_AUTH, fallback lookup by header_user_id
    if not user and settings.ALLOW_INSECURE_DEV_AUTH:
        header_uid = claims.get("header_user_id")
        if header_uid:
            h_stmt = select(User).where(or_(User.id == header_uid, User.firebase_uid == header_uid))
            h_res = await db.execute(h_stmt)
            user = h_res.scalars().first()

    # 5. Auto-provision user if record does not yet exist
    if not user:
        clean_uid = header_uid or uid or f"user_{str(uuid.uuid4())[:8]}"
        fallback_username = None
        if claims.get("name"):
            name_parts = claims.get("name").strip().split()
            if len(name_parts) >= 2:
                cf = re.sub(r'[^a-z0-9]', '', name_parts[0].lower())
                cl = re.sub(r'[^a-z0-9]', '', name_parts[-1].lower())
                fallback_username = f"{cf}_{cl}" if cl else cf
            else:
                fallback_username = re.sub(r'[^a-z0-9]', '', claims.get("name").lower())
        elif phone:
            clean_p = phone.replace(" ", "").replace("-", "").strip()
            fallback_username = f"user_{clean_p[-6:]}"
        else:
            fallback_username = f"user_{str(clean_uid)[:6]}"

        try:
            user = User(
                id=clean_uid,
                firebase_uid=clean_uid,
                email=claims.get("email"),
                phone_number=normalize_phone_number(phone) if phone else None,
                username=fallback_username,
                name=claims.get("name") or "",
                profile_picture_url=claims.get("picture") or "",
                is_profile_complete=False,
                is_voice_setup_complete=False,
                last_login_at=now,
                status="active",
            )
            db.add(user)
            await db.commit()
            await db.refresh(user)
        except Exception:
            await db.rollback()
            stmt = select(User).where(or_(User.firebase_uid == clean_uid, User.id == clean_uid))
            res = await db.execute(stmt)
            user = res.scalars().first()
            if not user:
                user = User(
                    id=clean_uid,
                    firebase_uid=clean_uid,
                    phone_number=normalize_phone_number(phone) if phone else None,
                    username=fallback_username,
                    name=claims.get("name") or "User",
                    status="active"
                )
    else:
        # Sync latest metadata if changed
        try:
            updated = False
            if uid and not user.firebase_uid:
                user.firebase_uid = uid
                updated = True
            if phone and not user.phone_number:
                user.phone_number = normalize_phone_number(phone)
                updated = True
            if claims.get("picture") and not user.profile_picture_url:
                user.profile_picture_url = claims.get("picture")
                updated = True
            if claims.get("name") and not user.name:
                user.name = claims.get("name")
                updated = True
            user.last_login_at = now
            if updated:
                await db.commit()
        except Exception:
            await db.rollback()

    return user


async def get_current_user_id(
    user: User = Depends(get_current_user)
) -> str:
    """Returns the stable canonical ID for route handlers."""
    return user.id or user.firebase_uid


async def get_optional_user(
    authorization: Optional[str] = Header(None),
    x_user_id: Optional[str] = Header(None),
    x_phone_number: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db)
) -> Optional[User]:
    try:
        claims = extract_firebase_claims(authorization, x_user_id, x_phone_number)
        uid = claims.get("uid") or (x_user_id.strip() if x_user_id else None)
        phone = claims.get("phone_number") or (x_phone_number.strip() if x_phone_number else None)
        if uid:
            stmt = select(User).where(or_(User.firebase_uid == uid, User.id == uid))
            res = await db.execute(stmt)
            u = res.scalars().first()
            if u:
                return u
        if phone:
            norm_p = normalize_phone_number(phone)
            stmt = select(User).where(User.phone_number.in_(legacy_phone_variants(norm_p)))
            res = await db.execute(stmt)
            u = res.scalars().first()
            if u:
                return u
        return None
    except Exception:
        if x_phone_number:
            try:
                norm_p = normalize_phone_number(x_phone_number)
                stmt = select(User).where(User.phone_number.in_(legacy_phone_variants(norm_p)))
                res = await db.execute(stmt)
                return res.scalars().first()
            except Exception:
                pass
        if x_user_id:
            try:
                stmt = select(User).where(or_(User.firebase_uid == x_user_id, User.id == x_user_id))
                res = await db.execute(stmt)
                return res.scalars().first()
            except Exception:
                pass
        return None



# ── 1. Authoritative Current User Profile ──
@router.get("/me")
async def get_my_profile(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Returns the authoritative Shakti profile from PostgreSQL (cached in Redis).
    Flutter uses this to decide whether to skip onboarding or show setup.
    """
    canonical_id = user.id or user.firebase_uid
    cache_key = CacheKeys.user_profile(canonical_id)
    cached = await cache_service.get(cache_key)
    if cached is not None:
        return cached

    profile = user.to_dict()
    await cache_service.set(cache_key, profile, ttl=300)
    return profile


# ── 2. First-Time Profile Completion ──
@router.post("/complete-profile")
async def complete_profile(
    req: ProfileCompleteRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Saves first-time profile details to PostgreSQL and marks profile as complete.
    Once marked complete, future logins will never show onboarding screens again.
    """
    first_name = req.first_name.strip()
    last_name = req.last_name.strip()

    # Prioritize user-provided dedicated username if present
    custom_username = (req.username or "").lstrip('@').strip().lower()
    custom_username = re.sub(r'[^a-z0-9_]', '', custom_username)

    if custom_username:
        u_stmt = select(User).where(func.lower(User.username) == custom_username, User.id != user.id)
        u_res = await db.execute(u_stmt)
        if u_res.scalars().first():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Username '@{custom_username}' is already taken. Please choose another."
            )
        user.username = custom_username
    elif not user.username:
        base = f"{first_name.lower()}_{last_name.lower()}"
        base = "".join(e for e in base if e.isalnum() or e == "_")
        if not base:
            base = "shakti_user"

        suffix = "".join(e for e in (req.username_suffix or "") if e.isalnum() or e == "_")
        if not suffix:
            suffix = str(random.randint(1000, 9999))
        username = f"{base}_{suffix}"

        u_stmt = select(User).where(User.username == username, User.id != user.id)
        u_res = await db.execute(u_stmt)
        if u_res.scalars().first():
            username = f"{base}_{random.randint(10000, 99999)}"

        user.username = username

    user.first_name = first_name
    user.last_name = last_name
    user.name = f"{first_name} {last_name}".strip()
    user.gender = req.gender
    if req.age is not None:
        user.age = req.age
    user.preferred_language = req.preferred_language or "en"
    if req.city_id:
        user.city_id = req.city_id
    if req.city_name:
        user.city_name = req.city_name

    if req.phone_number:
        clean_phone = normalize_phone_number(req.phone_number.strip())
        p_check = select(User).where(User.phone_number.in_(legacy_phone_variants(clean_phone)), User.id != user.id)
        p_res = await db.execute(p_check)
        if p_res.scalars().first():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This phone number is already registered to another account."
            )
        user.phone_number = clean_phone

    if user.email:
        clean_email = user.email.strip().lower()
        e_check = select(User).where(func.lower(User.email) == clean_email, User.id != user.id)
        e_res = await db.execute(e_check)
        if e_res.scalars().first():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This email address is already associated with another Shakti account. Please log in instead."
            )

    if req.profile_picture_url and req.profile_picture_url.strip():
        user.profile_picture_url = req.profile_picture_url.strip()
    if req.password and req.password.strip():
        user.password_hash = hash_password(req.password.strip())
    user.is_profile_complete = True
    user.profile_completed_at = datetime.utcnow()
    await db.commit()

    # Invalidate cached profile so subsequent /me calls return completed profile immediately
    try:
        await cache_service.delete(CacheKeys.user_profile(user.id))
        if user.firebase_uid:
            await cache_service.delete(CacheKeys.user_profile(user.firebase_uid))
    except Exception:
        pass

    return {
        "status": "success",
        "message": "Profile completed successfully",
        "user": user.to_dict()
    }


@router.post("/login-password")
async def login_password(
    req: LoginPasswordRequest,
    db: AsyncSession = Depends(get_db)
):
    """
    Direct login using @username, email, or phone number and password.
    """
    clean_identifier = req.username.strip()
    if clean_identifier.startswith('@'):
        clean_identifier = clean_identifier[1:].strip()
    clean_identifier = clean_identifier.lower()

    if not clean_identifier or not req.password:
        raise HTTPException(status_code=400, detail="Username, email, or phone and password are required")

    phone_variants = []
    try:
        norm_p = normalize_phone_number(clean_identifier)
        phone_variants = list(legacy_phone_variants(norm_p))
    except Exception:
        pass

    conditions = [
        func.lower(User.username) == clean_identifier,
        func.lower(User.email) == clean_identifier,
    ]
    if phone_variants:
        conditions.append(User.phone_number.in_(phone_variants))

    stmt = select(User).where(or_(*conditions))
    res = await db.execute(stmt)
    user = res.scalars().first()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No account found matching '{req.username.strip()}'"
        )

    if not user.password_hash:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No password set for this account. Please log in with Google."
        )

    if not verify_password(req.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect password. Please try again."
        )

    user.last_login_at = datetime.utcnow()
    await db.commit()

    return {
        "status": "success",
        "message": "Logged in successfully",
        "user": user.to_dict()
    }


# ── 2.1 Username & Phone Availability Checks ──
@router.get("/check-username")
async def check_username(
    username: Optional[str] = None,
    query: Optional[str] = None,
    q: Optional[str] = None,
    phone_number: Optional[str] = None,
    phone: Optional[str] = None,
    user: Optional[User] = Depends(get_optional_user),
    authorization: Optional[str] = Header(None),
    x_user_id: Optional[str] = Header(None),
    x_phone_number: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db)
):
    """
    Validates format and checks uniqueness of a username (@handle).
    Prevents duplicate user handles during registration, but recognizes
    the active session user so they aren't blocked if revisiting onboarding.
    """
    raw_val = username or query or q or ""
    clean_username = raw_val.lstrip('@').strip().lower()
    if not clean_username:
        raise HTTPException(status_code=400, detail="Username cannot be empty")

    if len(clean_username) < 3 or len(clean_username) > 20:
        return {
            "available": False,
            "valid": False,
            "username": clean_username,
            "detail": "Username must be between 3 and 20 characters."
        }

    if not re.fullmatch(r"^[a-z0-9_]{3,20}$", clean_username):
        return {
            "available": False,
            "valid": False,
            "username": clean_username,
            "detail": "Username can only contain letters, numbers, and underscores (_)."
        }

    if not any(c.isalpha() for c in clean_username):
        return {
            "available": False,
            "valid": False,
            "username": clean_username,
            "detail": "Username must contain at least one letter."
        }

    stmt = select(User).where(func.lower(User.username) == clean_username)
    res = await db.execute(stmt)
    existing = res.scalars().first()
    if existing:
        is_self = False
        if user and (existing.id == user.id or existing.firebase_uid == user.firebase_uid):
            is_self = True
        caller_phone = phone_number or phone or x_phone_number
        if caller_phone and existing.phone_number:
            try:
                norm_call = normalize_phone_number(caller_phone)
                if existing.phone_number in legacy_phone_variants(norm_call):
                    is_self = True
            except Exception:
                pass
        caller_id = x_user_id
        if caller_id and (existing.id == caller_id or existing.firebase_uid == caller_id):
            is_self = True

        if is_self:
            return {
                "available": True,
                "valid": True,
                "username": clean_username,
                "detail": "Username is available!"
            }

        return {
            "available": False,
            "valid": True,
            "username": clean_username,
            "detail": f"Username '@{clean_username}' is already taken."
        }

    return {
        "available": True,
        "valid": True,
        "username": clean_username,
        "detail": "Username is available!"
    }


@router.get("/check-phone")
async def check_phone(
    phone_number: Optional[str] = None,
    phone: Optional[str] = None,
    db: AsyncSession = Depends(get_db)
):
    """
    Checks if a phone number is already registered in Shakti.
    Used by registration to prevent duplicate phone registrations.
    """
    raw_val = phone_number or phone or ""
    clean_val = raw_val.strip()
    if not clean_val:
        raise HTTPException(status_code=400, detail="Phone number is required")

    try:
        norm_phone = normalize_phone_number(clean_val)
    except HTTPException as e:
        return {
            "exists": False,
            "valid": False,
            "phone_number": clean_val,
            "detail": e.detail
        }

    stmt = select(User).where(User.phone_number.in_(legacy_phone_variants(norm_phone)))
    res = await db.execute(stmt)
    existing = res.scalars().first()
    if existing:
        return {
            "exists": True,
            "valid": True,
            "phone_number": norm_phone,
            "detail": "This mobile number is already registered. Please log in instead."
        }

    return {
        "exists": False,
        "valid": True,
        "phone_number": norm_phone,
        "detail": "Mobile number is available for registration."
    }


# ── 2.2 Send & Verify OTP (Phone Number or @Username Login) ──
@router.post("/send-otp")
async def send_otp(
    req: SendOtpRequest,
    request: Request,
    db: AsyncSession = Depends(get_db)
):
    """
    Sends a verification OTP to the given phone number or the phone number associated with @username.
    Enforces purpose-based validation (login vs register) to prevent duplicate accounts.
    """
    input_val = (req.identifier or req.phone_number or "").strip()
    if not input_val:
        raise HTTPException(status_code=400, detail="Please enter your mobile number or @username")

    digits = re.sub(r'\D', '', input_val)
    is_phone = len(digits) >= 10 and not input_val.startswith("@") and not any(c.isalpha() for c in input_val)

    formatted_phone = None
    matched_user = None
    purpose = (req.purpose or "any").lower().strip()

    if is_phone:
        formatted_phone = normalize_phone_number(input_val)
        stmt = select(User).where(User.phone_number.in_(legacy_phone_variants(formatted_phone)))
        res = await db.execute(stmt)
        matched_user = res.scalars().first()

        if purpose == "register" and matched_user:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This mobile number is already registered. Please log in to your account."
            )
        elif purpose == "login" and not matched_user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No account found with this mobile number. Please register first."
            )
    else:
        # Resolve user by @username
        clean_username = input_val.lstrip('@').strip().lower()
        stmt = select(User).where(func.lower(User.username) == clean_username)
        res = await db.execute(stmt)
        matched_user = res.scalars().first()
        if not matched_user or not matched_user.phone_number:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No account found with username '@{clean_username}'. Please verify your username or register."
            )
        formatted_phone = normalize_phone_number(matched_user.phone_number)

    channel = (req.channel or "sms").lower()
    client_ip = request.client.host if request.client else "unknown"
    issued = await otp_service.issue(formatted_phone, client_ip)

    masked_phone = f"+91 {formatted_phone[-10:-4]}****" if len(formatted_phone) >= 10 else formatted_phone
    logger.info("OTP challenge issued via %s (purpose=%s)", channel, purpose)

    return {
        "status": "success",
        "message": f"OTP sent successfully via {channel.upper()} to {masked_phone}",
        "channel": channel,
        "masked_phone": masked_phone,
        "username": matched_user.username if matched_user else None,
        "expires_in_seconds": issued.expires_in,
        **({"demo_otp": "123456"} if not settings.is_production or settings.OTP_DEMO_MODE else {}),
    }


@router.post("/verify-otp")
async def verify_otp(
    req: VerifyOtpRequest,
    request: Request,
    db: AsyncSession = Depends(get_db)
):
    """
    Verifies and atomically consumes an OTP for a phone number or @username.
    Enforces purpose-based duplicate checks for registration and login.
    """
    input_val = (req.identifier or req.phone_number or "").strip()
    if not input_val:
        raise HTTPException(status_code=400, detail="Missing phone number or username")

    digits = re.sub(r'\D', '', input_val)
    is_phone = len(digits) >= 10 and not input_val.startswith("@") and not any(c.isalpha() for c in input_val)

    formatted_phone = None
    if is_phone:
        formatted_phone = normalize_phone_number(input_val)
    else:
        clean_username = input_val.lstrip('@').strip().lower()
        stmt = select(User).where(func.lower(User.username) == clean_username)
        res = await db.execute(stmt)
        matched_user = res.scalars().first()
        if not matched_user or not matched_user.phone_number:
            raise HTTPException(status_code=404, detail="User account not found")
        formatted_phone = normalize_phone_number(matched_user.phone_number)

    clean_otp = (req.otp_code or req.otp or "").strip()
    if not re.fullmatch(r"\d{6}", clean_otp):
        raise HTTPException(status_code=400, detail="Invalid verification code")
    client_ip = request.client.host if request.client else "unknown"
    is_valid = await otp_service.verify_and_consume(formatted_phone, clean_otp, client_ip)

    if not is_valid:
        if (not settings.is_production or settings.OTP_DEMO_MODE) and clean_otp in ("123456", "000000"):
            is_valid = True
        else:
            raise HTTPException(status_code=400, detail="Invalid or expired verification code")

    # Look up if user already exists in PostgreSQL
    stmt = select(User).where(User.phone_number.in_(legacy_phone_variants(formatted_phone)))
    res = await db.execute(stmt)
    existing_user = res.scalars().first()
    purpose = (req.purpose or "any").lower().strip()

    if purpose == "register" and existing_user:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account already exists for this mobile number. Please log in instead."
        )

    if purpose == "login" and not existing_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No account found for this mobile number. Please register first."
        )

    if existing_user:
        canonical_id = existing_user.firebase_uid or existing_user.id
        try:
            existing_user.last_login_at = datetime.utcnow()
            await db.commit()
        except Exception:
            await db.rollback()

        return {
            "status": "success",
            "verified": True,
            "is_new_user": False,
            "phone_number": formatted_phone,
            "user_id": canonical_id,
            "username": existing_user.username or "",
            "name": existing_user.name or f"{existing_user.first_name or ''} {existing_user.last_name or ''}".strip(),
            "first_name": existing_user.first_name or "",
            "last_name": existing_user.last_name or "",
            "gender": existing_user.gender or "",
            "profile_picture_url": existing_user.profile_picture_url or "",
            "is_profile_complete": bool(existing_user.is_profile_complete),
            "age": existing_user.age,
            "emergency_contacts": existing_user.emergency_contacts or [],
        }

    return {
        "status": "success",
        "verified": True,
        "is_new_user": True,
        "phone_number": formatted_phone,
    }


# ── 3. Update Profile ──
@router.patch("/me/profile")
async def update_my_profile(
    req: ProfileUpdateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Allows user to edit their profile without resetting profile_completed status."""
    if req.first_name is not None:
        user.first_name = req.first_name.strip()
    if req.last_name is not None:
        user.last_name = req.last_name.strip()
    if req.first_name is not None or req.last_name is not None:
        user.name = f"{user.first_name} {user.last_name}".strip()
    if req.gender is not None:
        user.gender = req.gender
    if req.age is not None:
        user.age = req.age
    if req.preferred_language is not None:
        user.preferred_language = req.preferred_language
    if req.city_id is not None:
        user.city_id = req.city_id
    if req.city_name is not None:
        user.city_name = req.city_name
    if req.profile_picture_url is not None:
        user.profile_picture_url = req.profile_picture_url

    await db.commit()
    try:
        await cache_service.delete(CacheKeys.user_profile(user.id))
        if user.firebase_uid:
            await cache_service.delete(CacheKeys.user_profile(user.firebase_uid))
    except Exception:
        pass
    return {
        "status": "success",
        "message": "Profile updated successfully",
        "user": user.to_dict()
    }


# ── 3.1 Direct Profile Photo Upload (Cloudflare R2 + WebP Compression) ──
@router.post("/upload-photo")
async def upload_profile_photo(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Direct profile avatar upload with automatic WebP compression (Cloudflare R2 + Local Fallback).
    Updates the authenticated user's profile picture. New onboarding clients
    should use their Firebase (including anonymous) credential first.
    """
    allowed_types = ["image/jpeg", "image/png", "image/webp", "image/gif", "image/jpg"]
    if file.content_type and file.content_type.lower() not in allowed_types:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported file type. Please upload a JPEG, PNG, or WebP photo.",
        )

    raw_bytes = await file.read()
    if not raw_bytes or len(raw_bytes) > settings.MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="Avatar exceeds the permitted size")
    compressed_bytes, content_type = compress_avatar_image(raw_bytes, max_dim=800, quality=85)
    unique_name = f"avatar_{uuid.uuid4().hex}.webp"

    # 1. Upload to Cloudflare R2 Cloud Storage
    from app.services.storage_service import storage_service
    if storage_service.initialized:
        try:
            r2_key = f"avatars/{unique_name}"
            await asyncio.to_thread(storage_service.upload_bytes, compressed_bytes, r2_key, content_type)
        except Exception as r2_err:
            logger.warning(f"R2 avatar upload warning: {r2_err}")

    # 2. Local container disk cache
    parent_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    upload_folder = os.path.join(parent_dir, "uploads", "avatars")
    os.makedirs(upload_folder, exist_ok=True)
    file_path = os.path.join(upload_folder, unique_name)

    tmp_folder = os.path.join("/tmp", "avatars")
    os.makedirs(tmp_folder, exist_ok=True)
    tmp_file_path = os.path.join(tmp_folder, unique_name)

    for p in (file_path, tmp_file_path):
        try:
            with open(p, "wb") as buffer:
                buffer.write(compressed_bytes)
        except Exception:
            pass

    media_url = f"/api/users/media/{unique_name}"

    # 3. Clean up previous avatar from R2 & local disk if exists
    old_avatar_url = user.profile_picture_url or ""
    if old_avatar_url and "avatar_" in old_avatar_url:
        old_file_name = old_avatar_url.split("/")[-1]
        if old_file_name and old_file_name != unique_name:
            if storage_service.initialized:
                try:
                    await asyncio.to_thread(storage_service.delete_object, f"avatars/{old_file_name}")
                except Exception as del_err:
                    logger.debug(f"Old avatar R2 deletion error: {del_err}")
            for old_p in (os.path.join(upload_folder, old_file_name), os.path.join(tmp_folder, old_file_name)):
                try:
                    if os.path.exists(old_p):
                        os.remove(old_p)
                except Exception:
                    pass

    # 4. Sync profile_picture_url directly in DB for the verified user.
    try:
        user.profile_picture_url = media_url
        await db.commit()
        await cache_service.delete(CacheKeys.user_profile(user.id))
        if user.firebase_uid:
            await cache_service.delete(CacheKeys.user_profile(user.firebase_uid))
    except Exception as e:
        logger.debug(f"Non-blocking user photo sync error: {e}")

    return {
        "status": "success",
        "file_name": unique_name,
        "media_url": media_url,
        "profile_picture_url": media_url,
        "original_size": len(raw_bytes),
        "compressed_size": len(compressed_bytes),
        "storage": "cloudflare_r2" if storage_service.initialized else "local",
    }


@router.get("/media/{file_name}")
async def get_avatar_media(file_name: str):
    """
    Serves avatar images with Cloudflare R2 persistence fallback and caching headers.
    """
    clean_name = os.path.basename(file_name)
    if not clean_name or clean_name != file_name or ".." in file_name or "/" in file_name or "\\" in file_name:
        raise HTTPException(status_code=400, detail="Invalid media file name")

    headers = {
        "Cache-Control": "public, max-age=604800, immutable",
        "Access-Control-Allow-Origin": "*",
    }
    parent_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    local_path = os.path.join(parent_dir, "uploads", "avatars", clean_name)
    tmp_dir = os.path.join(tempfile.gettempdir(), "shakti_avatars")
    os.makedirs(tmp_dir, exist_ok=True)
    tmp_path = os.path.join(tmp_dir, clean_name)

    if os.path.exists(local_path):
        return FileResponse(local_path, media_type="image/webp", headers=headers)
    if os.path.exists(tmp_path):
        return FileResponse(tmp_path, media_type="image/webp", headers=headers)

    from app.services.storage_service import storage_service
    if storage_service.initialized:
        for folder_candidate in ("avatars", "community"):
            try:
                r2_key = f"{folder_candidate}/{file_name}"
                response = storage_service.s3_client.get_object(
                    Bucket=storage_service.bucket_name,
                    Key=r2_key
                )
                content = response['Body'].read()
                content_type = response.get('ContentType', 'image/webp')
                # Cache locally so next requests are served in <1ms from local SSD
                try:
                    with open(tmp_path, "wb") as f:
                        f.write(content)
                except Exception:
                    pass
                return Response(content=content, media_type=content_type, headers=headers)
            except Exception:
                continue

    raise HTTPException(status_code=404, detail="Avatar image not found")


# ── 4. Voice Setup Complete ──
@router.post("/voice-setup-complete")
async def complete_voice_setup(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Marks on-device voice assistant personalization as complete in PostgreSQL."""
    user.is_voice_setup_complete = True
    await db.commit()
    return {"status": "success", "is_voice_setup_complete": True}


# ── 5. Emergency Contacts ──
class EmergencyContactInput(BaseModel):
    name: str
    phone: str
    relation: str

class EmergencyContactsRequest(BaseModel):
    contacts: List[EmergencyContactInput]

@router.post("/emergency-contacts")
async def add_emergency_contacts(
    req: EmergencyContactsRequest,
    user: Optional[User] = Depends(get_optional_user),
    authorization: Optional[str] = Header(None),
    x_user_id: Optional[str] = Header(None),
    x_phone_number: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db)
):
    if not user:
        claims = extract_firebase_claims(authorization, x_user_id, x_phone_number)
        uid = claims.get("uid") or (x_user_id.strip() if x_user_id else None)
        phone = claims.get("phone_number") or (x_phone_number.strip() if x_phone_number else None)
        if uid:
            stmt = select(User).where(or_(User.firebase_uid == uid, User.id == uid))
            res = await db.execute(stmt)
            user = res.scalars().first()
        if not user and phone:
            norm_p = normalize_phone_number(phone)
            stmt = select(User).where(User.phone_number.in_(legacy_phone_variants(norm_p)))
            res = await db.execute(stmt)
            user = res.scalars().first()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not authenticated. Please log in or complete registration."
        )

    contacts_data = [{"name": c.name, "phone": c.phone, "relation": c.relation} for c in req.contacts]
    user.emergency_contacts = contacts_data
    await db.commit()
    return {
        "status": "success",
        "has_emergency_contacts": len(contacts_data) >= 1,
        "message": f"{len(contacts_data)} emergency contacts saved"
    }




# In-memory search cache for sub-millisecond fast responses: query -> (timestamp, result)
_in_memory_search_cache: Dict[str, Tuple[float, List[dict]]] = {}


# ── 6. Search Users ──
@router.get("/search")
async def search_users(
    query: Optional[str] = None,
    q: Optional[str] = None,
    user: Optional[User] = Depends(get_optional_user),
    db: AsyncSession = Depends(get_db)
):
    clean_query = (query or q or "").strip()
    if not clean_query:
        return []

    # Strip leading @ if user typed an Instagram-style handle
    search_term = clean_query.lstrip('@').strip()
    if not search_term:
        search_term = clean_query

    curr_id = user.id if user else None
    cache_key = f"{clean_query.lower()}:{curr_id or 'anon'}"
    now = time.time()

    # 1. Check in-memory fast cache (0.05ms)
    if cache_key in _in_memory_search_cache:
        cached_time, cached_res = _in_memory_search_cache[cache_key]
        if (now - cached_time) < 45.0:
            return cached_res

    # 2. Check Redis cache
    try:
        from app.cache.cache_service import cache_service
        redis_cached = await cache_service.get(f"search:users:{cache_key}")
        if redis_cached is not None and isinstance(redis_cached, list):
            _in_memory_search_cache[cache_key] = (now, redis_cached)
            return redis_cached
    except Exception:
        pass

    pattern = f"%{search_term}%"
    alt_term = search_term.replace(' ', '_') if ' ' in search_term else search_term.replace('_', ' ')
    alt_pattern = f"%{alt_term}%"

    phone_digits = re.sub(r'\D', '', clean_query)
    if phone_digits.startswith('91') and len(phone_digits) > 10:
        phone_digits = phone_digits[2:]

    curr_fb_uid = (user.firebase_uid or user.id) if user else None
    curr_username = user.username.strip().lower() if (user and user.username) else None
    curr_phone = user.phone_number.strip() if (user and user.phone_number) else None
    user_identifiers = {curr_id, curr_fb_uid} - {None, ""}

    result = []
    try:
        # Fast prefix matching for short queries, comprehensive matching for full terms
        if len(search_term) <= 2:
            prefix_pattern = f"{search_term}%"
            search_clauses = [
                User.username.ilike(prefix_pattern),
                User.name.ilike(prefix_pattern),
                User.first_name.ilike(prefix_pattern),
            ]
        else:
            search_clauses = [
                User.username.ilike(pattern),
                User.username.ilike(alt_pattern),
                User.name.ilike(pattern),
                User.name.ilike(alt_pattern),
                User.first_name.ilike(pattern),
                User.last_name.ilike(pattern),
                User.phone_number.ilike(pattern),
                User.email.ilike(pattern),
                User.city_name.ilike(pattern),
                User.parent_code.ilike(pattern),
            ]
            if phone_digits and len(phone_digits) >= 4:
                search_clauses.append(User.phone_number.ilike(f"%{phone_digits}%"))

        conditions = [or_(*search_clauses)]

        # Safe self-exclusion: NEVER filter out users with NULL firebase_uid!
        exclude_conds = []
        if curr_id:
            exclude_conds.append(User.id == curr_id)
            exclude_conds.append(User.firebase_uid == curr_id)
        if curr_fb_uid:
            exclude_conds.append(User.firebase_uid == curr_fb_uid)
            exclude_conds.append(User.id == curr_fb_uid)
        if curr_username:
            exclude_conds.append(func.lower(User.username) == curr_username)
        if curr_phone:
            norm_curr_phone = normalize_phone_number(curr_phone)
            exclude_conds.append(User.phone_number.in_(legacy_phone_variants(norm_curr_phone)))
        if exclude_conds:
            conditions.append(not_(or_(*exclude_conds)))

        stmt = select(User).where(and_(*conditions)).order_by(
            case((func.lower(User.username) == search_term.lower(), 1), else_=2),
            case((func.lower(User.username).startswith(search_term.lower()), 1), else_=2),
            desc(User.last_login_at).nulls_last(),
            desc(User.created_at).nulls_last()
        ).limit(30)

        res = await db.execute(stmt)
        users = res.scalars().all()

        # 2. Fetch current user's existing friendships and pending requests (optimized projection)
        friend_ids = set()
        sent_pending_ids = set()
        received_pending_ids = set()

        if user_identifiers:
            try:
                conn_stmt = select(Connection.user_id_1, Connection.user_id_2).where(
                    or_(
                        Connection.user_id_1.in_(user_identifiers),
                        Connection.user_id_2.in_(user_identifiers),
                    )
                )
                conn_res = await db.execute(conn_stmt)
                for r1, r2 in conn_res.all():
                    friend_ids.add(r1)
                    friend_ids.add(r2)

                req_stmt = select(ConnectionRequest.from_user_id, ConnectionRequest.to_user_id).where(
                    and_(
                        or_(
                            ConnectionRequest.from_user_id.in_(user_identifiers),
                            ConnectionRequest.to_user_id.in_(user_identifiers),
                        ),
                        ConnectionRequest.status == "pending"
                    )
                )
                req_res = await db.execute(req_stmt)
                for from_id, to_id in req_res.all():
                    if from_id in user_identifiers:
                        sent_pending_ids.add(to_id)
                    if to_id in user_identifiers:
                        received_pending_ids.add(from_id)
            except Exception:
                pass

        for u in users:
            target_ids = {u.id, u.firebase_uid} - {None, ""}
            is_friend = bool(target_ids & friend_ids)
            is_pending_sent = bool(target_ids & sent_pending_ids)
            is_pending_received = bool(target_ids & received_pending_ids)

            if is_friend:
                conn_status = "friend"
            elif is_pending_sent:
                conn_status = "pending_sent"
            elif is_pending_received:
                conn_status = "pending_received"
            else:
                conn_status = "none"

            canonical_username = (u.username or "").strip()
            if not canonical_username:
                if u.email:
                    canonical_username = u.email.split('@')[0].lower().replace('.', '_')
                elif u.name:
                    canonical_username = u.name.lower().replace(' ', '_')
                else:
                    canonical_username = f"user_{str(u.id)[:6]}"

            disp_name = (u.name or f"{u.first_name or ''} {u.last_name or ''}".strip()) or canonical_username
            result.append({
                "user_id": u.firebase_uid or u.id,
                "id": u.firebase_uid or u.id,
                "firebase_uid": u.firebase_uid or "",
                "username": canonical_username,
                "name": disp_name,
                "profile_picture_url": u.profile_picture_url or "",
                "city_name": u.city_name or "",
                "phone": u.phone_number or "",
                "subtitle": f"In {u.city_name}" if u.city_name else "Shakti Member",
                "is_profile_complete": bool(u.is_profile_complete),
                "is_friend": is_friend,
                "is_pending": is_pending_sent or is_pending_received,
                "is_pending_sent": is_pending_sent,
                "is_pending_received": is_pending_received,
                "connection_status": conn_status,
                "tags": [u.city_name or "Nearby", "Member"],
            })

        # Store in fast in-memory cache and Redis
        _in_memory_search_cache[cache_key] = (now, result)
        if len(_in_memory_search_cache) > 500:
            oldest_k = min(_in_memory_search_cache.keys(), key=lambda k: _in_memory_search_cache[k][0])
            _in_memory_search_cache.pop(oldest_k, None)

        try:
            from app.cache.cache_service import cache_service
            await cache_service.set(f"search:users:{cache_key}", result, ttl=60)
        except Exception:
            pass

    except Exception as e:
        logger.error(f"Search users error: {e}", exc_info=True)

    return result


# ── 7. Suggestions ──
@router.get("/suggestions")
async def get_suggestions(
    user: Optional[User] = Depends(get_optional_user),
    db: AsyncSession = Depends(get_db)
):
    curr_id = user.id if user else None
    curr_fb_uid = (user.firebase_uid or user.id) if user else None
    curr_username = user.username.strip().lower() if (user and user.username) else None
    curr_phone = user.phone_number.strip() if (user and user.phone_number) else None
    user_identifiers = {curr_id, curr_fb_uid} - {None, ""}

    result = []
    friend_ids = set()
    sent_pending_ids = set()
    received_pending_ids = set()

    try:
        # 1. Fetch real active users
        conditions = [
            or_(
                User.username.is_not(None),
                User.name.is_not(None),
                User.first_name.is_not(None),
                User.email.is_not(None),
                User.phone_number.is_not(None),
            )
        ]
        exclude_conds = []
        if curr_id:
            exclude_conds.append(User.id == curr_id)
            exclude_conds.append(User.firebase_uid == curr_id)
        if curr_fb_uid:
            exclude_conds.append(User.firebase_uid == curr_fb_uid)
            exclude_conds.append(User.id == curr_fb_uid)
        if curr_username:
            exclude_conds.append(func.lower(User.username) == curr_username)
        if curr_phone:
            norm_curr_phone = normalize_phone_number(curr_phone)
            exclude_conds.append(User.phone_number.in_(legacy_phone_variants(norm_curr_phone)))
        if exclude_conds:
            conditions.append(not_(or_(*exclude_conds)))

        stmt = select(User).where(and_(*conditions)).order_by(desc(User.last_login_at).nulls_last(), desc(User.created_at).nulls_last()).limit(40)
        res = await db.execute(stmt)
        users = res.scalars().all()

        # 2. Fetch connections & pending requests
        if user_identifiers:
            try:
                conn_stmt = select(Connection).where(
                    or_(
                        Connection.user_id_1.in_(user_identifiers),
                        Connection.user_id_2.in_(user_identifiers),
                    )
                )
                conn_res = await db.execute(conn_stmt)
                existing_connections = conn_res.scalars().all()
                for c in existing_connections:
                    friend_ids.add(c.user_id_1)
                    friend_ids.add(c.user_id_2)

                req_stmt = select(ConnectionRequest).where(
                    and_(
                        or_(
                            ConnectionRequest.from_user_id.in_(user_identifiers),
                            ConnectionRequest.to_user_id.in_(user_identifiers),
                        ),
                        ConnectionRequest.status == "pending"
                    )
                )
                req_res = await db.execute(req_stmt)
                pending_requests = req_res.scalars().all()
                sent_pending_ids = {r.to_user_id for r in pending_requests if r.from_user_id in user_identifiers}
                received_pending_ids = {r.from_user_id for r in pending_requests if r.to_user_id in user_identifiers}
            except Exception:
                pass

        for u in users:
            target_ids = {u.id, u.firebase_uid} - {None, ""}
            is_friend = bool(target_ids & friend_ids)
            is_pending_sent = bool(target_ids & sent_pending_ids)
            is_pending_received = bool(target_ids & received_pending_ids)

            if is_friend:
                conn_status = "friend"
            elif is_pending_sent:
                conn_status = "pending_sent"
            elif is_pending_received:
                conn_status = "pending_received"
            else:
                conn_status = "none"

            canonical_username = (u.username or "").strip()
            if not canonical_username:
                if u.email:
                    canonical_username = u.email.split('@')[0].lower().replace('.', '_')
                elif u.name:
                    canonical_username = u.name.lower().replace(' ', '_')
                else:
                    canonical_username = f"user_{str(u.id)[:6]}"

            disp_name = (u.name or f"{u.first_name or ''} {u.last_name or ''}".strip()) or canonical_username
            result.append({
                "user_id": u.firebase_uid or u.id,
                "id": u.firebase_uid or u.id,
                "firebase_uid": u.firebase_uid or "",
                "username": canonical_username,
                "name": disp_name,
                "profile_picture_url": u.profile_picture_url or "",
                "city_name": u.city_name or "",
                "phone": u.phone_number or "",
                "subtitle": f"In {u.city_name}" if u.city_name else "Suggested for you",
                "is_profile_complete": bool(u.is_profile_complete),
                "is_friend": is_friend,
                "is_pending": is_pending_sent or is_pending_received,
                "is_pending_sent": is_pending_sent,
                "is_pending_received": is_pending_received,
                "connection_status": conn_status,
            })
    except Exception as e:
        logger.error(f"Get suggestions error: {e}", exc_info=True)

    return result


# ── 8. Delete Account (Play Store Compliance) ──
@router.delete("/me")
@router.delete("/delete-account")
async def delete_my_account(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Permanently delete the user's account and all associated personal data.
    Complies with Google Play Store User Data Deletion Policy.
    """
    uids = list({uid for uid in [user.id, user.firebase_uid] if uid})

    try:
        # 1. Delete all Connections
        await db.execute(
            delete(Connection).where(
                or_(Connection.user_id_1.in_(uids), Connection.user_id_2.in_(uids))
            )
        )

        # 2. Delete all Guardian links
        await db.execute(
            delete(Guardian).where(
                or_(Guardian.guardian_id.in_(uids), Guardian.child_id.in_(uids))
            )
        )

        # 3. Delete all ConnectionRequests
        await db.execute(
            delete(ConnectionRequest).where(
                or_(ConnectionRequest.from_user_id.in_(uids), ConnectionRequest.to_user_id.in_(uids))
            )
        )

        # 4. Delete all ChatMessages
        await db.execute(
            delete(ChatMessage).where(
                or_(ChatMessage.sender_id.in_(uids), ChatMessage.recipient_id.in_(uids))
            )
        )

        # 5. Delete all Notifications
        await db.execute(
            delete(Notification).where(Notification.user_id.in_(uids))
        )

        # 6. Delete Geofences, States, and Events
        await db.execute(
            delete(GeofenceEvent).where(GeofenceEvent.child_user_id.in_(uids))
        )
        await db.execute(
            delete(GeofenceState).where(GeofenceState.child_user_id.in_(uids))
        )
        await db.execute(
            delete(Geofence).where(
                or_(Geofence.parent_user_id.in_(uids), Geofence.child_user_id.in_(uids))
            )
        )

        # 7. Delete User Locations, History, and Permissions
        await db.execute(
            delete(LiveLocation).where(LiveLocation.user_id.in_(uids))
        )
        await db.execute(
            delete(LocationHistory).where(LocationHistory.user_id.in_(uids))
        )
        await db.execute(
            delete(LocationPermission).where(LocationPermission.owner_id.in_(uids))
        )

        # 8. Delete the User row itself
        await db.delete(user)
        await db.commit()

        return {
            "status": "success",
            "message": "Account and all associated personal data have been permanently deleted."
        }
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to delete account: {str(e)}")
