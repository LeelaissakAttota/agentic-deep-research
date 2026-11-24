# syntax=docker/dockerfile:1
# P7-01: digest-pinned base image. Debian 13 (trixie) instead of bookworm: the pinned
# bookworm base carried 56 High OS-package findings with no upstream fix; trixie has a
# newer package set. Build + scan evidence is recorded in docs/DEPLOYMENT.md.
FROM python:3.13-slim-trixie@sha256:7249d5587b78209a006dc4a3b5340678f84ea729239193aa559962cd8c1fce50 AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    UV_LINK_MODE=copy \
    DEEP_RESEARCH_RESEARCH_MODE=offline

WORKDIR /app

# Install from the checked-in lockfile with a pinned uv version so the resulting
# image does not depend on floating lower bounds in pyproject.toml.
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir uv==0.13.4 \
    && uv sync --frozen --no-dev --no-editable \
    && (python -m pip uninstall -y pip setuptools wheel >/dev/null 2>&1 || true)

# The base image ships pip with vendored urllib3/msgpack/setuptools copies that
# vulnerability scanners report even though the app never imports them. Remove
# those build-time tools after the frozen sync; uv and /app/.venv are untouched.

# Run as an unprivileged user.
RUN useradd --create-home --uid 10001 appuser
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status == 200 else 1)"

# Bind every container interface so a published port can reach uvicorn.
# docker-compose service `api` publishes that port on 127.0.0.1 only.
CMD ["/app/.venv/bin/uvicorn", "deep_research.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
