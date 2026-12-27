from datetime import timedelta, timezone
from hashlib import sha256
from uuid import uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import HTTPException
from sqlalchemy import delete, select

from app.config import settings
from app.database import RefreshToken, User, utcnow
from app.schemas import Profile

hasher = PasswordHasher()
dummy_hash = hasher.hash(uuid4().hex)
ACCESS_SECONDS = 1800
REFRESH_SECONDS = 7 * 86400


def verify_password(user, password):
    try:
        return hasher.verify(user.password_hash if user else dummy_hash, password)
    except VerifyMismatchError:
        return False


def digest(token):
    return sha256(token.encode()).hexdigest()


def issue_tokens(db, user):
    now = utcnow().replace(tzinfo=timezone.utc)

    def encode(kind, lifetime):
        return jwt.encode(
            {"sub": str(user.id), "type": kind, "role": user.role, "jti": uuid4().hex,
             "iat": now, "exp": now + timedelta(seconds=lifetime)},
            settings.jwt_secret.get_secret_value(), algorithm="HS256",
        )

    refresh = encode("refresh", REFRESH_SECONDS)
    db.add(RefreshToken(digest=digest(refresh), user_id=user.id,
                        expires_at=utcnow() + timedelta(seconds=REFRESH_SECONDS)))
    result = dict(access_token=encode("access", ACCESS_SECONDS), refresh_token=refresh,
                  token_type="bearer", expires_in=ACCESS_SECONDS, user=Profile.model_validate(user))
    db.commit()
    return result


def token_user(db, token, kind):
    try:
        claims = jwt.decode(token, settings.jwt_secret.get_secret_value(), algorithms=["HS256"],
                            options={"require": ["exp", "iat", "jti", "sub", "type"]})
        if claims["type"] != kind:
            raise jwt.InvalidTokenError()
        user_id = int(claims["sub"])
    except (jwt.InvalidTokenError, ValueError, TypeError):
        raise HTTPException(401, "Invalid or expired token") from None

    # Previously issued tokens without a role are student-only.
    role = claims.get("role", "student")
    if role not in ("admin", "student", "partner"):
        raise HTTPException(401, "Invalid or expired token")
    user = db.scalar(select(User).filter_by(id=user_id, is_active=True, role=role))
    if not user:
        raise HTTPException(401, "Invalid or expired token")
    return user


def consume_refresh(db, token):
    user = token_user(db, token, "refresh")
    # Only one concurrent request can delete the token and rotate it.
    deleted = db.execute(delete(RefreshToken).where(
        RefreshToken.digest == digest(token), RefreshToken.user_id == user.id,
        RefreshToken.expires_at > utcnow(),
    ))
    if deleted.rowcount != 1:
        raise HTTPException(401, "Invalid or expired token")
    return user
