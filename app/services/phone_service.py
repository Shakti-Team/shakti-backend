"""Canonical phone-number handling for authentication and account lookup."""
from __future__ import annotations

import re

import phonenumbers
from fastapi import HTTPException, status


def normalize_phone_number(value: str, default_region: str = "IN") -> str:
    """Return an E.164 number or raise a client-safe validation error."""
    raw = (value or "").strip()
    if not raw:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="A phone number is required")
    try:
        parsed = phonenumbers.parse(raw, None if raw.startswith("+") else default_region)
    except phonenumbers.NumberParseException as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Enter a valid phone number") from exc
    if not phonenumbers.is_valid_number(parsed):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Enter a valid phone number")
    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)


def legacy_phone_variants(value: str) -> tuple[str, ...]:
    """Exact legacy values only; never use wildcard matching for login."""
    canonical = normalize_phone_number(value)
    digits = re.sub(r"\D", "", canonical)
    national = digits[-10:]
    return tuple(dict.fromkeys((canonical, national)))
