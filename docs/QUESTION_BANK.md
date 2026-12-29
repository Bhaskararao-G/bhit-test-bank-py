# Partner question bank

Use an approved partner's bearer access token. All paths are relative to `/api/v1/partner`. The server derives ownership from the session. An inactive or deleted account cannot authenticate. Other roles and unapproved partners receive 403. Other partners' question IDs return 404.

| Verb | Path | Result |
| --- | --- | --- |
| POST | `/questions` | 201 with the active question and version 1 |
| GET | `/questions` | 200 with items, total, page and page_size |
| GET | `/questions/{id}` | 200 with current content including the answer key |
| PATCH | `/questions/{id}` | 200 with the updated question |
| DELETE | `/questions/{id}` | 200 with the deleted ID. Old revisions remain stored |
| PATCH | `/questions/{id}/deactivate` | 200 with the inactive question |
| PATCH | `/questions/{id}/activate` | 200 after checking the current syllabus and expertise |
| POST | `/question-images` | 201 with image_id and content_type |

## Create a question

Choose active IDs from the catalog. The exam and subject must belong to the approved expertise. The stage must belong to the exam. The selected topic must be mapped to the stage and subject. Use the `SINGLE_MCQ` type and an active difficulty level. IDs below are examples.

```json
{
  "exam_id": 1,
  "stage_id": 1,
  "subject_id": 1,
  "topic_id": 2,
  "difficulty_level_id": 1,
  "question_type_id": 1,
  "translations": [
    {"language_id": 1, "question_text": "20% of 500?", "explanation": "Divide 500 by five."},
    {"language_id": 2, "question_text": "500 లో 20% ఎంత?"}
  ],
  "options": [
    {"key": "A", "translations": [{"language_id": 1, "text": "50"}, {"language_id": 2, "text": "50"}]},
    {"key": "B", "translations": [{"language_id": 1, "text": "100"}, {"language_id": 2, "text": "100"}]}
  ],
  "correct_option": "B",
  "tag_ids": []
}
```

Use 1–10 approved languages, 2–10 distinct options with uppercase single-letter keys, one correct key and up to 50 distinct active tags. Each option must cover exactly the same languages as the question. A translation needs text, an image or both. The explanation is optional. The server rejects invalid data with 422 and duplicate questions with 409. Duplicate matching compares the same partner, exam, stage, topic, translated prompts and option content, including image IDs. It ignores option order, answer changes, explanations and repeated whitespace.

The response envelope contains `success`, `message` and `data`. For create, detail, edit and status operations, `data` includes the question fields plus `id`, `question_code`, `version`, `status`, `total_options`, `created_at` and `updated_at`. Keep the answer key in the partner UI only.

## Search and edit

Use `GET /questions?q=500&status=active&page=1&page_size=20`. Search matches the question code or translated prompt. Filters include exam_id, stage_id, subject_id, topic_id, difficulty_level_id, question_type_id, language_id and tag_id. When supplied, language_id limits prompt search to that language. Both active and inactive items are included by default. Results are newest ID first with page sizes from 1 to 100. The list omits answers, explanations and options.

Send only changed fields. Arrays replace the whole array. For example, `PATCH /questions/42?expected_version=1` with `{"tag_ids":[3]}` creates version 2 if the tags changed. Pass the last seen version to detect concurrent changes. Reload after 409. Edits keep inactive questions inactive. Activation, deactivation and deletion take no body. Deletion removes the question from the bank and releases its duplicate check.

## Images

Upload one JPEG or PNG as multipart field `file` (maximum 5 MiB and 12 megapixels). The server converts it to PNG with a maximum side of 2048 pixels and rejects converted files over 5 MiB. A sample response is `{"success":true,"message":"Question image uploaded","data":{"image_id":7,"content_type":"image/png"}}`.

Set `image_id` on a question or option translation, for example `{"language_id":1,"image_id":7}`. Use a local preview before saving. After saving, fetch `GET /questions/42?image_id=7` as an authenticated blob. The image must be attached to that question's current revision. Storage keys are private. Images are retained for historical versions. Unattached uploads currently have no automatic cleanup.

Render requires the [private storage configuration](../README.md#private-files) for images. Missing storage returns 503. Invalid file types return 422 and oversized uploads return 413.

## Exercise the workflow

Import the [Postman collection](../questions.postman_collection.json) into a test environment. Set access_token privately and replace the example catalog IDs. The collection creates a question, uses its ID for later operations, and soft-deletes it. Select a synthetic file before running the optional upload.
