# Authentication and OTP policy

Protected backend routes accept Firebase ID tokens verified by Firebase Admin. A token's JSON payload is never treated as proof of identity. The legacy `x-user-id` / `x-phone-number` compatibility mode requires `ALLOW_INSECURE_DEV_AUTH=True` and is blocked in production.

OTP state uses Redis and is shared across replicas: five-minute expiry, hashed codes, request limits by phone and IP, resend cooldown, five invalid-attempt limit, and atomic one-time consumption. Redis loss makes OTP operations fail safely in production; no in-process production fallback exists.

Use a long unique `OTP_HASH_SECRET` per environment, `rediss://` for managed Redis TLS, and `REDIS_REQUIRED_FOR_OTP=True` in production. `OTP_DEMO_MODE` is development-only and must remain false in production. Integrate the generated OTP with an approved SMS/WhatsApp provider; the repository currently contains no provider implementation.

The Flutter `AuthWrapper` currently allows a cached boolean to open Home while server verification runs. That preserves offline safety behavior but is not backend authorization. Server calls must always use a valid Firebase token; for a stricter online policy, remove the SharedPreferences shortcut in a separately tested Flutter change.
