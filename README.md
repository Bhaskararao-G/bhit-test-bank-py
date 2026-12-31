# BHIT authentication, exam catalog and partners

FastAPI, SQLAlchemy and MySQL 8. Run commands from the repository root in PowerShell.

## Student portal and publishing

Run `python -m alembic upgrade head` through revision `129165ddf4c0` before deploying the portal. The [student guide](docs/STUDENT_PORTAL.md) describes free series publication, enrollment, timed attempts, and result release.

## Admin test series review

See the [admin review guide](docs/ADMIN_SERIES.md) and [Postman collection](admin-series.postman_collection.json) to review, approve or reject partner submissions.

## Partner test series submission

Run `alembic upgrade head` through revision `febb82692b32`. See the [submission guide](docs/SERIES_SUBMISSION.md) and [Postman collection](series-submission.postman_collection.json) for validation, private preview, submission, history and resubmission.

## Assign questions to tests

Apply `alembic upgrade head` through revision `1688a02d8768`. See the [assignment guide](docs/TEST_QUESTIONS.md) and [Postman collection](test-questions.postman_collection.json) for manual selection, automatic proposals, revision pinning, marks and order.

## Partner test sections

Apply `alembic upgrade head` through revision `9401417db456`. See the [section management guide](docs/TEST_SECTIONS.md) and [Postman collection](test-sections.postman_collection.json) for ordering, marking and time allocation.

## Individual partner tests

Run `alembic upgrade head` through `614ffc1e6a99` to configure mock and scheduled tests under an editable series. See the [five API operations](docs/INDIVIDUAL_TESTS.md) and [Postman collection](individual-tests.postman_collection.json).

## Partner test series

Apply migration `775702fd14a3` with `alembic upgrade head`. Approved partners can manage their own draft series. See the [API guide](docs/TEST_SERIES.md) and [Postman collection](test-series.postman_collection.json).

## Partner question bank

Apply `alembic upgrade head` through revision `26d58d0e5b90`. See the [eight API operations and examples](docs/QUESTION_BANK.md) and [Postman collection](questions.postman_collection.json). Only approved partners can access their own bank. Text questions work without file storage.

## Partner onboarding

Individual partners can skip the profile form. Registration returns `profile_completed: true`, and with default document settings, login shows 75% completion and `next_step: "select_expertise"`. Valid expertise brings completion to 100%. Submission and admin approval are still required. For approved individuals without a display name, the public directory shows their registered name. Institutes, publishers and organizations must complete their business profile and address.

Install the updated requirements and run `alembic upgrade head` in the virtual environment before serving the new routes. Migration `f3125b117dd8` adds seven tables. Review the API in `/docs`. Paths below start at `/api/v1`.

| Caller | Workflow |
| --- | --- |
| New partner | POST /partner/auth/register then POST /partner/auth/login |
| Partner | PATCH /partner/profile, PUT /partner/expertise, POST /partner/documents, GET /partner/onboarding-status |
| Partner | POST /partner/submit-for-approval, GET /partner/dashboard and GET /partner/approval-history |
| Admin | GET /admin/partners?status=pending_review, GET /admin/partners/{id}/documents, PATCH /admin/partner-documents/{id}/verify or /reject |
| Admin | PATCH /admin/partners/{id}/approve, /reject, /suspend or /reactivate |
| Public | GET /partners and GET /partners/{id} show approved, active partners |

Documents and logos are optional by default for all partner types. After profile and expertise are complete, use `can_submit` and `next_step` from onboarding status to allow submission without uploads. Admins must verify any submitted documents before approval. A rejected document also rejects the application. Remove the rejected file before resubmission and replace it if required. Only draft and rejected applications allow edits. Suspension removes directory visibility and leaves read-only access.

### Private files

Local development uses the ignored `.partner-files/` directory. Keep it outside static file mounts. Render refuses local storage. For Render, set `PARTNER_STORAGE=s3`, `PARTNER_S3_BUCKET`, `AWS_DEFAULT_REGION` and AWS credentials through the service environment. Set `PARTNER_S3_ENDPOINT` for a custom HTTPS endpoint. Use a private bucket with GetObject, PutObject and DeleteObject access under `partners/`. With `PARTNER_STORAGE=disabled` or missing storage, file operations return 503. Applications without files can still be submitted and approved under the default rules.

