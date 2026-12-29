from typing import Annotated, Literal

from pydantic import Field, StringConstraints, create_model, model_validator

from app.catalog_schemas import Body, Id

Key = Annotated[str, StringConstraints(to_upper=True, pattern=r"^[A-Z]$")]
Text = Annotated[str, StringConstraints(min_length=1, max_length=8000)]


class Translation(Body):
    language_id: Id
    question_text: Text | None = None
    image_id: Id | None = None
    explanation: Text | None = None

    @model_validator(mode="after")
    def require_content(self):
        if not (self.question_text or self.image_id):
            raise ValueError("Provide question_text or image_id for each language")
        return self


class OptionTranslation(Body):
    language_id: Id
    text: Text | None = None
    image_id: Id | None = None

    @model_validator(mode="after")
    def require_content(self):
        if not (self.text or self.image_id):
            raise ValueError("Provide text or image_id for each option")
        return self


class Option(Body):
    key: Key
    translations: list[OptionTranslation] = Field(min_length=1, max_length=10)


class QuestionBody(Body):
    exam_id: Id
    stage_id: Id
    subject_id: Id
    topic_id: Id
    difficulty_level_id: Id
    question_type_id: Id
    translations: list[Translation] = Field(min_length=1, max_length=10)
    options: list[Option] = Field(min_length=2, max_length=10)
    correct_option: Key
    tag_ids: list[Id] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def validate_mcq(self):
        languages = {t.language_id for t in self.translations}
        if len(languages) != len(self.translations):
            raise ValueError("Duplicate language")
        keys = {o.key for o in self.options}
        if len(keys) != len(self.options) or self.correct_option not in keys:
            raise ValueError("Use distinct option keys and select one of them as correct")
        if len(set(self.tag_ids)) != len(self.tag_ids):
            raise ValueError("Duplicate tag")
        seen = set()
        for option in self.options:
            if (len(option.translations) != len(languages)
                    or {t.language_id for t in option.translations} != languages):
                raise ValueError("Every option must cover each question language exactly once")
            for item in option.translations:
                identity = (item.language_id, item.text, item.image_id)
                if identity in seen:
                    raise ValueError("Duplicate option in the same language")
                seen.add(identity)
        return self

    def image_ids(self):
        return {t.image_id for group in [self, *self.options] for t in group.translations if t.image_id}


# Apply only supplied fields, then validate the complete merged MCQ.
QuestionPatch = create_model(
    "QuestionPatch", __base__=Body,
    **{name: (field.rebuild_annotation(), None) for name, field in QuestionBody.model_fields.items()},
)


class QuestionFilters(Body):
    page: int = Field(1, ge=1, le=1000000)
    page_size: int = Field(20, ge=1, le=100)
    q: str | None = Field(None, min_length=1, max_length=160)
    status: Literal["active", "inactive"] | None = None
    exam_id: Id | None = None
    stage_id: Id | None = None
    subject_id: Id | None = None
    topic_id: Id | None = None
    difficulty_level_id: Id | None = None
    question_type_id: Id | None = None
    language_id: Id | None = None
    tag_id: Id | None = None
