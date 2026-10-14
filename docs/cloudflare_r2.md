# Cloudflare R2 media design

Evidence is private. The API issues an authenticated, short-lived direct-upload URL for `private/evidence/<authenticated-user-id>/<random-id>`. On registration it checks the uploaded object exists and stores the stable object key, not a temporary URL. Downloads are generated per authorized request as short-lived presigned URLs.

Set `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_ENDPOINT_URL`, and `R2_BUCKET_NAME`. The R2 token must be scoped to the intended bucket only. Do not configure public bucket access for evidence.

For public avatars/community media, create a separate public prefix or bucket and configure `R2_PUBLIC_BASE_URL` only after a verified Cloudflare custom domain is live. Existing `/uploads/community` routes remain for compatibility; they should be migrated incrementally. Do not store a presigned URL as permanent profile metadata.

The legacy `/api/evidence/upload` endpoint is bounded to `MAX_UPLOAD_BYTES` for migration. New clients should call `/api/evidence/upload-url`, upload directly to R2, then call `/api/evidence/register`.
