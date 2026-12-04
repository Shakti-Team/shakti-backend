from datetime import datetime
from typing import List, Literal, Optional, Any, Dict
from pydantic import BaseModel, Field


class CommunityAuthor(BaseModel):
    name: str
    avatar: Optional[str] = None
    role: Optional[str] = "Sister"
    verified: bool = True
    approximate_area: str = "Nearby"


class PromoBannerResponse(BaseModel):
    id: str
    tag: str
    title: str
    subtitle: str
    cta_text: str
    badge_color: str = "#E11D48"
    gradient_colors: List[str] = Field(default_factory=lambda: ["#FFF1F5", "#FFE4EC"])
    action_type: str = "internal"
    action_value: str = ""
    image_url: Optional[str] = None
    company_name: Optional[str] = None


class CommunityPostCreate(BaseModel):
    user_id: Optional[str] = None
    author_name: Optional[str] = "Sister"
    approximate_area: Optional[str] = "Nearby"
    city: str = "Nanded"
    city_id: Optional[str] = None
    category: str = "Safe Spots & Cafes"
    duration_hours: int = 24
    content: str
    image_url: Optional[str] = None
    image_urls: List[str] = Field(default_factory=list)
    tags: List[str] = Field(default_factory=list)
    visibility: Literal["public", "friends_only", "trusted_circle"] = "public"
    anonymous: bool = False
    is_business_post: bool = False
    original_price: Optional[float] = None
    offer_price: Optional[float] = None
    deal_valid_until: Optional[str] = None
    whatsapp_cta: Optional[str] = None
    device_id: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None


class CommunityPostUpdate(BaseModel):
    content: Optional[str] = None
    category: Optional[str] = None
    approximate_area: Optional[str] = None
    is_business_post: Optional[bool] = None
    original_price: Optional[float] = None
    offer_price: Optional[float] = None
    whatsapp_cta: Optional[str] = None


class MerchantProfileCreate(BaseModel):
    shop_name: str
    category: str
    address: str = ""
    landmark: str = ""
    city: str = "Nanded"
    whatsapp_number: str
    logo_url: Optional[str] = None
    banner_url: Optional[str] = None
    description: Optional[str] = ""
    safe_haven_committed: bool = True


class BannerCampaignCreate(BaseModel):
    title: str
    subtitle: str = ""
    tag: str = "SPONSORED SPOTLIGHT"
    image_url: str
    whatsapp_number: Optional[str] = None
    cta_text: str = "Order on WhatsApp"
    duration_days: int = 7
    city: str = "Nanded"


class CommunityCommentCreate(BaseModel):
    content: str
    parent_comment_id: Optional[str] = None
    device_id: Optional[str] = None
    anonymous: bool = False


class PostReportCreate(BaseModel):
    reason: str = "inappropriate_content"
    notes: Optional[str] = ""


class CommentReportCreate(BaseModel):
    reason: str = "inappropriate_content"


class BlockUserCreate(BaseModel):
    blocked_user_id: str


class TravelTogetherCreate(BaseModel):
    author_name: Optional[str] = "Sister"
    origin: str
    destination: str
    mode_of_transport: str = "Cab"
    notes: Optional[str] = ""


class SafeJourneyCreate(BaseModel):
    origin_name: str
    destination_name: str
    expected_duration_minutes: int = 30


class TrustedPlaceCreate(BaseModel):
    name: str
    address: Optional[str] = ""
    place_type: str = "safe_haven"
    latitude: float
    longitude: float
    phone: Optional[str] = None


class HelpRequestCreate(BaseModel):
    title: str
    description: str
    category: str = "emergency"
    latitude: Optional[float] = None
    longitude: Optional[float] = None


class MarketplaceListingCreate(BaseModel):
    title: str
    description: str
    price: float = 0.0
    category: str = "safety_gear"
    image_url: Optional[str] = None
    contact_phone: Optional[str] = None


class JobApplyCreate(BaseModel):
    message: Optional[str] = "I am interested in this role"
    resume_url: Optional[str] = None


class EventJoinCreate(BaseModel):
    notes: Optional[str] = None


class JobCreate(BaseModel):
    title: str
    company: str
    salary: Optional[str] = "Negotiable"
    location: str = ""
    description: Optional[str] = ""
    city_name: str = "Nanded"
    category: str = "Gigs & Jobs"
    apply_url: Optional[str] = None
    contact_email: Optional[str] = None
