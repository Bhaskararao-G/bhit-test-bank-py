"""Student portal, partner publishing and public test discovery."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import Field, StrictBool
from sqlalchemy import select

from app import attempt_service as work, series_service, storage_service, student_library as lib
from app.assessment import Assessment
from app.catalog_api import DB
from app.catalog_schemas import Body, Id
from app.database import User
from app.schemas import Profile, success
from app.security import token_user
from app.series_api import Owner
from app.question_schemas import Key

public = APIRouter(prefix="/api/v1", tags=["Series discovery"])
router = APIRouter(prefix="/api/v1/student", tags=["Student portal"])


def require_student(db: DB, credentials: Annotated[HTTPAuthorizationCredentials, Depends(HTTPBearer())]):
    user = token_user(db, credentials.credentials, "access")
    if user.role != "student":
        raise HTTPException(403, "Student account required")
    return user


Student = Annotated[User, Depends(require_student)]


class Filters(Body):
    page: int = Field(1, ge=1, le=1000000)
    page_size: int = Field(12, ge=1, le=100)
    q: str | None = Field(None, max_length=160)
    category_id: Id | None = None
    exam_id: Id | None = None
    language_id: Id | None = None


class Answer(Body):
    selected: Key | None


class Flag(Body):
    flagged: StrictBool


class ProfileEdit(Body):
    name: str = Field(min_length=1, max_length=150)
    preferred_language: str = Field(pattern=r"^[a-z]{2,3}(-[A-Z]{2})?$")


@public.patch("/partner/test-series/{series_id}/publish")
def publish(series_id: Id, partner: Owner, db: DB):
    return success("Series published", lib.visibility(db, partner, series_id, True))


@public.patch("/partner/test-series/{series_id}/unpublish")
def unpublish(series_id: Id, partner: Owner, db: DB):
    return success("Series unpublished", lib.visibility(db, partner, series_id, False))


@public.get("/test-series")
def discover(filters: Annotated[Filters, Query()], db: DB):
    return success("Published series", lib.browse(db, filters))


@public.get("/partners/{partner_id}/test-series")
def by_partner(partner_id: Id, filters: Annotated[Filters, Query()], db: DB):
    return success("Published series", lib.browse(db, filters, partner_id))


@public.get("/test-series/{series_id}")
def series_details(series_id: Id, db: DB, thumbnail: bool = False):
    row = lib.published(db, series_id)
    version = row[1]
    if thumbnail:
        if not version.thumbnail_key:
            raise HTTPException(404, "Thumbnail not found")
        return storage_service.file_response(version.thumbnail_key, "image/png", "thumbnail", inline=True)
    ids = series_service.languages(db, [version.id])[version.id]
    return success("Series details", lib.card(*row, ids))


@public.get("/test-series/{series_id}/tests")
def public_tests(series_id: Id, db: DB):
    v = lib.published(db, series_id)[1]
    tests = db.scalars(select(Assessment).filter_by(series_version_id=v.id, deleted_at=None)
                       .order_by(Assessment.display_order, Assessment.id))
    return success("Tests", [lib.test_info(t) for t in tests])


@router.patch("/profile")
def profile(body: ProfileEdit, user: Student, db: DB):
    user.name = body.name
    user.preferred_language = body.preferred_language
    db.commit()
    return success("Profile updated", Profile.model_validate(user))


@router.post("/test-series/{series_id}/enroll", status_code=201)
def enroll(series_id: Id, user: Student, db: DB):
    return success("Enrolled", lib.enroll(db, user.id, series_id))


@router.get("/enrollments")
def enrollments(user: Student, db: DB):
    return success("My test series", lib.library(db, user.id))


@router.get("/enrollments/{enrollment_id}")
def enrollment(enrollment_id: Id, user: Student, db: DB):
    rows = lib.library(db, user.id, enrollment_id)
    if not rows:
        raise HTTPException(404, "Enrollment not found")
    return success("Enrollment", rows[0])


@router.get("/test-series/{series_id}/tests")
def my_tests(series_id: Id, user: Student, db: DB):
    return success("My tests", lib.tests(db, user.id, sid=series_id))


@router.get("/tests/upcoming")
def upcoming(user: Student, db: DB):
    return success("Upcoming tests", lib.tests(db, user.id, upcoming=True))


@router.get("/tests/{test_id}/instructions")
def instructions(test_id: Id, user: Student, db: DB):
    return success("Test instructions", lib.tests(db, user.id, tid=test_id)[0])


@router.post("/tests/{test_id}/start")
def start(test_id: Id, user: Student, db: DB):
    return success("Test session", work.start(db, user.id, test_id))


@router.get("/attempts")
def attempts(user: Student, db: DB):
    return success("Attempt history", work.history(db, user.id))


@router.get("/attempts/{attempt_id}")
@router.get("/attempts/{attempt_id}/summary")
def attempt(attempt_id: Id, user: Student, db: DB):
    a, t, v, now = work.fetch(db, user.id, attempt_id)
    data = work.summary(a, t, v, now)
    rows = work.responses(db, a, t, lock=True)
    return success("Attempt", dict(data, total=len(rows), answered=sum(r[-1].selected is not None for r in rows),
                                    flagged=sum(r[-1].flagged for r in rows)))


@router.get("/attempts/{attempt_id}/questions")
def questions(attempt_id: Id, user: Student, db: DB, image_id: Id | None = None):
    result = work.paper(db, user.id, attempt_id, image_id=image_id)
    return result if image_id else success("Questions", result)


@router.put("/attempts/{attempt_id}/answers/{question_id}")
def answer(attempt_id: Id, question_id: Id, body: Answer, user: Student, db: DB):
    return success("Answer saved", work.save(db, user.id, attempt_id, question_id, body.model_dump()))


@router.patch("/attempts/{attempt_id}/questions/{question_id}/review")
def flag(attempt_id: Id, question_id: Id, body: Flag, user: Student, db: DB):
    return success("Review flag saved", work.save(db, user.id, attempt_id, question_id, body.model_dump()))


@router.post("/attempts/{attempt_id}/submit")
def submit(attempt_id: Id, user: Student, db: DB):
    return success("Attempt submitted", work.summary(*work.fetch(db, user.id, attempt_id, submit=True)))


def released(db, uid, aid):
    data = work.summary(*work.fetch(db, uid, aid))
    if not data["result_available"]:
        raise HTTPException(403, "Results are not available")
    return data


@router.get("/attempts/{attempt_id}/result")
def result(attempt_id: Id, user: Student, db: DB):
    return success("Result", released(db, user.id, attempt_id))


@router.get("/attempts/{attempt_id}/section-analysis")
def analysis(attempt_id: Id, user: Student, db: DB):
    return success("Section scores", released(db, user.id, attempt_id)["result"]["sections"])


@router.get("/attempts/{attempt_id}/solutions")
def solutions(attempt_id: Id, user: Student, db: DB, image_id: Id | None = None):
    result = work.paper(db, user.id, attempt_id, solutions=True, image_id=image_id)
    return result if image_id else success("Solutions", result)


def performance_stats(rows):
    visible = [r["result"] for r in rows if r["result_available"]]
    attempted = sum(s["attempted"] for s in visible)
    correct = sum(s["correct"] for s in visible)
    return dict(completed=sum(r["status"] == "submitted" for r in rows), released=len(visible),
                accuracy=round(100 * correct / attempted, 2) if attempted else None,
                average_percent=round(sum(100 * float(s["score"]) / float(s["maximum"]) for s in visible)
                                      / len(visible), 2) if visible else None)


@router.get("/performance")
def performance(user: Student, db: DB):
    return success("Performance", performance_stats(work.history(db, user.id)))


@router.get("/performance/subjects")
def subjects(user: Student, db: DB):
    buckets = {}
    for row in work.history(db, user.id):
        if row["result_available"]:
            for section in row["result"]["sections"]:
                bucket = buckets.setdefault(section["subject_id"], dict(subject_id=section["subject_id"],
                                                                        correct=0, attempted=0, unanswered=0))
                for field in ("correct", "attempted", "unanswered"):
                    bucket[field] += section[field]
    return success("Subject performance", list(buckets.values()))


@router.get("/dashboard")
@router.get("/dashboard/summary")
def dashboard(user: Student, db: DB):
    rows = work.history(db, user.id)
    library = lib.library(db, user.id)
    tests = lib.tests(db, user.id)
    stats = dict(performance_stats(rows), enrolled=sum(not e["expired"] for e in library),
                 available=sum(t["status"] == "ready" for t in tests),
                 pending=sum(t["status"] == "ready" and not t["attempts_used"] for t in tests))
    return success("Student dashboard", dict(summary=stats, name=user.name, recent=rows[:5],
                   in_progress=[r for r in rows if r["status"] == "in_progress"],
                   upcoming=lib.tests(db, user.id, upcoming=True)[:5]))
