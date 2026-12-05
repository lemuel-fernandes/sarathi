# Persistence

Cases and approvals use a repository interface with two implementations:

| Backend | Setting | Use |
| --- | --- | --- |
| Memory | `SARATHI_PERSISTENCE_BACKEND=memory` | Tests and local development |
| SQL | `SARATHI_PERSISTENCE_BACKEND=postgres` | Durable deployments |

The SQL adapter uses SQLAlchemy with JSON payload columns and composite
`(tenant_id, id)` primary keys. The same adapter runs on Postgres in deployments
and on SQLite in tests.

```sh
SARATHI_PERSISTENCE_BACKEND=postgres
SARATHI_DATABASE_URL=postgresql+psycopg://user:password@host:5432/sarathi
```

At startup the API calls `create_all` for the `cases` and `approvals` tables.
There is no migration tool yet; schema changes are applied by recreating tables
or adding migrations before a production rollout.

Docker Compose sets the Postgres backend and points at the bundled Postgres
service. The API waits for the Postgres health check before starting. With the
memory backend, cases and approvals are lost on restart.

## Stored fields

The full Pydantic case document is stored, including reasons, audit entries,
investigation evidence, citations, and approval references. This keeps reads
consistent with the API contract and makes tenant isolation a query condition.
The `pack`, `status`, and `created_at` columns are projected for filtering and
ordering.

## Limits

- No Alembic migrations or schema version checks.
- No row-level security; tenant isolation is enforced in repository queries.
- No archival or retention policy.
- Device freeze state is still in the tool service memory and is not persisted.
