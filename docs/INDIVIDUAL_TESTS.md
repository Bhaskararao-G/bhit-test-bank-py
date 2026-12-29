# Individual test management

Run `alembic upgrade head` through migration `614ffc1e6a99`. Use an approved partner's bearer token. All routes below start at `/api/v1/partner`.

| Method | Path | Success |
| --- | --- | --- |
| POST | `/test-series/{series_id}/tests` | 201 with the created test |
| GET | `/test-series/{series_id}/tests` | 200 with items, total, page and page_size |
| GET | `/tests/{test_id}` | 200 with the current configuration |
| PATCH | `/tests/{test_id}` | 200 with the updated configuration |
| DELETE | `/tests/{test_id}` | 200 with the soft-deleted ID |

## Create a mock test

Send the following body to `POST /api/v1/partner/test-series/42/tests`. Replace 42 with a draft or rejected series you own.

```json
{
  "title": "IBPS PO Mock Test 01",
  "test_type": "mock",
  "instructions": "Answer all questions.",
  "duration_minutes": 60,
  "expected_question_count": 100,
  "default_marks": 1,
  "negative_marking_enabled": true,
  "default_negative_marks": 0.25,
  "max_attempts": 3,
  "sectional_timer_enabled": true,
  "shuffle_questions": true,
  "shuffle_options": false,
  "result_visibility": "immediate",
  "answer_review_visibility": "after_submission",
  "is_free_preview": false,
  "display_order": 1
}
```

Required fields are title, test_type, duration_minutes and expected_question_count. Durations, counts and max_attempts are positive integers. Defaults are one attempt, one mark per question, zero penalty, immediate results, hidden answer review, display order zero and all switches off. Marks allow four decimal places. Supply a positive penalty magnitude when negative marking is enabled. To disable it, send both `negative_marking_enabled: false` and `default_negative_marks: 0`.

Use `is_free_preview: true` only within a paid series. Disable any current free previews before changing a paid series to free. The preview flag describes future student access. The partner reads the configuration with the details endpoint.

Successful responses have success, message and data. Create, detail and update return the full configuration in data, plus id, series_id, series_version, created_at and updated_at. Use data.id for individual operations.

## Schedule a test

Use the same creation endpoint, or PATCH an existing mock test with all schedule fields. Use future dates for the following example.

```json
{
  "title": "IBPS PO Grand Test",
  "test_type": "scheduled",
  "duration_minutes": 60,
  "expected_question_count": 100,
  "start_at": "2030-02-15T10:00:00+05:30",
  "end_at": "2030-02-15T12:00:00+05:30",
  "result_visibility": "after_test_end",
  "answer_review_visibility": "after_test_end"
}
```

Supply timestamps with a time zone. The API returns start_at and end_at in UTC. The window must fit a full attempt and the closing time must be in the future when saving. Result visibility accepts immediate, after_test_end or never. Answer review accepts after_submission, after_test_end or never. Only scheduled tests can use after_test_end.

PATCH replaces supplied fields and validates the complete result. To turn a scheduled test back into a mock, clear both dates and change any closing-time settings in the same request.

```json
{
  "test_type": "mock",
  "start_at": null,
  "end_at": null,
  "result_visibility": "immediate",
  "answer_review_visibility": "never"
}
```

## Listing and totals

Use `GET /api/v1/partner/test-series/42/tests?q=mock&test_type=mock&is_free_preview=false&page=1&page_size=20`. All filters are optional. The maximum page size is 100. Results sort by display_order then ID, both ascending. Set display_order on creation or edit.

Creating, editing or deleting a test updates the current series revision in the same transaction. total_tests counts non-deleted tests. total_questions sums their expected_question_count values. These are planned counts. See [section management](TEST_SECTIONS.md) for subject allocations. Question assignments and student attempt execution are separate modules.

Only the owning approved partner can read these tests. Edits require the series to be draft or rejected. Another partner's test, an archived series or a deleted test returns 404. Invalid input returns 422, locked series return 409 and invalid sessions or roles return 401 or 403.

[Postman collection](../individual-tests.postman_collection.json) contains all five requests. Set access_token privately and series_id to an editable series in a test database. Running in order creates and then soft-deletes a sample test.
