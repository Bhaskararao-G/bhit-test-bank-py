from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from limits import RateLimitItemPerMinute
from limits.storage import storage_from_string
from limits.strategies import FixedWindowRateLimiter
from starlette.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as HTTPError

from app import (admin_partner_api, admin_series_api, assessment_api, assignment_api, partner_api, partner_service,
                 question_api, question_import_api, section_api, series_api, student_api, submission_api)
from app.catalog_api import admin_router, public_router
from app.config import settings
from app.database import User, get_db, utcnow
from app.schemas import Login, Profile, Refresh, Register, normalize_phone, success
from app.security import consume_refresh, hasher, issue_tokens, token_user, verify_password
from app.storage_service import MAX_BYTES

app = FastAPI(title="BHIT Test Bank")
router = APIRouter(prefix="/api/v1/auth", tags=["Student authentication"])
limiter = storage_from_string(settings.rate_limit_storage)
strategy = FixedWindowRateLimiter(limiter)
limits = {router.prefix + "/" + name: RateLimitItemPerMinute(count)
          for name, count in (("register", 5), ("login", 10), ("refresh", 30), ("logout", 30))}
limits["/api/v1/admin/auth/login"] = RateLimitItemPerMinute(10)
limits["/api/v1/partner/auth/login"] = RateLimitItemPerMinute(10)
limits["/api/v1/partner/auth/register"] = RateLimitItemPerMinute(5)
THUMBNAIL = series_api.PREFIX + "/{series_id}/thumbnail"
UPLOADS = {"/api/v1/partner/questions/import/validate",
           "/api/v1/partner/documents", "/api/v1/partner/profile/logo", "/api/v1/partner/question-images",
           THUMBNAIL}
limits.update({path: RateLimitItemPerMinute(15) for path in UPLOADS})
DB = Annotated[Session, Depends(get_db)]


def error(status, message, headers=None):
    return JSONResponse({"success": False, "message": message, "data": None},
                        status_code=status, headers=headers)


@app.exception_handler(HTTPError)
async def http_error(request, exc):
    return error(exc.status_code, exc.detail, exc.headers)


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    first = exc.errors()[0]
    field = ".".join(map(str, first["loc"][1:]))
    return error(422, f"{field}: {first['msg']}" if field else first["msg"])


@app.middleware("http")
async def rate_limit(request: Request, call_next):
    path = request.url.path.rstrip("/")
    if path.startswith(series_api.PREFIX + "/") and path.endswith("/thumbnail"):
        path = THUMBNAIL
    if request.method == "POST" and path in UPLOADS:
        length = request.headers.get("content-length", "")
        if not length.isdigit():
            return error(411, "Upload requires Content-Length")
        if int(length) > MAX_BYTES + 65536:
            return error(413, "Maximum upload size is 5 MiB")
    if request.method == "POST" and path in limits:
        host = request.client.host if request.client else "unknown"
        if not await run_in_threadpool(strategy.hit, limits[path], host, path):
            return error(429, "Too many requests. Try again later.")
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response


# Register after the rate limiter so its 429 responses also carry CORS headers.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
    allow_credentials=False,
)


@router.post("/register", status_code=201)
def register(body: Register, db: DB):
    user = User(name=body.name, mobile=body.mobile, email=body.email.lower() if body.email else None,
                preferred_language=body.preferred_language, role="student",
                password_hash=hasher.hash(body.password.get_secret_value()))
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if exc.orig.args[0] != 1062 and "UNIQUE constraint failed" not in str(exc.orig):
            raise
        raise HTTPException(409, "Mobile number or email already registered") from None
    return success("Student registered successfully", Profile.model_validate(user))


@router.post("/login")
def login(body: Login, db: DB):
    return authenticate(body, db, "student")


@app.post("/api/v1/admin/auth/login", tags=["Admin authentication"])
def admin_login(body: Login, db: DB):
    return authenticate(body, db, "admin")


@app.post("/api/v1/partner/auth/login", tags=["Partner onboarding"])
def partner_login(body: Login, db: DB):
    return authenticate(body, db, "partner")


def session_data(db, user):
    if user.role != "partner":
        return issue_tokens(db, user)
    partner = partner_service.get_partner(db, user_id=user.id)
    info = {**partner_service.summary(partner), **partner_service.onboarding(db, partner)}
    return {**issue_tokens(db, user), "partner": info}


def authenticate(body, db, role):
    identifier = body.identifier.strip()
    try:
        match = User.email == identifier.lower() if "@" in identifier else User.mobile == normalize_phone(identifier)
        user = db.scalar(select(User).where(match))
    except ValueError:
        user = None
    if not verify_password(user, body.password.get_secret_value()) or not user or not user.is_active or user.role != role:
        raise HTTPException(401, "Invalid login credentials")
    user.last_login_at = utcnow()
    return success("Login successful", session_data(db, user))


@router.post("/refresh")
def refresh(body: Refresh, db: DB):
    user = consume_refresh(db, body.refresh_token.get_secret_value())
    return success("Session refreshed", session_data(db, user))


@router.get("/me")
def me(db: DB, credentials: Annotated[HTTPAuthorizationCredentials, Depends(HTTPBearer())]):
    user = token_user(db, credentials.credentials, "access")
    return success(f"{user.role.title()} profile", Profile.model_validate(user))


@router.post("/logout")
def logout(body: Refresh, db: DB):
    consume_refresh(db, body.refresh_token.get_secret_value())
    db.commit()
    return success("Logged out successfully")


@app.get("/health", include_in_schema=False)
def health():
    return {"status": "ok"}


app.include_router(router)
app.include_router(admin_router)
app.include_router(public_router)
app.include_router(partner_api.router)
app.include_router(question_import_api.router)
app.include_router(question_api.router)
app.include_router(series_api.router)
app.include_router(submission_api.router)
app.include_router(assessment_api.router)
app.include_router(section_api.router)
app.include_router(assignment_api.router)
app.include_router(admin_partner_api.router)
app.include_router(admin_series_api.router)
app.include_router(admin_partner_api.public)
app.include_router(student_api.public)
app.include_router(student_api.router)
