from decimal import Decimal
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.assessment_schemas import PositiveCount
from app.catalog_schemas import Body, Id


def distinct(ids):
    if len(set(ids)) != len(ids):
        raise ValueError("Supply each ID only once")
    return ids


class AddQuestions(Body):
    question_ids: list[Id] = Field(min_length=1, max_length=500)
    expected_versions: dict[Id, PositiveCount] | None = None

    @model_validator(mode="after")
    def validate_ids(self):
        distinct(self.question_ids)
        if self.expected_versions is not None and set(self.expected_versions) != set(self.question_ids):
            raise ValueError("Supply one version per selected question")
        return self


class DifficultyCount(Body):
    difficulty_level_id: Id
    count: PositiveCount


class AutoSelect(Body):
    topic_ids: list[Id] = Field(default_factory=list, max_length=500)
    difficulty_distribution: list[DifficultyCount] = Field(min_length=1, max_length=50)
    exclude_existing_questions: Literal[True] = True

    @model_validator(mode="after")
    def validate_distribution(self):
        distinct(self.topic_ids)
        distinct([item.difficulty_level_id for item in self.difficulty_distribution])
        if sum(item.count for item in self.difficulty_distribution) > 500:
            raise ValueError("Select at most 500 questions per batch")
        return self


class AssignmentMarks(Body):
    marks: Decimal | None = Field(None, gt=0, max_digits=10, decimal_places=4)
    negative_marks: Decimal | None = Field(None, ge=0, max_digits=10, decimal_places=4)


class AssignmentOrder(Body):
    test_question_ids: list[Id] = Field(min_length=1, description="All assignment IDs in their new order")

    _unique = field_validator("test_question_ids")(distinct)
