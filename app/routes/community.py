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

def _seed_promos():
    return [
        {
            "id": "promo-1",
            "tag": "SHAKTI SPOTLIGHT",
            "title": "Free Self-Defense Workshop 🥋",
            "subtitle": "Join this Sunday at SGGS Auditorium. Certified female instructors.",
            "cta_text": "Register Now",
            "badge_color": "#E94E77",
            "gradient_colors": ["#FFF1F5", "#FFE4EC"],
            "action_type": "event",
            "action_value": "self_defense_workshop",
        },
        {
            "id": "promo-2",
            "tag": "LOCAL ENTREPRENEUR",
            "title": "Pooja's Boutique & Design Studio ✨",
            "subtitle": "Women-led bespoke tailoring & festive collections in Shivaji Nagar.",
            "cta_text": "View Studio",
            "badge_color": "#7C3AED",
            "gradient_colors": ["#F5F3FF", "#EDE9FE"],
            "action_type": "profile",
            "action_value": "pooja_boutique",
        },
        {
            "id": "promo-3",
            "tag": "SHAKTI SHIELD",
            "title": "Activate 24/7 Live Guardian ETA 🛡️",
            "subtitle": "Share real-time encrypted journey tracking directly with family.",
            "cta_text": "Set Route",
            "badge_color": "#0EA5A4",
            "gradient_colors": ["#F0FDFA", "#CCFBF1"],
            "action_type": "safe_journey",
            "action_value": "safe_journey",
        },
    ]

def _seed_posts(city: str = "Nanded"):
    now = datetime.utcnow()
    return [
        {
            "id": "post-gig-1",
            "author": {"name": "Sneha Kulkarni", "verified": True, "approximate_area": "Vishnupuri", "avatar": ""},
            "city": city,
            "category": "Gigs & Jobs",
            "duration_hours": 48,
            "content": "Looking for a female Graphic Designer for our college fest marketing brochures (2-day gig, paid). Remote or on-campus!",
            "image_urls": [],
            "likes": 28,
            "comments": 9,
            "saved": False,
            "visibility": "public",
            "anonymous": False,
            "created_at": _iso(now - timedelta(minutes=45)),
        },
        {
            "id": "post-safety-1",
            "author": {"name": "Nisha Patil", "verified": True, "approximate_area": "Shivaji Nagar", "avatar": ""},
            "city": city,
            "category": "Safety Alerts",
            "duration_hours": 12,
            "content": "⚠️ Canal road streetlights are off tonight. Recommended to take the Main Road route after 8 PM for safety.",
            "image_urls": [],
            "likes": 87,
            "comments": 15,
            "saved": True,
            "visibility": "public",
            "anonymous": False,
            "created_at": _iso(now - timedelta(hours=2, minutes=10)),
        },
        {
            "id": "post-advice-1",
            "author": {"name": "Anonymous Sister", "verified": True, "approximate_area": city, "avatar": ""},
            "city": city,
            "category": "Legal & Advice",
            "duration_hours": 72,
            "content": "Need recommendation for a trusted female lawyer or legal counselor in Nanded for tenancy/hostel deposit dispute.",
            "image_urls": [],
            "likes": 34,
            "comments": 12,
            "saved": False,
            "visibility": "public",
            "anonymous": True,
            "created_at": _iso(now - timedelta(hours=5)),
        },
        {
            "id": "post-event-1",
            "author": {"name": "Meera Joshi", "verified": True, "approximate_area": "V.M. Road", "avatar": ""},
            "city": city,
            "category": "Events",
            "duration_hours": 24,
            "content": "Join our Weekend Women Coders Meetup at SGGS Incubation Center this Saturday 11 AM! Free passes for students.",
            "image_urls": [],
            "likes": 65,
            "comments": 21,
            "saved": False,
            "visibility": "public",
            "anonymous": False,
            "created_at": _iso(now - timedelta(hours=9)),
        }
    ]

def _seed_payload(city: str = "Nanded"):
    return {
        "user": {
            "name": "Priya",
            "city": city,
            "weather": "29 C, clear",
            "verification_status": "Phone & ID Verified",
            "safety_status": "Protected",
            "community_points": 1280,
        },
        "promos": _seed_promos(),
        "quick_actions": [
            "Emergency SOS", "Safe Journey", "Campus Circle", "Gigs & Jobs",
        ],
        "categories": ["All", "Gigs & Jobs", "Legal & Advice", "Safety Alerts", "Events"],
        "posts": _seed_posts(city),
        "jobs": [
            {
                "title": "Junior Flutter Developer",
                "company": "TechSakhi Labs",
                "salary": "₹15k - ₹25k / mo",
                "distance": "Vishnupuri, Nanded",
                "category": "Tech & Engineering",
            },
            {
                "title": "Content & Community Lead",
                "company": "WomenEmpower NGO",
                "salary": "₹12k - ₹18k / mo",
                "distance": "Station Road, Nanded",
                "category": "Creative & Media",
            },
        ],
        "events": [
            {
                "title": "Women in Tech Hackathon",
                "date": "This Saturday",
                "time": "10:00 AM",
                "location": "SGGS Campus, Nanded",
                "organizer": "Shakti Community",
            },
            {
                "title": "Safe Streets Walk & Audit",
                "date": "Sunday Evening",
                "time": "5:30 PM",
                "location": "Shivaji Nagar Ground",
                "organizer": "Nanded Sisters Club",
            },
        ],
        "trusted_places": [
            {
                "name": "SGGS College of Engg & Tech",
                "area": "Vishnupuri, Nanded",
                "routine": "Mon - Fri • 9:00 AM - 5:30 PM",
            }
        ],
        "city_insights": {
            "safe_areas": 12,
            "unsafe_reports": 1,
            "active_discussions": 28,
            "verified_members": 340,
        },
    }

@router.get("/home")
async def get_community_home(
    user_id: str = Query(default="flutter_user"),
    city: str = Query(default="Nanded"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=10, ge=1, le=30),
    db: AsyncSession = Depends(get_db),
):
    offset = (page - 1) * limit
    stmt = select(CommunityPost).order_by(desc(CommunityPost.created_at)).offset(offset).limit(limit)
    res = await db.execute(stmt)
    posts_db = res.scalars().all()

    payload = _seed_payload(city)
    if posts_db:
        payload["posts"] = [
            {
                "id": p.id,
                "author": {"name": p.author_name, "verified": True, "avatar": p.author_avatar or "", "approximate_area": getattr(p, "approximate_area", city)},
                "city": city,
                "category": p.post_type or "Gigs & Jobs",
                "duration_hours": getattr(p, "duration_hours", 24),
                "content": p.content,
                "likes": p.likes,
                "comments": p.comments_count,
                "saved": False,
                "anonymous": p.author_name == "Anonymous",
                "created_at": p.created_at.isoformat() if p.created_at else _iso(datetime.utcnow()),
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
        "author": {"name": author_name, "verified": True, "approximate_area": payload.approximate_area, "avatar": ""},
        "city": payload.city,
        "category": payload.category,
        "duration_hours": payload.duration_hours,
        "content": payload.content,
        "likes": 0,
        "comments": 0,
        "saved": False,
        "anonymous": payload.anonymous,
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
