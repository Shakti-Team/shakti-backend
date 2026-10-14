# Shakti backend architecture audit — 2026-10-14

## Verified architecture

- Flutter client: `D:\My Project\Shakti\Shakti-Main`; it uses Firebase Auth, `SharedPreferences`, and `AuthWrapper` for session restoration.
- API: FastAPI entry point is `app/main.py`; routes use async SQLAlchemy sessions from `app/database.py`.
- Data: local SQLite is supported; deployed configuration targets PostgreSQL via `asyncpg`. Alembic has one existing safety-core migration.
- Shared cache: `app/cache/redis_client.py` provides an async Redis pool; it was previously only a cache dependency.
- Media: community images are local/public routes; evidence has an R2 presigned-upload path and a legacy FastAPI file-proxy path.

## Confirmed findings and implemented fixes

| Severity | Finding | Location | Status |
| --- | --- | --- | --- |
| Critical | OTPs, attempt counters, and rate limits were process-local; OTP values were logged and demo codes bypassed verification. | `app/routes/users.py` | Replaced with `app/services/otp_service.py`: HMAC-protected Redis challenge, TTL, request/IP throttling, resend cooldown, atomic single use, attempt limit. Demo output is explicit non-production configuration only. |
| Critical | A bearer token payload was decoded without signature verification; `x-user-id` and phone headers could impersonate a user. | `app/routes/users.py` | Requests now require Firebase Admin verification. Legacy header authentication is disabled by default and cannot operate in production. |
| Critical | Friends and live-location routes independently decoded unsigned JWT payloads and accepted caller identity headers. | `app/routes/friends.py`, `app/routes/location.py` | Both now use the central Firebase-verified identity dependency. |
| Critical | Parental-monitoring routes independently decoded unsigned JWT payloads and accepted caller identity headers. | `app/routes/parental.py` | The router now uses the central Firebase-verified identity dependency. |
| Critical | Legacy social routes treated the bearer token text itself as a user ID. | `app/routes/social.py` | The router now uses the central Firebase-verified identity dependency. |
| High | AI assistant requests accepted a client-selected user ID, allowing a caller to select another account's context. | `app/routes/ai.py` | Authenticated AI context now comes only from the verified Firebase token; guests are anonymous. |
| Critical | Evidence endpoints trusted body/form `user_id`; raw evidence was saved under public static uploads. | `app/routes/evidence.py`, `app/main.py` | Endpoints now derive ownership from authentication, use private unpredictable R2 keys, enforce object ownership, file type/size checks, and short-lived download URLs. The broad static upload mount has been removed. |
| High | CORS allowed every origin while credentials were enabled. | `app/main.py` | CORS is now allow-list based, with a development localhost default. |
| High | Startup declared health before DB/Redis initialization completed. | `app/main.py` | Required initialization occurs before startup finishes; continuous cleanup runs as a managed background task. |
| Medium | Feed/history lookup indexes were incomplete and no migration covered them. | `app/models/sql_models.py`, `alembic/versions/b8d91e0c4a22_add_scaling_indexes.py` | Added additive indexes for phone lookup, lower-case username lookup, evidence history, feed ordering, and location history. |
| Medium | Phone identity was manually transformed to Indian numbers and login used suffix wildcard matching. | `app/routes/users.py` | Authentication paths use `phonenumbers` E.164 normalization and exact legacy variants only. |

## Risks intentionally not auto-changed

- Existing deployed phone rows can contain duplicates/non-E.164 values. A unique phone constraint is therefore not included; normalize and review conflicts first.
- This repository has no configured SMS/WhatsApp provider. OTP issuance is secure but delivery must be wired to the existing selected provider before production login can work.
- Firebase Admin credentials must be configured on every production replica; otherwise all authenticated API access correctly fails closed.
- Public community media remains local for backward compatibility. Move it to a dedicated public R2 prefix only after the public media domain is configured.

## Prioritized next actions

1. Configure Redis TLS, Firebase Admin, SMS delivery, PostgreSQL, and private R2 in staging.
2. Run the migration and normalize phone data before adding a reviewed unique constraint.
3. Move public community/avatars to a separate R2 public prefix; never move evidence there.
4. Load test staging using the included plan before setting capacity targets.
