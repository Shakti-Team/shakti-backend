import pytest

pytest.importorskip("phonenumbers")

from fastapi import HTTPException
from app.services.phone_service import legacy_phone_variants, normalize_phone_number


def test_indian_number_normalizes_to_e164():
    assert normalize_phone_number("98765 43210") == "+919876543210"
    assert "+919876543210" in legacy_phone_variants("98765 43210")


def test_invalid_number_is_rejected():
    with pytest.raises(HTTPException):
        normalize_phone_number("123")
