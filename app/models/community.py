from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field


class CommunityAuthor(BaseModel):
    name: str
    avatar: Optional[str] = None
    verified: bool = True
    approximate_area: str


class PromoBannerResponse(BaseModel):
    id: str
    tag: str
    title: str
    subtitle: str
    cta_text: str
    badge_color: str = "#E94E77"
    gradient_colors: List[str] = Field(default_factory=lambda: ["#FFF1F5", "#FFE4EC"])
    action_type: str = "internal"
    action_value: str = ""


class CommunityPostCreate(BaseModel):
    user_id: str = "community_user"
    author_name: str = "Priya"
    approximate_area: str = "Nanded"
    city: str = "Nanded"
    category: str = "Gigs"
    duration_hours: int = 24
    content: str
    image_urls: List[str] = Field(default_factory=list)
    visibility: Literal["public", "friends_only", "trusted_circle"] = "public"
    anonymous: bool = False


class CommunityPostResponse(BaseModel):
    id: str
    author: CommunityAuthor
    city: str = "Nanded"
    category: str
    duration_hours: int = 24
    content: str
    image_urls: List[str] = Field(default_factory=list)
    likes: int = 0
    comments: int = 0
    saved: bool = False
    visibility: str = "public"
    anonymous: bool = False
    created_at: datetime


class TravelTogetherCreate(BaseModel):
    user_id: str
    starting_location: str
    destination: str
    departure_time: datetime
    expected_arrival: datetime
    transport_type: Literal["auto", "bus", "train", "metro", "walking", "private_vehicle"]
    seats_available: Optional[int] = None
    visibility: Literal["public", "friends_only", "trusted_circle"] = "trusted_circle"


class SafeJourneyCreate(BaseModel):
    user_id: str
    starting_location: str
    destination: str
    start_time: datetime = Field(default_factory=datetime.utcnow)
    expected_arrival: datetime
    trusted_contacts: List[str] = Field(default_factory=list)


class TrustedPlaceCreate(BaseModel):
    user_id: str
    name: str
    place_type: Literal["college", "office", "home", "gym", "hostel", "other"] = "college"
    approximate_area: str
    usual_days: List[str] = Field(default_factory=list)
    arrival_window: Optional[str] = None
    departure_window: Optional[str] = None
    notify_circle_ids: List[str] = Field(default_factory=list)


class HelpRequestCreate(BaseModel):
    user_id: str
    need_type: str
    approximate_area: str
    description: str
    urgency: Literal["low", "normal", "urgent"] = "normal"


class MarketplaceListingCreate(BaseModel):
    user_id: str
    title: str
    category: str
    price: Optional[str] = None
    approximate_area: str
    listing_type: Literal["sell", "rent", "exchange", "wishlist"] = "sell"

