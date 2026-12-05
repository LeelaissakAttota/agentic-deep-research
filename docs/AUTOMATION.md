# Scheduled research runner (`scripts/scheduled_research.py`)

A small, offline-by-default CLI that an OS scheduler (Windows Task Scheduler, cron) can call to
run a list of research jobs. It validates a JSON jobs file, prints a dry-run plan by default, and
only starts real research runs when `--execute` is passed.

## What it does

- Reads one JSON jobs file (path argument). Every job is validated strictly: allowed keys are
  `name`, `query`, `enabled`, and optional `tenant_id`; unknown keys, missing keys, duplicate
  names, blank values and wrong types are rejected with a clear message and exit code 2.
- **Default (`--dry-run`):** validates and prints one JSON line per enabled job containing only
  `name` and `query`. No network, LLM or database call happens.
- **`--execute`:** runs enabled jobs sequentially through the existing programmatic entry point
  `deep_research.cli.run_once(question, files, mode=None)` (which calls
  `ResearchApplication.submit` in `src/deep_research/api/research_service.py`). Each job is
  wrapped in its own `try/except`: one failure is logged and the remaining jobs still run.
- If a job has `tenant_id`, the runner binds `deep_research.tenancy.context.TenantContext` for
  that job and resets it afterwards; without it, the run is ordinary legacy/self-hosted mode.
- Emits one structured JSON log line per event via the project's `structlog` and
  `deep_research.observability.redaction.redact_event`. Exceptions are logged by **type name
  only** — no messages, env values, tokens, passwords or DB URLs are logged.
- Uses only the Python standard library plus dependencies the project already has. No new
  dependency, no migration, and no change to provider or persistence settings. PostgreSQL
  remains the persistence backend; SQLite is not used.

## Sample jobs file

```json
[
  {
    "name": "nightly-reefs",
    "query": "Placeholder query: summarise recent research on coral reef heat stress",
    "enabled": true
  },
  {
    "name": "policy-scan",
    "query": "Placeholder query: compare published approaches to climate adaptation policy",
    "enabled": true,
    "tenant_id": "example-tenant"
  },
  {
    "name": "paused-job",
    "query": "Placeholder query: this one is skipped until enabled",
    "enabled": false
  }
]
```

An object with a single `jobs` key holding the array is also accepted:

```json
{"jobs": [ {"name": "one", "query": "Placeholder query", "enabled": true} ]}
```

**`tenant_id` trust boundary:** a `tenant_id` in the jobs file is **trusted operator input**. The
runner binds it as tenant context for that job but performs **no API-token or membership check**.
Keep the jobs file and its directory access-restricted to trusted operators; anyone able to edit
it can choose which tenant context a run uses.

## Dry-run first

Always validate before scheduling. From the repository root:

```sh
uv run python scripts/scheduled_research.py /path/to/jobs.json
```

Only after the printed plan looks right, add `--execute`:

```sh
uv run python scripts/scheduled_research.py /path/to/jobs.json --execute
```

In this development workspace the host environment points at another virtualenv, so unset it
for the command (POSIX: `env -u PYTHONPATH -u VIRTUAL_ENV uv run ...`; PowerShell: remove those
two variables in the calling shell first).

## Offline vs paid provider warning

The runner **never** passes a mode or provider setting: `run_once` builds `Settings` from the
current environment. `Settings.research_mode` defaults to `offline`
(`src/deep_research/core/config.py`), and `ResearchApplication` then selects the deterministic,
network-free agents (`_build_research_agent`: `if self.settings.research_mode != "live": return
DeterministicResearchAgent()`; the `agentic` property also disables LLM providers outside live
mode). **However**, if the scheduled environment already sets live mode or API credentials,
`--execute` will honour that configuration and may use external/paid providers. Check the
scheduler's environment before enabling the task. Dry-run never reaches the provider at all.

> **Cost warning:** the default is `offline` (deterministic, no network). If `research_mode` is
> set to `live` in the environment/config, `--execute` makes **real LLM and web-search calls**,
> which may be paid. **Always run `--dry-run` first**, and verify the scheduler's provider
> configuration before enabling `--execute`. A dry-run makes no runner, LLM, search or DB call.

## Windows Task Scheduler example

Create a daily task at 02:00 (adjust paths; quote each executable and the jobs file):

```bat
schtasks /Create /TN "DeepResearch Nightly" /SC DAILY /ST 02:00 /F ^
  /TR "cmd /c \"cd /d C:\path\to\agentic-deep-research && uv run python scripts\scheduled_research.py C:\path\to\jobs.json --execute >> C:\path\to\scheduled_research.log 2>&1\""
```

