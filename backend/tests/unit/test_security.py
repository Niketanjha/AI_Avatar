import uuid

import pytest

from app.core.errors import AuthError
from app.core.security import (
    generate_token,
    hash_token,
    issue_access_token,
    verify_access_token,
)


def test_token_hash_stable_and_distinct() -> None:
    token = generate_token()
    assert hash_token(token) == hash_token(token)
    assert hash_token(token) != hash_token(generate_token())
    assert len(token) >= 32


def test_jwt_roundtrip() -> None:
    device_id = uuid.uuid4()
    token = issue_access_token(device_id, "secret", 60)
    assert verify_access_token(token, "secret") == device_id


def test_jwt_wrong_secret_rejected() -> None:
    token = issue_access_token(uuid.uuid4(), "secret", 60)
    with pytest.raises(AuthError):
        verify_access_token(token, "other-secret")


def test_jwt_expired_rejected() -> None:
    token = issue_access_token(uuid.uuid4(), "secret", -10)
    with pytest.raises(AuthError):
        verify_access_token(token, "secret")


def test_jwt_garbage_rejected() -> None:
    with pytest.raises(AuthError):
        verify_access_token("not-a-jwt", "secret")
