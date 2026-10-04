"""
Server-side Reverse Geocoding with Geohash Cache & Zone Place Label Matching (T1-4)
Caches reverse-geocoded addresses by geohash, updates only when movement > 50m.
"""
import logging
import math
import asyncio
from typing import Optional, Tuple, Dict, Any
import httpx

from app.cache import cache_service
from app.config import settings

logger = logging.getLogger(__name__)

# Base32 characters for geohashing
_BASE32 = "0123456789bcdefghjkmnpqrstuvwxyz"
_BASE32_MAP = {c: i for i, c in enumerate(_BASE32)}


def encode_geohash(latitude: float, longitude: float, precision: int = 7) -> str:
    """Encodes latitude and longitude into a geohash string."""
    lat_interval = [-90.0, 90.0]
    lon_interval = [-180.0, 180.0]
    geohash = []
    bits = [16, 8, 4, 2, 1]
    bit = 0
    ch = 0
    even = True

    while len(geohash) < precision:
        if even:
            mid = (lon_interval[0] + lon_interval[1]) / 2
            if longitude > mid:
                ch |= bits[bit]
                lon_interval[0] = mid
            else:
                lon_interval[1] = mid
        else:
            mid = (lat_interval[0] + lat_interval[1]) / 2
            if latitude > mid:
                ch |= bits[bit]
                lat_interval[0] = mid
            else:
                lat_interval[1] = mid

        even = not even
        if bit < 4:
            bit += 1
        else:
            geohash.append(_BASE32[ch])
            bit = 0
            ch = 0

    return "".join(geohash)


class ReverseGeocodingService:
    """
    Reverse geocodes coordinates with geohash-based caching and provider abstraction.
    Only queries remote providers when location changes > 50m.
    """
    def __init__(self):
        self._memory_cache: Dict[str, str] = {}

    async def get_address(
        self,
        lat: float,
        lng: float,
        prev_lat: Optional[float] = None,
        prev_lng: Optional[float] = None,
        prev_address: Optional[str] = None
    ) -> str:
        """
        Returns a short readable address.
        Skips remote lookup if moved <= 50m from previous fix.
        """
        if prev_lat is not None and prev_lng is not None and prev_address:
            # Calculate distance moved
            from app.services.location_service import _haversine_distance_meters
            dist = _haversine_distance_meters(prev_lat, prev_lng, lat, lng)
            if dist <= 50.0:
                return prev_address

        gh = encode_geohash(lat, lng, precision=7)  # ~153m x 153m cell
        cache_key = f"geohash:addr:{gh}"

        # 1. Try Redis cache
        try:
            cached = await cache_service.get(cache_key)
            if cached and isinstance(cached, str):
                return cached
            elif cached and isinstance(cached, dict) and "address" in cached:
                return cached["address"]
        except Exception:
            pass

        # 2. Try in-memory cache
        if gh in self._memory_cache:
            return self._memory_cache[gh]

        # 3. Provider lookup with timeout & graceful degradation
        address = await self._query_provider(lat, lng)
        if not address:
            address = f"Near {lat:.4f}, {lng:.4f}"

        # Cache address for 7 days
        self._memory_cache[gh] = address
        try:
            await cache_service.set(cache_key, address, ttl=7 * 86400)
        except Exception:
            pass

        return address

    async def _query_provider(self, lat: float, lng: float) -> Optional[str]:
        """Queries OpenStreetMap Nominatim or Google Directions/Geocoding API."""
        # 1. Google Geocoding if API key provided
        if getattr(settings, "GOOGLE_DIRECTIONS_API_KEY", None):
            try:
                url = "https://maps.googleapis.com/maps/api/geocode/json"
                params = {
                    "latlng": f"{lat},{lng}",
                    "key": settings.GOOGLE_DIRECTIONS_API_KEY,
                }
                async with httpx.AsyncClient(timeout=3.0) as client:
                    resp = await client.get(url, params=params)
                    if resp.status_code == 200:
                        data = resp.json()
                        results = data.get("results", [])
                        if results:
                            # Extract short formatted address
                            addr = results[0].get("formatted_address", "")
                            # Shorten if long
                            parts = [p.strip() for p in addr.split(",") if p.strip()]
                            return ", ".join(parts[:3]) if len(parts) > 3 else addr
            except Exception as e:
                logger.debug(f"Google geocoding error: {e}")

        # 2. Free OpenStreetMap Nominatim fallback
        try:
            url = "https://nominatim.openstreetmap.org/reverse"
            params = {
                "lat": lat,
                "lon": lng,
                "format": "jsonv2",
                "zoom": 17,
                "addressdetails": 1,
            }
            headers = {"User-Agent": "Shakti-Safety-Core/2.0 (contact@shaktisafety.app)"}
            async with httpx.AsyncClient(timeout=3.0) as client:
                resp = await client.get(url, params=params, headers=headers)
                if resp.status_code == 200:
                    data = resp.json()
                    name = data.get("name")
                    addr_dict = data.get("address", {})
                    road = addr_dict.get("road") or addr_dict.get("suburb") or addr_dict.get("neighbourhood")
                    city = addr_dict.get("city") or addr_dict.get("town") or addr_dict.get("village") or addr_dict.get("state_district")

                    parts = [p for p in [name or road, city] if p]
                    if parts:
                        return ", ".join(parts)
                    return data.get("display_name", "")[:60]
        except Exception as e:
            logger.debug(f"Nominatim geocoding error: {e}")

        return None


geocoding_service = ReverseGeocodingService()
