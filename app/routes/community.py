import uuid
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, Query

from app.database import get_database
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
            "author": {
                "name": "Aarohi Sharma",
                "verified": True,
                "approximate_area": "Vishnupuri",
            },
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
            "author": {
                "name": "Nisha Patil",
                "verified": True,
                "approximate_area": "Shivaji Nagar",
            },
            "category": "Safety",
            "content": "Canal road ke paas two streetlights off hain. I marked it as a local safety update, avoid the shortcut after 8 PM.",
            "image_urls": [],
            "likes": 87,
            "comments": 15,
            "saved": True,
            "visibility": "public",
            "anonymous": False,
            "created_at": _iso(now - timedelta(hours=1, minutes=12)),
        },
        {
            "id": "seed-job-1",
            "author": {
                "name": "Women Founders Hub",
                "verified": True,
                "approximate_area": "City Center",
            },
            "category": "Jobs",
            "content": "Verified employer hiring two part-time front desk interns. Evening shift, safe commute support available.",
            "image_urls": [],
            "likes": 31,
            "comments": 11,
            "saved": False,
            "visibility": "public",
            "anonymous": False,
            "created_at": _iso(now - timedelta(hours=3)),
        },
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
            "Emergency SOS",
            "Safe Journey",
            "Travel Together",
            "Nearby Women",
            "Community Feed",
            "Jobs",
            "Events",
            "Marketplace",
            "Help Requests",
            "AI Assistant",
        ],
        "posts": _seed_posts(),
        "nearby_women": [
            {
                "name": "Sana",
                "distance": "650 m away",
                "interests": ["Coding", "Yoga"],
                "mutual_groups": 2,
                "verification_status": "ID verified",
            },
            {
                "name": "Meera",
                "distance": "1.2 km away",
                "interests": ["Career", "Books"],
                "mutual_events": 1,
                "verification_status": "Phone verified",
            },
        ],
        "jobs": [
            {
                "title": "Remote Customer Support",
                "company": "Verified Business",
                "salary": "INR 18k - INR 24k",
                "distance": "Remote",
                "category": "Work From Home",
            },
            {
                "title": "Teaching Assistant",
                "company": "City Learning Center",
                "salary": "INR 10k - INR 15k",
                "distance": "2.4 km",
                "category": "Teaching",
            },
        ],
        "events": [
            {
                "title": "Self Defence Workshop",
                "date": "Today",
                "time": "6:00 PM",
                "location": "City Sports Complex",
                "organizer": "Shakti Volunteers",
            },
            {
                "title": "Women in Tech Meetup",
                "date": "Tomorrow",
                "time": "11:00 AM",
                "location": "Innovation Hub",
                "organizer": "Women Founders Hub",
            },
        ],
        "trusted_places": [
            {
                "name": "SGGS College",
                "type": "college",
                "area": "Vishnupuri",
                "routine": "Mon-Fri, 9 AM to 5 PM",
            }
        ],
        "city_insights": {
            "safe_areas": 18,
            "unsafe_reports": 4,
            "events_today": 7,
            "jobs_posted": 12,
            "travel_requests": 23,
            "help_requests": 3,
            "emergency_alerts": 1,
        },
    }


import json
def _serialize_doc(doc):
    doc["id"] = str(doc.get("id") or uuid.uuid4())
    if isinstance(doc.get("created_at"), datetime):
        doc["created_at"] = _iso(doc["created_at"])
    author_name = doc.get("author_name", "Priya")
    author_verified = doc.get("author_verified", True)
    approximate_area = doc.get("approximate_area", "")
    image_urls = doc.get("image_urls", [])
    if isinstance(image_urls, str):
        try:
            image_urls = json.loads(image_urls)
        except Exception:
            image_urls = []
    return {
        "id": doc["id"],
        "author": {
            "name": author_name,
            "verified": author_verified,
            "approximate_area": approximate_area,
        },
        "category": doc.get("category", "General"),
        "content": doc.get("content", ""),
        "image_urls": image_urls,
        "likes": doc.get("likes", 0),
        "comments": doc.get("comments", 0),
        "saved": doc.get("saved", False),
        "visibility": doc.get("visibility", "public"),
        "anonymous": doc.get("anonymous", False),
        "created_at": doc["created_at"],
    }


@router.get("/home")
async def get_community_home(
    user_id: str = Query(default="flutter_user"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=10, ge=1, le=30),
    db=Depends(get_database),
):
    if db is None:
        return _seed_payload()

    from app.database import fetch_all
    skip = (page - 1) * limit
    rows = await fetch_all(
        "SELECT * FROM community_posts ORDER BY created_at DESC OFFSET $1 LIMIT $2",
        skip, limit
    )
    posts = [_serialize_doc(doc) for doc in rows]
    payload = _seed_payload()
    payload["posts"] = posts or payload["posts"]
    payload["user"]["id"] = user_id
    return payload


