"""Password hashing and session-based authentication helpers."""
import hashlib
import hmac
import secrets

from fastapi import Depends, Request, status
from sqlalchemy.orm import Session

from .database import get_db
from .errors import ApiError
from .models import User, UserRole

PBKDF2_ITERATIONS = 200_000


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), PBKDF2_ITERATIONS)
    return f"{salt}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, expected = stored_hash.split("$", 1)
    except ValueError:
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), PBKDF2_ITERATIONS)
    return hmac.compare_digest(digest.hex(), expected)


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    user_id = request.session.get("user_id")
    user = db.get(User, user_id) if user_id else None
    if user is None:
        raise ApiError(status.HTTP_401_UNAUTHORIZED, "auth_required", "You must sign in.")
    return user


def require_roles(*roles: UserRole):
    """Dependency factory: only lets through users with one of the given roles."""

    def checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise ApiError(status.HTTP_403_FORBIDDEN, "forbidden", "You are not allowed to perform this action.")
        return user

    return checker


student_only = require_roles(UserRole.STUDENT)
professor_or_admin = require_roles(UserRole.PROFESSOR, UserRole.ADMIN)
admin_only = require_roles(UserRole.ADMIN)
