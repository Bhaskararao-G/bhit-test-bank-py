# BHIT student authentication

FastAPI, SQLAlchemy and MySQL 8. Run commands from the repository root in PowerShell.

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
  "password": "ExamplePass@123",
  "confirm_password": "ExamplePass@123"
}
```

Passwords must contain 12–128 characters. National numbers use PHONE_REGION (IN by default). International numbers can include a leading + and country code. Responses include success, message and data. Registration returns 201, duplicates 409, invalid input 422, failed authentication 401 and throttled requests 429.

Access tokens expire after 30 minutes. Each refresh token expires after seven days or on use. Logout revokes that refresh token. An issued access token remains valid until expiry unless the account is disabled or loses the student role.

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
