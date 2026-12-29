# Partner test series

Run `alembic upgrade head` through `775702fd14a3`. Use an approved partner's bearer token with the base path `/api/v1/partner/test-series`. The API derives ownership from the session and the exam category from the exam. All JSON examples use sample IDs.

| Method | Path under the base | Success |
| --- | --- | --- |
| POST | Base path | 201 with the newly created draft |
| GET | Base path | 200 with the partner's non-archived series |
| GET | `/{id}` | 200 with series details |
| PATCH | `/{id}` | 200 with updated details |
| POST | `/{id}/thumbnail` | 201 with a private thumbnail URL |
| GET | `/{id}/summary` | 200 with counts and access settings |
| DELETE | `/{id}` | 200 with the archived ID and status |

## Create a draft

Send this body to `POST /api/v1/partner/test-series`.

```json
{
  "title": "IBPS PO Prelims 2027",
  "description": "Preliminary exam practice series",
  "exam_id": 1,
  "stage_id": 1,
  "language_ids": [
    1
  ],
  "access_type": "paid",
  "price": 299,
  "currency": "INR",
  "validity_days": 180
}
```

Choose an active exam from the partner's approved expertise and a stage belonging to that exam. Use 1–100 distinct active language IDs from the same partner's expertise. Title, exam, stage, languages, access type and positive integer validity in days are required. Description is optional. Free series accept zero or omitted price. Paid series require a positive INR amount with up to two decimal places. Pricing only configures the draft. This API does not collect payments or publish the series.

Read `data.id` from the success envelope. The returned details include the submitted fields, series_code, partner_id, status, version, created_at, updated_at, thumbnail_url, total_tests and total_questions. A new series starts at version 1 with status draft. Editing a draft updates that revision in place.

## Find and edit

Use `GET /api/v1/partner/test-series?q=IBPS&status=draft&page=1&page_size=20`. Search matches the title or series code. Filter by status, exam_id, stage_id, language_id and access_type. The response data includes items, total, page and page_size, ordered newest ID first. The maximum page size is 100.

Send only changed fields to `PATCH /api/v1/partner/test-series/42`. For example, to switch a paid draft to free, submit `{"access_type":"free","price":0}`. The complete resulting draft must be valid. A supplied language_ids array replaces all selections. Set description to null to clear it. Status, ownership and counts are server-managed.

## Thumbnail

Send one JPEG or PNG as multipart field `file`. The maximum input size is 5 MiB and 12 megapixels. The backend converts to PNG with a maximum side of 2048 pixels and rejects output over 5 MiB. A new upload replaces the previous thumbnail. Fetch the returned root-relative `thumbnail_url` from the backend origin with the bearer token as a blob. It uses the detail endpoint with `?thumbnail=true`. Omit the flag for JSON. Configure [private storage](../README.md#private-files) for Render.

## Summary and archive

Example response for `GET /api/v1/partner/test-series/42/summary` after editing and uploading a thumbnail.

```json
{
  "success": true,
  "message": "Test series summary",
  "data": {
    "id": 42,
    "series_code": "TS0123456789ABCDEF0123456789ABCDEF",
    "title": "IBPS PO Prelims 2027",
    "status": "draft",
    "version": 1,
    "total_tests": 0,
    "total_questions": 0,
    "total_languages": 1,
    "has_thumbnail": true,
    "access_type": "free",
    "price": 0,
    "currency": "INR",
    "validity_days": 90
  }
}
```

[Individual test management](INDIVIDUAL_TESTS.md) updates total_tests and total_questions automatically. The latter sums the expected question counts of non-deleted tests. Disable all free previews before switching a paid series to free. Only drafts and rejected series allow edits, thumbnail changes and archiving. DELETE archives the record, retaining its revisions and media. Archived series disappear from the list and return 404 on subsequent reads and writes.

Handle 401 for invalid sessions, 403 for unapproved partners or other roles, 404 for unavailable or unowned resources, 409 for locked states and 422 for invalid input. Uploads can also return 411, 413, 429 or 503.

[Import the seven Postman requests](../test-series.postman_collection.json) into an isolated environment. Set access_token privately and replace exam_id, stage_id and language_id with valid values. Select a synthetic file for the thumbnail step. The last request archives the sample draft.
