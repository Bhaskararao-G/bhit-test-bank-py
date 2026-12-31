# Student portal

All paths start at `/api/v1`. Use the bearer token for the matching role. See the running service's `/docs` for query parameters. Send JSON bodies only where indicated. Read the JSON envelope's `data` field, except for image downloads.

## Publication

Use the [admin review process](ADMIN_SERIES.md) first. Partners can call these actions from the series list.

| Method | Path | Effect |
| --- | --- | --- |
| PATCH | `/partner/test-series/{id}/publish` | Recheck readiness and publish an approved or unpublished free series. |
| PATCH | `/partner/test-series/{id}/unpublish` | Hide from discovery and stop new enrollments. Retain existing access until expiry. |

Each change creates a review history event. Publication leaves tests, sections, assignments and their question revisions locked. Paid series cannot be published in this release.

## Discovery and access

Public GET routes need no token. Lists accept `page`, `page_size`, `q`, `category_id`, `exam_id` and `language_id`.

- `/test-series` and `/partners/{partner_id}/test-series` return paginated series.
- `/test-series/{series_id}` returns details. Add `?thumbnail=true` to fetch an available thumbnail.
- `/test-series/{series_id}/tests` returns test metadata without questions.

Students register and sign in through `/auth/register` and `/auth/login`. Read `GET /auth/me`. Update the name and language with `PATCH /student/profile` and `{"name":"Asha","preferred_language":"te"}`. Use `POST /auth/logout` with the refresh token to sign out.

The following paths start with `/student` after the API prefix.

| Method | Path | Screen |
| --- | --- | --- |
| GET | `/dashboard` or `/dashboard/summary` | Counts, resume links, upcoming and recent attempts |
| POST | `/test-series/{series_id}/enroll` | Free enrollment. Save the returned enrollment ID. Duplicate enrollment returns 409. |
| GET | `/enrollments` or `/enrollments/{enrollment_id}` | My Test Series. Use `enrollment_id` for this route and `id` for the series. |
| GET | `/test-series/{series_id}/tests` | Tests with availability, attempt counts and last attempt ID |
| GET | `/tests/upcoming` | Future tests within enrolled access |
| GET | `/tests/{test_id}/instructions` | Time limits, schedule, marking rules and instructions |

## Attempt workflow

1. Send `POST /tests/{test_id}/start`. Save the attempt `id`. A second start returns the active attempt. An expired or exhausted test returns 409.
2. Read `GET /attempts/{id}/questions`. Preserve the question and option order. Use the original option key in saves even if the on-screen order is shuffled. Request attached images from the same path with `?image_id=7` and authorization.
3. Send `PUT /attempts/{id}/answers/{question_id}` with `{"selected":"A"}` or `{"selected":null}` to clear. Use `PATCH /attempts/{id}/questions/{question_id}/review` with `{"flagged":true}`. A flagged answer still counts.
4. Read `GET /attempts/{id}` or `/attempts/{id}/summary` for progress. Use `POST /attempts/{id}/submit` for final submission. It is safe to repeat if the connection drops.

Timestamps are UTC. Use `server_time` and `section_deadline` for the countdown. A timed section exposes only its own questions. Refresh the question list when the section changes. The overall deadline is the earliest of duration, scheduled end and enrollment expiry. Answer changes after that deadline fail. The server finalizes an abandoned test on the next relevant request, using the deadline as the submission time. No background worker is required.

## Results, history and analysis

- `GET /attempts` returns the student's attempts in reverse order. Check `result_available` and `solutions_available` independently.
- `GET /attempts/{id}/result` and `GET /attempts/{id}/section-analysis` use the result release policy. Each correct answer earns the effective marks. Wrong answers deduct the effective penalty. Skipped questions score zero.
- `GET /attempts/{id}/solutions` uses the answer review policy and supports the same image query. Hidden results and unavailable solutions return 403.
- `GET /performance` and `GET /performance/subjects` use released scores only. Accuracy is correct divided by attempted. Mean score averages each released attempt's percentage.

To smoke-test, publish a free approved series, enroll a student, unpublish and verify the existing enrollment still opens. Save an answer, refresh, submit and compare the section breakdown with the history. Use `python -m pytest tests/test_student.py` for automated checks.
