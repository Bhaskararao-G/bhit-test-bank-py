# Submit a test series for review

Use an approved partner's bearer token and the **series ID** from [series management](TEST_SERIES.md). All paths below start with `/api/v1/partner/test-series/{series_id}`. Both POST requests take an empty body.

| Method | Path | When to use it |
| --- | --- | --- |
| GET | `/validate` | Check readiness when opening the review screen or after edits. |
| GET | `/preview` | Show ordered tests, sections and questions with effective marks and pinned answers. Keep this response private to the author. |
| POST | `/submit` | Send a complete draft for review. |
| GET | `/review-history` | Show events across revisions, oldest first, including any rejection reason. |
| POST | `/resubmit` | Send a corrected rejected series back for review. |

## Enable the submit button

Validation returns HTTP 200 even for an incomplete series. Enable the action named by `data.action` only when `data.can_submit` is true. A series with no tests returns the following example.

```json
{
  "success": true,
  "message": "Series validation completed",
  "data": {
    "series_id": 42, "version": 1, "status": "draft",
    "can_submit": false, "action": "submit",
    "total_tests": 0, "valid_tests": 0, "invalid_tests": 0,
    "errors": [{"message": "Add at least one test"}]
  }
}
```

Show each error's message. Use any returned `test_id`, `section_id`, `question_id` and `assignment_id` to link to the affected content. Check the active syllabus, translations, available bank questions, test schedule, counts, marks and timed section allocations. Editing a bank question does not update its pinned revision.

## Handle submission

Both POST operations recheck readiness. A successful draft submission returns HTTP 200.

```json
{
  "success": true,
  "message": "Series submitted for review",
  "data": {
    "series_id": 42, "version": 1, "status": "pending_review",
    "submitted_at": "2026-12-29T08:15:00", "review_id": 17
  }
}
```

While pending review, disable editing for the series and its tests, sections and question assignments. [Admin review](ADMIN_SERIES.md) can approve the series or return it for corrections. Approval does not publish content.

- **422** for incomplete content includes the validation report in `data`. The status stays unchanged.
- **409** indicates a conflicting state. Refresh the series before retrying.
- **401 / 403** indicate missing or invalid credentials or insufficient access.
- **404** includes archived series and series belonging to another partner.

Import the [Postman collection](../series-submission.postman_collection.json). Set `base_url` including `/api/v1`, a private `access_token`, and a complete draft's `series_id`. Use test data because submitting locks the draft. Run the last request only with a corrected `rejected_series_id`.
