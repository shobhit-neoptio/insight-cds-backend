"""Password hashing and policy validation."""

from __future__ import annotations

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from neoptio.shared_kernel.errors import ValidationError

_ph = PasswordHasher()

COMMON_PASSWORDS = frozenset([
    "password", "123456", "12345678", "qwerty", "abc123", "password1",
    "password123", "letmein", "welcome", "admin", "iloveyou", "sunshine",
    "princess", "football", "charlie", "access", "master", "dragon",
    "login", "mustang", "hello", "shadow", "monkey", "trustno1",
])


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, hash: str) -> bool:
    try:
        return _ph.verify(hash, password)
    except VerifyMismatchError:
        return False


def check_needs_rehash(hash: str) -> bool:
    return _ph.check_needs_rehash(hash)


def validate_password_policy(password: str, email: str) -> None:
    if len(password) < 12:
        raise ValidationError("Password must be at least 12 characters")
    if len(password) > 128:
        raise ValidationError("Password must be at most 128 characters")
    if not any(c.isupper() for c in password):
        raise ValidationError("Password must contain at least one uppercase letter")
    if not any(c.islower() for c in password):
        raise ValidationError("Password must contain at least one lowercase letter")
    if not any(c.isdigit() for c in password):
        raise ValidationError("Password must contain at least one number")
    if not any(not c.isalnum() for c in password):
        raise ValidationError("Password must contain at least one special character")
    if password.lower() == email.lower():
        raise ValidationError("Password cannot be the same as email")
    if password.lower() in COMMON_PASSWORDS:
        raise ValidationError("Password is too common")