Verify with `schtasks /Query /TN "DeepResearch Nightly"` and run once manually with
`schtasks /Run /TN "DeepResearch Nightly"`.

## cron example

```cron
0 2 * * * cd /path/to/agentic-deep-research && env -u PYTHONPATH -u VIRTUAL_ENV uv run python scripts/scheduled_research.py /path/to/jobs.json --execute >> /var/log/deep-research-scheduled.log 2>&1
```

## Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Validation OK and (in `--execute`) every enabled job succeeded; dry-run always returns 0. |
| `1` | At least one enabled job failed. **If the lock is held by another run, exit 1 and no job runs** (same code for a lock that cannot be created). |
| `2` | Bad input: missing/unreadable jobs file, invalid JSON, schema violation, or invalid `--lock-timeout`. |

## Lock behaviour

- Before any job starts, `--execute` creates an exclusive lock file named from the SHA-256 of
  the jobs file path, under a state directory: `$TMPDIR/deep_research_scheduled` on POSIX or
  `%TEMP%\deep_research_scheduled` on Windows. Override with `--state-dir`.
- Creation uses `os.open(..., O_CREAT | O_EXCL | O_WRONLY)`, so two schedulers cannot both own
  the lock. The file contains only a PID and a UTC creation timestamp.
- A second run that finds a fresh lock logs `lock_busy` and exits 1 **without running any job**.
- A lock older than `--lock-timeout` seconds (default 3600) is treated as stale, removed and
  re-acquired once; a competing reclaim still fails safely because creation is exclusive.
- The lock is removed in a context manager when the run finishes. After a hard crash, the stale
  timeout is what releases it.

## Limitations

- There is no built-in scheduler daemon — an external OS scheduler must invoke the script.
- No retry/backoff, cancellation, alerting or monitoring yet: inspect stdout logs and the exit
  code yourself (the unit tests call the runner with mocks only; no network, DB or paid calls).
- Jobs run strictly sequentially; there is no parallelism or per-job timeout beyond the
  application's own settings.
- Dry-run prints only the plan; it does not verify that the environment is reachable or that a
  live provider is configured.
- Only the jobs file schema and structured stdout logs are produced; no separate result store
  or dashboard integration is added here.

## Health monitoring

`scripts/monitor_health.py` is a small loopback-only health monitor an OS scheduler can call. Each
cycle does `GET /health` (liveness, always 200 when the process answers) and `GET /ready` (200 only
when PostgreSQL answers; 503 when it cannot), plus optional `GET /metrics` with
`--include-metrics`. It prints one JSON line per HTTP check — UTC timestamp, endpoint, status code,
latency in ms, ok/fail and the consecutive failed-cycle count — and appends the same lines to
`--out` when given. No headers, tokens or response bodies are logged.

Run one check from the repository root:

```sh
uv run python scripts/monitor_health.py --once
```

Run continuously, appending a JSONL log and stopping after three consecutive failed cycles:

```sh
uv run python scripts/monitor_health.py --interval 300 --max-consecutive-failures 3 --out /var/log/deep-research-health.jsonl
```

If an endpoint needs a bearer token, put the token in an environment variable and pass **only its
name**. The value is never accepted on the command line and never printed:

```sh
ADR_MONITOR_TOKEN=... uv run python scripts/monitor_health.py --once --token-env ADR_MONITOR_TOKEN --include-metrics
```

### Windows Task Scheduler example (every 5 minutes)

```bat
schtasks /Create /TN "DeepResearch Health" /SC MINUTE /MO 5 /F ^
  /TR "cmd /c \"cd /d C:\path\to\agentic-deep-research && uv run python scripts\monitor_health.py --once >> C:\path\to\health.log 2>&1\""
```

### cron example (every 5 minutes)

```cron
*/5 * * * * cd /path/to/agentic-deep-research && uv run python scripts/monitor_health.py --once >> /var/log/deep-research-health.log 2>&1
```

### Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Healthy: all required checks returned 2xx. |
| `1` | Unhealthy: a `--once` check failed, or `--max-consecutive-failures` cycles failed in a row. |
| `2` | Bad arguments: non-loopback `--base-url`, invalid timeout/interval/count, or missing token env var. |

### Limitations

- Local only: the target host must be `127.0.0.1`, `localhost` or `::1`; non-loopback URLs are
  rejected before any request. There is no alert delivery, webhook, email or external notification —
  the OS scheduler must act on the exit code or on the JSONL log.
- `/metrics` is opt-in at the server (`ADR_METRICS_SCRAPE_ENABLED`) and needs a bearer token; when
  disabled the server answers 404 and the monitor counts that check as failed.
- This is a liveness/readiness signal, not an accuracy or performance benchmark. The script makes
  no writes to the API and sends no request bodies.
