from decimal import Decimal

from pydantic import Field, create_model, field_validator

from app.assessment_schemas import PositiveCount
from app.catalog_schemas import Body, Id, Label


class SectionBody(Body):
    title: Label
    subject_id: Id
    expected_question_count: PositiveCount
    duration_minutes: PositiveCount | None = None
    marks_per_question: Decimal | None = Field(None, gt=0, max_digits=10, decimal_places=4)
    negative_marks: Decimal | None = Field(None, ge=0, max_digits=10, decimal_places=4)
    display_order: PositiveCount | None = None


SectionPatch = create_model(
    "SectionPatch", __base__=Body,
    **{name: (field.rebuild_annotation(), None) for name, field in SectionBody.model_fields.items()},
)


class SectionOrder(Body):
    section_ids: list[Id] = Field(min_length=1, description="All current section IDs in the desired order")

    @field_validator("section_ids")
    @classmethod
    def unique_ids(cls, values):
        if len(values) != len(set(values)):
            raise ValueError("Supply each section ID only once")
        return values
