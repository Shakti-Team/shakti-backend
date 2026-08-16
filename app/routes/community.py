"""
Community Routes (PostgreSQL)
"""
import uuid
from datetime import datetime, timedelta
from typing import Optional
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc

from app.database import get_db
from app.models.sql_models import (
    CommunityPost,
    TravelTogether,
    SafeJourney,
    TrustedPlace,
    HelpRequest,
    MarketplaceListing
)
from app.models.community import (
    CommunityPostCreate,
    HelpRequestCreate,
    MarketplaceListingCreate,
    SafeJourneyCreate,
    TravelTogetherCreate,
    TrustedPlaceCreate,
)

router = APIRouter(prefix="/api/community", tags=["Community"])

def _iso(dt: datetime) -> str:
    return dt.isoformat()

def _seed_posts():
    now = datetime.utcnow()
    return [
        {
            "id": "seed-travel-1",
            "author": {"name": "Aarohi Sharma", "verified": True, "approximate_area": "Vishnupuri"},
            "category": "Travel",
            "content": "Metro station se SGGS college side ja rahi hu at 5:30 PM. Same route ho to Travel Together request join kar sakti ho.",
            "image_urls": [],
            "likes": 42,
            "comments": 8,
            "saved": False,
            "visibility": "public",
            "anonymous": False,
            "created_at": _iso(now - timedelta(minutes=18)),
        },
        {
            "id": "seed-safety-1",
            "author": {"name": "Nisha Patil", "verified": True, "approximate_area": "Shivaji Nagar"},
            "category": "Safety",
            "content": "Canal road ke paas two streetlights off hain. I marked it as a local safety update, avoid the shortcut after 8 PM.",
            "image_urls": [],
            "likes": 87,
            "comments": 15,
            "saved": True,
            "visibility": "public",
            "anonymous": False,
            "created_at": _iso(now - timedelta(hours=1, minutes=12)),
        }
    ]

def _seed_payload():
    return {
        "user": {
            "name": "Priya",
            "city": "Nanded",
            "weather": "29 C, clear",
            "verification_status": "Phone verified",
            "safety_status": "Protected",
            "community_points": 1280,
        },
        "quick_actions": [
            "Emergency SOS", "Safe Journey", "Travel Together", "Nearby Women",
            "Community Feed", "Jobs", "Events", "Marketplace", "Help Requests",
        ],
        "categories": ["All", "Safety", "Travel", "Jobs", "Help", "Health", "Events"],
        "posts": _seed_posts(),
    }

@router.get("/home")
async def get_community_home(
    user_id: str = Query(default="flutter_user"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=10, ge=1, le=30),
    db: AsyncSession = Depends(get_db),
):
    offset = (page - 1) * limit
    stmt = select(CommunityPost).order_by(desc(CommunityPost.created_at)).offset(offset).limit(limit)
    res = await db.execute(stmt)
    posts_db = res.scalars().all()

    payload = _seed_payload()
    if posts_db:
        payload["posts"] = [
            {
                "id": p.id,
                "author": {"name": p.author_name, "verified": True, "avatar": p.author_avatar},
                "category": p.post_type,
                "content": p.content,
                "likes": p.likes,
                "comments": p.comments_count,
                "created_at": p.created_at.isoformat() if p.created_at else None,
            }
            for p in posts_db
        ]
    payload["user"]["id"] = user_id
    return payload

@router.post("/posts")
async def create_post(payload: CommunityPostCreate, db: AsyncSession = Depends(get_db)):
    author_name = "Anonymous" if payload.anonymous else payload.author_name
    post = CommunityPost(
        user_id="community_user",
        author_name=author_name,
        content=payload.content,
        post_type=payload.category,
    )
    db.add(post)
    await db.commit()
    return {
        "id": post.id,
        "author": {"name": author_name, "verified": True, "approximate_area": payload.approximate_area},
        "category": payload.category,
        "content": payload.content,
        "created_at": post.created_at.isoformat() if post.created_at else _iso(datetime.utcnow()),
    }

@router.post("/travel-together")
async def create_travel_request(payload: TravelTogetherCreate, db: AsyncSession = Depends(get_db)):
    req = TravelTogether(
        user_id="community_user",
        author_name=payload.author_name,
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
        "message": "Nearby verified women on a similar route will be notified."
    }

@router.post("/safe-journeys")
async def start_safe_journey(payload: SafeJourneyCreate, db: AsyncSession = Depends(get_db)):
    journey = SafeJourney(
        user_id="community_user",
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
        "safety_actions": ["live_tracking", "eta_monitoring", "emergency_contacts_ready"]
    }

@router.post("/trusted-places")
async def add_trusted_place(payload: TrustedPlaceCreate, db: AsyncSession = Depends(get_db)):
    place = TrustedPlace(
        user_id="community_user",
        name=payload.name,
        address=payload.address,
        place_type=payload.place_type,
        latitude=payload.latitude,
        longitude=payload.longitude,
        phone=payload.phone,
    )
    db.add(place)
    await db.commit()
    return {
        "id": place.id,
        "name": place.name,
        "message": "Trusted place saved. Shakti can use it for routine-aware safety check-ins."
    }

@router.post("/help-requests")
async def create_help_request(payload: HelpRequestCreate, db: AsyncSession = Depends(get_db)):
    req = HelpRequest(
        user_id="community_user",
        title=payload.title,
        description=payload.description,
        category=payload.category,
        latitude=payload.latitude,
        longitude=payload.longitude,
    )
    db.add(req)
    await db.commit()
    return {"id": req.id, "title": req.title, "status": req.status}

@router.post("/marketplace")
async def create_marketplace_listing(payload: MarketplaceListingCreate, db: AsyncSession = Depends(get_db)):
    item = MarketplaceListing(
        user_id="community_user",
        title=payload.title,
        description=payload.description,
        price=payload.price,
        category=payload.category,
        image_url=payload.image_url,
        contact_phone=payload.contact_phone,
    )
    db.add(item)
    await db.commit()
    return {"id": item.id, "title": item.title, "status": item.status}
