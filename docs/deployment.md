# Deployment checklist

1. Use PostgreSQL with SSL (`DATABASE_URL`) and a connection budget shared across all API replicas. Current pool capacity is up to 80 connections per process; set replica count and provider limits before scaling.
2. Run `alembic upgrade head` during release, after a tested backup.
3. Set `ENVIRONMENT=production`, a specific HTTPS `ALLOWED_ORIGINS` list, `TRUSTED_HOSTS`, Firebase Admin credentials, Redis TLS URL, `REDIS_REQUIRED_FOR_OTP=True`, and a random `OTP_HASH_SECRET`.
4. Configure private R2 and an SMS provider integration. Verify a user cannot request or read another user's evidence.
5. Probe `/api/monitoring/liveness` for process liveness and `/api/monitoring/ready` for dependencies. Readiness is unavailable when database or production-required Redis is unavailable.
6. Roll back application code first if needed. The added migration is additive; roll it back only if index removal is necessary.

Never upload `.env`, Firebase JSON keys, R2 secrets, or OTP values. Configure alerts for 5xx rate, auth/OTP failures, DB pool saturation, Redis failures, R2 errors, and readiness failures.
