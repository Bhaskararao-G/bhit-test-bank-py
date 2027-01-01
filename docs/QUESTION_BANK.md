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
| GET | `/questions/import/template` | Excel workbook for one approved syllabus |
| POST | `/questions/import/validate` | Preview valid, invalid and duplicate rows |
| POST | `/questions/import/confirm` | Save valid questions as active version 1 |

## Import an Excel workbook

1. Request `/questions/import/template?exam_id=1&stage_id=1&subject_id=1&language_ids=1&language_ids=2`. Repeat `language_ids` for each approved language. Read the response as a blob and save it as `questions.xlsx`.
2. Fill rows 2–501 on **Questions**. Keep the template headers and hidden context intact. Choose Topic and Difficulty from the dropdowns, select `SINGLE_MCQ` and provide the correct letter. Fill 2–5 consecutive options starting with A in every selected language. Explanations are optional. English uses `Question` and `Option_A`, while Telugu uses `Question_TE` and `Option_A_TE`. Only Questions is imported. The sample sheet is for reference.
3. Send the completed .xlsx as multipart field `file` to `/questions/import/validate`. The file limit is 5 MiB. Use text and numbers, with no images, macros or formulas. A successful response includes these fields inside `data`.

```json
{
  "import_id": 101, "total_rows": 2, "valid_rows": 1, "invalid_rows": 1,
  "duplicate_rows": 0, "can_import": true,
  "errors": [{"row_number": 3, "column": "Correct Answer", "message": "Correct answer must match an available option"}],
  "rows": [
    {"row_number": 2, "question_text": "2 + 3?", "topic": "Percentages", "difficulty": "Easy", "correct_option": "B", "status": "valid", "errors": []},
    {"row_number": 3, "question_text": "3 + 4?", "topic": "Percentages", "difficulty": "Easy", "correct_option": "E", "status": "invalid", "errors": [{"row_number": 3, "column": "Correct Answer", "message": "Correct answer must match an available option"}]}
  ]
}
```

4. Review the preview. The bank remains unchanged until confirmation. Correct and revalidate the file or send `{"import_id":101,"skip_invalid":true}` to `/questions/import/confirm` within 24 hours. The default `false` requires every row to be valid. With `true`, both invalid rows and duplicates are skipped. At least one valid row is required.
5. Refresh the question list on success. The example returns `{"import_id":101,"total_rows":2,"imported":1,"skipped":1}` in `data`. A repeated confirmation returns 409. Revalidate if the bank or syllabus has changed. Expired previews return 410 until removed on that partner's next validation. Unknown or other partners' previews return 404.

The API stores parsed valid content temporarily and clears it on confirmation. It does not retain the uploaded workbook. Imports create new questions only and do not attach them to tests.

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
