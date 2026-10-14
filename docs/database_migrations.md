# Database migration and rollback

Run migrations against a backed-up staging or production PostgreSQL database:

```powershell
$env:DATABASE_URL = 'postgresql+asyncpg://USER:PASSWORD@HOST:5432/shakti_db'
alembic upgrade head
```

`b8d91e0c4a22_add_scaling_indexes.py` only adds indexes. It does not mutate or delete data. It intentionally does **not** add a unique phone constraint because historical phone values may not yet be normalized.

Before enforcing phone uniqueness, use a staging copy to normalize all parseable values to E.164, list duplicate canonical values, resolve each conflict manually, then create a separately reviewed unique index. Do not merge user accounts automatically.

Rollback the new indexes only if required:

```powershell
alembic downgrade 4267899ba75b
```

For a large PostgreSQL table, schedule index creation in a maintenance change and use PostgreSQL `CREATE INDEX CONCURRENTLY` outside Alembic's normal transaction. This migration uses portable transactional index operations for the current project size; measure lock behavior first.
