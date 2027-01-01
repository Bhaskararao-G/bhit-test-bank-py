"""Validate Excel uploads separately from the atomic question-bank write."""
from collections import Counter
from datetime import timedelta
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, Response, UploadFile
from pydantic import Field, ValidationError
from sqlalchemy import delete, insert, select
from sqlalchemy.exc import IntegrityError

from app import question_workbook as excel
from app.catalog import Difficulty, Language, QuestionType, Topic
from app.catalog_api import DB
from app.catalog_schemas import Body, Id
from app.database import utcnow
from app.partner import PartnerLanguage
from app.question import Question, QuestionImport, QuestionImportRow, QuestionTranslation, QuestionVersion
from app.question_api import Owner
from app.question_schemas import QuestionBody
from app.question_service import CLASSIFICATION, active, fingerprint, syllabus_topics
from app.schemas import success

router = APIRouter(prefix="/api/v1/partner/questions/import", tags=["Partner question imports"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class Confirmation(Body):
    import_id: Id
    skip_invalid: bool = Field(False, strict=True)


class Catalog:
    def __init__(self, db, partner, scope):
        self.scope = scope
        self.languages = db.scalars(select(Language).join(PartnerLanguage).where(
            PartnerLanguage.partner_id == partner.id, active(Language),
            Language.id.in_(scope.language_ids)).order_by(Language.code)).all()
        if len(self.languages) != len(scope.language_ids):
            raise HTTPException(422, "Select distinct active languages from your approved expertise")
        self.topics = db.scalars(syllabus_topics(partner, scope).order_by(Topic.name_en)).all()
        self.levels = db.scalars(select(Difficulty).where(active(Difficulty)).order_by(Difficulty.display_order)).all()
        self.type_id = db.scalar(select(QuestionType.id).where(
            active(QuestionType), QuestionType.code == "SINGLE_MCQ"))
        if not self.topics:
            raise HTTPException(422, "Choose a syllabus with active topics within your approved expertise")
        if not self.levels or not self.type_id:
            raise HTTPException(422, "No active difficulty levels or SINGLE_MCQ type")
        self.headers = excel.columns(self.languages)
        self.topic_ids = lookup(self.topics)
        self.level_ids = lookup(self.levels)


def lookup(items):
    result = {}
    for item in items:
        for name in (excel.label(item), item.name_en, item.name_te, item.code):
            if name:
                key = name.strip().casefold()
                if result.setdefault(key, item.id) != item.id:
                    result[key] = None
    return result


@router.get("/template", response_class=Response, responses={200: {"content": {XLSX: {}}}})
def download(scope: Annotated[excel.Scope, Query()], partner: Owner, db: DB):
    catalog = Catalog(db, partner, scope)
    return Response(excel.template(scope, catalog.languages, catalog.topics, catalog.levels),
                    media_type=XLSX, headers={"Content-Disposition": 'attachment; filename="questions.xlsx"',
                                              "Cache-Control": "private, no-store"})


def parse_row(catalog, number, values, bad):
    errors = []

    def error(index, message):
        errors.append(dict(row_number=number, column=catalog.headers[index], message=message))

    for i in bad:
        error(i, "Use plain text instead of a formula, date or Excel error")
    for i, text in enumerate(values):
        if len(text) > 8000:
            error(i, "Maximum length is 8000 characters")
    topic = catalog.topic_ids.get(values[0].casefold())
    level = catalog.level_ids.get(values[1].casefold())
    if not topic:
        error(0, "Choose a topic from Topics")
    if not level:
        error(1, "Choose a difficulty from Difficulty Levels")
    if values[2].upper() != "SINGLE_MCQ":
        error(2, "Select SINGLE_MCQ")
    answer = values[3].upper()
    translations = []
    options = {key: [] for key in excel.KEYS}
    for pos, lang in enumerate(catalog.languages):
        start = 4 + 7 * pos
        if not values[start]:
            error(start, "Question text is required")
        translations.append(dict(language_id=lang.id, question_text=values[start],
                                 explanation=values[start + 6] or None))
        for i, key in enumerate(excel.KEYS, 1):
            if text := values[start + i]:
                options[key].append(dict(language_id=lang.id, text=text))
    count = max([2] + [i for i, texts in enumerate(options.values(), 1) if texts])
    for pos in range(len(catalog.languages)):
        for i in range(count):
            index = 5 + 7 * pos + i
            if not values[index]:
                error(index, "Fill each option in every language without gaps")
    if answer not in options or len(options[answer]) != len(catalog.languages):
        error(3, "Correct answer must match an available option")
    body = None
    if not errors:
        try:
            body = QuestionBody(**catalog.scope.model_dump(exclude={"language_ids"}), topic_id=topic,
                                difficulty_level_id=level, question_type_id=catalog.type_id,
                                translations=translations, correct_option=answer,
                                options=[dict(key=k, translations=v) for k, v in options.items() if v])
        except ValidationError as exc:
            error(4, exc.errors()[0]["msg"])
    preview = dict(row_number=number, question_text=values[4][:250], topic=values[0][:240],
                   difficulty=values[1][:240], correct_option=answer[:5], errors=errors)
    return body, preview


def existing(db, partner, hashes):
    return set(db.scalars(select(Question.fingerprint).where(
        Question.partner_id == partner.id, Question.fingerprint.in_(hashes))))


@router.post("/validate")
def validate(file: UploadFile, partner: Owner, db: DB):
    scope, headers, rows = excel.read(file)
    catalog = Catalog(db, partner, scope)
    if headers != catalog.headers + [None]:
        raise HTTPException(422, "Question headers changed. Download a fresh template.")
    parsed = [parse_row(catalog, *row) for row in rows]
    hashes = [fingerprint(body) if body else None for body, _ in parsed]
    known = existing(db, partner, [h for h in hashes if h])
    seen = set()
    preview, saved, errors = [], [], []
    for (body, row), identity in zip(parsed, hashes):
        status = "invalid"
        if body:
            if identity in known or identity in seen:
                status = "duplicate"
                message = "Already in your question bank" if identity in known else "Repeated in this file"
                row["errors"].append(dict(row_number=row["row_number"], column=catalog.headers[4], message=message))
            else:
                seen.add(identity)
                status = "valid"
        row["status"] = status
        preview.append(row)
        errors.extend(row["errors"])
        saved.append(dict(row_number=row["row_number"], status=status, errors=row["errors"],
                          content=body.model_dump() if status == "valid" else None))
    counts = Counter(row["status"] for row in preview)
    totals = dict(total_rows=len(rows), valid_rows=counts["valid"], invalid_rows=counts["invalid"],
                  duplicate_rows=counts["duplicate"])
    now = utcnow()
    expired = select(QuestionImport.id).where(QuestionImport.partner_id == partner.id, QuestionImport.expires_at <= now)
    db.execute(delete(QuestionImportRow).where(QuestionImportRow.import_id.in_(expired)))
    db.execute(delete(QuestionImport).where(QuestionImport.partner_id == partner.id, QuestionImport.expires_at <= now))
    batch = QuestionImport(partner_id=partner.id, context=scope.model_dump(), filename=file.filename[:255],
                           expires_at=now + timedelta(hours=24), **totals)
    db.add(batch)
    db.flush()
    db.execute(insert(QuestionImportRow), [dict(import_id=batch.id, **row) for row in saved])
    db.commit()
    return success("File validation completed", dict(import_id=batch.id, **totals, can_import=bool(counts["valid"]),
                                                      errors=errors, rows=preview))


def write_questions(db, partner, rows, bodies, hashes):
    # Resolve generated IDs by code so MySQL can insert a batch without a round trip per ID.
    codes = ["QST" + uuid4().hex.upper() for _ in bodies]
    db.execute(insert(Question), [dict(partner_id=partner.id, question_code=code, fingerprint=h)
                                  for code, h in zip(codes, hashes)])
    ids = dict(db.execute(select(Question.question_code, Question.id).where(Question.question_code.in_(codes))).all())
    versions = []
    for code, row, body in zip(codes, rows, bodies):
        row.question_id = ids[code]
        row.content = None
        versions.append(dict(question_id=row.question_id, version=1, content=body.model_dump(),
                             **{key: getattr(body, key) for key in CLASSIFICATION}))
    db.execute(insert(QuestionVersion), versions)
    revision = dict(db.execute(select(QuestionVersion.question_id, QuestionVersion.id).where(
        QuestionVersion.question_id.in_(list(ids.values())), QuestionVersion.version == 1)).all())
    db.execute(insert(QuestionTranslation), [
        dict(version_id=revision[row.question_id], language_id=t.language_id, question_text=t.question_text)
        for row, body in zip(rows, bodies) for t in body.translations])


@router.post("/confirm")
def confirm(request: Confirmation, partner: Owner, db: DB):
    batch = db.scalar(select(QuestionImport).where(QuestionImport.id == request.import_id,
                                                   QuestionImport.partner_id == partner.id).with_for_update())
    if not batch:
        raise HTTPException(404, "Import not found")
    if batch.status != "validated":
        raise HTTPException(409, "Already imported")
    if batch.expires_at <= utcnow():
        raise HTTPException(410, "Preview expired. Validate the file again.")
    if not batch.valid_rows or (batch.valid_rows < batch.total_rows and not request.skip_invalid):
        raise HTTPException(422, "Fix the file or choose to import valid questions only")
    catalog = Catalog(db, partner, excel.Scope.model_validate(batch.context))
    rows = db.scalars(select(QuestionImportRow).filter_by(import_id=batch.id, status="valid")
                      .order_by(QuestionImportRow.row_number)).all()
    bodies = [QuestionBody.model_validate(row.content) for row in rows]
    if len(rows) != batch.valid_rows or any(
            body.topic_id not in catalog.topic_ids.values() or body.difficulty_level_id not in catalog.level_ids.values()
            or body.question_type_id != catalog.type_id for body in bodies):
        raise HTTPException(409, "Catalog changed. Validate the file again.")
    hashes = [fingerprint(b) for b in bodies]
    if existing(db, partner, hashes):
        raise HTTPException(409, "Question bank changed. Validate the file again.")
    try:
        batch.status = "confirmed"
        batch.confirmed_at = utcnow()
        write_questions(db, partner, rows, bodies, hashes)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Questions changed. Validate the file again.") from None
    return success("Questions imported", dict(import_id=batch.id, total_rows=batch.total_rows,
                                              imported=len(rows), skipped=batch.total_rows - len(rows)))
