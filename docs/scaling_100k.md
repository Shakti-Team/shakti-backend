# Scaling for 100,000 registered users

100,000 registered users is a data-volume goal, not a concurrency guarantee. The service is designed to scale across API replicas when PostgreSQL, Redis, Firebase verification, and R2 are configured as shared services. Capacity must be measured in staging.

- Use managed PostgreSQL and track total connections: `replicas × (pool_size + max_overflow)`. Reduce the current defaults before adding replicas if provider limits are lower.
- Use managed Redis/TLS for OTP state and rate limits. Do not use process memory for shared security state.
- Direct clients to R2/CDN for public media and direct private presigned URLs for evidence; FastAPI should not proxy ordinary media bytes.
- Apply the feed/history indexes in the migration and use bounded pagination. Review slow queries with safe staging `EXPLAIN ANALYZE`.
- Keep emergency actions synchronous or backed by a durable delivery mechanism. FastAPI in-process tasks do not survive process restart.
