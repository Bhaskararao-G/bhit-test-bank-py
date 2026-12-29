# Admin review of partner test series

Sign in at `POST /api/v1/admin/auth/login` and send `Authorization: Bearer <admin_token>`. Use the [Postman collection](../admin-series.postman_collection.json) with test data. The approval and rejection examples use separate pending IDs to avoid conflicting decisions.

| Method | Path under `/api/v1/admin/test-series` | Result |
| --- | --- | --- |
| GET | `?status=pending_review&page=1&page_size=20` | Review queue in `data.items`, plus total, page and page_size |
| GET | `/{id}` | Current series, partner, tests, sections, question snapshots and answers |
| PATCH | `/{id}/approve` | Approve without publishing. Send no body. |
| PATCH | `/{id}/reject` | Return for corrections with a required reason |

Omit status to list all unarchived series, including drafts. Search by title or series code with `q`. Filters include `exam_id`, `stage_id`, `language_id` and `access_type`. Page size ranges from 1 to 100. On the detail route use `?thumbnail=true` or `?image_id=123` for an assigned image. Keep answer keys and images private.

## Reject and request corrections

Send 1–1000 characters after trimming whitespace. The partner sees the reason in their [review history](SERIES_SUBMISSION.md).

```json
{"reason":"Correct the answer to question 4 in the reasoning section."}
```

Example response

```json
{
  "success": true,
  "message": "Test series rejected",
  "data": {
    "series_id": 42, "version": 1, "status": "rejected",
    "reason": "Correct the answer to question 4 in the reasoning section.",
    "reviewed_at": "2026-12-29T09:30:00", "review_id": 18
  }
}
```

Approval returns the same fields with status `approved` and a null reason. Both decisions record the reviewer and timestamp. Only `pending_review` accepts decisions. Rejected content can be edited and resubmitted. Approved content remains locked.

Refresh on 409 for a conflicting decision or ineligible partner. Approval rechecks content and returns 422 with `data.errors` if validation fails. The submission stays pending so the reviewer can reject with feedback. Missing or archived series return 404. Invalid credentials return 401 and non-admin accounts receive 403.
