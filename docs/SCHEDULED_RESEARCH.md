# Scheduled research

Saved research queries that run on their own at a fixed time (hourly, daily or
weekly, wall clock in the schedule's time zone, default `Asia/Kolkata` / IST).

> **Migration `0009_research_schedules` NEEDS OWNER APPROVAL.** It has not been
> applied to any real database. A build that contains it accepts only a database
> at `0009` (single required head), so apply it as `adr_migrator` with
> `alembic upgrade head` (after a `pg_dump`) before deploying the build.

## Pieces

| Piece | Where |
|---|---|
| Table `research_schedules` (tenant RLS) | `alembic/versions/0009_research_schedules.py` |
| Validation, next-run maths, store | `src/deep_research/control/schedules_store.py` |
| Control API routes | `src/deep_research/control/api.py` (`/control/schedules…`) |
| Worker | `src/deep_research/control/scheduler.py` |

The older file-driven runner `scripts/scheduled_research.py` (jobs JSON + OS
scheduler) is unchanged and still works without the database.

## Control API

All routes need the control bearer token. The tenant always comes from the
token (tenant-bound tokens) or is the single-operator `legacy` tenant; it is
never read from the request body. Reads need `research.read`; writes and
run-now need the ADMIN-level `provider.configure` permission (tenant-bound
tokens). Every write is recorded in the control audit log (ids only, never the
query text).

| Method | Path | Result |
|---|---|---|
| GET | `/control/schedules` | JSON array of schedules (same bare-array style as `GET /control/runs`) |
| POST | `/control/schedules` | 201 + schedule |
| GET | `/control/schedules/{id}` | schedule |
| PATCH | `/control/schedules/{id}` | schedule (only sent fields change) |
| DELETE | `/control/schedules/{id}` | `{"schedule_id", "deleted": true}` |
| POST | `/control/schedules/{id}/run-now` | 201 + `{"schedule_id", "run_id"}` |

Schedule JSON: `id, name, query, frequency, minute, hour, weekday, timezone,
enabled, next_run_at, last_run_at, last_run_id, last_status, created_at,
updated_at` (timestamps are ISO-8601 UTC strings ending in `Z`, or `null`).
POST/PATCH accept `name, query, frequency, minute, hour, weekday, timezone,
enabled`. `hour` is required for daily/weekly, `weekday` (Mon=0 … Sun=6) for
weekly. Errors: 422 validation, 409 duplicate name in the tenant, 404 unknown
id or another tenant's id, 503 when the database/table is not available.

## Running the worker

```powershell
# next to the control API (python -m deep_research.control.server)
uv run python -m deep_research.control.scheduler --once
uv run python -m deep_research.control.scheduler --loop --interval 60
```

Environment (values are never printed): `ADR_DATABASE_URL` (PostgreSQL at
`0009`, runtime role `adr_app`), `DEEP_RESEARCH_CONTROL_URL` (default
`http://127.0.0.1:8711`), `DEEP_RESEARCH_CONTROL_TOKEN`, and
`ADR_SCHEDULER_TENANTS` (comma separated tenants this worker serves, default
`legacy`).

Each pass claims due schedules tenant by tenant inside a tenant transaction
(`SELECT … FOR UPDATE SKIP LOCKED`, RLS applies, no BYPASSRLS) and advances
`next_run_at` in the same transaction, so a slot is never started twice even
with two workers. Each claim starts one run through `POST /control/runs` with
`{"objective": query}` only, so research mode and providers stay at the control
API's defaults (offline unless the operator changed them). The run id, or
`failed: <ErrorType>`, is stored in `last_run_id` / `last_status`.