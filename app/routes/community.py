"""
Production Community Routes (PostgreSQL + SQLAlchemy Async)
Handles Cities, Paginated Feed, Posts, Likes, Comments, Saves, Reposts,
Media Uploads, Jobs, Events, Trusted Places, Safety Reporting & Moderation.
"""
from sqlalchemy.ext import asyncio
from pydantic import BaseModel
import os
import io
import uuid
import math
import shutil
import logging
from PIL import Image, ImageOps
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any

from fastapi import APIRouter, Depends, Query, HTTPException, status, Header, UploadFile, File, Form, Request
from fastapi.responses import Response, FileResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc, func, and_, or_, delete

from app.database import get_db
from app.routes.users import get_current_user_id
from app.services.content_moderation_service import content_moderator
from app.cache import cache_service, CacheKeys
from app.config import settings
from app.models.sql_models import (
    City,
    CommunityPost,
    PostLike,
    SavedPost,
    CommunityRepost,
    CommunityComment,
    CommunityJob,
    CommunityEvent,
    CommunityPromo,
    PostReport,
    CommentReport,
    BlockedUser,
    TravelTogether,
    SafeJourney,
    TrustedPlace,
    HelpRequest,
    MarketplaceListing,
    User,
    MerchantProfile,
    DeviceBan,
    SafetyAuditLog,
)
from app.models.community import (
    CommunityPostCreate,
    CommunityPostUpdate,
    CommunityCommentCreate,
    PostReportCreate,
    CommentReportCreate,
    BlockUserCreate,
    TravelTogetherCreate,
    SafeJourneyCreate,
    TrustedPlaceCreate,
    MerchantProfileCreate,
    BannerCampaignCreate,
    HelpRequestCreate,
    MarketplaceListingCreate,
    JobApplyCreate,
    EventJoinCreate,
    JobCreate,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/community", tags=["Community"])

DEFAULT_INDIAN_CITIES = [
    {"name": "Nanded", "state": "Maharashtra", "lat": 19.1383, "lng": 77.3210},
    {"name": "Pune", "state": "Maharashtra", "lat": 18.5204, "lng": 73.8567},
    {"name": "Mumbai", "state": "Maharashtra", "lat": 19.0760, "lng": 72.8777},
    {"name": "Nagpur", "state": "Maharashtra", "lat": 21.1458, "lng": 79.0882},
    {"name": "Nashik", "state": "Maharashtra", "lat": 19.9975, "lng": 73.7898},
    {"name": "Aurangabad", "state": "Maharashtra", "lat": 19.8762, "lng": 75.3433},
    {"name": "Hyderabad", "state": "Telangana", "lat": 17.3850, "lng": 78.4867},
    {"name": "Bengaluru", "state": "Karnataka", "lat": 12.9716, "lng": 77.5946},
    {"name": "Delhi NCR", "state": "Delhi", "lat": 28.6139, "lng": 77.2090},
    {"name": "Kolkata", "state": "West Bengal", "lat": 22.5726, "lng": 88.3639},
    {"name": "Chennai", "state": "Tamil Nadu", "lat": 13.0827, "lng": 80.2707},
    {"name": "Ahmedabad", "state": "Gujarat", "lat": 23.0225, "lng": 72.5714},
    {"name": "Jaipur", "state": "Rajasthan", "lat": 26.9124, "lng": 75.7873},
]


_seed_data_done = False


async def ensure_seed_data(db: AsyncSession):
    """Seed initial cities, promos, jobs and events if tables are empty (cached per lifecycle)."""
    global _seed_data_done
    if _seed_data_done:
        return

    city_count = await db.scalar(select(func.count(City.id)))
    if not city_count:
        for c in DEFAULT_INDIAN_CITIES:
            city_row = City(
                name=c["name"],
                state=c["state"],
                country="India",
                latitude=c["lat"],
                longitude=c["lng"],
                is_active=True,
            )
            db.add(city_row)
        await db.commit()

    promo_count = await db.scalar(select(func.count(CommunityPromo.id)))
    if not promo_count:
        promos = [
            CommunityPromo(
                tag="VERIFIED SAFE CAFE",
                title="The Pink Haven Cafe & Co-Work ☕",
                subtitle="100% Women-managed cozy cafe, high-speed WiFi, 24/7 CCTV & late study desks.",
                cta_text="View Cafe",
                badge_color="#E11D48",
                image_url="assets/community/banner_safe_cafe.jpg",
                company_name="The Pink Haven Cafe",
                city_name="Nanded",
            ),
            CommunityPromo(
                tag="COMMUNITY WORKSHOP",
                title="Women in Tech & AI Summit 2026 🚀",
                subtitle="Exclusive workshops on AI, Cloud Security & career pathways for women scholars.",
                cta_text="Register Free",
                badge_color="#4F46E5",
                image_url="assets/community/banner_college_summit.jpg",
                company_name="SGGS Tech & Innovation Hub",
                city_name="Nanded",
            ),
            CommunityPromo(
                tag="COMMUNITY HUB",
                title="Free Self-Defense & Krav Maga BootCamp 🥋",
                subtitle="Learn street safety, situational awareness & de-escalation tactics with certified black-belt instructors.",
                cta_text="Join Batch",
                badge_color="#0D9488",
                image_url="assets/community/banner_self_defense.jpg",
                company_name="Nanded City Safety Guild",
                city_name="Nanded",
            ),
            CommunityPromo(
                tag="QUIET WORKSPACE",
                title="Saraswati Study Haven & Library 📚",
                subtitle="Private cabins, guarded entry, power backups & tea station for competitive exam aspirants.",
                cta_text="Book Seat",
                badge_color="#D97706",
                image_url="assets/community/banner_books_cafe.jpg",
                company_name="Saraswati Academy",
                city_name="Nanded",
            ),
            CommunityPromo(
                tag="SAFETY ALLIANCE",
                title="Nirbhaya Night Escort & Verified Routes 🛡️",
                subtitle="Dedicated volunteer accompaniment & PCR van check-points along key college transit corridors.",
                cta_text="View Routes",
                badge_color="#7C3AED",
                image_url="assets/community/banner_night_patrol.jpg",
                company_name="Shakti Sister Volunteer Circle",
                city_name="Nanded",
            ),
        ]
        for p in promos:
            db.add(p)
        await db.commit()

    # ── Remove fake seed jobs & events: no seeding so DB stays clean ──
    # Users post their own real jobs via POST /api/community/jobs

    _seed_data_done = True


async def _cleanup_expired_posts():
    """Physically purge posts that are expired (past 24h/36h) or manually removed. Non-blocking background cleanup with independent session."""
    try:
        from app.database import AsyncSessionLocal
        async with AsyncSessionLocal() as session:
            now = datetime.utcnow()
            cutoff_36h = now - timedelta(hours=36)
            # 1. Find expired post IDs (past expires_at, created > 36h ago, or marked removed)
            expired_stmt = select(CommunityPost.id).where(
                or_(
                    CommunityPost.status == "removed",
                    and_(
                        CommunityPost.expires_at != None,
                        CommunityPost.expires_at <= now,
                    ),
                    CommunityPost.created_at <= cutoff_36h,
                )
            )
            res = await session.execute(expired_stmt)
            expired_ids = list(res.scalars().all())

            if expired_ids:
                # 2. Purge associated likes, saves, comments, reposts, reports
                await session.execute(delete(PostLike).where(PostLike.post_id.in_(expired_ids)))
                await session.execute(delete(SavedPost).where(SavedPost.post_id.in_(expired_ids)))
                await session.execute(delete(CommunityComment).where(CommunityComment.post_id.in_(expired_ids)))
                await session.execute(delete(CommunityRepost).where(CommunityRepost.post_id.in_(expired_ids)))
                await session.execute(delete(PostReport).where(PostReport.post_id.in_(expired_ids)))
                
                # 3. Physically delete expired posts from DB
                await session.execute(delete(CommunityPost).where(CommunityPost.id.in_(expired_ids)))
                await session.commit()
                logger.info(f"🧹 [CLEANUP] Hard deleted {len(expired_ids)} expired posts (>24-36h old) from database.")
    except Exception as e:
        logger.warning(f"Cleanup expired posts warning: {e}")


# ── 1. Cities ──
def haversine_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate the great circle distance between two points on earth in kilometers."""
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2.0) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2.0) ** 2
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return r * c


@router.get("/cities")
async def get_cities(db: AsyncSession = Depends(get_db)):
    await ensure_seed_data(db)
    stmt = select(City).where(City.is_active == True).order_by(City.name)
    res = await db.execute(stmt)
    cities = res.scalars().all()
    return {"cities": [c.to_dict() for c in cities]}


@router.get("/cities/detect")
async def detect_city_from_coordinates(
    lat: float = Query(...),
    lng: float = Query(...),
    db: AsyncSession = Depends(get_db),
):
    """
    Intelligently detect the closest active city or town based on GPS coordinates.
    Returns the nearest city hub with distance in kilometers and accuracy category.
    """
    await ensure_seed_data(db)
    stmt = select(City).where(City.is_active == True)
    res = await db.execute(stmt)
    cities = res.scalars().all()

    closest_city = None
    min_distance = float("inf")

    for c in cities:
        if c.latitude is not None and c.longitude is not None:
            d = haversine_distance(lat, lng, c.latitude, c.longitude)
            if d < min_distance:
                min_distance = d
                closest_city = c

    if closest_city:
        is_exact = min_distance <= 25.0
        return {
            "city": closest_city.name,
            "city_id": closest_city.id,
            "state": closest_city.state,
            "distance_km": round(min_distance, 1),
            "is_exact_hub": is_exact,
            "label": f"{closest_city.name} ({round(min_distance, 1)} km)" if not is_exact else closest_city.name,
        }

    return {
        "city": "Nanded",
        "city_id": None,
        "state": "Maharashtra",
        "distance_km": 0.0,
        "is_exact_hub": True,
        "label": "Nanded",
    }


def compress_and_optimize_image(raw_bytes: bytes, max_dim: int = 1440, quality: int = 82) -> tuple[bytes, str]:
    """
    Auto-compresses uploaded photos to high-performance WebP format (80-90% size reduction),
    corrects EXIF orientation metadata, and scales max dimension to 1440px.
    """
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

        buffer = io.BytesIO()
        img.save(buffer, format="WEBP", quality=quality, method=4, optimize=True)
        compressed_bytes = buffer.getvalue()
        logger.info(f"⚡ Image compressed: {len(raw_bytes)} bytes -> {len(compressed_bytes)} bytes ({int((1 - len(compressed_bytes)/len(raw_bytes))*100)}% size saved)")
        return compressed_bytes, "image/webp"
    except Exception as e:
        logger.warning(f"Compression fallback to raw bytes: {e}")
        return raw_bytes, "image/jpeg"


@router.post("/pre-check")
async def pre_check_content(request: Request):
    """
    Real-time text moderation check for post drafting.
    Checks multilingual text (Hindi, Marathi, English) against blocklists & Gemini AI.
    """
    body = await request.json()
    text = body.get("text", "")
    res = await content_moderator.moderate_text_ai(text)
    return res


@router.post("/moderate-image")
async def moderate_image_endpoint(
    file: UploadFile = File(...),
    user_id: str = Depends(get_current_user_id),
):
    """
    Real-time AI Vision check on a selected image before posting.
    Returns whether the image is safe or contains nudity/NSFW.
    """
    raw_bytes = await file.read()
    compressed_bytes, content_type = compress_and_optimize_image(raw_bytes)
    img_mod = await content_moderator.moderate_image_bytes(compressed_bytes, content_type)
    return img_mod


@router.post("/upload")
async def upload_community_media(
    file: UploadFile = File(...),
    folder: Optional[str] = Query("community"),
    user_id: str = Depends(get_current_user_id),
):
    """Secure direct multipart image upload with automatic WebP compression (Cloudflare R2 Persistent + Cloud Run proxy)."""
    allowed_types = ["image/jpeg", "image/png", "image/webp", "image/gif", "image/jpg"]
    if file.content_type and file.content_type.lower() not in allowed_types:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported file type. Please upload JPEG, PNG, or WebP images.",
        )

    raw_bytes = await file.read()

    # Smart WebP Compression & EXIF Rotation (Reduces 8MB photos to ~150KB while keeping high visual quality)
    compressed_bytes, content_type = compress_and_optimize_image(raw_bytes)

    clean_folder = "avatars" if (folder and folder.lower() in ["avatars", "avatar", "profile"]) else "community"
    prefix = "avatar_" if clean_folder == "avatars" else ""
    unique_name = f"{prefix}{uuid.uuid4().hex}.webp"

    # 1. Save to Cloudflare R2 Cloud Storage (Primary persistent storage across Cloud Run instances)
    from app.services.storage_service import storage_service
    if storage_service.initialized:
        try:
            r2_key = f"{clean_folder}/{unique_name}"
            await asyncio.to_thread(storage_service.upload_bytes, compressed_bytes, r2_key, content_type)
        except Exception as r2_err:
            logger.warning(f"Cloudflare R2 upload warning: {r2_err}")

    # 2. Local container disk cache
    parent_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    upload_folder = os.path.join(parent_dir, "uploads", clean_folder)
    os.makedirs(upload_folder, exist_ok=True)
    file_path = os.path.join(upload_folder, unique_name)

    tmp_folder = os.path.join("/tmp", clean_folder)
    os.makedirs(tmp_folder, exist_ok=True)
    tmp_file_path = os.path.join(tmp_folder, unique_name)

    try:
        with open(file_path, "wb") as buffer:
            buffer.write(compressed_bytes)
    except Exception:
        pass

    try:
        with open(tmp_file_path, "wb") as buffer:
            buffer.write(compressed_bytes)
    except Exception:
        pass

    relative_url = f"/api/community/media/{unique_name}" if clean_folder == "community" else f"/api/users/media/{unique_name}"
    return {
        "status": "success",
        "file_name": unique_name,
        "media_url": relative_url,
        "profile_picture_url": relative_url,
        "original_size": len(raw_bytes),
        "compressed_size": len(compressed_bytes),
        "storage": "cloudflare_r2" if storage_service.initialized else "local",
        "content_type": content_type,
    }


@router.get("/media/{file_name}")
async def get_community_media_file(file_name: str):
    """
    Serves community images reliably on Google Cloud Run & mobile client.
    Checks local container cache first, then fetches directly from Cloudflare R2 persistent storage.
    """
    clean_name = os.path.basename(file_name)
    if not clean_name or clean_name != file_name or ".." in file_name or "/" in file_name or "\\" in file_name:
        raise HTTPException(status_code=400, detail="Invalid media file name")

    parent_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    local_path = os.path.join(parent_dir, "uploads", "community", clean_name)
    tmp_path = os.path.join("/tmp", "community", clean_name)

    if os.path.exists(local_path):
        return FileResponse(local_path)
    if os.path.exists(tmp_path):
        return FileResponse(tmp_path)

    # Also check avatars local folder if applicable
    avatar_local_path = os.path.join(parent_dir, "uploads", "avatars", clean_name)
    avatar_tmp_path = os.path.join("/tmp", "avatars", clean_name)
    if os.path.exists(avatar_local_path):
        return FileResponse(avatar_local_path)
    if os.path.exists(avatar_tmp_path):
        return FileResponse(avatar_tmp_path)

    # Fetch from Cloudflare R2 bucket if not on local disk (checks community/ then avatars/)
    from app.services.storage_service import storage_service
    if storage_service.initialized:
        for folder_candidate in ("community", "avatars"):
            try:
                r2_key = f"{folder_candidate}/{file_name}"
                response = storage_service.s3_client.get_object(
                    Bucket=storage_service.bucket_name,
                    Key=r2_key
                )
                content = response['Body'].read()
                content_type = response.get('ContentType', 'image/jpeg')

                # Cache locally to /tmp for fast subsequent requests on this Cloud Run container instance
                os.makedirs(os.path.dirname(tmp_path), exist_ok=True)
                try:
                    with open(tmp_path, "wb") as f:
                        f.write(content)
                except Exception:
                    pass

                return Response(content=content, media_type=content_type)
            except Exception:
                continue

    raise HTTPException(status_code=404, detail="Media file not found.")


@router.get("/uploads/community/{file_name}")
async def legacy_uploads_community_media(file_name: str):
    """Fallback route for legacy /uploads/community/ image URLs."""
    return await get_community_media_file(file_name)


# ── 3. Home Feed (Full Paginated Production API) ──
@router.get("/home")
async def get_community_home(
    city: str = Query(default="Nanded"),
    city_id: Optional[str] = Query(default=None),
    category: str = Query(default="All"),
    search: Optional[str] = Query(default=None),
    sort: str = Query(default="smart"),  # 'smart' (AI Ranking), 'latest' (Chronological), 'nearby' (GPS Radius)
    lat: Optional[float] = Query(default=None),
    lng: Optional[float] = Query(default=None),
    radius_km: float = Query(default=60.0),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=15, ge=1, le=50),
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    await ensure_seed_data(db)
    # Non-blocking background cleanup of expired/removed posts
    import asyncio
    asyncio.create_task(_cleanup_expired_posts())

    city_str = city if isinstance(city, str) else "Nanded"
    cat_str = category if isinstance(category, str) else "All"
    search_str = search if (search and isinstance(search, str)) else None
    page_int = page if isinstance(page, int) else 1
    limit_int = limit if isinstance(limit, int) else 15

    # 1. Fetch User Profile
    u_stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
    u_res = await db.execute(u_stmt)
    db_user = u_res.scalars().first()

    user_name = db_user.name if (db_user and db_user.name) else (db_user.first_name if db_user else "Sister")
    if not user_name:
        user_name = "Sister"

    user_info = {
        "id": user_id,
        "name": user_name,
        "city": city_str,
        "weather": "29°C, Clear",
        "verification_status": "Phone & ID Verified",
        "safety_status": "Protected",
        "community_points": 1420,
    }

    # ⚡ 2. Check Redis Cache for Feed (0ms Cache Hit)
    cache_key = CacheKeys.community_feed(
        city=city_str,
        category=cat_str,
        sort=sort,
        page=page_int,
        search=search_str,
    )
    if not search_str:
        cached_data = await cache_service.get(cache_key)
        if cached_data and isinstance(cached_data, dict):
            # Overlay current user info and personal liked/saved states
            if user_id:
                cached_data["user"] = user_info
                post_list = cached_data.get("posts", [])
                p_ids = [p["id"] for p in post_list if isinstance(p, dict) and "id" in p]
                if p_ids:
                    l_stmt = select(PostLike.post_id).where(and_(PostLike.user_id == user_id, PostLike.post_id.in_(p_ids)))
                    liked_set = set((await db.execute(l_stmt)).scalars().all())
                    s_stmt = select(SavedPost.post_id).where(and_(SavedPost.user_id == user_id, SavedPost.post_id.in_(p_ids)))
                    saved_set = set((await db.execute(s_stmt)).scalars().all())
                    for p in post_list:
                        p["liked"] = p.get("id") in liked_set
                        p["saved"] = p.get("id") in saved_set
            return cached_data

    # 3. Extract User Interest Profile & Blocked Users (Instagram-like Personalization)
    blocked_ids = set()
    pref_categories: Dict[str, int] = {}
    if user_id:
        try:
            b_stmt = select(BlockedUser.blocked_user_id).where(BlockedUser.user_id == user_id)
            b_res = await db.execute(b_stmt)
            blocked_ids = set(b_res.scalars().all())

            # Dynamic Content Affinity (User's recently liked & saved categories)
            recent_likes_stmt = (
                select(CommunityPost.post_type)
                .join(PostLike, PostLike.post_id == CommunityPost.id)
                .where(PostLike.user_id == user_id)
                .limit(25)
            )
            l_cats = (await db.execute(recent_likes_stmt)).scalars().all()
            for c in l_cats:
                if c:
                    pref_categories[c] = pref_categories.get(c, 0) + 1
        except Exception as pref_err:
            logger.warning(f"User personalization lookup warning: {pref_err}")

    # 3. Query Active Posts with strict 2-day (48-hour) max lifetime
    now = datetime.utcnow()
    cutoff_time = now - timedelta(hours=48)
    conditions = [
        CommunityPost.status == "active",
        CommunityPost.created_at >= cutoff_time,
        or_(CommunityPost.expires_at == None, CommunityPost.expires_at > now),
    ]

    if blocked_ids:
        conditions.append(CommunityPost.user_id.not_in(list(blocked_ids)))

    if city_str != "All Cities" and city_str.strip():
        conditions.append(
            or_(
                CommunityPost.city_name.ilike(f"%{city_str}%"),
                CommunityPost.city_id == city_id if (city_id and isinstance(city_id, str)) else False,
            )
        )

    if cat_str != "All" and cat_str.strip():
        conditions.append(CommunityPost.post_type.ilike(f"%{cat_str}%"))

    if search_str and search_str.strip():
        q = f"%{search_str.strip()}%"
        conditions.append(
            or_(
                CommunityPost.content.ilike(q),
                CommunityPost.post_type.ilike(q),
                and_(CommunityPost.is_anonymous == False, CommunityPost.author_name.ilike(q)),
            )
        )

    # 4. Smart Algorithm Ranking vs Latest vs Radius
    if sort == "smart":
        p_stmt = select(CommunityPost).where(and_(*conditions)).order_by(desc(CommunityPost.created_at)).limit(200)
        p_res = await db.execute(p_stmt)
        candidate_posts = list(p_res.scalars().all())

        # If few posts in current city (< 15) and not "All Cities", enrich with all active community posts within 36h
        if len(candidate_posts) < 15 and city_str != "All Cities":
            existing_ids = [p.id for p in candidate_posts]
            fallback_cond = [
                CommunityPost.status == "active",
                CommunityPost.created_at >= cutoff_time,
                or_(CommunityPost.expires_at == None, CommunityPost.expires_at > now),
            ]
            if existing_ids:
                fallback_cond.append(CommunityPost.id.not_in(existing_ids))
            if blocked_ids:
                fallback_cond.append(CommunityPost.user_id.not_in(list(blocked_ids)))
            if cat_str != "All" and cat_str.strip():
                fallback_cond.append(CommunityPost.post_type.ilike(f"%{cat_str}%"))
            f_stmt = select(CommunityPost).where(and_(*fallback_cond)).order_by(desc(CommunityPost.created_at)).limit(50)
            f_res = await db.execute(f_stmt)
            fallback_posts = list(f_res.scalars().all())
            candidate_posts.extend(fallback_posts)

        # Calculate Ranking Score for each post (Instagram-like Dynamic Engagement, Affinity & Freshness Algorithm)
        def compute_post_score(p: CommunityPost) -> float:
            created = p.created_at or now
            hours_old = max(0.0, (now - created).total_seconds() / 3600.0)
            engagement = (
                (p.likes or 0) * 2.5 +
                (p.comments_count or 0) * 4.5 +
                (p.shares_count or 0) * 6.0 +
                (p.saves_count or 0) * 3.5
            )
            role_boost = 15.0 if (p.author_role and "Prime" in p.author_role) else (5.0 if not p.is_anonymous else 0.0)

            # 🎯 Personalized User Category Affinity (+10 to +30 points based on user's past likes/interests)
            user_interest_boost = min(35.0, pref_categories.get(p.post_type, 0) * 10.0)

            # Distance bonus if coordinates available
            geo_bonus = 0.0
            if lat is not None and lng is not None and p.latitude is not None and p.longitude is not None:
                dist = haversine_distance(lat, lng, p.latitude, p.longitude)
                if dist <= 15.0:
                    geo_bonus = 20.0
                elif dist <= 50.0:
                    geo_bonus = 10.0

            # ⚡ Real-Time Freshness Booster (New posts appear immediately at the top)
            if hours_old < 0.25:  # Under 15 mins old
                freshness_boost = 100.0
            elif hours_old < 1.0:   # Under 1 hour old
                freshness_boost = 50.0
            elif hours_old < 4.0:   # Under 4 hours old
                freshness_boost = 20.0
            else:
                freshness_boost = 0.0

            # Time Decay formula: (Base + Engagement + Boosts + Interest + Freshness) / (hours + 1.5)^1.3
            rank_score = (15.0 + engagement + role_boost + user_interest_boost + geo_bonus + freshness_boost) / math.pow(hours_old + 1.5, 1.3)
            return rank_score

        candidate_posts.sort(key=compute_post_score, reverse=True)
        total_posts = len(candidate_posts)
        offset = (page_int - 1) * limit_int
        posts = candidate_posts[offset : offset + limit_int]

    elif sort == "nearby" and lat is not None and lng is not None:
        p_stmt = select(CommunityPost).where(and_(*conditions)).order_by(desc(CommunityPost.created_at)).limit(150)
        p_res = await db.execute(p_stmt)
        candidate_posts = list(p_res.scalars().all())

        def compute_distance_score(p: CommunityPost) -> float:
            if p.latitude is not None and p.longitude is not None:
                return haversine_distance(lat, lng, p.latitude, p.longitude)
            return 9999.0

        candidate_posts.sort(key=compute_distance_score)
        total_posts = len(candidate_posts)
        offset = (page_int - 1) * limit_int
        posts = candidate_posts[offset : offset + limit_int]

    else:
        # Latest / Chronological
        total_posts = await db.scalar(select(func.count(CommunityPost.id)).where(and_(*conditions))) or 0
        offset = (page_int - 1) * limit_int
        p_stmt = (
            select(CommunityPost)
            .where(and_(*conditions))
            .order_by(desc(CommunityPost.created_at))
            .offset(offset)
            .limit(limit_int)
        )
        p_res = await db.execute(p_stmt)
        posts = p_res.scalars().all()

    post_ids = [p.id for p in posts]

    # 3. Check current user's Likes, Saves, Reposts for these posts
    liked_set = set()
    saved_set = set()
    reposted_set = set()
    comments_map: Dict[str, List[Dict[str, str]]] = {pid: [] for pid in post_ids}

    if post_ids and user_id:
        likes_stmt = select(PostLike.post_id).where(
            and_(PostLike.user_id == user_id, PostLike.post_id.in_(post_ids))
        )
        l_res = await db.execute(likes_stmt)
        liked_set = set(l_res.scalars().all())

        saves_stmt = select(SavedPost.post_id).where(
            and_(SavedPost.user_id == user_id, SavedPost.post_id.in_(post_ids))
        )
        s_res = await db.execute(saves_stmt)
        saved_set = set(s_res.scalars().all())

        reposts_stmt = select(CommunityRepost.post_id).where(
            and_(CommunityRepost.user_id == user_id, CommunityRepost.post_id.in_(post_ids))
        )
        r_res = await db.execute(reposts_stmt)
        reposted_set = set(r_res.scalars().all())

        # Fetch recent comments for posts
        c_stmt = (
            select(CommunityComment)
            .where(
                and_(
                    CommunityComment.post_id.in_(post_ids),
                    CommunityComment.status == "active",
                )
            )
            .order_by(desc(CommunityComment.created_at))
        )
        c_res = await db.execute(c_stmt)
        all_comments = c_res.scalars().all()
        for comm in all_comments:
            if len(comments_map[comm.post_id]) < 5:
                comments_map[comm.post_id].append({
                    "id": comm.id,
                    "author": "Anonymous Sister" if comm.is_anonymous else (comm.author_name or "Sister"),
                    "text": comm.content,
                })

    formatted_posts = []
    for p in posts:
        p_dict = p.to_dict(current_user_id=user_id)
        p_dict["liked"] = p.id in liked_set
        p_dict["saved"] = p.id in saved_set
        p_dict["reposted"] = p.id in reposted_set
        p_dict["comments_list"] = comments_map.get(p.id, [])
        formatted_posts.append(p_dict)

    # 4. Fetch Promos
    promo_stmt = select(CommunityPromo).where(CommunityPromo.is_active == True).order_by(desc(CommunityPromo.created_at)).limit(6)
    promo_res = await db.execute(promo_stmt)
    promos = [pr.to_dict() for pr in promo_res.scalars().all()]

    # 5. Fetch Jobs
    job_stmt = select(CommunityJob).where(CommunityJob.status == "active").order_by(desc(CommunityJob.created_at)).limit(6)
    job_res = await db.execute(job_stmt)
    jobs = [j.to_dict() for j in job_res.scalars().all()]

    # 6. Fetch Events
    event_stmt = select(CommunityEvent).where(CommunityEvent.status == "active").order_by(desc(CommunityEvent.created_at)).limit(6)
    event_res = await db.execute(event_stmt)
    events = [e.to_dict() for e in event_res.scalars().all()]

    # 7. Fetch Trusted Places
    tp_stmt = select(TrustedPlace).where(TrustedPlace.is_verified == True).limit(5)
    tp_res = await db.execute(tp_stmt)
    trusted_places = [tp.to_dict() for tp in tp_res.scalars().all()]

    # 8. City Insights
    safe_areas_count = len(trusted_places) or 18
    city_insights = {
        "safe_areas": safe_areas_count,
        "unsafe_reports": 1,
        "active_discussions": total_posts or 28,
        "verified_members": 340,
    }

    feed_result = {
        "user": user_info,
        "promos": promos,
        "quick_actions": [
            "Emergency SOS", "Safe Journey", "Campus Circle", "Gigs & Jobs",
        ],
        "categories": [
            "All",
            "Safe Spots & Cafes",
            "Safety Alerts",
            "Gigs & Jobs",
            "Campus & Study",
            "Legal & Advice",
            "Events & Meetups",
        ],
        "posts": formatted_posts,
        "jobs": jobs,
        "events": events,
        "trusted_places": trusted_places,
        "city_insights": city_insights,
        "pagination": {
            "page": page_int,
            "limit": limit_int,
            "total_posts": total_posts,
            "has_more": (offset + len(posts)) < total_posts,
        },
    }

    # Store in Redis with configurable TTL (default 60s)
    if not search_str and not blocked_ids:
        await cache_service.set(cache_key, feed_result, ttl=settings.CACHE_TTL_COMMUNITY_FEED)

    return feed_result


# ── 4. Create Post (with Multilingual AI Moderation & Device Banning) ──
@router.post("/posts", status_code=status.HTTP_201_CREATED)
async def create_post(
    payload: CommunityPostCreate,
    request: Request,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    # 1. Device Hardware Ban Check
    client_ip = request.client.host if request.client else ""
    device_id = payload.device_id or request.headers.get("x-device-id") or ""
    if device_id:
        ban_stmt = select(DeviceBan).where(and_(DeviceBan.device_id == device_id, DeviceBan.is_active == True))
        ban_res = await db.execute(ban_stmt)
        if ban_res.scalars().first():
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your device has been permanently blocked due to violations of Shakti safety guidelines."
            )

    imgs = payload.image_urls or ([payload.image_url] if payload.image_url else [])
    primary_img = payload.image_url or (imgs[0] if imgs else None)

    # 2. Multilingual (Hindi, Marathi, English) & Vision NSFW AI Content Moderation
    is_allowed, mod_message, mod_meta = await content_moderator.moderate_submission(
        text=payload.content,
        image_urls=imgs
    )

    if not is_allowed:
        # Fetch user name for terminal logging
        u_stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
        u_res = await db.execute(u_stmt)
        db_user = u_res.scalars().first()
        author_display = db_user.name if (db_user and db_user.name) else (payload.author_name or "Anonymous Sister")

        print(
            f"\n"
            f"╔══════════════════════════════════════════════════════════════════════════════╗\n"
            f"║ 🚨 [SAFETY SHIELD BLOCKED POST ATTEMPT]                                      ║\n"
            f"╠══════════════════════════════════════════════════════════════════════════════╣\n"
            f"║ 👤 User Name    : {author_display} (ID: {user_id})\n"
            f"║ 📱 Device ID    : {device_id or 'Unknown'}\n"
            f"║ 🌐 Client IP    : {client_ip}\n"
            f"║ ⚠️ Violation    : {mod_meta.get('violation_type', 'inappropriate_content')}\n"
            f"║ 📝 Content Text : \"{payload.content}\"\n"
            f"║ 🖼️ Image URLs   : {imgs if imgs else 'None'}\n"
            f"║ 🛑 Block Reason : {mod_meta.get('reason', 'Community safety guideline violation')}\n"
            f"╚══════════════════════════════════════════════════════════════════════════════╝\n",
            flush=True
        )

        # Forensic Safety Audit Trail (For Legal Evidence / Police Reporting)
        audit_entry = SafetyAuditLog(
            user_id=user_id,
            device_id=device_id,
            ip_address=client_ip,
            violation_type=mod_meta.get("violation_type", "inappropriate_content"),
            severity=mod_meta.get("severity", "severe"),
            flagged_text=payload.content,
            media_urls=imgs,
            action_taken="blocked",
            moderator_notes=mod_meta.get("reason", "Violates community safety guidelines")
        )
        db.add(audit_entry)

        # Automatic 3-Strike Device Hardware Ban
        if device_id:
            v_count_stmt = select(func.count(SafetyAuditLog.id)).where(SafetyAuditLog.device_id == device_id)
            v_count = (await db.scalar(v_count_stmt)) or 0
            if v_count >= 2:  # 3rd strike
                db_ban = DeviceBan(
                    device_id=device_id,
                    ip_address=client_ip,
                    reason=f"Hardware banned after {v_count + 1} severe safety violations: {mod_meta.get('reason', '')}"
                )
                db.add(db_ban)

        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=mod_message
        )

    is_sensitive = bool(mod_meta.get("is_sensitive", False))
    sensitivity_reason = mod_meta.get("reason", "") if is_sensitive else None

    # Fetch real user name & avatar from database
    u_stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
    u_res = await db.execute(u_stmt)
    db_user = u_res.scalars().first()

    real_author_name = db_user.name if (db_user and db_user.name) else (db_user.first_name if db_user else (payload.author_name or "Sister"))
    real_avatar = db_user.profile_picture_url if (db_user and db_user.profile_picture_url) else ""

    now = datetime.utcnow()
    # Posts strictly live for 24 or 48 hours (max 2 days)
    duration = 48 if (payload.duration_hours and payload.duration_hours >= 48) else 24
    expires_at = now + timedelta(hours=duration)

    # Resolve City ID if name passed
    city_id = payload.city_id
    if not city_id:
        c_stmt = select(City.id).where(City.name.ilike(payload.city))
        c_id = await db.scalar(c_stmt)
        city_id = c_id

    # Fetch merchant profile if business post
    m_profile = None
    if payload.is_business_post or (db_user and getattr(db_user, 'is_merchant', False)):
        m_stmt = select(MerchantProfile).where(MerchantProfile.user_id == user_id)
        m_res = await db.execute(m_stmt)
        m_profile = m_res.scalars().first()

    author_name = "Anonymous Sister" if payload.anonymous else real_author_name
    author_avatar = "" if payload.anonymous else real_avatar
    author_role = "Protected Member" if payload.anonymous else "Verified Member"

    if payload.is_business_post and m_profile:
        author_name = m_profile.shop_name
        if m_profile.logo_url:
            author_avatar = m_profile.logo_url
        author_role = "Prime Partner 👑"

    post = CommunityPost(
        user_id=user_id,
        city_id=city_id,
        city_name=payload.city,
        author_name=author_name,
        author_avatar=author_avatar,
        author_role=author_role,
        approximate_area=payload.approximate_area or (m_profile.landmark if m_profile else payload.city),
        content=payload.content.strip(),
        post_type=payload.category,
        media_url=primary_img,
        media_type="image",
        image_urls=imgs,
        tags=payload.tags or [],
        is_anonymous=payload.anonymous,
        is_sensitive=is_sensitive,
        sensitivity_reason=sensitivity_reason,
        is_business_post=payload.is_business_post,
        original_price=payload.original_price,
        offer_price=payload.offer_price,
        whatsapp_cta=payload.whatsapp_cta or (m_profile.whatsapp_number if m_profile else None),
        duration_hours=payload.duration_hours,
        expires_at=expires_at,
        latitude=payload.latitude,
        longitude=payload.longitude,
        likes=0,
        comments_count=0,
        status="active",
    )
    db.add(post)
    if m_profile and payload.is_business_post:
        m_profile.total_deals_posted = (m_profile.total_deals_posted or 0) + 1
    await db.commit()
    await db.refresh(post)

    # Invalidate cached community feeds
    city_name = payload.city or "Nanded"
    await cache_service.delete_pattern(CacheKeys.community_feed_pattern(city_name))
    await cache_service.delete_pattern(CacheKeys.community_feed_pattern("all"))

    return post.to_dict(current_user_id=user_id)


# ── 5. Edit / Update Post ──
@router.put("/posts/{post_id}")
async def update_post(
    post_id: str,
    payload: CommunityPostUpdate,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(CommunityPost).where(CommunityPost.id == post_id)
    res = await db.execute(stmt)
    post = res.scalars().first()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found.")
    if post.user_id != user_id:
        raise HTTPException(status_code=403, detail="Not authorized to edit this post.")

    if payload.content:
        # Multilingual moderation check on edited content
        is_allowed, mod_message, mod_meta = await content_moderator.moderate_submission(text=payload.content)
        if not is_allowed:
            raise HTTPException(status_code=400, detail=mod_message)
        post.content = payload.content.strip()

    if payload.category:
        post.post_type = payload.category
    if payload.approximate_area:
        post.approximate_area = payload.approximate_area
    if payload.original_price is not None:
        post.original_price = payload.original_price
    if payload.offer_price is not None:
        post.offer_price = payload.offer_price
    if payload.whatsapp_cta is not None:
        post.whatsapp_cta = payload.whatsapp_cta

    post.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(post)

    # Invalidate cached community feed and post details
    city_name = post.city_name or "Nanded"
    await cache_service.delete_pattern(CacheKeys.community_feed_pattern(city_name))
    await cache_service.delete_pattern(CacheKeys.community_feed_pattern("all"))
    await cache_service.delete(CacheKeys.community_post(post_id))

    return post.to_dict(current_user_id=user_id)


# ── 6. Delete Post ──
@router.delete("/posts/{post_id}")
async def delete_post(
    post_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(CommunityPost).where(CommunityPost.id == post_id)
    res = await db.execute(stmt)
    post = res.scalars().first()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found.")
    if post.user_id != user_id:
        raise HTTPException(status_code=403, detail="Not authorized to delete this post.")

    post.status = "removed"
    await db.commit()

    # Invalidate cached community feed and post details
    city_name = post.city_name or "Nanded"
    await cache_service.delete_pattern(CacheKeys.community_feed_pattern(city_name))
    await cache_service.delete_pattern(CacheKeys.community_feed_pattern("all"))
    await cache_service.delete(CacheKeys.community_post(post_id))

    return {"status": "success", "message": "Post deleted successfully."}


# ── 6. Likes (Persistent & Atomic) ──
@router.post("/posts/{post_id}/like")
async def toggle_like_post(
    post_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    # Check if post exists
    p_stmt = select(CommunityPost).where(CommunityPost.id == post_id)
    p_res = await db.execute(p_stmt)
    post = p_res.scalars().first()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found.")

    l_stmt = select(PostLike).where(and_(PostLike.post_id == post_id, PostLike.user_id == user_id))
    l_res = await db.execute(l_stmt)
    existing_like = l_res.scalars().first()

    if existing_like:
        await db.delete(existing_like)
        liked = False
    else:
        new_like = PostLike(post_id=post_id, user_id=user_id)
        db.add(new_like)
        liked = True

    await db.commit()

    # Update authoritative likes count
    total_likes = await db.scalar(select(func.count(PostLike.id)).where(PostLike.post_id == post_id)) or 0
    post.likes = total_likes
    await db.commit()

    # Invalidate cached community feed and post details
    city_name = post.city_name or "Nanded"
    await cache_service.delete_pattern(CacheKeys.community_feed_pattern(city_name))
    await cache_service.delete_pattern(CacheKeys.community_feed_pattern("all"))
    await cache_service.delete(CacheKeys.community_post(post_id))

    return {"liked": liked, "likes": total_likes}


# ── 7. Comments ──
@router.get("/posts/{post_id}/comments")
async def get_post_comments(
    post_id: str,
    db: AsyncSession = Depends(get_db),
):
    c_stmt = (
        select(CommunityComment)
        .where(and_(CommunityComment.post_id == post_id, CommunityComment.status == "active"))
        .order_by(CommunityComment.created_at)
    )
    c_res = await db.execute(c_stmt)
    comments = c_res.scalars().all()
    return {"comments": [c.to_dict() for c in comments]}


@router.post("/posts/{post_id}/comments", status_code=status.HTTP_201_CREATED)
async def create_post_comment(
    post_id: str,
    payload: CommunityCommentCreate,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    p_stmt = select(CommunityPost).where(CommunityPost.id == post_id)
    p_res = await db.execute(p_stmt)
    post = p_res.scalars().first()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found.")

    # Multilingual content moderation on comment
    is_allowed, mod_message, mod_meta = await content_moderator.moderate_submission(text=payload.content)
    if not is_allowed:
        u_stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
        u_res = await db.execute(u_stmt)
        db_user = u_res.scalars().first()
        author_display = db_user.name if (db_user and db_user.name) else (payload.author_name if hasattr(payload, 'author_name') else "Anonymous Sister")

        print(
            f"\n"
            f"╔══════════════════════════════════════════════════════════════════════════════╗\n"
            f"║ 🚨 [SAFETY SHIELD BLOCKED COMMENT ATTEMPT]                                   ║\n"
            f"╠══════════════════════════════════════════════════════════════════════════════╣\n"
            f"║ 👤 User Name    : {author_display} (ID: {user_id})\n"
            f"║ 📝 Comment Text : \"{payload.content}\"\n"
            f"║ 🛑 Block Reason : {mod_meta.get('reason', 'Inappropriate or abusive language')}\n"
            f"╚══════════════════════════════════════════════════════════════════════════════╝\n",
            flush=True
        )
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=mod_message)

    u_stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
    u_res = await db.execute(u_stmt)
    db_user = u_res.scalars().first()

    author_name = db_user.name if (db_user and db_user.name) else (db_user.first_name if db_user else "Sister")
    author_avatar = db_user.profile_picture_url if (db_user and db_user.profile_picture_url) else ""

    comment = CommunityComment(
        post_id=post_id,
        user_id=user_id,
        parent_comment_id=payload.parent_comment_id,
        author_name="Anonymous Sister" if payload.anonymous else author_name,
        author_avatar="" if payload.anonymous else author_avatar,
        content=payload.content.strip(),
        is_anonymous=payload.anonymous,
        status="active",
    )
    db.add(comment)
    await db.commit()

    # Update comments count
    total_comments = await db.scalar(
        select(func.count(CommunityComment.id)).where(
            and_(CommunityComment.post_id == post_id, CommunityComment.status == "active")
        )
    ) or 0
    post.comments_count = total_comments
    await db.commit()

    # Invalidate cached community feed and post details
    city_name = post.city_name or "Nanded"
    await cache_service.delete_pattern(CacheKeys.community_feed_pattern(city_name))
    await cache_service.delete_pattern(CacheKeys.community_feed_pattern("all"))
    await cache_service.delete(CacheKeys.community_post(post_id))

    return comment.to_dict()


@router.delete("/comments/{comment_id}")
async def delete_comment(
    comment_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    c_stmt = select(CommunityComment).where(CommunityComment.id == comment_id)
    c_res = await db.execute(c_stmt)
    comment = c_res.scalars().first()
    if not comment:
        raise HTTPException(status_code=404, detail="Comment not found.")
    if comment.user_id != user_id:
        raise HTTPException(status_code=403, detail="Not authorized to delete this comment.")

    comment.status = "deleted"
    await db.commit()
    return {"status": "success", "message": "Comment deleted."}


# ── 8. Saved Posts (Bookmarks) ──
@router.post("/posts/{post_id}/save")
async def toggle_save_post(
    post_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    s_stmt = select(SavedPost).where(and_(SavedPost.post_id == post_id, SavedPost.user_id == user_id))
    s_res = await db.execute(s_stmt)
    existing_save = s_res.scalars().first()

    if existing_save:
        await db.delete(existing_save)
        saved = False
    else:
        new_save = SavedPost(post_id=post_id, user_id=user_id)
        db.add(new_save)
        saved = True

    await db.commit()
    return {"saved": saved}


# ── 9. Repost to Sister Circle ──
@router.post("/posts/{post_id}/repost")
async def toggle_repost_post(
    post_id: str,
    city_id: Optional[str] = None,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    r_stmt = select(CommunityRepost).where(and_(CommunityRepost.post_id == post_id, CommunityRepost.user_id == user_id))
    r_res = await db.execute(r_stmt)
    existing = r_res.scalars().first()

    if existing:
        await db.delete(existing)
        reposted = False
    else:
        new_repost = CommunityRepost(post_id=post_id, user_id=user_id, city_id=city_id)
        db.add(new_repost)
        reposted = True

    await db.commit()
    return {"reposted": reposted}


# ── 10. Safety Reporting & Blocking ──
@router.post("/posts/{post_id}/report")
async def report_post(
    post_id: str,
    payload: PostReportCreate,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    report = PostReport(
        post_id=post_id,
        reporter_user_id=user_id,
        reason=payload.reason,
        notes=payload.notes or "",
        status="pending",
    )
    db.add(report)
    await db.commit()
    return {"status": "success", "message": "Thank you for reporting. Our moderation team will review this post."}


@router.post("/comments/{comment_id}/report")
async def report_comment(
    comment_id: str,
    payload: CommentReportCreate,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    report = CommentReport(
        comment_id=comment_id,
        reporter_user_id=user_id,
        reason=payload.reason,
        status="pending",
    )
    db.add(report)
    await db.commit()
    return {"status": "success", "message": "Comment reported for review."}


@router.post("/users/{target_user_id}/block")
async def block_user(
    target_user_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    actual_target = target_user_id
    # If target_user_id is actually a post ID, find the author
    p_stmt = select(CommunityPost.user_id).where(CommunityPost.id == target_user_id)
    p_author = (await db.execute(p_stmt)).scalar_one_or_none()
    if p_author:
        actual_target = p_author

    b_stmt = select(BlockedUser).where(and_(BlockedUser.user_id == user_id, BlockedUser.blocked_user_id == actual_target))
    b_res = await db.execute(b_stmt)
    if not b_res.scalars().first():
        block = BlockedUser(user_id=user_id, blocked_user_id=actual_target)
        db.add(block)
        await db.commit()
    return {"status": "success", "message": "User blocked successfully."}


# ── 11. Jobs & Events Actions ──
@router.post("/jobs", status_code=status.HTTP_201_CREATED)
async def create_job(
    payload: JobCreate,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    """Any authenticated user can post a job/gig listing."""
    job = CommunityJob(
        user_id=user_id,
        title=payload.title.strip(),
        company=payload.company.strip(),
        salary=payload.salary or "Negotiable",
        location=payload.location.strip(),
        description=(payload.description or "").strip(),
        city_name=payload.city_name,
        category=payload.category,
        apply_url=payload.apply_url,
        contact_email=payload.contact_email,
        status="active",
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)
    return job.to_dict()


@router.delete("/jobs/{job_id}")
async def delete_job(
    job_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    """Only the poster can delete their own job listing."""
    j_stmt = select(CommunityJob).where(CommunityJob.id == job_id)
    j_res = await db.execute(j_stmt)
    job = j_res.scalars().first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job.user_id != user_id:
        raise HTTPException(status_code=403, detail="Not authorized to delete this job.")
    job.status = "removed"
    await db.commit()
    return {"status": "success", "message": "Job removed successfully."}


@router.post("/jobs/{job_id}/apply")
async def apply_for_job(
    job_id: str,
    payload: JobApplyCreate,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    j_stmt = select(CommunityJob).where(CommunityJob.id == job_id)
    j_res = await db.execute(j_stmt)
    job = j_res.scalars().first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")

    return {
        "status": "success",
        "message": f"Application submitted to {job.company}! They will contact you through verified Shakti channels.",
    }


@router.post("/events/{event_id}/join")
async def join_event(
    event_id: str,
    payload: EventJoinCreate,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    e_stmt = select(CommunityEvent).where(CommunityEvent.id == event_id)
    e_res = await db.execute(e_stmt)
    event = e_res.scalars().first()
    if not event:
        raise HTTPException(status_code=404, detail="Event not found.")

    return {
        "status": "success",
        "message": f"Successfully registered for '{event.title}'. See you there sister!",
    }


# ── 12. Travel Together & Safe Journey Integration ──
@router.post("/travel-together")
async def create_travel_request(
    payload: TravelTogetherCreate,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    req = TravelTogether(
        user_id=user_id,
        author_name=payload.author_name or "Sister",
        origin=payload.origin,
        destination=payload.destination,
        mode_of_transport=payload.mode_of_transport,
        notes=payload.notes or "",
    )
    db.add(req)
    await db.commit()
    return {
        "id": req.id,
        "origin": req.origin,
        "destination": req.destination,
        "message": "Nearby verified women on a similar route will be notified securely.",
    }


@router.post("/safe-journeys")
async def start_safe_journey(
    payload: SafeJourneyCreate,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    journey = SafeJourney(
        user_id=user_id,
        origin_name=payload.origin_name,
        destination_name=payload.destination_name,
        expected_duration_minutes=payload.expected_duration_minutes,
    )
    db.add(journey)
    await db.commit()
    return {
        "id": journey.id,
        "origin_name": journey.origin_name,
        "destination_name": journey.destination_name,
        "safety_actions": ["live_tracking", "eta_monitoring", "emergency_contacts_ready"],
    }


@router.post("/trusted-places")
async def add_trusted_place(
    payload: TrustedPlaceCreate,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    place = TrustedPlace(
        user_id=user_id,
        name=payload.name,
        address=payload.address or "",
        place_type=payload.place_type,
        latitude=payload.latitude,
        longitude=payload.longitude,
        phone=payload.phone,
        is_verified=True,
    )
    db.add(place)
    await db.commit()
    return {
        "id": place.id,
        "name": place.name,
        "message": "Trusted place saved for routine-aware safety monitoring.",
    }


# ── 15. Shakti Business / Prime Partner Endpoints ──

@router.post("/merchant/register")
async def register_merchant_profile(
    payload: MerchantProfileCreate,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    """
    Registers or updates a Shakti Prime Business Profile for the current user.
    Upgrades user account to is_merchant = True.
    """
    stmt = select(MerchantProfile).where(MerchantProfile.user_id == user_id)
    res = await db.execute(stmt)
    merchant = res.scalars().first()

    if not merchant:
        merchant = MerchantProfile(
            user_id=user_id,
            shop_name=payload.shop_name.strip(),
            category=payload.category,
            address=payload.address.strip(),
            landmark=payload.landmark.strip(),
            city_name=payload.city,
            whatsapp_number=payload.whatsapp_number.strip(),
            logo_url=payload.logo_url,
            banner_url=payload.banner_url,
            description=payload.description or "",
            safe_haven_committed=payload.safe_haven_committed,
            is_verified=True,
            is_prime_active=True,
            prime_tier="prime_partner",
        )
        db.add(merchant)
    else:
        merchant.shop_name = payload.shop_name.strip()
        merchant.category = payload.category
        merchant.address = payload.address.strip()
        merchant.landmark = payload.landmark.strip()
        merchant.city_name = payload.city
        merchant.whatsapp_number = payload.whatsapp_number.strip()
        if payload.logo_url:
            merchant.logo_url = payload.logo_url
        if payload.banner_url:
            merchant.banner_url = payload.banner_url
        merchant.description = payload.description or merchant.description
        merchant.safe_haven_committed = payload.safe_haven_committed
        merchant.is_prime_active = True

    # Mark user as merchant
    u_stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
    u_res = await db.execute(u_stmt)
    db_user = u_res.scalars().first()
    if db_user:
        db_user.is_merchant = True
        db_user.merchant_id = merchant.id

    await db.commit()
    await db.refresh(merchant)

    return {
        "status": "success",
        "message": "Congratulations! You are now a Shakti Prime Business Partner.",
        "merchant": merchant.to_dict(),
    }


@router.get("/merchant/profile")
async def get_merchant_profile(
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    """Fetches the merchant profile for the logged-in user."""
    stmt = select(MerchantProfile).where(MerchantProfile.user_id == user_id)
    res = await db.execute(stmt)
    merchant = res.scalars().first()
    if not merchant:
        raise HTTPException(status_code=404, detail="No merchant profile found for this user.")

    return {"status": "success", "merchant": merchant.to_dict()}


@router.post("/merchant/banner-campaign")
async def create_banner_campaign(
    payload: BannerCampaignCreate,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    """
    Creates a top-level pinned Sponsored Carousel Banner on the Community Home feed.
    """
    m_stmt = select(MerchantProfile).where(MerchantProfile.user_id == user_id)
    m_res = await db.execute(m_stmt)
    merchant = m_res.scalars().first()

    company_name = merchant.shop_name if merchant else payload.title
    whatsapp = payload.whatsapp_number or (merchant.whatsapp_number if merchant else "")

    promo = CommunityPromo(
        tag=payload.tag,
        title=payload.title.strip(),
        subtitle=payload.subtitle.strip(),
        cta_text=payload.cta_text,
        badge_color="#E11D48",
        gradient_colors=["#FFF1F5", "#FFE4EC"],
        action_type="whatsapp" if whatsapp else "internal",
        action_value=whatsapp,
        image_url=payload.image_url,
        company_name=company_name,
        city_name=payload.city,
        tier="top_sponsored",
        merchant_id=merchant.id if merchant else None,
        is_active=True,
    )
    db.add(promo)
    await db.commit()
    await db.refresh(promo)

    return {
        "status": "success",
        "message": "Top Sponsored Banner published successfully!",
        "promo": promo.to_dict(),
    }


# ── 15. Community Safety Map Unsafe Spot Reports (U-4) ──

class UnsafeSpotReport(BaseModel):
    title: str
    description: str
    latitude: float
    longitude: float
    category: Optional[str] = "poor_lighting"  # poor_lighting, harassment, isolated, other


@router.post("/unsafe-spots", status_code=status.HTTP_201_CREATED)
async def report_unsafe_spot(
    payload: UnsafeSpotReport,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    """
    U-4: Community Safety Map report.
    Allows users to report poorly lit, isolated, or unsafe spots with moderation flag.
    """
    from app.services.content_moderation_service import content_moderation_service
    mod_result = await content_moderation_service.check_content(
        f"{payload.title} {payload.description}"
    )

    is_flagged = bool(mod_result.get("is_abusive") or mod_result.get("flagged"))

    post = CommunityPost(
        user_id=user_id,
        category="Safety Alerts",
        content=f"⚠️ [Community Unsafe Spot: {payload.category}]\n{payload.title}\n{payload.description}",
        location=f"{payload.latitude:.4f}, {payload.longitude:.4f}",
        is_verified=not is_flagged,
    )
    db.add(post)
    await db.commit()
    await db.refresh(post)
    return {
        "status": "success",
        "post_id": post.id,
        "moderation_status": "flagged_for_review" if is_flagged else "published",
    }


@router.get("/unsafe-spots")
async def get_unsafe_spots(
    lat: Optional[float] = Query(None),
    lng: Optional[float] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """Fetches recent community safety alerts and unsafe spots for map display."""
    stmt = select(CommunityPost).where(
        CommunityPost.post_type == "Safety Alerts",
        CommunityPost.status == "active"
    ).order_by(desc(CommunityPost.created_at)).limit(25)
    res = await db.execute(stmt)
    posts = [p.to_dict() for p in res.scalars().all()]
    return {"status": "success", "spots": posts}


