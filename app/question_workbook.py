"""Partner question template and bounded XLSX reader."""
from io import BytesIO
from zipfile import ZipFile

from fastapi import HTTPException
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.workbook.defined_name import DefinedName
from pydantic import Field

from app.catalog_schemas import Body, Id
from app.storage_service import MAX_BYTES

LIMIT = 500
KEYS = "ABCDE"


class Scope(Body):
    exam_id: Id
    stage_id: Id
    subject_id: Id
    language_ids: list[Id] = Field(min_length=1, max_length=10)


def columns(languages):
    names = ["Topic", "Difficulty", "Question Type", "Correct Answer"]
    for lang in languages:
        code = lang.code.upper()
        suffix = "" if code == "EN" else "_" + code
        names.extend([name + suffix for name in ["Question", *["Option_" + k for k in KEYS], "Explanation"]])
    return names


def label(item):
    return f"{item.name_en} [{item.code}]"


def template(scope, languages, topics, levels):
    book = Workbook()
    sheet = book.active
    sheet.title = "Questions"
    headers = columns(languages)
    sheet.append(headers)
    guide = book.create_sheet("Instructions")
    guide.append(["How to import questions"])
    for line in [
        "Fill Questions only. Keep all sheets and headers unchanged. Upload up to 500 rows, 5 MiB.",
        "Select Topic and Difficulty from the lists. Use SINGLE_MCQ and one correct letter A–E.",
        "Enter 2–5 options starting with A. Fill the same options and question in every selected language.",
        "Explanation is optional. Use text only. No formulas, images or macros. See Sample Questions.",
        "English uses unsuffixed columns. Other columns end with the language code.",
        "Languages: " + ", ".join(f"{x.name_en} ({x.code.upper()})" for x in languages),
        f"Exam ID {scope.exam_id} / Stage ID {scope.stage_id} / Subject ID {scope.subject_id}",
    ]:
        guide.append([line])
    guide.column_dimensions["A"].width = 118
    meta = book.create_sheet("_Context")
    meta.append(["question-v1", scope.model_dump_json()])
    meta.sheet_state = "hidden"
    choices = []
    for title, items, name in [("Topics", topics, "TopicChoices"), ("Difficulty Levels", levels, "LevelChoices")]:
        ref = book.create_sheet(title)
        ref.append(["Selection", "Telugu"])
        for item in items:
            ref.append([label(item), item.name_te])
            for cell in ref[ref.max_row]:
                cell.data_type = "s"
        ref.column_dimensions["A"].width = 56
        ref.column_dimensions["B"].width = 40
        book.defined_names.add(DefinedName(name, attr_text=f"'{title}'!$A$2:$A${len(items)+1}"))
        choices.append(name)
    for col, source in zip("ABCD", [*choices, '"SINGLE_MCQ"', '"A,B,C,D,E"']):
        rule = DataValidation(type="list", formula1=source, showErrorMessage=True)
        rule.error = "Select a value from the dropdown."
        sheet.add_data_validation(rule)
        rule.add(f"{col}2:{col}{LIMIT+1}")
    sample = book.create_sheet("Sample Questions")
    sample.append(headers)
    example = [label(topics[0]), label(levels[0]), "SINGLE_MCQ", "B"]
    for lang in languages:
        example.extend(["2 + 3 = ?", "4", "5", "6", "", "", "2 + 3 = 5"])
    sample.append(example)
    for cell in sample[2]:
        cell.data_type = "s"
    for tab in (sheet, sample):
        tab.freeze_panes = "E2"
        for index, title in enumerate(headers, 1):
            dim = tab.column_dimensions[get_column_letter(index)]
            dim.width = 42 if title.startswith(("Topic", "Question", "Explanation")) else 24
            dim.number_format = "@"
    for tab in book.worksheets:
        if tab is meta:
            continue
        for cell in tab[1]:
            cell.fill = PatternFill("solid", fgColor="17375E")
            cell.font = Font(color="FFFFFF", bold=True)
    buf = BytesIO()
    book.save(buf)
    return buf.getvalue()


def read(file):
    if not (file.filename or "").lower().endswith(".xlsx"):
        raise HTTPException(422, "Upload an .xlsx template")
    raw = file.file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise HTTPException(413, "Maximum upload size is 5 MiB")
    try:
        with ZipFile(BytesIO(raw)) as archive:
            entries = archive.infolist()
            if len(entries) > 100 or sum(e.file_size for e in entries) > 24 * 1024**2:
                raise HTTPException(422, "Workbook too large or complex")
            if any(any(part in e.filename.lower() for part in ("vbaproject", "externallinks/", "media/", "embeddings/"))
                   for e in entries):
                raise HTTPException(422, "Use a text-only workbook without macros or external links")
        book = load_workbook(BytesIO(raw), read_only=True, keep_links=False)
        try:
            version, context = next(book["_Context"].iter_rows(max_row=1, max_col=2, values_only=True))
            if version != "question-v1":
                raise ValueError
            scope = Scope.model_validate_json(context)
            sheet = book["Questions"]
            width = 4 + 7 * len(scope.language_ids)
            if (sheet.max_row or 0) > LIMIT + 1 or (sheet.max_column or 0) > width:
                raise HTTPException(422, "Keep the original columns and at most 500 question rows")
            sheet.reset_dimensions()
            rows = sheet.iter_rows(max_col=width + 1, max_row=LIMIT + 2)
            headers = [c.value for c in next(rows)]
            result = []
            size = 0
            for number, cells in enumerate(rows, 2):
                if all(c.value is None for c in cells):
                    continue
                if number > LIMIT + 1 or cells[-1].value is not None:
                    raise HTTPException(422, "Unexpected columns or more than 500 rows")
                values = [str(c.value).strip() if c.value is not None else "" for c in cells[:-1]]
                size += sum(len(v) for v in values)
                if size > MAX_BYTES:
                    raise HTTPException(422, "Too much question text. Split the file.")
                bad = [i for i, c in enumerate(cells[:-1]) if c.data_type in ("f", "e", "d")]
                if any(values) or bad:
                    result.append((number, values, bad))
            if not result:
                raise HTTPException(422, "Fill at least one row in Questions")
            return scope, headers, result
        finally:
            book.close()
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(422, "Unreadable workbook. Download a fresh question template.") from None
