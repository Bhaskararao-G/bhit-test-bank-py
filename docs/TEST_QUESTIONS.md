# Assign questions to a partner test

Run `alembic upgrade head` through revision `1688a02d8768`. Use an approved partner's bearer token. All paths below start at `/api/v1/partner`.

| Method | Path | Success |
| --- | --- | --- |
| POST | `/test-sections/{section_id}/questions` | 201 with the updated list |
| GET | `/test-sections/{section_id}/questions` | 200 with the ordered question snapshots |
| POST | `/test-sections/{section_id}/auto-select` | 200 with a proposal or shortages |
| PATCH | `/test-questions/{assignment_id}` | 200 with updated marks and list |
| DELETE | `/test-questions/{assignment_id}` | 200 with the remaining list |
| PATCH | `/test-sections/{section_id}/questions/reorder` | 200 with the reordered list |

## Choose questions manually

Use the [question bank](QUESTION_BANK.md) to find or create questions. Use the [section list](TEST_SECTIONS.md) to get the section ID and remaining capacity. Submit the bank IDs in display order to `POST /test-sections/42/questions`.

```json
{"question_ids":[101,102]}
```

The API appends the entire batch or rejects it. Choose up to 500 distinct active questions from the partner's own bank. Each must match the series exam and stage, the section subject, an active syllabus topic and all required series languages. A question may appear once per test, including across sections. It can be reused in another test.

Each assignment pins the selected bank revision. Editing, deactivating or deleting the bank question later leaves its existing test content and answer key intact. To adopt the latest revision, remove the assignment and add the question again.

## Request automatic selection

Send a difficulty distribution and optional topic IDs to `POST /test-sections/42/auto-select`. Omit topic_ids or send an empty list to include all eligible topics. Questions already in the test are always excluded.

```json
{
  "topic_ids": [2, 3],
  "difficulty_distribution": [
    {"difficulty_level_id": 1, "count": 1},
    {"difficulty_level_id": 2, "count": 1}
  ],
  "exclude_existing_questions": true
}
```

This call does not change the test. Review `data.items`. When `data.can_apply` is true, send the returned `data.selection` object unchanged to the manual add endpoint. Example confirmation body:

```json
{"question_ids":[101,102],"expected_versions":{"101":2,"102":1}}
```

The optional version map prevents saving revisions that changed after review. If a difficulty has too few candidates, can_apply is false, selection is null and shortages lists difficulty_level_id, requested, available and missing. Adjust the filters or counts and retry.

## Read and edit assigned questions

JSON responses use success, message and data. The assigned list includes test_id, section_id, items, total, remaining_questions and total_marks. Each item's **id** is the assignment ID used for editing, removal and reordering. **question_id** is the original bank ID. The item also includes question_version_id, version, question_code, display_order, marks, negative_marks and the pinned question object, including its answer key. Keep this data in the partner interface.

To display an attached private image, use the same GET with `?image_id=7` and fetch an authenticated blob. Only images referenced by the section's pinned revisions are available.

- PATCH `/test-questions/81` with `{"marks":2,"negative_marks":0.5}`. The penalty is a positive magnitude. Zero clears the penalty for this question. Null restores inheritance from the section, then the test. A positive penalty requires test-level negative marking.
- PATCH `/test-sections/42/questions/reorder` with `{"test_question_ids":[82,81]}`. Include all current assignment IDs exactly once.
- DELETE `/test-questions/81` without a body. This removes the association, closes the order gap and keeps the question in the bank. Deleting an editable section removes its assignments.

Section totals distinguish assigned_questions and assigned_marks from planned totals. Test and series planned counts remain unchanged. Clear incompatible mappings before changing stage, subject, language coverage or reducing capacity below the assigned count.

Only drafts and rejected series allow changes. A missing session returns 401, a disallowed role or status 403, an unavailable or unowned section or assignment 404, and invalid input 422. On 409 reload the section and bank before retrying.

[Postman collection](../test-questions.postman_collection.json) includes all six operations. Use an empty disposable section with two free slots, at least two eligible questions at the chosen difficulty, and private access_token, section_id and difficulty_level_id variables. Review the first response before running confirmation. The final request removes one assignment and leaves one in the sample section.