Unset `PARTNER_REQUIRED_DOCUMENTS` for optional uploads, or supply a JSON object mapping individual, institute, publisher and organization to required document type arrays. Use `[]` for each type with no requirements. Upload one file per type as multipart fields `file` and `document_type`. Logos take only `file` at /partner/profile/logo. Maximum 5 MiB per file, JPEG/PNG up to 12 megapixels or PDF for verification documents. PDF checks only inspect the header and end marker. There is no malware scanner.

### Try the workflow

Import [the partner Postman collection](./partner.postman_collection.json) against an isolated, seeded database with a test admin. Set admin_identifier, admin_password, partner_email, partner_mobile and partner_password in a private Postman environment. Skip Upload identity proof, Download document and Verify document for onboarding without files. Otherwise select a synthetic PNG or JPEG for upload. Run in order with unused registration details. This creates and reviews a real test account in the target database.

## Existing local setup

This workspace has a gitignored virtual environment and an isolated development MySQL instance on port 13316. If MySQL has stopped, restart it in its own terminal.

```powershell
mysqld --no-defaults --datadir="$PWD\.mysql-test\data" --bind-address=127.0.0.1 --port=13316 --mysqlx=OFF --console
```

The app uses a database-specific user. Keep the local bootstrap credentials in .mysql-test private. Do not run the initialization SQL again.

## Fresh installation

Use Python 3.12 and MySQL 8. Create a database named `bhit_test_bank` with utf8mb4 and grant a dedicated local user access to that database, including schema migration privileges.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
```

Set JWT_SECRET to the generated value and update DATABASE_URL with your MySQL connection details. URL-encode special characters in the password. Keep .env private.

## Run

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Open [Swagger UI](http://127.0.0.1:8000/docs) or import [the Postman collection](student-auth.postman_collection.json). Run the requests in order. Postman captures tokens on login and refresh. Use test credentials only.

## Student endpoints under `/api/v1/auth`

| Method | Path | Input |
| --- | --- | --- |
| POST | /register | JSON example below. Email and preferred_language are optional. |
| POST | /login | JSON with identifier (mobile or email) and password |
| GET | /me | Authorization header with Bearer followed by the access token |
| POST | /refresh | JSON with refresh_token. Replace both tokens after success. |
| POST | /logout | JSON with refresh_token. Discard both tokens locally. |

```json
{
  "name": "Student",
  "mobile": "9876543210",
  "email": "student@example.com",
  "preferred_language": "en",
  "password": "Demo@123",
  "confirm_password": "Demo@123"
}
```

New student, partner and admin passwords must contain exactly 8 characters. Existing passwords still work at login. Only individual partners can omit business_name or clear it with null or blank text. Apply migration ea8f42074a91 before using this change.

National numbers use PHONE_REGION (IN by default). International numbers can include a leading + and country code. Responses include success, message and data. Registration returns 201, duplicates 409, invalid input 422, failed authentication 401 and throttled requests 429.

Access tokens expire after 30 minutes. Each refresh token expires after seven days or on use. Logout revokes that refresh token. An issued access token remains valid until expiry unless the account is disabled or loses the student role.

## Admin setup and master data

Check DATABASE_URL before running these commands. The admin command prompts for a unique phone number, name, optional email and a password with confirmation. It never promotes an existing student. There are no default credentials or public admin signup routes.

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m app.manage seed
.\.venv\Scripts\python.exe -m app.manage create-admin
```

Seeding is optional. It inserts an illustrative English and Telugu catalog with sample banking mappings, not a complete official syllabus. Repeating the command skips known codes and mappings, including inactive and deleted records. Changing a seed code makes the old code eligible for insertion again. Seeded rows have null creator IDs.

