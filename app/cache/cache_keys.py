"""
Deterministic Namespaced Cache Key Strategies for SHAKTI
Provides collision-free, sanitized, and predictable cache keys.
"""
import hashlib
from typing import Optional


class CacheKeys:
    """Centralized key generator adhering to namespaced naming conventions."""

    PREFIX = "shakti"

    @staticmethod
    def _normalize(val: Optional[str], default: str = "default") -> str:
        if not val or not str(val).strip():
            return default
        return str(val).strip().lower().replace(" ", "_").replace(":", "_")

    @classmethod
    def community_feed(
        cls,
        city: str = "all",
        category: str = "all",
        sort: str = "smart",
        page: int = 1,
        search: Optional[str] = None,
    ) -> str:
        """Cache key for public city community feed."""
        norm_city = cls._normalize(city, "all")
        norm_cat = cls._normalize(category, "all")
        norm_sort = cls._normalize(sort, "smart")
        if search and search.strip():
            search_hash = hashlib.md5(search.strip().lower().encode()).hexdigest()[:8]
            return f"{cls.PREFIX}:community:feed:{norm_city}:{norm_cat}:{norm_sort}:p{page}:q{search_hash}"
        return f"{cls.PREFIX}:community:feed:{norm_city}:{norm_cat}:{norm_sort}:p{page}"

    @classmethod
    def community_post(cls, post_id: str) -> str:
        """Cache key for single community post details."""
        return f"{cls.PREFIX}:community:post:{post_id}"

    @classmethod
    def community_categories(cls, city: str = "all") -> str:
        """Cache key for categories and city metadata."""
        norm_city = cls._normalize(city, "all")
        return f"{cls.PREFIX}:community:categories:{norm_city}"

    @classmethod
    def community_feed_pattern(cls, city: Optional[str] = None) -> str:
        """Pattern to invalidate community feeds across all pages/categories for a city or globally."""
        if city and city.strip() and city.lower() != "all":
            norm_city = cls._normalize(city)
            return f"{cls.PREFIX}:community:feed:{norm_city}:*"
        return f"{cls.PREFIX}:community:feed:*"

    @classmethod
    def nearby_places(cls, lat: float, lng: float, radius_km: float = 5.0) -> str:
        """
        Geohash / Grid quantized key for static emergency places (police, hospital, shelters).
        Rounding lat/lng to 2 decimal places (~1.1 km precision) prevents cache misses on slight GPS drift.
        """
        grid_lat = round(lat, 2)
        grid_lng = round(lng, 2)
        return f"{cls.PREFIX}:places:nearby:{grid_lat}_{grid_lng}:r{int(radius_km)}"

    @classmethod
    def area_safety(cls, lat: float, lng: float) -> str:
        """Quantized grid key for aggregate safety score and lighting/crowd status."""
        grid_lat = round(lat, 2)
        grid_lng = round(lng, 2)
        return f"{cls.PREFIX}:safety:area:{grid_lat}_{grid_lng}"

    @classmethod
    def app_config(cls) -> str:
        """Global app configuration and version check key."""
        return f"{cls.PREFIX}:config:global"

    @classmethod
    def threat_alert(cls, alert_key: str = "global") -> str:
        """Short-lived threat alert state across worker instances."""
        return f"{cls.PREFIX}:threat:active:{cls._normalize(alert_key)}"

    @classmethod
    def sos_active(cls, sos_id: str) -> str:
        """Temporary SOS workflow state and deduplication."""
        return f"{cls.PREFIX}:sos:active:{sos_id}"

    @classmethod
    def user_live_location(cls, user_id: str) -> str:
        """Cache key for authoritatively storing active live location state in Redis."""
        return f"{cls.PREFIX}:location:live:{cls._normalize(user_id)}"

    @classmethod
    def user_presence(cls, user_id: str) -> str:
        """Cache key for active user online / heartbeat presence."""
        return f"{cls.PREFIX}:presence:{cls._normalize(user_id)}"

    @classmethod
    def user_profile(cls, user_id: str) -> str:
        """Cache key for authoritatively storing serialized user profile."""
        return f"{cls.PREFIX}:user:profile:{cls._normalize(user_id)}"

