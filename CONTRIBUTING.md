# Contributing

Contributions must keep the bounded, provider-neutral, evidence-first design described in
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) and the policies in [`docs/policies/`](docs/policies/).

## Setup

Python 3.11, 3.12 or 3.13, with [`uv`](https://docs.astral.sh/uv/):

```bash
git clone https://github.com/LeelaissakAttota/agentic-deep-research.git
cd agentic-deep-research
uv sync --frozen --extra test --extra dashboard
cp .env.example .env    # placeholders only; generate local secrets, never commit .env
```

## Local validation gates

Run all of these before opening a pull request:

```bash
ruff check .
mypy src
mypy --platform win32 src
uv lock --check
alembic check
docker compose --profile api config --quiet
ADR_REQUIRE_PG=1 pytest       # real PostgreSQL, with ADR_TEST_DATABASE_URL set
```

The test suite must stay deterministic: no live model or paid API calls, $0 to run. When you change a
boundary, add tests for success, failure, invalid input, exhaustion, state transitions and provenance.

Never commit `.env`, credentials, runtime databases, generated research, logs, caches or bytecode.
Use short-lived feature branches and Conventional Commit messages (`feat:`, `fix:`, `docs:`, `chore:`).
Open one PR per change, keep it draft until the gates above pass, reply to every review comment, and
do not merge your own PR.
