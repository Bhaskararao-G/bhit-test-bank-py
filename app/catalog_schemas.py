"""Request models shared by the catalog endpoints."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StringConstraints, create_model

from app.catalog import (Category, Difficulty, Exam, ExamSubject, ExamTopic, Language,
                         Named, QuestionType, Stage, Subject, Tag, Topic)

Id = Annotated[int, Field(gt=0, le=2**63 - 1)]
Label = Annotated[str, StringConstraints(min_length=1, max_length=160)]
Code = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,64}$", to_upper=True)]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Status(Body):
    is_active: bool = Field(strict=True)


class Ordered(Body):
    display_order: int = Field(default=0, ge=0, le=2**31 - 1)


class NamedBody(Ordered):
    code: Code
    name_en: Label
    name_te: Label | None = None
    description: str | None = Field(default=None, max_length=2000)


class LanguageBody(NamedBody):
    code: Annotated[str, StringConstraints(pattern=r"^[a-z]{2,3}(-[A-Z]{2})?$")]


class ListingBody(NamedBody):
    slug: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=160)
    image_url: Annotated[HttpUrl, Field(max_length=1024)] | None = None


class ExamBody(ListingBody):
    exam_category_id: Id
    conducting_body: Label | None = None


class StageBody(NamedBody):
    exam_id: Id


class TopicBody(NamedBody):
    subject_id: Id
    parent_id: Id | None = None


class ExamSubjectBody(Ordered):
    stage_id: Id
    subject_id: Id


class ExamTopicBody(Ordered):
    exam_subject_id: Id
    topic_id: Id


BODIES = {
    Category: ListingBody, Exam: ExamBody, Stage: StageBody, Subject: NamedBody,
    Topic: TopicBody, ExamSubject: ExamSubjectBody, ExamTopic: ExamTopicBody,
    Language: LanguageBody, Difficulty: NamedBody, QuestionType: NamedBody, Tag: NamedBody,
}


def patch_model(model):
    # Omitted fields are unchanged. Explicit null is valid only for nullable columns.
    fields = {}
    for name, field in BODIES[model].model_fields.items():
        if name in ("subject_id", "exam_id"):
            continue  # Topics and stages cannot move between owners.
        fields[name] = (field.rebuild_annotation(), None)
    return create_model(model.__name__ + "Patch", __base__=Body, **fields)


class Page(Body):
    page: int = Field(1, ge=1, le=1000000)
    page_size: int = Field(20, ge=1, le=100)
    q: str | None = Field(None, min_length=1, max_length=160)
    sort_by: Literal["id", "display_order", "created_at"] = "display_order"
    order: Literal["asc", "desc"] = "asc"


class NamedPage(Page):
    sort_by: Literal["id", "display_order", "created_at", "name_en", "code"] = "display_order"


FILTERS = {
    Exam: ("category_id",), Stage: ("exam_id",),
    Subject: ("exam_id", "stage_id"), Topic: ("subject_id", "parent_id", "exam_id", "stage_id"),
    ExamSubject: ("exam_id", "stage_id", "subject_id"),
    ExamTopic: ("exam_id", "stage_id", "subject_id", "exam_subject_id", "topic_id"),
}


def page_model(model, admin):
    fields = {name: (Id | None, None) for name in FILTERS.get(model, ())}
    if admin:
        fields["is_active"] = (bool | None, None)
    base = NamedPage if issubclass(model, Named) else Page
    prefix = "Admin" if admin else "Public"
    return create_model(prefix + model.__name__ + "Page", __base__=base, **fields)