@router.post("/posts")
async def create_post(payload: CommunityPostCreate, db=Depends(get_database)):
    post_id = str(uuid.uuid4())
    author_name = "Anonymous" if payload.anonymous else payload.author_name
    now = datetime.utcnow()
    image_urls_json = json.dumps(payload.image_urls)

    if db is not None:
        from app.database import execute
        await execute(
            """INSERT INTO community_posts (id, author_name, author_verified, approximate_area, category, content, image_urls, likes, comments, saved, visibility, anonymous, created_at)
               VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb, 0, 0, FALSE, $8, $9, $10)""",
            post_id, author_name, True, payload.approximate_area, payload.category, payload.content, image_urls_json, payload.visibility, payload.anonymous, now
        )

    return {
        "id": post_id,
        "author": {
            "name": author_name,
            "verified": True,
            "approximate_area": payload.approximate_area,
        },
        "category": payload.category,
        "content": payload.content,
        "image_urls": payload.image_urls,
        "likes": 0,
        "comments": 0,
        "saved": False,
        "visibility": payload.visibility,
        "anonymous": payload.anonymous,
        "created_at": _iso(now),
    }


@router.post("/travel-together")
async def create_travel_request(payload: TravelTogetherCreate, db=Depends(get_database)):
    doc = payload.dict()
    now = datetime.utcnow()
    doc_id = str(uuid.uuid4())
    doc.update({"id": doc_id, "status": "open", "created_at": now})

    if db is not None:
        from app.database import execute
        await execute(
            """INSERT INTO travel_together (id, user_id, starting_location, destination, departure_time, expected_arrival, transport_type, seats_available, visibility, status, created_at)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)""",
            doc_id, payload.user_id, payload.starting_location, payload.destination, payload.departure_time, payload.expected_arrival, payload.transport_type, payload.seats_available, payload.visibility, "open", now
        )

    doc["created_at"] = _iso(now)
    doc["departure_time"] = _iso(payload.departure_time)
    doc["expected_arrival"] = _iso(payload.expected_arrival)
    doc["message"] = "Nearby verified women on a similar route will be notified."
    return doc


@router.post("/safe-journeys")
async def start_safe_journey(payload: SafeJourneyCreate, db=Depends(get_database)):
    doc = payload.dict()
    now = datetime.utcnow()
    doc_id = str(uuid.uuid4())
    doc.update({"id": doc_id, "status": "active", "created_at": now})

    if db is not None:
        from app.database import execute
        await execute(
            """INSERT INTO safe_journeys (id, user_id, starting_location, destination, start_time, expected_arrival, trusted_contacts, status, created_at)
               VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb, $8, $9)""",
            doc_id, payload.user_id, payload.starting_location, payload.destination, payload.start_time, payload.expected_arrival, json.dumps(payload.trusted_contacts), "active", now
        )

    doc["created_at"] = _iso(now)
    doc["start_time"] = _iso(payload.start_time)
    doc["expected_arrival"] = _iso(payload.expected_arrival)
    doc["safety_actions"] = ["live_tracking", "eta_monitoring", "emergency_contacts_ready"]
    return doc


@router.post("/trusted-places")
async def add_trusted_place(payload: TrustedPlaceCreate, db=Depends(get_database)):
    doc = payload.dict()
    now = datetime.utcnow()
    doc_id = str(uuid.uuid4())
    doc.update({"id": doc_id, "privacy": "approximate_location_only", "created_at": now})

    if db is not None:
        from app.database import execute
        await execute(
            """INSERT INTO trusted_places (id, user_id, name, place_type, approximate_area, usual_days, arrival_window, departure_window, notify_circle_ids, privacy, created_at)
               VALUES ($1, $2, $3, $4, $5, $6::jsonb, $7, $8, $9::jsonb, $10, $11)""",
            doc_id, payload.user_id, payload.name, payload.place_type, payload.approximate_area, json.dumps(payload.usual_days), payload.arrival_window, payload.departure_window, json.dumps(payload.notify_circle_ids), "approximate_location_only", now
        )

    doc["created_at"] = _iso(now)
    doc["message"] = "Trusted place saved. Shakti can use it for routine-aware safety check-ins."
    return doc


@router.post("/help-requests")
async def create_help_request(payload: HelpRequestCreate, db=Depends(get_database)):
    doc = payload.dict()
    now = datetime.utcnow()
    doc_id = str(uuid.uuid4())
    doc.update({"id": doc_id, "status": "open", "created_at": now})

    if db is not None:
        from app.database import execute
        await execute(
            """INSERT INTO help_requests (id, user_id, need_type, approximate_area, description, urgency, status, created_at)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8)""",
            doc_id, payload.user_id, payload.need_type, payload.approximate_area, payload.description, payload.urgency, "open", now
        )

    doc["created_at"] = _iso(now)
    return doc


@router.post("/marketplace")
async def create_marketplace_listing(payload: MarketplaceListingCreate, db=Depends(get_database)):
    doc = payload.dict()
    now = datetime.utcnow()
    doc_id = str(uuid.uuid4())
    doc.update({"id": doc_id, "verified_women_only": True, "created_at": now})

    if db is not None:
        from app.database import execute
        await execute(
            """INSERT INTO marketplace_listings (id, user_id, title, category, price, approximate_area, listing_type, verified_women_only, created_at)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)""",
            doc_id, payload.user_id, payload.title, payload.category, payload.price, payload.approximate_area, payload.listing_type, True, now
        )

    doc["created_at"] = _iso(now)
    return doc
