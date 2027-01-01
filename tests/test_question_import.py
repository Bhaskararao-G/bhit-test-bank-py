from datetime import timedelta
from io import BytesIO

from openpyxl import load_workbook
from sqlalchemy import select, update

from app.catalog import Difficulty
from app.database import utcnow
from app.question import QuestionImport, QuestionImportRow

BANK = "http://testserver/api/v1/partner/questions"
ROOT = BANK + "/import/"


def template(c, **kwargs):
    scope = dict(exam_id=c.exam_id, stage_id=c.stage_id, subject_id=c.subject_id, language_ids=c.language_ids)
    return c.get(ROOT + "template", params={**scope, **kwargs})


def workbook(c):
    res = template(c)
    assert res.status_code == 200, res.content[:250]
    return load_workbook(BytesIO(res.content))


def upload(c, book, expected=200):
    buf = BytesIO()
    book.save(buf)
    response = c.post(ROOT + "validate", files={"file": ("bank.xlsx", buf.getvalue())})
    assert response.status_code == expected, response.text[:400]
    return response.json()["data"]


def confirm(c, data, skip=False):
    return c.post(ROOT + "confirm", json=dict(import_id=data["import_id"], skip_invalid=skip))


def example(book):
    return [cell.value for cell in book["Sample Questions"][2]]


def test_partial_and_duplicate(approved_partner):
    c = approved_partner
    book = workbook(c)
    sheet = book["Questions"]
    assert len(sheet.data_validations.dataValidation) == 4
    assert "Question_TE" in [cell.value for cell in sheet[1]]
    row = example(book)
    row[11] = "రెండు + మూడు?"
    sheet.append(row)
    sheet.append(row)
    sheet.append(row[:3] + ["E"] + row[4:])
    sheet.append(row[:12])
    sheet.append(row[:4] + ["=2+3"] + row[5:])
    preview = upload(c, book)
    assert [r["status"] for r in preview["rows"]] == ["valid", "duplicate", "invalid", "invalid", "invalid"]
    assert preview["errors"][1]["column"] == "Correct Answer"
    assert c.get(BANK).json()["data"]["total"] == 0
    assert confirm(c, preview).status_code == 422
    result = confirm(c, preview, True).json()["data"]
    assert result["imported"] == 1 and result["skipped"] == 4
    assert confirm(c, preview, True).status_code == 409
    qid = c.conn.scalar(select(QuestionImportRow.question_id).filter_by(import_id=preview["import_id"], row_number=2))
    question = c.get(f"{BANK}/{qid}").json()["data"]
    assert question["translations"][1]["question_text"] == row[11]
    assert question["correct_option"] == "B"
    assert upload(c, book)["duplicate_rows"] == 2


def test_scope_and_limits(approved_partner):
    c = approved_partner
    assert template(c, language_ids=[999999]).status_code == 422
    assert template(c, stage_id=999999).status_code == 422
    assert c.post(ROOT + "validate", files={"file": ("a.xlsx", b"broken")}).status_code == 422
    assert c.post(ROOT + "validate", files={"file": ("a.csv", b"ab")}).status_code == 422
    assert c.post(ROOT + "validate", files={"file": ("a.xlsx", bytes(5242881))}).status_code == 413
    book = workbook(c)
    upload(c, book, 422)
    book.active.append(example(book))
    book.active["A1"] = "invalid"
    upload(c, book, 422)
    book.active["A1"] = "Topic"
    book.active["A502"] = "too many"
    upload(c, book, 422)


def test_conflicts_and_ownership(approved_partner):
    c = approved_partner
    book = workbook(c)
    book.active.append(example(book))
    first, second = upload(c, book), upload(c, book)
    assert confirm(c, first).status_code == 200
    assert confirm(c, second).status_code == 409
    c.conn.execute(update(QuestionImport).where(QuestionImport.id == second["import_id"])
                   .values(expires_at=utcnow()-timedelta(minutes=1)))
    assert confirm(c, second).status_code == 410
    c.account("another@example.com", "9876543201")
    assert confirm(c, first).status_code == 404
    assert upload(c, book)["valid_rows"] == 1


def test_full_single_language_batch(approved_partner):
    c = approved_partner
    book = load_workbook(BytesIO(template(c, language_ids=c.language_ids[:1]).content))
    row = example(book)
    for n in range(500):
        book.active.append(row[:4] + [f"Question {n}", 0, 1])
    data = upload(c, book)
    assert data["valid_rows"] == 500
    assert confirm(c, data).json()["data"]["imported"] == 500
    assert c.get(BANK).json()["data"]["total"] == 500


def test_cleanup_and_recheck_catalog(approved_partner):
    c = approved_partner
    book = workbook(c)
    book.active.append(example(book))
    expired = upload(c, book)["import_id"]
    c.conn.execute(update(QuestionImport).where(QuestionImport.id == expired)
                   .values(expires_at=utcnow() - timedelta(minutes=1)))
    pending = upload(c, book)
    assert not c.conn.scalar(select(QuestionImportRow.id).filter_by(import_id=expired))
    assert not c.conn.scalar(select(QuestionImport.id).filter_by(id=expired))
    content = c.conn.scalar(select(QuestionImportRow.content).filter_by(import_id=pending["import_id"]))
    c.conn.execute(update(Difficulty).where(Difficulty.id == content["difficulty_level_id"]).values(is_active=False))
    assert confirm(c, pending).status_code in (409, 422)
    assert c.get(BANK).json()["data"]["total"] == 0
