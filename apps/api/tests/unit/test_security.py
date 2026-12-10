"""Unit tests for password policy, hashing, JWT, and CSRF helpers."""

from __future__ import annotations

import uuid

import pytest

from app.core.security import (
    constant_time_compare,
    create_access_token,
    decode_access_token,
    hash_password,
    validate_password_policy,
    verify_password,
)


def test_password_hashing_and_verification() -> None:
    hashed = hash_password("EnterprisePass!2026")
    assert verify_password("EnterprisePass!2026", hashed) is True
    assert verify_password("WrongPassword!2026", hashed) is False


def test_validate_password_policy() -> None:
    validate_password_policy("StrongPass!2026", email="alice@acme.com")
    with pytest.raises(ValueError, match="between 10 and 128"):
        validate_password_policy("short")
    with pytest.raises(ValueError, match="whitespace-only"):
        validate_password_policy("            ")
    with pytest.raises(ValueError, match="email username"):
        validate_password_policy("alice1234567", email="alice@acme.com")


def test_access_token_round_trip_and_constant_time_compare() -> None:
    uid = uuid.uuid4()
    tok = create_access_token(user_id=uid, auth_epoch=3)
    payload = decode_access_token(tok)
    assert payload["sub"] == str(uid)
    assert payload["auth_epoch"] == 3
    assert constant_time_compare("abc", "abc") is True
    assert constant_time_compare("abc", "abd") is False


def test_verify_password_handles_malformed_hash_safely() -> None:
    assert verify_password("EnterprisePass!2026", "not-an-argon2-hash") is False
    valid = hash_password("EnterprisePass!2026")
    assert verify_password("EnterprisePass!2026", valid) is True
