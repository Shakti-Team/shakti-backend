# Staging load-test plan

Do not run load tests against production without approval. Use a separate staging database, Redis, Firebase test project, R2 test bucket, and SMS mock.

Stage workloads at 100, 500, and 1,000 virtual users. Measure authenticated `/api/users/me`, community feed reads, location updates, OTP request/verify through a mock provider, and R2 direct-upload metadata separately from CDN/R2 byte delivery. Record p50/p95/p99 latency, errors, throughput, CPU/memory, PostgreSQL query and connection metrics, and Redis latency.

Set pass/fail targets with the deployment owner before testing. No capacity result has been measured by this change.