Sign in at `POST /api/v1/admin/auth/login` with the same identifier and password fields as student login. Use the access token in Swagger's **Authorize** dialog. Both roles use the existing refresh, logout and profile endpoints. A change to the account role invalidates existing tokens.

Run the [catalog Postman collection](catalog.postman_collection.json) in order using the collection runner against a disposable database. Set `admin_identifier` and `admin_password` privately in your environment. Requests pass IDs and tokens through local run variables. The last folder soft deletes the demo records.

### Catalog endpoints

For each resource below, use `/api/v1/admin/{resource}` to list (GET) or create (POST). Append `/{id}` for GET, PATCH or soft DELETE. PATCH `/{id}/status` with `{"is_active": false}` to deactivate. Public GET endpoints use `/api/v1/{resource}` and `/api/v1/{resource}/{id}` and return only active records without audit fields.

| Resource | Additional required fields on creation | List filters |
| --- | --- | --- |
| exam-categories | slug | |
| exams | slug, exam_category_id | category_id |
| exam-stages | exam_id | exam_id |
| subjects | | exam_id, stage_id |
| topics | subject_id, optional parent_id | subject_id, parent_id, exam_id, stage_id |
| exam-subjects | stage_id, subject_id | exam_id, stage_id, subject_id |
| exam-topics | exam_subject_id, topic_id | exam_id, stage_id, subject_id, exam_subject_id, topic_id |
| languages, difficulty-levels, question-types, tags | | |

Named records require `code` and `name_en` and accept `name_te` and `description`. Codes are uppercased except language codes such as `en` and `te`. Stage codes are unique per exam and topic codes per subject. Other codes are unique within their respective resources. Listings accept `image_url` and exams accept `conducting_body`. Mappings take only their foreign keys and optional display order.

Every list supports `q`, `page`, `page_size` (1–100), `sort_by` (display_order, id, created_at, plus code and name_en on named records) and `order` (asc or desc). Admins can filter by `is_active`. The response data contains items, total, page and page_size.

### Syllabus workflow

1. Create a category, exam and stage. Use a single stage for a one-stage exam. Fetch stages with `GET /api/v1/exams/{exam_id}/stages`.
2. Create reusable subjects and topics. Subtopics use a parent_id within the same subject. Stage ownership and subject ownership are fixed after creation.
3. POST `{"stage_id": 1, "subject_id": 2}` to `/api/v1/admin/exam-subjects`. Use the returned ID as exam_subject_id in the next request.
4. POST `{"exam_subject_id": 3, "topic_id": 4}` to `/api/v1/admin/exam-topics`. Map each desired topic explicitly. Replace example IDs with actual IDs.
5. Read the active syllabus with `GET /api/v1/subjects?stage_id=1` and `GET /api/v1/topics?stage_id=1&subject_id=2`.

Deactivate active dependents before their parents. Soft delete all dependent records before deleting a parent. Conflicts return 409. Invalid links and cycles return 422. The API tracks creation and last modification by user and UTC time.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Tests default to in-memory SQLite. To exercise MySQL, set TEST_DATABASE_URL to a separate empty test database with migrations applied. Tests use transaction rollback.

## Render test deployment

Create a Blueprint from this repository using `render.yaml`. Use a dedicated empty hosted MySQL database with a publicly trusted TLS certificate. Set DATABASE_URL in Render only, using the format `mysql+pymysql://USER:PASSWORD@HOST:PORT/DATABASE?charset=utf8mb4`. URL-encode the username and password separately. Never use the local .env file on Render.

The Blueprint configures a free Singapore web service, verifies the database certificate and hostname, and generates a JWT secret. Each startup applies Alembic migrations before launching one Uvicorn worker. Automatic deploys are disabled. Check `/health` for process liveness, then use `/docs` to exercise signup and login with synthetic data.

## Before deployment

This development version allows immediate login without mobile or email verification. Add verification before public registration. Use HTTPS and private secrets. Rate limits are per IP per process by default. For multiple workers use shared storage supported by limits, install its driver and set RATE_LIMIT_STORAGE. Only trust forwarded IP headers from your own proxy. Schedule cleanup of expired refresh token rows.
