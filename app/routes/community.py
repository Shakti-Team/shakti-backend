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


def _serialize_doc(doc):
    doc["id"] = str(doc.pop("_id", doc.get("id", uuid.uuid4())))
    if isinstance(doc.get("created_at"), datetime):
        doc["created_at"] = _iso(doc["created_at"])
    return doc


@router.get("/home")
async def get_community_home(
    user_id: str = Query(default="flutter_user"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=10, ge=1, le=30),
    db=Depends(get_database),
):
    if db is None:
        return _seed_payload()

    skip = (page - 1) * limit
    cursor = db.community_posts.find({}).sort("created_at", -1).skip(skip).limit(limit)
    posts = [_serialize_doc(doc) async for doc in cursor]
    payload = _seed_payload()
    payload["posts"] = posts or payload["posts"]
    payload["user"]["id"] = user_id
    return payload


@router.post("/posts")
async def create_post(payload: CommunityPostCreate, db=Depends(get_database)):
    post = {
        "author": {
            "name": "Anonymous" if payload.anonymous else payload.author_name,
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
        "created_at": datetime.utcnow(),
    }
    if db is None:
        return {"id": str(uuid.uuid4()), **post, "created_at": _iso(post["created_at"])}
    result = await db.community_posts.insert_one(post)
    post["id"] = str(result.inserted_id)
    post["created_at"] = _iso(post["created_at"])
    return post


@router.post("/travel-together")
async def create_travel_request(payload: TravelTogetherCreate, db=Depends(get_database)):
    doc = payload.dict()
    doc.update({"status": "open", "created_at": datetime.utcnow()})
    if db is not None:
        result = await db.travel_together.insert_one(doc)
        doc["id"] = str(result.inserted_id)
    else:
        doc["id"] = str(uuid.uuid4())
    doc["message"] = "Nearby verified women on a similar route will be notified."
    return doc


@router.post("/safe-journeys")
async def start_safe_journey(payload: SafeJourneyCreate, db=Depends(get_database)):
    doc = payload.dict()
    doc.update({"status": "active", "created_at": datetime.utcnow()})
    if db is not None:
        result = await db.safe_journeys.insert_one(doc)
        doc["id"] = str(result.inserted_id)
    else:
        doc["id"] = str(uuid.uuid4())
    doc["safety_actions"] = ["live_tracking", "eta_monitoring", "emergency_contacts_ready"]
    return doc


@router.post("/trusted-places")
async def add_trusted_place(payload: TrustedPlaceCreate, db=Depends(get_database)):
    doc = payload.dict()
    doc.update({"privacy": "approximate_location_only", "created_at": datetime.utcnow()})
    if db is not None:
        result = await db.trusted_places.insert_one(doc)
        doc["id"] = str(result.inserted_id)
    else:
        doc["id"] = str(uuid.uuid4())
    doc["message"] = "Trusted place saved. Shakti can use it for routine-aware safety check-ins."
    return doc


@router.post("/help-requests")
async def create_help_request(payload: HelpRequestCreate, db=Depends(get_database)):
    doc = payload.dict()
    doc.update({"status": "open", "created_at": datetime.utcnow()})
    if db is not None:
        result = await db.help_requests.insert_one(doc)
        doc["id"] = str(result.inserted_id)
    else:
        doc["id"] = str(uuid.uuid4())
    return doc


@router.post("/marketplace")
async def create_marketplace_listing(payload: MarketplaceListingCreate, db=Depends(get_database)):
    doc = payload.dict()
    doc.update({"verified_women_only": True, "created_at": datetime.utcnow()})
    if db is not None:
        result = await db.marketplace_listings.insert_one(doc)
        doc["id"] = str(result.inserted_id)
    else:
        doc["id"] = str(uuid.uuid4())
    return doc
