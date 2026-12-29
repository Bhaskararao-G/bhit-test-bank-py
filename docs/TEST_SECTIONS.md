# Partner test sections

Apply migration `9401417db456` with `alembic upgrade head`. Send an approved partner's bearer token. These routes use the prefix `/api/v1/partner`.

| Method | Path | Success |
| --- | --- | --- |
| POST | `/tests/{test_id}/sections` | 201 with the new section |
| GET | `/tests/{test_id}/sections` | 200 with ordered sections and allocation totals |
| PATCH | `/test-sections/{section_id}` | 200 with the updated section |
| DELETE | `/test-sections/{section_id}` | 200 with the soft-deleted section ID |
| PATCH | `/tests/{test_id}/sections/reorder` | 200 with the reordered list and totals |

Only the owner can access the current series revision. Writes require a draft or rejected series. Archived series and deleted tests or sections are unavailable.

## Create and update

Example for a timed test with negative marking enabled. Replace the subject ID with an active subject from the partner's approved expertise and the series stage syllabus.

```json
{
  "title": "Quantitative Aptitude",
  "subject_id": 2,
  "expected_question_count": 35,
  "duration_minutes": 20,
  "marks_per_question": 1,
  "negative_marks": 0.25,
  "display_order": 1
}
```

Title, subject ID and positive question count are required. Timed tests require positive section minutes. For untimed tests, minutes are optional and can be entered before enabling the timer. The sum of planned minutes and the sum of planned questions must each stay within their test limits. Partial allocations are allowed while building a draft.

Omit marks or send null to inherit the test defaults. An explicit positive marks_per_question or nonnegative negative_marks overrides the corresponding default. Use a positive penalty magnitude, or zero to disable the penalty for a section. Penalties require test-level negative marking. The response shows effective values, inheritance flags and planned total_marks.

Send only changed fields in a PATCH. For example, `{"expected_question_count":30,"marks_per_question":null}` changes the count and restores the test's default marks. Section changes do not change the configured test question count or double-count questions in series totals.

## Order and allocation

Positions start at 1. Omit display_order to append on creation or keep the existing position on edit. Passing null moves the section to the end. Insertions, moves and deletions keep the positions consecutive.

For bulk reordering send `{"section_ids":[13,11,12]}` with every live section of this test exactly once. If the list is stale or contains another test's ID, reload the list. No partial reordering occurs.

Example GET response for one section in a 100-question, 60-minute test:

```json
{
  "success": true,
  "message": "Test sections",
  "data": {
    "test_id": 42,
    "items": [
      {
        "id": 11,
        "test_id": 42,
        "title": "Quantitative Aptitude",
        "subject_id": 2,
        "display_order": 1,
        "expected_question_count": 35,
        "duration_minutes": 20,
        "marks_per_question": 1,
        "negative_marks": 0.25,
        "inherits_marks": false,
        "inherits_negative_marks": false,
        "total_marks": 35
      }
    ],
    "total": 1,
    "total_questions": 35,
    "total_marks": 35,
    "remaining_questions": 65,
    "sectional_timer_enabled": true,
    "total_minutes": 20,
    "remaining_minutes": 40
  }
}
```

Untimed tests return null for remaining_minutes. The counts measure planned allocations. [Assign questions](TEST_QUESTIONS.md) to populate assigned_questions and assigned_marks. The per-section remaining_questions counts unfilled slots. The top-level remaining_questions counts questions still to allocate to sections. Planned total_marks accounts for individual overrides.

Invalid sessions return 401, unapproved partners and other roles 403, unavailable resources 404, locked series 409 and invalid input 422. Parent test edits must still fit existing sections. A stage change must preserve the subject mappings of all live sections.

[Postman collection](../test-sections.postman_collection.json) covers all five operations. Use a disposable empty draft test with at least ten questions and ten minutes. Set access_token privately, test_id and subject_id. The last request removes the sample section.
