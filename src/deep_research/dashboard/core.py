"""Dashboard logic kept free of Streamlit so it can be unit-tested.

* :class:`ControlClient` talks to the local control API (bearer token, 127.0.0.1).
* :class:`RunStore` persists finished/observed runs as JSON so "All Runs" survives restarts.
* Helpers turn API payloads into display rows (stages, citations, stats, provider health).

Nothing here ever returns or logs a full API key: key views come from the API's masked
``/control/keys`` endpoint only.
"""

from __future__ import annotations

import base64
import json
import os
import re
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote, urlparse
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from deep_research.evidence.scoring import claim_scores, clean_claim_text, credibility

DEFAULT_API_URL = "http://127.0.0.1:8711"
MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024
PDF_TYPES = {"pdf": "application/pdf"}
DOC_TYPES = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "txt": "text/plain",
    "md": "text/markdown",
    "markdown": "text/markdown",
}
MEDIA_TYPES = {
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "m4a": "audio/mp4",
    "ogg": "audio/ogg",
    "flac": "audio/flac",
    "mp4": "video/mp4",
    "webm": "video/webm",
    "mov": "video/quicktime",
    "mkv": "video/x-matroska",
}
_MEDIA_HOSTS = ("youtube.com", "youtu.be", "vimeo.com")
IMAGE_TYPES = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp", "gif": "image/gif"}
TERMINAL = ("completed", "failed", "stopped")
#: Step retry runs synchronously inside the control API request, so allow longer than the default.
RETRY_TIMEOUT_SECONDS = 120.0
#: Decision notes are capped by the control API (DecisionBody.note max_length).
NOTE_MAX_CHARS = 512
#: Audit / approvals ``limit`` bounds accepted by the control API.
AUDIT_LIMIT_MAX = 1000
#: New Research locked-option tooltips (lock icon + help text).
LOCKED_WEBSITE_HELP = "Available in Live mode only"
LOCKED_DOCUMENT_HELP = "Requires .[media] extras — pip install agentic-deep-research[media]"
LOCKED_IMAGE_HELP = "Requires .[media] extras"
IMAGE_EXTRAS_MESSAGE = "Install media extras to enable image analysis"

#: Message shown when the control API has no ``/control/schedules`` routes (backend not deployed yet).
SCHEDULES_UNAVAILABLE = "Scheduling API not available on this server"
SCHEDULE_FREQUENCIES = ("hourly", "daily", "weekly")
SCHEDULE_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
SCHEDULE_NAME_MAX = 120
SCHEDULE_QUERY_MAX = 4000
DEFAULT_SCHEDULE_TZ = "Asia/Kolkata"
_SCHEDULE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")

#: Engine step kind -> (stage label, agent name, one-line explanation).
STAGES: dict[str, tuple[str, str, str]] = {
    "planning": ("Plan", "planning_agent", "Splits the question into research tasks and picks tools."),
    "research_task": ("Research", "research_agent", "Runs one task: web search, page fetch, PDF or image read."),
    "analysis": ("Analyze", "analysis_agent", "Turns evidence into claims linked to sources."),
    "evaluation": ("Evaluate", "evaluation_agent", "Decides COMPLETE, CONTINUE or FAILED and lists gaps."),
    "reporting": ("Report", "report_agent", "Writes the Markdown report with numbered citations."),
}
STATE_ICON = {"succeeded": "✓", "approved": "✓", "running": "▶", "pending_approval": "!", "rejected": "✕", "failed": "✕", "skipped": "–"}


def display_zone() -> Any:
    """Zone for all displayed times: DEEP_RESEARCH_DISPLAY_TZ, default Asia/Kolkata (IST)."""

    try:
        return ZoneInfo(os.environ.get("DEEP_RESEARCH_DISPLAY_TZ") or "Asia/Kolkata")
    except (ZoneInfoNotFoundError, ValueError):
        return None


class ControlError(RuntimeError):
    """The control API is unreachable or returned an error (message is safe to show)."""


class ControlClient:
    def __init__(
        self,
        base_url: str | None = None,
        token: str | None = None,
        *,
        operator: str = "dashboard",
        timeout: float = 10.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = (base_url or os.environ.get("DEEP_RESEARCH_CONTROL_URL") or DEFAULT_API_URL).rstrip("/")
        self._token = token if token is not None else os.environ.get("DEEP_RESEARCH_CONTROL_TOKEN", "")
        self._client = httpx.Client(base_url=self.base_url, timeout=timeout, transport=transport, headers={"X-Operator": operator})

    @property
    def has_token(self) -> bool:
        return len(self._token) >= 16

    def _call(self, method: str, path: str, **kw: Any) -> Any:
        return self._send(method, path, **kw).json()

    def _send(self, method: str, path: str, **kw: Any) -> httpx.Response:
        """One authenticated request; raises :class:`ControlError` (safe message) on transport or HTTP errors."""
        headers = {"Authorization": f"Bearer {self._token}"} if self._token else {}
        try:
            resp = self._client.request(method, path, headers=headers, **kw)
        except httpx.HTTPError as exc:
            raise ControlError(f"control API not reachable at {self.base_url} ({type(exc).__name__})") from None
        if resp.status_code >= 400:
            try:
                detail = resp.json().get("detail", resp.text)
            except ValueError:
                detail = resp.text
            raise ControlError(f"{resp.status_code}: {str(detail)[:200]}")
        return resp

    def health(self) -> dict[str, Any]:
        return dict(self._call("GET", "/control/health"))

    def settings(self) -> dict[str, bool]:
        return dict(self._call("GET", "/control/settings"))

    def update_settings(self, **values: bool) -> dict[str, bool]:
        return dict(self._call("PUT", "/control/settings", json=values))

    def create_run(
        self,
        objective: str,
        *,
        mode: str,
        attachments: list[dict[str, str]] | None = None,
        approval_mode: bool | None = None,
        source_tools: list[str] | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"objective": objective, "mode": mode}
        if attachments:
            params["attachments"] = attachments
        if source_tools is not None:
            # Per-run override; validated by the control API. "" means none.
            params["live_source_tools"] = ",".join(source_tools)
        body: dict[str, Any] = {"params": params}
        if approval_mode is not None:
            body["approval_mode"] = bool(approval_mode)
        return dict(self._call("POST", "/control/runs", json=body))

    def list_runs(self) -> list[dict[str, Any]]:
        return list(self._call("GET", "/control/runs"))

    def get_run(self, run_id: str) -> dict[str, Any]:
        return dict(self._call("GET", f"/control/runs/{run_id}"))

    def lifecycle(self, run_id: str, action: str) -> dict[str, Any]:
        if action not in ("pause", "resume", "stop"):
            raise ValueError(action)
        return dict(self._call("POST", f"/control/runs/{run_id}/{action}"))

    def decide(self, run_id: str, step_id: str, action: str, note: str | None = None) -> dict[str, Any]:
        if action not in ("approve", "reject"):
            raise ValueError(action)
        return dict(self._call("POST", f"/control/runs/{run_id}/steps/{step_id}/{action}", json={"note": clean_note(note)}))

    def retry_step(
        self, run_id: str, step_id: str, inputs: dict[str, Any] | None = None, timeout: float = RETRY_TIMEOUT_SECONDS
    ) -> dict[str, Any]:
        """Re-run a finished step (``POST .../retry``); returns the NEW step. Runs synchronously on the server."""
        body: dict[str, Any] = {"inputs": inputs} if inputs else {}
        return dict(self._call("POST", f"/control/runs/{run_id}/steps/{step_id}/retry", json=body, timeout=timeout))

    def audit(self, limit: int = 200) -> list[dict[str, Any]]:
        """Newest-first audit events; the API applies tenant scoping (admin-level tokens only)."""
        return list(self._call("GET", "/control/audit", params={"limit": clamp_limit(limit)}))

    def approvals(self, run_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        """Newest-first step decisions (approve / reject / auto / re-run), optionally for one run."""
        params: dict[str, Any] = {"limit": clamp_limit(limit)}
        if run_id:
            params["run_id"] = run_id
        return list(self._call("GET", "/control/approvals", params=params))

    def logs(self, run_id: str, after: int = 0) -> list[dict[str, Any]]:
        return list(self._call("GET", f"/control/runs/{run_id}/logs", params={"after": after}).get("logs") or [])

    def keys(self) -> dict[str, Any]:
        return dict(self._call("GET", "/control/keys"))

    def set_key(self, name: str, value: str) -> dict[str, Any]:
        return dict(self._call("PUT", f"/control/keys/{name}", json={"value": value}))

    def create_share(self, run_id: str, report: dict[str, Any] | None = None, expires_in_days: float | None = None) -> dict[str, Any]:
        """New read-only share link; ``url`` holds the token and is shown once (it is not stored)."""
        body: dict[str, Any] = {"report": report}
        if expires_in_days is not None:
            body["expires_in_days"] = expires_in_days
        share = dict(self._call("POST", f"/control/runs/{run_id}/shares", json=body))
        # Prefer the fragment form: the token is never sent to a server or logged.
        path = share.pop("fragment_path", None) or share.pop("path", "")
        share.pop("path", None)
        share["url"] = self.base_url + str(path)
        return share

    def list_shares(self, run_id: str | None = None) -> list[dict[str, Any]]:
        return list(self._call("GET", "/control/shares", params={"run_id": run_id} if run_id else None))

    def revoke_share(self, share_id: str) -> dict[str, Any]:
        return dict(self._call("POST", f"/control/shares/{share_id}/revoke"))

    def save_artifact(self, run_id: str, fmt: str, report: dict[str, Any] | None = None) -> dict[str, Any]:
        """Store an export in the artifact store (local folder, or S3/MinIO when ADR_S3_* is set)."""
        return dict(self._call("POST", f"/control/runs/{run_id}/artifacts", params={"format": fmt}, json={"report": report}))

    def list_artifacts(self, run_id: str | None = None) -> list[dict[str, Any]]:
        return list(self._call("GET", "/control/artifacts", params={"run_id": run_id} if run_id else None))

    def download_artifact(self, key: str) -> bytes:
        """Raw bytes of one stored artifact (``GET /control/artifacts/{key}``); the key is validated first."""
        return self._send("GET", f"/control/artifacts/{quote(safe_artifact_key(key), safe='/')}").content

    def clips(self, limit: int = 50) -> list[dict[str, Any]]:
        """Pages sent from the browser extension as sources (newest first)."""
        return list(self._call("GET", "/control/clips", params={"limit": limit}))

    # ----- scheduled research (/control/schedules) -----

    def _schedule_send(self, method: str, path: str, **kw: Any) -> httpx.Response:
        """Like ``_send`` but maps a missing route (plain 404 'Not Found') to :data:`SCHEDULES_UNAVAILABLE`."""
        try:
            return self._send(method, path, **kw)
        except ControlError as exc:
            message = str(exc)
            if message.startswith("404:") and message[4:].strip().lower() in ("not found", "404 page not found"):
                raise ControlError(SCHEDULES_UNAVAILABLE) from None
            raise

    def list_schedules(self) -> list[dict[str, Any]]:
        """All schedules of this tenant; accepts a bare array or an ``{"items": [...]}`` envelope."""
        data = self._schedule_send("GET", "/control/schedules").json()
        if isinstance(data, dict):
            data = data.get("items") if data.get("items") is not None else data.get("schedules")
        return [dict(item) for item in (data or []) if isinstance(item, dict)]

    def create_schedule(
        self,
        name: str,
        query: str,
        frequency: str,
        minute: int,
        hour: int | None = None,
        weekday: int | None = None,
        timezone: str = DEFAULT_SCHEDULE_TZ,
        enabled: bool = True,
    ) -> dict[str, Any]:
        body = build_schedule_payload(
            name=name, query=query, frequency=frequency, minute=minute, hour=hour, weekday=weekday, timezone=timezone, enabled=enabled
        )
        return dict(self._schedule_send("POST", "/control/schedules", json=body).json())

    def update_schedule(self, schedule_id: str, **fields: Any) -> dict[str, Any]:
        """``PATCH`` any subset of the schedule fields, e.g. ``enabled=False``."""
        path = f"/control/schedules/{safe_schedule_id(schedule_id)}"
        return dict(self._schedule_send("PATCH", path, json=build_schedule_patch(fields)).json())

    def delete_schedule(self, schedule_id: str) -> dict[str, Any]:
        resp = self._schedule_send("DELETE", f"/control/schedules/{safe_schedule_id(schedule_id)}")
        try:
            data = resp.json()
        except ValueError:
            return {}
        return dict(data) if isinstance(data, dict) else {}

    def run_schedule_now(self, schedule_id: str) -> dict[str, Any]:
        """Start the schedule's research immediately; returns ``{"schedule_id", "run_id"}``."""
        return dict(self._schedule_send("POST", f"/control/schedules/{safe_schedule_id(schedule_id)}/run-now").json())


# ----- attachments ---------------------------------------------------------------


def build_attachment(name: str, data: bytes) -> dict[str, str]:
    """Encode an uploaded PDF/image/document/audio/video file as the engine's ``data:`` URL attachment."""

    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext in PDF_TYPES:
        kind, mime = "pdf", PDF_TYPES[ext]
    elif ext in IMAGE_TYPES:
        kind, mime = "image", IMAGE_TYPES[ext]
    elif ext in DOC_TYPES:
        kind, mime = "document", DOC_TYPES[ext]
    elif ext in MEDIA_TYPES:
        kind, mime = "media", MEDIA_TYPES[ext]
    else:
        raise ValueError(
            "only PDF, DOCX, PPTX, TXT, MD, PNG, JPG, WEBP, GIF or audio/video "
            "(MP3, WAV, M4A, OGG, FLAC, MP4, WEBM, MOV, MKV) files are supported"
        )
    if not data:
        raise ValueError("the file is empty")
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise ValueError("the file is larger than 20 MB")
    safe = re.sub(r"[^\w.\- ]", "_", Path(name).name)[:200]
    return {"kind": kind, "name": safe, "data": f"data:{mime};base64,{base64.b64encode(data).decode()}"}


# ----- persistence ---------------------------------------------------------------


class RunStore:
    """One JSON file per run under ``dashboard_runs/`` (attachment bytes are dropped)."""

    def __init__(self, root: Path) -> None:
        self.root = root

    @staticmethod
    def _clean(run: dict[str, Any]) -> dict[str, Any]:
        data = json.loads(json.dumps(run, default=str))
        params = data.get("params") or {}
        if params.get("attachments"):
            params["attachments"] = [{"kind": a.get("kind"), "name": a.get("name")} for a in params["attachments"]]
        return dict(data)

    def save(self, run: dict[str, Any]) -> Path:
        run_id = str(run.get("run_id", ""))
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", run_id):
            raise ValueError("invalid run id")
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.root / f"{run_id}.json"
        fd, tmp = tempfile.mkstemp(dir=self.root, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self._clean(run), fh, indent=1)
            fd = -1
            self._replace_atomic(tmp, path)
        except Exception:
            if fd >= 0:
                try:
                    os.close(fd)
                except OSError:
                    pass
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return path

    @staticmethod
    def _is_transient_permission(exc: OSError) -> bool:
        if not isinstance(exc, PermissionError):
            return False
        win = getattr(exc, "winerror", None)
        return win in (None, 5, 32) or getattr(exc, "errno", None) in (13, 11)

    def _replace_atomic(self, tmp: str, path: Path, *, attempts: int = 5) -> None:
        last: OSError | None = None
        for attempt in range(attempts):
            try:
                os.replace(tmp, path)
                return
            except PermissionError as exc:
                last = exc
                if not self._is_transient_permission(exc) or attempt + 1 >= attempts:
                    raise
                time.sleep(0.05 * (2**attempt))
        if last is not None:
            raise last

    def get(self, run_id: str) -> dict[str, Any] | None:
        path = self.root / f"{run_id}.json"
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", run_id) or not path.exists():
            return None
        try:
            return dict(json.loads(path.read_text(encoding="utf-8")))
        except ValueError:
            return None

    def list(self) -> list[dict[str, Any]]:
        out = []
        for path in self.root.glob("*.json") if self.root.exists() else []:
            try:
                out.append(json.loads(path.read_text(encoding="utf-8")))
            except ValueError:
                continue
        return sorted(out, key=lambda r: str(r.get("created_at", "")), reverse=True)


def merge_runs(live: list[dict[str, Any]], stored: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Live API runs win over stored copies; stored-only runs keep showing after a restart."""

    seen = {r["run_id"]: r for r in stored if r.get("run_id")}
    seen.update({r["run_id"]: {**seen.get(r["run_id"], {}), **r} for r in live if r.get("run_id")})
    return sorted(seen.values(), key=lambda r: str(r.get("created_at", "")), reverse=True)


# ----- display helpers -------------------------------------------------------------


@dataclass(frozen=True)
class StageRow:
    index: int
    step_id: str
    label: str
    agent: str
    detail: str
    state: str
    risk: str
    decision: str
    kind: str = ""

    @property
    def icon(self) -> str:
        return STATE_ICON.get(self.state, "…")

    @property
    def awaiting(self) -> bool:
        return self.state == "pending_approval"

    @property
    def retryable(self) -> bool:
        """The control API re-runs finished ``research_task`` steps only (service._rerun, runtime.retry)."""
        return self.kind == "research_task" and self.state in RETRYABLE_STATES


def stage_rows(steps: list[dict[str, Any]]) -> list[StageRow]:
    rows: list[StageRow] = []
    for s in steps:
        label, agent, _ = STAGES.get(str(s.get("kind")), (str(s.get("kind", "step")).title(), str(s.get("kind")), ""))
        detail = str(s.get("name") or "")
        if s.get("error"):
            detail = f"{detail} · {s['error']}"
        rows.append(
            StageRow(
                int(s.get("index", len(rows))),
                str(s.get("step_id", "")),
                label,
                agent,
                shorten(detail, 110),
                str(s.get("state", "")),
                str(s.get("risk", "")),
                str(s.get("decision") or ""),
                str(s.get("kind") or ""),
            )
        )
    return rows


#: Finished step states a re-run may start from (pending/running/approved-but-not-started are excluded).
RETRYABLE_STATES = ("succeeded", "failed", "rejected", "skipped")


def clean_note(note: Any) -> str | None:
    """Optional approve/reject note: trimmed, capped at the API limit, ``None`` when blank."""

    text = " ".join(str(note or "").split())
    return text[:NOTE_MAX_CHARS] or None


def clamp_limit(limit: Any) -> int:
    """Keep audit/approvals ``limit`` inside the API's accepted 1..1000 range."""

    try:
        value = int(limit)
    except (TypeError, ValueError):
        return 200
    return max(1, min(AUDIT_LIMIT_MAX, value))


def shorten(text: str, limit: int) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def preview_text(markdown: str, limit: int = 600) -> str:
    """Plain-text preview of a Markdown report: skips headings and the attachment list."""

    keep = []
    for line in str(markdown).splitlines():
        t = line.strip()
        if not t or t.startswith("#") or t.lower().startswith("- attached"):
            continue
        keep.append(re.sub(r"[*_`>]+", "", t.lstrip("-• ")))
    return shorten(" ".join(keep), limit)


def report_of(run: dict[str, Any]) -> dict[str, Any] | None:
    result = run.get("result")
    if isinstance(result, dict) and isinstance(result.get("report"), dict):
        return dict(result["report"])
    return None


def citations(report: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for c in report.get("citations") or []:
        if isinstance(c, dict):
            out.append(
                {
                    "number": c.get("number"),
                    "title": shorten(str(c.get("title") or "Untitled source"), 120),
                    "url": c.get("url"),
                    "kind": c.get("kind") or ("web" if c.get("url") else "source"),
                    "page": c.get("page"),
                    "credibility": c.get("credibility") or credibility(c.get("url"), kind=c.get("kind")),
                }
            )
    return out


def run_stats(run: dict[str, Any]) -> dict[str, str]:
    result = run.get("result") if isinstance(run.get("result"), dict) else {}
    usage = ((result or {}).get("runtime") or {}).get("usage") or {}
    report = report_of(run) or {}
    calls = int(usage.get("tool_calls", 0)) + int(usage.get("model_calls", 0))
    elapsed = usage.get("elapsed_seconds")
    return {
        "status": str(run.get("status", "unknown")).replace("_", " ").title(),
        "steps": str(run.get("step_count", len(run.get("steps") or []))),
        "calls": str(calls) if usage else "–",
        "evidence": str(len(report.get("evidence_gathered") or [])) if report else "–",
        "elapsed": f"{float(elapsed):.1f} s" if isinstance(elapsed, (int, float)) else "–",
    }


def title_of(run: dict[str, Any]) -> str:
    return shorten(str((run.get("params") or {}).get("objective") or "(no question)"), 90)


def provider_health(settings: Any, masked_keys: dict[str, Any] | None, api_ok: bool) -> list[dict[str, str]]:
    """Rows for the Provider Health page. ``masked_keys`` comes from /control/keys (never raw values)."""

    keys = (masked_keys or {}).get("keys") or {}

    def key_state(name: str, env_present: bool) -> tuple[str, str]:
        info = keys.get(name) if isinstance(keys, dict) else None
        if isinstance(info, dict) and info.get("configured"):
            return "ok", f"set in key store ({info.get('masked', '****')})"
        if env_present:
            return "ok", "set via environment / .env"
        return "off", "not configured (offline fallback used)"

    def env(field: str) -> bool:
        return getattr(settings, field, None) is not None

    rows = [
        {
            "name": "Control API",
            "state": "ok" if api_ok else "down",
            "detail": "reachable on 127.0.0.1" if api_ok else "not reachable: start scripts/start-dashboard.ps1",
        }
    ]
    for label, name, field in (
        ("OpenRouter (free LLMs)", "OPENROUTER_API_KEY", "openrouter_api_key"),
        ("Tavily search", "TAVILY_API_KEY", "tavily_api_key"),
        ("NVIDIA speech-to-text", "NVIDIA_API_KEY", "nvidia_api_key"),
        ("Hugging Face", "HUGGINGFACE_API_KEY", "huggingface_api_key"),
    ):
        state, detail = key_state(name, env(field))
        rows.append({"name": label, "state": state, "detail": detail})
    rows.append({"name": "DuckDuckGo / Wikipedia", "state": "ok", "detail": "keyless fallback search (live mode)"})
    rows.append({"name": "Free-model guard", "state": "ok", "detail": f"model-gateway policy (see {MODEL_POLICY_DOC})"})
    return rows


#: Engine fallback claims that only name an evidence id (deterministic analysis); not worth showing.
_PLACEHOLDER_CLAIM = re.compile(r"^Claim based on evidence [0-9a-f-]{8,}$", re.I)


def claims(report: dict[str, Any]) -> list[dict[str, Any]]:
    """Per-claim confidence rows: scored cited statements when the report has citations, else engine claims."""

    scored = report.get("claim_scores")
    if scored is None and report.get("citations"):
        scored = claim_scores(str(report.get("content") or ""), [{**c, "credibility": c["credibility"]} for c in citations(report)])
    if scored:
        return [
            {
                "text": shorten(clean_claim_text(str(c.get("text", ""))), 240),
                "evidence": len(c.get("citations") or []),
                "citations": list(c.get("citations") or []),
                "confidence": f"{float(c.get('confidence', 0)):.0%}",
                "score": float(c.get("confidence", 0)),
                "label": str(c.get("label") or ""),
                "reason": str(c.get("reason") or ""),
                "section": str(c.get("section") or ""),
            }
            for c in scored
            if isinstance(c, dict) and c.get("text")
        ]
    out = []
    for c in report.get("claims") or []:
        if isinstance(c, dict) and c.get("text") and not _PLACEHOLDER_CLAIM.match(str(c["text"])):
            conf = c.get("confidence")
            out.append(
                {
                    "text": shorten(str(c["text"]), 240),
                    "evidence": len(c.get("evidence_ids") or []),
                    "confidence": f"{float(conf):.0%}" if isinstance(conf, (int, float)) else "–",
                }
            )
    return out


def local_time(value: Any) -> str:
    """ISO timestamp (UTC) -> local wall time with a zone label, e.g. '2026-10-24 22:18 IST'."""

    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(display_zone())
    except ValueError:
        return str(value or "")[:16]
    offset = dt.utcoffset()
    label = "IST" if offset is not None and offset.total_seconds() == 19800 else (dt.tzname() or "")
    return f"{dt:%Y-%m-%d %H:%M} {label}".strip()


# ----- v2 dashboard aggregates (all derived from real runs, never invented) -------------------

APP_TITLE = "Agentic Deep Research"


def _package_version() -> str:
    """Installed package version (pyproject ``version``); falls back to the Settings default."""
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("agentic_deep_research")
    except PackageNotFoundError:
        from deep_research.core.config import Settings

        return str(Settings.model_fields["version"].default)


APP_VERSION = _package_version()
REPO_URL = "https://github.com/LeelaissakAttota/agentic-deep-research"
ACTIVE = ("queued", "running", "paused", "waiting_approval", "stopping")


def _parse(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def duration_seconds(run: dict[str, Any]) -> float | None:
    """Wall-clock seconds of a finished run: engine usage first, else finished_at - created_at."""

    result = run.get("result") if isinstance(run.get("result"), dict) else {}
    elapsed = (((result or {}).get("runtime") or {}).get("usage") or {}).get("elapsed_seconds")
    if isinstance(elapsed, (int, float)) and elapsed > 0:
        return float(elapsed)
    start, end = _parse(run.get("created_at")), _parse(run.get("finished_at"))
    if start and end and end >= start:
        return (end - start).total_seconds()
    return None


def fmt_duration(seconds: float | None) -> str:
    if seconds is None:
        return "–"
    if seconds < 1:
        return "< 1 s"
    if seconds < 60:
        return f"{seconds:.0f} s"
    if seconds < 3600:
        return f"{seconds / 60:.1f} min"
    return f"{seconds / 3600:.1f} h"


def summary(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """Counts for the four dashboard tiles."""

    total = len(runs)
    done = [r for r in runs if r.get("status") == "completed"]
    active = [r for r in runs if r.get("status") not in TERMINAL]
    failed = [r for r in runs if r.get("status") in ("failed", "stopped")]
    durations = [d for d in (duration_seconds(r) for r in done) if d is not None]
    avg = sum(durations) / len(durations) if durations else None
    return {
        "total": total,
        "completed": len(done),
        "active": len(active),
        "failed": len(failed),
        "success_rate": f"{len(done) / total:.0%}" if total else "–",
        "avg_seconds": avg,
        "avg": fmt_duration(avg),
        "timed": len(durations),
        "awaiting": sum(bool(r.get("pending_approvals")) for r in active),
    }


def status_badge(status: Any) -> tuple[str, str]:
    """(label, css class) for a run status."""

    s = str(status or "unknown")
    if s == "completed":
        return "Completed", "b-ok"
    if s in ("failed", "stopped"):
        return s.title(), "b-bad"
    if s == "waiting_approval":
        return "Needs approval", "b-wait"
    return "In Progress" if s in ACTIVE else s.replace("_", " ").title(), "b-run"


def run_tags(run: dict[str, Any]) -> list[str]:
    """Factual tags: mode, attachment kinds, approval mode, citation count."""

    params = run.get("params") or {}
    tags = [str(params.get("mode") or "offline").title()]
    kinds = {str(a.get("kind")) for a in params.get("attachments") or [] if isinstance(a, dict)}
    tags += [label for kind, label in (("pdf", "PDF"), ("document", "Doc"), ("image", "Image"), ("url", "Link")) if kind in kinds]
    if run.get("approval_mode"):
        tags.append("Step approval")
    report = report_of(run)
    if report and report.get("citations"):
        tags.append(f"{len(report['citations'])} sources")
    return tags


def filter_runs(runs: list[dict[str, Any]], query: str = "", status: str = "All") -> list[dict[str, Any]]:
    q = query.strip().lower()
    out = []
    for r in runs:
        label = status_badge(r.get("status"))[0]
        if status != "All" and label != status:
            continue
        hay = " ".join([title_of(r), str(r.get("run_id", "")), " ".join(run_tags(r))]).lower()
        if q and q not in hay:
            continue
        out.append(r)
    return out


def _domain(url: Any) -> str:
    m = re.match(r"https?://(?:www\.)?([^/:?#]+)", str(url or ""))
    return m.group(1) if m else ""


def source_rows(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every cited source across saved reports, de-duplicated by URL (or title for non-web)."""

    seen: dict[str, dict[str, Any]] = {}
    for r in runs:
        report = report_of(r)
        if not report:
            continue
        for c in citations(report):
            key = str(c.get("url") or f"{c['kind']}:{c['title']}")
            row = seen.setdefault(key, {**c, "domain": _domain(c.get("url")) or c["kind"], "runs": [], "first_seen": r.get("created_at")})
            if r.get("run_id") not in row["runs"]:
                row["runs"].append(r.get("run_id"))
            verdicts = row.setdefault("verdicts", {})
            for v in _verdicts_for_citation(report, c.get("number")):
                verdicts[v] = verdicts.get(v, 0) + 1
    return sorted(seen.values(), key=lambda x: (-len(x["runs"]), str(x["title"])))


#: Citation ``kind`` of public-source tools -> Sources-page filter label.
SOURCE_KIND_LABELS = {"academic": "Academic", "video": "Video", "social": "Discussions"}
SOURCE_FILTERS = ["All Sources", "Web", "Academic", "Video", "Discussions", "Images", "Documents"]
KIND_ICONS = {
    "Web": ("🌐", "c1"),
    "Academic": ("🎓", "c2"),
    "Video": ("🎬", "c6"),
    "Discussions": ("💬", "c5"),
    "Images": ("🖼️", "c4"),
    "Documents": ("📄", "c3"),
    "Other": ("📎", "c3"),
}


def _verdicts_for_citation(report: dict[str, Any], number: Any) -> list[str]:
    result = report.get("verification")
    if not isinstance(result, dict) or number is None:
        return []
    return [str(r.get("verdict")) for r in result.get("claims") or [] if isinstance(r, dict) and number in (r.get("citations") or [])]


_SHORT = (("supported", "✓"), ("partially_supported", "~"), ("unsupported", "?"), ("contradicted", "✗"), ("unverified", "!"))


def verdict_label(counts: dict[str, Any] | None) -> str:
    """Compact verdict counts, e.g. '3✓ 1~ 1✗'; '' when nothing was checked."""
    counts = counts or {}
    return " ".join(f"{int(counts[k])}{sym}" for k, sym in _SHORT if counts.get(k))


def verification_summary(report: dict[str, Any]) -> dict[str, Any] | None:
    """Support score and verdict counts of one report, or None when it was not fact-checked."""
    result = report.get("verification")
    if not isinstance(result, dict) or not result.get("total"):
        return None
    counts = {k: int(v) for k, v in (result.get("counts") or {}).items() if isinstance(v, (int, float))}
    score = result.get("support_score")
    return {
        "score": float(score) if isinstance(score, (int, float)) else None,
        "counts": counts,
        "label": verdict_label(counts),
        "contradictions": len(report.get("contradictions") or []),
    }


def source_kind(row: dict[str, Any]) -> str:
    kind = str(row.get("kind") or "")
    if kind in ("pdf", "document"):
        return "Documents"
    if kind == "image":
        return "Images"
    if kind in SOURCE_KIND_LABELS:
        return SOURCE_KIND_LABELS[kind]
    return "Web" if row.get("url") else "Other"


def _source_tool_state(settings: Any, mode: str, tool_id: str, enabled_tools: list[str] | None = None) -> str:
    try:
        enabled = settings.enabled_source_tools()
    except AttributeError:
        enabled = []
    if enabled_tools is not None and tool_id not in enabled_tools:
        return "disabled"
    if tool_id not in enabled:
        return "disabled"
    return "on" if mode == "live" else "live mode"


#: (tool id, dashboard name, detail, icon, filter label) for the keyless public-source tools.
SOURCE_TOOL_ROWS = (
    ("academic_search", "Academic Search", "arXiv, Semantic Scholar, OpenAlex (keyless)", "🎓", "Academic"),
    ("youtube_transcript", "YouTube Transcripts", "public caption tracks of videos (keyless)", "🎬", "Video"),
    ("reddit_search", "Reddit Discussions", "Reddit posts + comments (official OAuth if keys set, else public JSON)", "💬", "Discussions"),
    ("commons_image_search", "Image Search", "Wikimedia Commons, freely licensed, with licence/author", "🖼️", "Images"),
    ("hackernews_search", "Hacker News", "HN stories + comments via the Algolia HN API (keyless)", "🟧", "Discussions"),
    ("bluesky_search", "Bluesky Posts", "public post search (keyless AppView; optional BSKY_HANDLE/APP_PASSWORD)", "🦋", "Discussions"),
    ("stackexchange_search", "Stack Exchange", "Stack Overflow + stats/math/physics/quant/money Q&A (keyless)", "🧮", "Discussions"),
)


def source_catalog(settings: Any, mode: str, enabled_tools: list[str] | None = None) -> list[dict[str, str]]:
    """Source types for the Sources page with their real state (no 'coming soon' placeholders)."""
    live = mode == "live"
    rows = [
        {
            "name": "Web Search",
            "detail": "Tavily / DuckDuckGo / Wikipedia",
            "icon": "🌐",
            "cls": "c1",
            "state": "Active" if live else "Live mode",
        },
        {"name": "Documents", "detail": "PDF, DOCX, PPTX, TXT/MD", "icon": "📄", "cls": "c3", "state": "Active"},
        {"name": "Uploaded images", "detail": "Local image upload", "icon": "🖼️", "cls": "c4", "state": "Active"},
        {"name": "Web links", "detail": "Web pages, PDF / doc / image URLs", "icon": "🔗", "cls": "c5", "state": "Active"},
    ]
    for tool_id, name, detail, icon, label in SOURCE_TOOL_ROWS:
        state = _source_tool_state(settings, mode, tool_id, enabled_tools)
        rows.append(
            {
                "name": name,
                "detail": detail,
                "icon": icon,
                "cls": KIND_ICONS[label][1],
                "tool": tool_id,
                "state": {"on": "Active", "live mode": "Live mode", "disabled": "Disabled"}[state],
            }
        )
    return rows


def knowledge(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """Knowledge-base counts and items: reports, claims, sources and uploaded files."""

    reports, claim_rows, files = [], [], []
    verified: list[dict[str, Any]] = []
    for r in runs:
        params = r.get("params") or {}
        for a in params.get("attachments") or []:
            if isinstance(a, dict):
                files.append(
                    {
                        "name": str(a.get("name") or "file"),
                        "kind": str(a.get("kind") or ""),
                        "run_id": r.get("run_id"),
                        "when": r.get("created_at"),
                    }
                )
        report = report_of(r)
        if report:
            ver = verification_summary(report)
            reports.append(
                {
                    "title": title_of(r),
                    "run_id": r.get("run_id"),
                    "when": r.get("created_at"),
                    "claims": len(claims(report)),
                    "citations": len(citations(report)),
                    "verification": ver,
                }
            )
            if ver:
                verified.append(ver)
            claim_rows += [{**c, "run_id": r.get("run_id")} for c in claims(report)]
    sources = source_rows(runs)
    return {
        "reports": reports,
        "claims": claim_rows,
        "sources": sources,
        "files": files,
        "web": sum(source_kind(s) == "Web" for s in sources),
        "documents": sum(f["kind"] in ("pdf", "document") for f in files),
        "images": sum(f["kind"] == "image" for f in files),
        "videos": sum(f["kind"] == "media" for f in files),
        "verification": _aggregate(verified),
    }


def graph_inputs(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Per-report claims + citations for :func:`deep_research.scale.graph.build_graph`."""
    out = []
    for r in runs:
        report = report_of(r)
        if report and report.get("claim_scores"):
            # raw claim text: the same node ids the report chat's graph retrieval looks up
            from deep_research.scale.graphrag import report_input

            out.append(report_input(str(r.get("run_id") or ""), report, title_of(r)))
        elif report:
            out.append(
                {
                    "run_id": r.get("run_id"),
                    "title": title_of(r),
                    "claims": claims(report),
                    "citations": citations(report),
                    "contradictions": report.get("contradictions") or [],
                }
            )
    return out


def knowledge_graph(runs: list[dict[str, Any]]) -> Any:
    from deep_research.scale.graph import build_graph

    return build_graph(graph_inputs(runs))


def entity_graph(runs: list[dict[str, Any]], max_chunks: int = 2_000) -> Any:
    """Step 4: the entity graph the KG retrieval uses, built from saved reports (no model, no network)."""
    from deep_research.rag.chunking import chunk_report
    from deep_research.rag.kg import build_entity_graph

    chunks: list[Any] = []
    for r in runs:
        report = report_of(r)
        if report:
            chunks.extend(chunk_report(str(r.get("run_id") or ""), report, title=title_of(r)))
        if len(chunks) >= max_chunks:
            break
    return build_entity_graph(chunks[:max_chunks])


def _aggregate(verified: list[dict[str, Any]]) -> dict[str, Any]:
    counts: dict[str, int] = {}
    for v in verified:
        for k, n in v["counts"].items():
            counts[k] = counts.get(k, 0) + n
    scores = [v["score"] for v in verified if v["score"] is not None]
    return {
        "reports": len(verified),
        "counts": counts,
        "label": verdict_label(counts),
        "score": sum(scores) / len(scores) if scores else None,
        "contradictions": sum(v["contradictions"] for v in verified),
    }


def verification_line(agg: dict[str, Any]) -> str:
    """One-line fact-check status for the Sources / Knowledge Base pages."""
    if not agg.get("reports"):
        return "No fact-checked reports yet. Live runs verify every cited claim."
    score = f"{agg['score']:.0%}" if agg.get("score") is not None else "–"
    return (
        f"{agg['reports']} fact-checked report(s) · mean support {score} · {agg['label'] or 'no verdicts'}"
        f" · {agg['contradictions']} contradiction(s)"
    )


def _ocr_ready() -> bool:
    import importlib.util

    return any(importlib.util.find_spec(m) is not None for m in ("rapidocr_onnxruntime", "pytesseract"))


def _export_ready() -> bool:
    import importlib.util

    return all(importlib.util.find_spec(m) is not None for m in ("fpdf", "docx", "pptx"))


def memory_status(vector_dir: Path | None = None) -> dict[str, Any]:
    """Which long-term memory components are active (no model is loaded to answer this)."""

    import importlib.util

    from deep_research.memory.vector_store import DEFAULT_VECTOR_DIR

    vdir = vector_dir or DEFAULT_VECTOR_DIR
    has_st = importlib.util.find_spec("sentence_transformers") is not None
    has_chroma = importlib.util.find_spec("chromadb") is not None
    on_disk = sum(f.stat().st_size for f in vdir.rglob("*") if f.is_file()) if vdir.exists() else 0
    return {
        "embedder": "all-MiniLM-L6-v2 (local)" if has_st else "hashing (deterministic fallback)",
        # memory_search() always uses LexicalReranker; a cross-encoder belongs to report RAG only.
        "reranker": "lexical overlap (memory search)",
        "vector_store": "Chroma (local)" if has_chroma else "local JSON (fallback)",
        "path": str(vdir),
        "bytes_on_disk": on_disk,
    }


def memory_items(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Claims and cited sources from saved reports, as indexable memory items."""

    items: dict[str, dict[str, Any]] = {}
    for r in runs:
        report = report_of(r)
        if not report:
            continue
        rid = str(r.get("run_id"))
        for i, c in enumerate(claims(report)):
            items[f"{rid}:claim:{i}"] = {"kind": "claim", "text": c["text"], "run_id": rid, "title": title_of(r)}
        for c in citations(report):
            key = f"source:{c.get('url') or c['title']}"
            items.setdefault(key, {"kind": "source", "text": str(c["title"]), "run_id": rid, "title": title_of(r), "url": c.get("url")})
    return [{"id": k, **v} for k, v in items.items()]


def persistent_memory_search(runs: list[dict[str, Any]], query: str, k: int, vector_dir: Path) -> list[dict[str, Any]]:
    """Search the on-disk long-term vector store written by research runs; [] when absent/unusable."""

    if not vector_dir.is_dir() or not any(vector_dir.iterdir()):
        return []
    try:
        from deep_research.memory.embeddings import get_embedder
        from deep_research.memory.reranker import LexicalReranker
        from deep_research.memory.vector_store import get_vector_store

        store = get_vector_store(vector_dir)
        if store.count() == 0:
            return []
        hits = [h for h in store.search(get_embedder().embed([query])[0], k * 3) if h.score > 0]
    except Exception:  # noqa: BLE001 - corrupt store / dimension mismatch -> fall back
        return []
    by_session = {str((r.get("result") or {}).get("session_id")): r for r in runs if isinstance(r.get("result"), dict)}
    rr = LexicalReranker().score(query, [h.text for h in hits])
    ranked = sorted(zip(hits, rr), key=lambda p: (-(0.5 * p[0].score + 0.5 * p[1]), p[0].id))
    out = []
    for h, r in ranked[:k]:
        run = by_session.get(str(h.metadata.get("session_id")))
        out.append(
            {
                "id": h.id,
                "kind": "memory",
                "text": shorten(h.text, 240),
                "score": round(0.5 * h.score + 0.5 * r, 3),
                "run_id": run.get("run_id") if run else None,
                "title": title_of(run) if run else f"session {str(h.metadata.get('session_id'))[:8]}",
                "backend": "persistent",
            }
        )
    return out


def rag_line(service: Any) -> str:
    """Knowledge Base status row for report RAG (no model is loaded to answer this)."""
    if service is not None:
        return str(service.label)
    from deep_research.rag.service import status

    st = status()
    if not st["enabled"]:
        return "off (ADR_RAG_ENABLED=false) · word overlap"
    return f"word overlap fallback · {st['embeddings']}"


def rag_search(service: Any, runs: list[dict[str, Any]], query: str, k: int = 10) -> list[dict[str, Any]]:
    """Hybrid BM25 + vector search over every saved report's chunks; [] when RAG is off or fails.

    Reports not yet indexed (or changed since) are indexed first; up-to-date ones cost a hash check.
    """
    if service is None or not query.strip():
        return []
    by_id: dict[str, dict[str, Any]] = {}
    try:
        for r in runs:
            report = report_of(r)
            if report and r.get("run_id"):
                by_id[str(r["run_id"])] = r
                service.index_report(str(r["run_id"]), report, title=title_of(r))
        hits = service.search(query, k)
    except Exception:  # noqa: BLE001 - fall back to the memory search
        return []
    out = []
    for h in hits:
        run = by_id.get(h.chunk.run_id)
        cites = "".join(f"[{n}]" for n in h.chunk.citations)
        out.append(
            {
                "id": h.chunk.chunk_id,
                "kind": "claim" if h.chunk.kind == "claim" else "source" if h.chunk.kind == "source" else "memory",
                "text": shorten(f"{h.chunk.text} {cites}".strip(), 240),
                "score": round(h.score, 4),
                "run_id": h.chunk.run_id if run else None,
                "title": title_of(run) if run else h.chunk.title or h.chunk.run_id,
                "citations": list(h.chunk.citations),
                "backend": service.label,
            }
        )
    return out


def memory_search(runs: list[dict[str, Any]], query: str, k: int = 10, vector_dir: Path | None = None) -> list[dict[str, Any]]:
    """Semantic search: the persistent vector store when present, else an in-memory index of saved runs."""

    if vector_dir is not None and query.strip():
        persistent = persistent_memory_search(runs, query, k, vector_dir)
        if persistent:
            return persistent

    from deep_research.memory.embeddings import HashingEmbedder
    from deep_research.memory.reranker import LexicalReranker
    from deep_research.memory.vector_store import LocalVectorStore

    items = memory_items(runs)
    if not query.strip() or not items:
        return []
    emb, store = HashingEmbedder(), LocalVectorStore()
    store.upsert(
        [i["id"] for i in items], emb.embed([i["text"] for i in items]), [i["text"] for i in items], [{"n": n} for n in range(len(items))]
    )
    hits = [h for h in store.search(emb.embed([query])[0], k * 3) if h.score > 0]
    rr = LexicalReranker().score(query, [h.text for h in hits])
    ranked = sorted(zip(hits, rr), key=lambda p: (-(0.5 * p[0].score + 0.5 * p[1]), p[0].id))
    by_id = {i["id"]: i for i in items}
    return [{**by_id[h.id], "score": round(0.5 * h.score + 0.5 * r, 3), "backend": "in-memory"} for h, r in ranked[:k]]


def tool_catalog(
    settings: Any, masked_keys: dict[str, Any] | None, mode: str, enabled_tools: list[str] | None = None
) -> list[dict[str, str]]:
    """Real engine tools with an honest state: on / needs key / offline only / coming soon."""

    keys = (masked_keys or {}).get("keys") or {}
    media = media_status()

    def has(name: str, field: str) -> bool:
        info = keys.get(name) if isinstance(keys, dict) else None
        return bool(isinstance(info, dict) and info.get("configured")) or getattr(settings, field, None) is not None

    live = mode == "live"
    tavily = has("TAVILY_API_KEY", "tavily_api_key")
    rows = [
        {
            "name": "Web Search",
            "detail": "Tavily, then DuckDuckGo / Wikipedia (keyless)" if tavily else "DuckDuckGo / Wikipedia, keyless (Tavily key not set)",
            "state": "on" if live else "live mode",
            "icon": "🌐",
        },
        {
            "name": "Web Page Fetch",
            "detail": "reads up to the configured number of public pages per task",
            "state": "on" if live else "live mode",
            "icon": "🔗",
        },
        {
            "name": "Web Page Reader",
            "detail": "reads a page you link in From URL as a cited source (SSRF-guarded)",
            "state": "on" if live else "live mode",
            "icon": "🧭",
        },
        {"name": "Document Analysis", "detail": "PDF, DOCX, PPTX, TXT and Markdown with page/slide citations", "state": "on", "icon": "📄"},
        {
            "name": "Image Analysis",
            "detail": "free vision model (OpenRouter key) + local OCR (RapidOCR), metadata fallback",
            "state": "on" if has("OPENROUTER_API_KEY", "openrouter_api_key") else "needs key",
            "icon": "🖼️",
        },
        {
            "name": "LLM Agents",
            "detail": "planning, analysis, evaluation and reporting on ':free' models",
            "state": "on" if has("OPENROUTER_API_KEY", "openrouter_api_key") else "needs key",
            "icon": "🧠",
        },
        *(
            {
                "name": name,
                "detail": detail,
                "state": _source_tool_state(settings, mode, tool_id, enabled_tools),
                "icon": icon,
                "tool": tool_id,
            }
            for tool_id, name, detail, icon, _ in SOURCE_TOOL_ROWS
        ),
        {
            "name": "OCR",
            "detail": "local RapidOCR for images and scanned PDFs (free, no key)"
            if _ocr_ready()
            else "pip install rapidocr-onnxruntime to read text in images and scans",
            "state": "on" if _ocr_ready() else "not installed",
            "icon": "🔤",
        },
        {
            "name": "Source Credibility",
            "detail": "domain heuristic on every cited source + per-claim confidence",
            "state": "on",
            "icon": "🛡️",
        },
        {
            "name": "Report Export",
            "detail": "PDF, DOCX, PPTX, JSON and Markdown downloads"
            if _export_ready()
            else "JSON/Markdown; pip install fpdf2 python-docx python-pptx for PDF/DOCX/PPTX",
            "state": "on",
            "icon": "📤",
        },
        {
            "name": "Audio Analysis",
            "detail": f"timestamped transcripts of audio uploads: {media['line']}",
            "state": media["state"],
            "icon": "🎙️",
        },
        {
            "name": "Video Analysis",
            "detail": f"video files and YouTube links (transcript + keyframes): {media['line']}",
            "state": media["state"],
            "icon": "🎬",
        },
    ]
    return rows


class Prefs:
    """Small JSON preferences file next to the saved runs (no secrets)."""

    DEFAULTS: dict[str, Any] = {
        "default_mode": "offline",
        "step_approval": False,
        "list_limit": 5,
        "show_closed": True,
        "last_seen_version": "",
        "demo_mode": False,
        "theme": "Warm paper",
        "enabled_tools": [],
        "display_tz": "Asia/Kolkata",
    }

    def __init__(self, path: Path, default_mode: str | None = None) -> None:
        self.path = path
        #: Until the user saves a choice, the dashboard default follows the server's configured mode
        #: (``DEEP_RESEARCH_RESEARCH_MODE``) instead of always "offline".
        self.defaults = dict(self.DEFAULTS)
        if default_mode in ("offline", "live"):
            self.defaults["default_mode"] = default_mode

    def load(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        return {k: data.get(k, v) for k, v in self.defaults.items()}

    def save(self, **values: Any) -> dict[str, Any]:
        data = {**self.load(), **{k: v for k, v in values.items() if k in self.defaults}}
        if data["default_mode"] not in ("offline", "live"):
            raise ValueError("default_mode must be offline or live")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, indent=1), encoding="utf-8")
        return data


#: Catalog display name -> learning ``tool_stats`` keys (internal ids / assigned_tool aliases).
#: SOURCE_TOOL_ROWS entries also carry a ``tool`` id on the catalog row; that is preferred.
CATALOG_TOOL_STATS_KEYS: dict[str, tuple[str, ...]] = {
    "Web Search": ("live_web_search", "web_search"),
    "Web Page Fetch": ("live_web_fetch",),
    "Web Page Reader": ("web_page_reader",),
    "Document Analysis": ("document_parser", "pdf_reader"),
    "Image Analysis": ("image_analyzer",),
    "LLM Agents": ("research",),
    "OCR": ("ocr",),
    "Source Credibility": ("source_credibility", "credibility"),
    "Report Export": ("report_export", "export"),
    "Audio Analysis": ("media_analyzer",),
    "Video Analysis": ("media_analyzer",),
    "Academic Search": ("academic_search",),
    "YouTube Transcripts": ("youtube_transcript",),
    "Reddit Discussions": ("reddit_search",),
    "Image Search": ("commons_image_search",),
    "Hacker News": ("hackernews_search",),
    "Bluesky Posts": ("bluesky_search",),
    "Stack Exchange": ("stackexchange_search",),
}


def _merge_tool_stats(keys: tuple[str, ...], by_id: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Sum calls across alias keys; success_rate is successes/calls (0 when unused)."""
    calls = 0
    successes = 0.0
    for key in keys:
        row = by_id.get(key)
        if not row:
            continue
        c = int(row.get("calls") or 0)
        calls += c
        successes += float(row.get("success_rate") or 0.0) * c
    rate = (successes / calls) if calls else 0.0
    return {"calls": calls, "success_rate": rate}


def tool_usage_rows(
    catalog: list[dict[str, Any]],
    stats: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Join every ``tool_catalog`` entry with learning ``tool_stats`` for the home Tools panel.

    Counts come only from recorded stats (never invented). Unknown / unused tools show 0 calls.
    Matching prefers the catalog row's ``tool`` id, then ``CATALOG_TOOL_STATS_KEYS`` aliases.
    """
    by_id = {str(s.get("tool") or ""): s for s in stats if s.get("tool")}
    rows: list[dict[str, Any]] = []
    for tool in catalog:
        name = str(tool.get("name") or "")
        keys: list[str] = []
        tid = tool.get("tool")
        if isinstance(tid, str) and tid.strip():
            keys.append(tid.strip())
        for alias in CATALOG_TOOL_STATS_KEYS.get(name, ()):
            if alias not in keys:
                keys.append(alias)
        merged = _merge_tool_stats(tuple(keys), by_id)
        calls = int(merged["calls"])
        rate = float(merged["success_rate"])
        if calls:
            usage = f"{calls} call{'s' if calls != 1 else ''} · {round(100 * rate)}% success"
        else:
            usage = "0 calls · not used yet"
        rows.append(
            {
                "name": name,
                "icon": str(tool.get("icon") or "⚙"),
                "detail": str(tool.get("detail") or ""),
                "state": str(tool.get("state") or ""),
                "tool": keys[0] if keys else "",
                "calls": calls,
                "success_rate": rate,
                "usage": usage,
            }
        )
    return rows


def build_header_notifications(
    *,
    reminders: list[dict[str, Any]],
    notes: list[dict[str, Any]],
    version: str,
    last_seen_version: str,
    waiting_runs: list[dict[str, Any]],
    reminder_limit: int = 8,
    note_limit: int = 5,
) -> list[dict[str, str]]:
    """Bell dropdown items: reminders, recent notes/messages, version notice, approvals.

    Each item is ``{kind, title, detail, href}``. Callers HTML-escape before render.
    ``href`` values are relative query strings (``?page=...``); empty means no link.
    """
    items: list[dict[str, str]] = []
    ver = str(version or "").strip()
    seen = str(last_seen_version or "").strip()
    if ver and ver != seen:
        items.append(
            {
                "kind": "version",
                "title": f"Agentic Deep Research v{ver} released",
                "detail": "New version available",
                "href": f"?page=dashboard&ack_version={ver}",
            }
        )
    for rem in reminders[:reminder_limit]:
        text = str(rem.get("text") or "").strip() or "(reminder)"
        due_raw = rem.get("due")
        overdue = bool(rem.get("overdue"))
        due_label = local_time(due_raw) if due_raw else "unknown"
        detail = ("Overdue · " if overdue else "Due · ") + due_label
        rid = rem.get("run_id")
        if rid:
            href = f"?page=researches&run={rid}&view=report"
        else:
            href = "?page=settings&tab=reminders"
        items.append({"kind": "reminder", "title": text, "detail": detail, "href": href})
    for note in notes[:note_limit]:
        snippet = shorten(str(note.get("text") or "").strip() or "(note)", 80)
        rid = note.get("run_id")
        href = f"?page=researches&run={rid}&view=report" if rid else "?page=dashboard"
        when_raw = note.get("updated_at") or note.get("created_at")
        when = local_time(when_raw) if when_raw else ""
        items.append({"kind": "note", "title": snippet, "detail": f"Note · {when}" if when else "Note", "href": href})
    for run in waiting_runs:
        title = title_of(run)
        rid = str(run.get("run_id") or "")
        href = f"?page=researches&run={rid}&view=live" if rid else "?page=researches&status=Needs%20approval"
        items.append({"kind": "approval", "title": f"Needs approval: {title}", "detail": "Run waiting for your decision", "href": href})
    return items


def build_header_activity(runs: list[dict[str, Any]]) -> list[dict[str, str]]:
    """In-flight work for the topbar process indicator (hover list).

    Includes every non-terminal run so questions asked and actions in progress are visible.
    Idle apps return an empty list (caller shows a still control + "No process running").
    """
    out: list[dict[str, str]] = []
    for run in runs:
        status = str(run.get("status") or "")
        if status in TERMINAL:
            continue
        title = title_of(run)
        pending = bool(run.get("pending_approvals"))
        if status == "waiting_approval" or pending:
            label = f"Waiting for approval: {title}"
        elif status == "paused":
            label = f"Paused: {title}"
        elif status == "queued":
            label = f"Queued: {title}"
        elif status == "stopping":
            label = f"Stopping: {title}"
        else:
            label = f"Research running: {title}"
        out.append({"label": label, "status": status or "running", "title": title, "run_id": str(run.get("run_id") or "")})
    return out


def needs_detail(run: dict[str, Any]) -> bool:
    """A finished run listed without its result should be fetched once (to get report + citations)."""

    return run.get("status") == "completed" and "result" not in run


MAX_URL_BYTES = 20 * 1024 * 1024
_PAGE_TYPES = ("text/html", "application/xhtml+xml", "text/plain")


def _media_attachment(url: str, check: Callable[[str], bool]) -> dict[str, str] | None:
    """Return a media attachment for ``url``, or ``None`` when the link is not media."""
    if not is_media_link(url):
        return None
    if not check(url):
        raise ValueError("that link points to a private or non-public address")
    return {"kind": "media", "name": shorten(url, 200), "data": url}


def _resolve_link_file(
    url: str,
    check: Callable[[str], bool],
    peer: Callable[[Any], bool],
    transport: httpx.BaseTransport | None,
) -> tuple[str, str, bytes] | None:
    """Follow redirects and download a non-page file.

    Returns ``(final url, extension, bytes)`` or ``None`` when the response is a web page.
    Raises ``ValueError`` for private hosts, HTTP errors and unsupported/too-large files.
    """
    files = {v: k for k, v in {**PDF_TYPES, **IMAGE_TYPES, **DOC_TYPES, **MEDIA_TYPES}.items()}
    body = b""
    with httpx.Client(timeout=20.0, follow_redirects=False, transport=transport) as http:
        for _ in range(6):
            if not check(url):
                raise ValueError("that link points to a private or non-public address")
            with http.stream("GET", url) as resp:
                if not peer(resp):
                    raise ValueError("that link resolved to a private or non-public address")
                if resp.is_redirect and resp.headers.get("location"):
                    url = str(resp.url.join(resp.headers["location"]))
                    continue
                if resp.status_code >= 400:
                    raise ValueError(f"the link returned HTTP {resp.status_code}")
                ctype = resp.headers.get("content-type", "").split(";")[0].strip().lower()
                if ctype in _PAGE_TYPES or not ctype:
                    return None
                ext = files.get(ctype)
                if ext is None:
                    raise ValueError(
                        f"unsupported link type {ctype}; use a web page, PDF, DOCX, PPTX, TXT/MD, image, audio/video file or YouTube link"
                    )
                for chunk in resp.iter_bytes():
                    body += chunk
                    if len(body) > MAX_URL_BYTES:
                        raise ValueError("the linked file is larger than 20 MB")
                break
        else:
            raise ValueError("too many redirects")
    return url, ext, body


def attachment_from_url(
    url: str,
    *,
    transport: httpx.BaseTransport | None = None,
    validator: Any = None,
) -> dict[str, str]:
    """Attach a public link: PDF/image/Office files are downloaded; web pages become ``url`` attachments.

    Every hop goes through the engine's SSRF guard (public http(s) hosts only, redirects re-checked),
    and downloads are capped at 20 MB. Web pages are read by the engine in live mode.
    """
    from deep_research.tools.web_tools import is_public_http_url, peer_is_public

    check = validator or is_public_http_url
    url = url.strip()
    if not re.match(r"https?://[^\s/]+\.[^\s]+$", url):
        raise ValueError("enter a full https:// link to a web page, PDF, document or image")
    media = _media_attachment(url, check)
    if media is not None:
        return media
    try:
        resolved = _resolve_link_file(url, check, peer_is_public, transport)
    except httpx.HTTPError as exc:
        raise ValueError(f"could not download the link ({type(exc).__name__})") from None
    if resolved is None:
        return {"kind": "url", "name": shorten(url, 200), "data": url}
    final_url, ext, body = resolved
    name = Path(final_url.split("?")[0]).name or "download"
    if not name.lower().endswith(f".{ext}") and not (ext == "jpeg" and name.lower().endswith(".jpg")):
        name = f"{name}.{ext}"
    return build_attachment(name, body)


def page_label(page: Any) -> str:
    """`` p.3`` for documents, `` at 01:23`` for audio/video timestamps, empty when unknown."""

    if not page:
        return ""
    return f" at {page}" if ":" in str(page) else f" p.{page}"


def is_media_link(url: str) -> bool:
    """YouTube/Vimeo pages are analysed as media (yt-dlp in the engine), not downloaded here."""

    host = (urlparse(url).hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in _MEDIA_HOSTS)


def media_status() -> dict[str, Any]:
    """Real state of the optional media stack (no import of heavy modules)."""

    import importlib.util
    import shutil

    from deep_research.media.config import MediaSettings

    try:
        settings = MediaSettings()
        enabled, transcriber = settings.enabled, settings.transcriber
    except Exception:  # noqa: BLE001 - a bad env value must not break the dashboard
        enabled, transcriber = False, "local"
    found = {
        name: importlib.util.find_spec(mod) is not None
        for name, mod in (("faster-whisper", "faster_whisper"), ("yt-dlp", "yt_dlp"), ("PyAV", "av"))
    }
    found["ffmpeg"] = shutil.which("ffmpeg") is not None
    missing = [
        n
        for n, ok in found.items()
        if not ok and not (n == "faster-whisper" and transcriber == "api") and n != "ffmpeg" and not (n == "PyAV" and found["ffmpeg"])
    ]
    if not enabled:
        state, line = "off", 'off - set ADR_MEDIA_ENABLED=true and pip install -e ".[media]"'
    elif missing:
        state, line = "not installed", f'missing {", ".join(missing)} - pip install -e ".[media]"'
    else:
        frames = "ffmpeg" if found["ffmpeg"] else "PyAV"
        engine = "faster-whisper (local)" if transcriber == "local" else "local/free transcription API"
        state, line = "on", f"{engine}; YouTube captions via yt-dlp; keyframes via {frames} + vision model"
    return {"enabled": enabled, "state": state, "line": line, "found": found, "ready": state == "on"}


def image_extras_notice(media_ready: bool) -> str | None:
    """Message when image analysis extras are not installed; None when upload is active."""

    return None if media_ready else IMAGE_EXTRAS_MESSAGE


def md_safe(markdown: str) -> str:
    """Escape ``$`` so Streamlit does not render prices like "$4,000–7,000" as LaTeX."""

    return re.sub(r"(?<!\\)\$", r"\\$", str(markdown))


def live_feed(logs: list[dict[str, Any]], *, max_cards: int = 8, max_lines: int = 60) -> dict[str, Any]:
    """Split the run log into source cards (real URLs/files the agents read) and terminal lines."""

    cards: list[dict[str, Any]] = []
    lines: list[dict[str, Any]] = []
    for item in logs:
        seq = int(item.get("seq", len(lines)))
        kind = str(item.get("event") or "")
        if kind == "source":
            cards.append(
                {
                    "seq": seq,
                    "title": shorten(str(item.get("title") or item.get("url") or "source"), 90),
                    "url": str(item.get("url") or ""),
                    "domain": _domain(item.get("url")) or "attached file",
                    "snippet": shorten(str(item.get("snippet") or ""), 160),
                }
            )
        tag = {"plan": "PLAN", "search": "SEARCH", "source": "FETCH", "verdict": "EVAL"}.get(kind)
        if not tag:
            msg = str(item.get("message", ""))
            tag = "ERROR" if item.get("level") == "error" else "WAIT" if "awaiting approval" in msg else "STEP"
        dt = _parse(item.get("at"))
        when = dt.astimezone(display_zone()).strftime("%H:%M:%S") if dt else ""
        lines.append({"seq": seq, "time": when, "tag": tag, "text": shorten(str(item.get("message", "")), 220)})
    queries = sum(line["tag"] == "SEARCH" for line in lines)
    return {"cards": cards[-max_cards:][::-1], "lines": lines[-max_lines:], "sources": len(cards), "queries": queries}


def report_charts(report: dict[str, Any]) -> list[dict[str, Any]]:
    """Chart specs saved with a report -> ``{"title", "unit", "labels", "values"}`` rows for native charts."""
    out = []
    for chart in report.get("charts") or []:
        if not isinstance(chart, dict):
            continue
        data = [d for d in chart.get("data") or [] if isinstance(d, dict) and isinstance(d.get("value"), (int, float))]
        if data:
            out.append(
                {
                    "id": str(chart.get("id") or ""),
                    "title": str(chart.get("title") or "Chart"),
                    "unit": str(chart.get("unit") or ""),
                    "labels": [str(d.get("label")) for d in data],
                    "values": [float(d["value"]) for d in data],
                    "kind": str(chart.get("kind") or "bar").lower(),
                    "explanation": str(chart.get("explanation") or ""),
                }
            )
    return out


_VERDICT_BADGE = {
    "supported": ("Supported", "b-ok"),
    "partially_supported": ("Partial", "b-wait"),
    "unsupported": ("Unsupported", "b-off"),
    "contradicted": ("Contradicted", "b-bad"),
    "no_evidence": ("No evidence", "b-off"),
    "unverified": ("Unverified", "b-off"),
}


def verification_rows(report: dict[str, Any]) -> dict[str, Any]:
    """Per-claim verdicts for the report viewer: score, method and rows with a badge label/class."""
    result = report.get("verification")
    if not isinstance(result, dict):
        return {"score": None, "methods": [], "rows": [], "contradictions": []}
    rows = []
    for r in result.get("claims") or []:
        if isinstance(r, dict):
            label, css = _VERDICT_BADGE.get(str(r.get("verdict")), (str(r.get("verdict")), "b-off"))
            rows.append(
                {
                    "claim": shorten(str(r.get("claim", "")), 220),
                    "label": label,
                    "css": css,
                    "cites": ", ".join(str(n) for n in r.get("citations") or []),
                    "method": "LLM judge" if str(r.get("method", "")).startswith("llm") else "offline heuristic",
                }
            )
    conflicts = [c for c in report.get("contradictions") or [] if isinstance(c, dict)]
    score = result.get("support_score")
    return {
        "score": f"{float(score):.0%}" if isinstance(score, (int, float)) else None,
        "methods": list(result.get("methods") or []),
        "rows": rows,
        "contradictions": conflicts,
    }


def strip_section(markdown: str, title: str) -> str:
    """Drop one ``## title`` section (used to show native charts instead of the text charts)."""
    import re

    return re.sub(rf"(?ms)^## {re.escape(title)}\s*\n.*?(?=^## |\Z)", "", markdown).rstrip() + "\n"


STEP_LABEL = "Step-by-step approval"
STEP_HELP = "Asks for your OK before each important step"


def approval_state_html(run: dict[str, Any]) -> str:
    """Run page line: is Step-by-step approval on for this run, and where the value came from."""
    on = bool(run.get("approval_mode"))
    src = {"run": "set for this run", "settings": "from Settings"}.get(str(run.get("approval_source") or ""), "")
    text = (
        f"<b>{STEP_LABEL}: {'ON' if on else 'OFF'}</b>"
        + (f" <span class='muted'>({src})</span>" if src else "")
        + (" — each stage waits for your Approve or Reject." if on else " — stages run straight through.")
    )
    return f"<div class='note'>{text}</div>"


# ----- downloads -------------------------------------------------------------------------------------


def run_log_bytes(run: dict[str, Any]) -> bytes:
    """Redacted pretty JSON of the run record. Attachment bodies are dropped, same as a saved run."""

    from deep_research.observability.redaction import redact_value

    return json.dumps(redact_value("run", RunStore._clean(run)), indent=2, ensure_ascii=False, default=str).encode("utf-8")


# ----- Interview / demo mode + honest status (pure helpers, no Streamlit) --------------------------

#: Documented project status, deliberately NOT derived from the tool catalog's "coming soon" flag.
HONEST_STATUS_LINE = "28/28 tasks implemented · 53 High CVEs documented"
MODEL_POLICY_DOC = "docs/policies/MODEL_POLICY.md"
TEST_SUITE_LINE = "Full suite: see README.md (test results table)"
DEMO_BADGE = "Demo Mode ON · controls locked"
NOT_RECORDED = "not recorded"

#: Patterns used only when Demo Mode is on; redact personal paths and anything token-shaped.
_WIN_HOME_RE = re.compile(r"(?i)\b([a-z]:[\\/]users[\\/])[^\\/\r\n]*")
_POSIX_HOME_RE = re.compile(r"(/(?:home|Users)/)[^/\s\r\n]+")
_URL_CREDS_RE = re.compile(r"(?i)(\bhttps?://)([^/\s:@]+):([^/\s@]+)@")
_SECRET_QUERY_RE = re.compile(r"(?i)([?&](?:token|api[_-]?key|key|secret|signature|sig)=)[^\s&#]+")
_BEARER_RE = re.compile(r"(?i)(\bbearer\s+)[A-Za-z0-9._-]+")
_API_KEY_RE = re.compile(r"\b(sk-(?:or|proj|ant|live|test)?-?[A-Za-z0-9._-]{8,}|gh[pousr]_[A-Za-z0-9]{16,})\b")


def demo_mode_enabled(pref: Any = None) -> bool:
    """Whether Interview / Demo Mode is on.

    Accepts a :class:`Prefs` instance or an already-loaded prefs dict. Missing, corrupt or
    non-boolean values default to ``False`` so a stale file can never lock the controls by accident.
    """

    source = pref.load() if hasattr(pref, "load") else pref
    if not isinstance(source, dict):
        return False
    return source.get("demo_mode") is True


def sanitize_text(text: Any, *, demo_mode: bool = False) -> str:
    """Redact secrets and personal filesystem paths when ``demo_mode`` is on.

    With ``demo_mode=False`` the input is returned unchanged (byte-identical normal behavior).
    """

    out = str(text)
    if not demo_mode:
        return out
    out = _URL_CREDS_RE.sub(r"\1***@", out)
    out = _SECRET_QUERY_RE.sub(r"\1***", out)
    out = _BEARER_RE.sub(r"\1***", out)
    out = _API_KEY_RE.sub("***", out)
    out = _WIN_HOME_RE.sub(r"\1***", out)
    out = _POSIX_HOME_RE.sub(r"\1***", out)
    return out


def model_policy_line(settings: Any = None, masked_keys: Any = None, api_ok: bool = False) -> str:
    """Honest, provider-health-derived wording for the free-model policy (no blanket assertions)."""

    guard = next((r for r in provider_health(settings, masked_keys, api_ok) if r.get("name") == "Free-model guard"), None)
    if guard and guard.get("state") == "ok":
        detail = str(guard.get("detail") or "").strip()
        # The guard detail already cites the policy doc; append it only when it is missing (no duplicate text).
        parts = ["Free-model guard reported ON by provider health"]
        if detail:
            parts.append(detail)
        if MODEL_POLICY_DOC not in detail:
            parts.append(f"policy: {MODEL_POLICY_DOC}")
        return " · ".join(parts)
    return f"Free-model policy not confirmed at runtime — see {MODEL_POLICY_DOC}"


def _count(value: Any) -> str:
    if isinstance(value, (list, tuple, dict)):
        return str(len(value))
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(int(value))
    return NOT_RECORDED


def verification_stats(run: dict[str, Any], report: dict[str, Any] | None = None) -> dict[str, str]:
    """Verification / evidence figures for a Report view, read defensively from real run data.

    Missing keys never raise and are reported as ``"not recorded"`` — no numbers are fabricated.
    """

    rep = report if isinstance(report, dict) else (report_of(run) or {})
    result_raw = run.get("result")
    result: dict[str, Any] = result_raw if isinstance(result_raw, dict) else {}
    runtime_raw = result.get("runtime")
    runtime: dict[str, Any] = runtime_raw if isinstance(runtime_raw, dict) else {}
    usage_raw = runtime.get("usage")
    usage: dict[str, Any] = usage_raw if isinstance(usage_raw, dict) else {}

    scored = rep.get("claim_scores")
    claim_count = _count(scored) if isinstance(scored, (list, dict)) and scored else _count(rep.get("claims"))

    evidence_ids: set[str] = set()
    for c in rep.get("claims") or []:
        if isinstance(c, dict):
            evidence_ids.update(str(x) for x in (c.get("evidence_ids") or []))
    for item in rep.get("evidence_gathered") or []:
        if isinstance(item, dict):
            if item.get("id") is not None:
                evidence_ids.add(str(item["id"]))
        elif item is not None:
            evidence_ids.add(str(item))
    evidence_count = str(len(evidence_ids)) if ("claims" in rep or "evidence_gathered" in rep) else NOT_RECORDED

    ver = verification_rows(rep)
    verified = isinstance(rep.get("verification"), dict)
    external = usage.get("external_api_calls")
    external_calls = str(int(external)) if isinstance(external, (int, float)) and not isinstance(external, bool) else NOT_RECORDED

    mode = str((run.get("params") or {}).get("mode") or "offline").lower()
    if mode == "offline":
        cost = "₹0 in offline mode"
    else:
        estimate = runtime.get("cost_estimate") or usage.get("cost_estimate")
        ledger_cost = ((rep.get("token_usage") or {}).get("cost") or {}) if isinstance(rep.get("token_usage"), dict) else {}
        if isinstance(estimate, dict) and isinstance(estimate.get("total"), (int, float)):
            cost = f"{estimate.get('currency') or 'USD'} {float(estimate['total']):.4f} (estimated)"
        elif isinstance(ledger_cost, dict) and isinstance(ledger_cost.get("total_usd"), (int, float)):
            label = "estimated" if ledger_cost.get("status") == "estimated" else "partial: some prices unknown"
            cost = f"{ledger_cost.get('currency') or 'USD'} {float(ledger_cost['total_usd']):.4f} ({label})"
        else:
            cost = NOT_RECORDED

    return {
        "claims": claim_count,
        "evidence_ids": evidence_count,
        "sources": _count(citations(rep)) if "citations" in rep else NOT_RECORDED,
        "verdicts": str(len(ver["rows"])) if verified else NOT_RECORDED,
        "support": str(ver["score"]) if ver["score"] is not None else NOT_RECORDED,
        "contradictions": str(len(ver["contradictions"])) if verified else NOT_RECORDED,
        "external_api_calls": external_calls,
        "cost": cost,
        "test_suite": TEST_SUITE_LINE,
    }


def token_usage_table(report: dict[str, Any] | None) -> dict[str, Any] | None:
    """Step 5: per-agent token/cost rows from ``report["token_usage"]`` (None when not recorded).

    Costs are shown exactly as recorded: ``0`` for free models, a catalog estimate,
    or "unknown" when no price evidence exists - never invented.
    """
    usage = (report or {}).get("token_usage") if isinstance(report, dict) else None
    if not isinstance(usage, dict) or not isinstance(usage.get("rows"), list):
        return None
    rows: list[dict[str, Any]] = []
    for row in usage["rows"]:
        if not isinstance(row, dict):
            continue
        cost = row.get("cost_usd")
        rows.append(
            {
                "agent": str(row.get("agent", "")),
                "model": str(row.get("model_id", "")),
                "calls": int(row.get("calls", 0) or 0),
                "prompt tokens": int(row.get("prompt_tokens", 0) or 0),
                "completion tokens": int(row.get("completion_tokens", 0) or 0),
                "total tokens": int(row.get("total_tokens", 0) or 0),
                "cost (USD)": "unknown" if not isinstance(cost, (int, float)) else f"{float(cost):.6f}",
                "price": str(row.get("price_source", "unknown")),
            }
        )
    raw_cost = usage.get("cost")
    cost_info: dict[str, Any] = raw_cost if isinstance(raw_cost, dict) else {}
    total = cost_info.get("total_usd")
    budget = usage.get("budget_usd")
    line = (
        f"{usage.get('calls', 0)} model calls · {usage.get('total_tokens', 0)} tokens · cost "
        + (f"USD {float(total):.6f}" if isinstance(total, (int, float)) else "unknown")
        + f" ({cost_info.get('status', 'unknown')})"
        + (f" · run budget USD {float(budget):.2f}" if isinstance(budget, (int, float)) else "")
    )
    return {"rows": rows, "line": line}


# ----- Audit log + approval history (pure helpers; data comes only from the control API) -----------

#: Event fields shown in their own column; everything else is summarized in "Details".
_AUDIT_COLUMNS = ("at", "event", "by", "tenant_id", "run_id", "step_id")
#: Field names never echoed into the Details column (defence in depth; the API never stores values).
_AUDIT_HIDDEN = re.compile(r"(?i)(token|secret|password|value|key_value|authorization)")
AUDIT_PAGE_SIZES = (25, 50, 100)
AUDIT_LIMITS = (100, 200, 500, 1000)


def audit_actions(events: list[dict[str, Any]]) -> list[str]:
    """Sorted distinct event names, for the Action filter."""

    return sorted({str(e.get("event") or "") for e in events if isinstance(e, dict) and e.get("event")})


def filter_audit(events: list[dict[str, Any]], *, run_id: str = "", action: str = "") -> list[dict[str, Any]]:
    """Client-side filters on what the API already returned (never widens tenant scope)."""

    rid = run_id.strip().lower()
    out = []
    for e in events:
        if not isinstance(e, dict):
            continue
        if rid and not str(e.get("run_id") or "").lower().startswith(rid):
            continue
        if action and str(e.get("event") or "") != action:
            continue
        out.append(e)
    return out


def _audit_details(event: dict[str, Any]) -> str:
    parts = []
    for name, value in event.items():
        if name in _AUDIT_COLUMNS or value in (None, "", [], {}):
            continue
        if _AUDIT_HIDDEN.search(str(name)):
            continue
        parts.append(f"{name}={shorten(str(value), 60)}")
    return shorten(" · ".join(parts), 220)


def audit_rows(events: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Display rows: local time (DEEP_RESEARCH_DISPLAY_TZ, IST by default), action, actor, tenant, run, step, details."""

    rows = []
    for e in events:
        if not isinstance(e, dict):
            continue
        rows.append(
            {
                "Time": local_time(e.get("at")) if e.get("at") else "—",
                "Action": str(e.get("event") or "—"),
                "Actor": str(e.get("by") or "—"),
                "Tenant": str(e.get("tenant_id") or "—")[:8],
                "Run": str(e.get("run_id") or "—")[:12],
                "Step": str(e.get("step_id") or "—")[:12],
                "Details": _audit_details(e) or "—",
            }
        )
    return rows


def approval_rows(events: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Approval history rows from ``GET /control/approvals`` (``step_decision`` events)."""

    rows = []
    for e in events:
        if not isinstance(e, dict):
            continue
        idx = e.get("step_index")
        step_name = shorten(str(e.get("step_name") or ""), 60)
        rows.append(
            {
                "Time": local_time(e.get("at")) if e.get("at") else "—",
                "Decision": str(e.get("decision") or "—"),
                "By": str(e.get("by") or "—"),
                "Run": str(e.get("run_id") or "—")[:12],
                "Step": (f"#{idx + 1} {step_name}".strip() if isinstance(idx, int) else step_name) or "—",
                "Kind": str(e.get("kind") or "—"),
                "Risk": str(e.get("risk") or "—"),
                "Note": shorten(str(e.get("note") or ""), 120) or "—",
            }
        )
    return rows


def paginate(rows: list[Any], page: int, size: int) -> tuple[list[Any], int, int]:
    """Slice ``rows`` for a 1-based ``page``; returns (rows, page actually shown, total pages)."""

    size = max(1, int(size))
    pages = max(1, -(-len(rows) // size))
    page = max(1, min(int(page), pages))
    return rows[(page - 1) * size : page * size], page, pages


# ----- Version / build info -------------------------------------------------------------------------

DEFAULT_RESEARCH_API_URL = "http://127.0.0.1:8000"


def git_commit(repo: Path | None = None) -> str | None:
    """Short commit of a source checkout, read from ``.git`` files (no subprocess); None when unavailable."""

    env_commit = (os.environ.get("ADR_BUILD_COMMIT") or "").strip()
    if re.fullmatch(r"[0-9a-fA-F]{7,40}", env_commit):
        return env_commit[:7].lower()
    root = repo or Path(__file__).resolve().parents[3]
    git = root / ".git"
    try:
        if git.is_file():  # worktree: "gitdir: <path>"
            git = Path(git.read_text(encoding="utf-8").split(":", 1)[1].strip())
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if head.startswith("ref:"):
            ref = head.split(":", 1)[1].strip()
            common = git / "commondir"
            base = (git / common.read_text(encoding="utf-8").strip()).resolve() if common.is_file() else git
            for candidate in (git / ref, base / ref):
                if candidate.is_file():
                    head = candidate.read_text(encoding="utf-8").strip()
                    break
            else:
                packed = base / "packed-refs"
                head = (
                    next((ln.split()[0] for ln in packed.read_text(encoding="utf-8").splitlines() if ln.endswith(" " + ref)), "")
                    if packed.is_file()
                    else ""
                )
    except (OSError, IndexError):
        return None
    return head[:7].lower() if re.fullmatch(r"[0-9a-fA-F]{40}", head) else None


def build_info(api_url: str | None = None, *, transport: httpx.BaseTransport | None = None, timeout: float = 1.5) -> dict[str, str]:
    """Version/build facts for the footer and Settings → General.

    Reads the research API's public ``GET /version`` (no token is sent) for the app name and
    environment, but the version always comes from the installed package metadata (``pyproject``),
    so an older API build cannot display a stale version. Falls back to the checkout for ``commit``.
    """

    url = (api_url or os.environ.get("DEEP_RESEARCH_API_URL") or DEFAULT_RESEARCH_API_URL).rstrip("/")
    info = {
        "app_name": APP_TITLE,
        "version": APP_VERSION,
        "environment": "unknown",
        "source": "installed package (research API not reachable)",
        "commit": git_commit() or "not available",
    }
    try:
        with httpx.Client(timeout=timeout, transport=transport) as http:
            resp = http.get(f"{url}/version")
        data = resp.json() if resp.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        data = None
    if isinstance(data, dict):
        # Version comes from the installed package metadata (pyproject), never from the API:
        # an older research API build would otherwise show a stale version in the sidebar.
        for field in ("app_name", "environment"):
            if data.get(field):
                info[field] = shorten(str(data[field]), 60)
        info["source"] = "research API /version (version from the installed package)"
    return info


def build_info_line(info: dict[str, str]) -> str:
    """One-line footer text, e.g. 'v0.1.0 · development · commit e227f46'."""

    commit = info.get("commit") or "not available"
    return f"v{info.get('version', '?')} · {info.get('environment', 'unknown')} · commit {commit}"


def default_preselect_tools(saved: Any) -> list[str]:
    """Settings → General "Enabled source tools" as the starting selection of New Research → Pre-select.

    Unknown ids are dropped; a missing/empty/invalid value means every tool (same as the Settings page).
    """

    known = [tool_id for tool_id, *_ in SOURCE_TOOL_ROWS]
    if not isinstance(saved, (list, tuple)):
        return known
    chosen = [tool_id for tool_id in known if tool_id in {str(x) for x in saved}]
    return chosen or known


# ----- Artifacts browser (pure helpers; storage and tenant scoping stay in the control API) ----------

_ARTIFACT_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
#: Extensions the page can show inline as text; everything else is download-only.
ARTIFACT_TEXT_TYPES = {"md": "markdown", "markdown": "markdown", "json": "json", "html": "html", "txt": "text"}
ARTIFACT_PREVIEW_MAX_BYTES = 200_000
ARTIFACT_DOWNLOAD_MAX_BYTES = 50 * 1024 * 1024
ARTIFACT_MIME = {
    "pdf": "application/pdf",
    "json": "application/json",
    "md": "text/markdown",
    "html": "text/html",
    **{k: v for k, v in DOC_TYPES.items() if k in ("docx", "pptx")},
}


def safe_artifact_key(key: str) -> str:
    """Same rule as the store's ``safe_key``: relative ``a/b/c.ext``, no ``..``, backslashes or odd characters."""

    parts = str(key).split("/")
    if not parts or len(parts) > 8 or any(not _ARTIFACT_SEGMENT.match(p) or ".." in p for p in parts):
        raise ValueError("invalid artifact key")
    return "/".join(parts)


def human_size(size: Any) -> str:
    try:
        n = float(size)
    except (TypeError, ValueError):
        return "—"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{int(n)} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return "—"


def artifact_ext(key: str) -> str:
    name = str(key).rsplit("/", 1)[-1]
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def artifact_run_id(key: str) -> str:
    """Run id from a ``runs/<run_id>/<file>`` key; empty for other layouts."""

    parts = str(key).split("/")
    return parts[1] if len(parts) >= 3 and parts[0] == "runs" else ""


def artifact_viewable(item: dict[str, Any]) -> bool:
    """Text-like and small enough to show inline."""

    try:
        size = int(item.get("size", 0))
    except (TypeError, ValueError):
        return False
    return artifact_ext(str(item.get("key", ""))) in ARTIFACT_TEXT_TYPES and size <= ARTIFACT_PREVIEW_MAX_BYTES


def artifact_downloadable(item: dict[str, Any]) -> bool:
    try:
        return int(item.get("size", 0)) <= ARTIFACT_DOWNLOAD_MAX_BYTES
    except (TypeError, ValueError):
        return False


def filter_artifacts(items: list[dict[str, Any]], *, run_id: str = "", fmt: str = "") -> list[dict[str, Any]]:
    """Client-side narrowing of what the API listed (never widens tenant scope); newest first."""

    rid = run_id.strip().lower()
    out = []
    for item in items:
        if not isinstance(item, dict) or not item.get("key"):
            continue
        key = str(item["key"])
        if rid and not artifact_run_id(key).lower().startswith(rid):
            continue
        if fmt and artifact_ext(key) != fmt:
            continue
        out.append(item)
    return sorted(out, key=lambda i: str(i.get("modified") or ""), reverse=True)


def artifact_rows(items: list[dict[str, Any]]) -> list[dict[str, str]]:
    rows = []
    for item in items:
        key = str(item.get("key", ""))
        rows.append(
            {
                "Run": artifact_run_id(key)[:12] or "—",
                "File": key.rsplit("/", 1)[-1] or "—",
                "Format": artifact_ext(key) or "—",
                "Size": human_size(item.get("size")),
                "Saved": local_time(item.get("modified")) if item.get("modified") else "—",
                "Store": str(item.get("store") or "—"),
                "Key": key,
            }
        )
    return rows


def decode_preview(data: bytes, limit: int = ARTIFACT_PREVIEW_MAX_BYTES) -> str:
    return data[:limit].decode("utf-8", errors="replace")


def runs_with_reports(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Runs whose stored result holds a report (candidates for "Save to artifact store")."""

    return [r for r in runs if isinstance(r, dict) and r.get("run_id") and report_of(r)]


# ----- Health monitor (research API + control API; read-only GETs) --------------------------------------

#: (service, path, needs bearer token). /health, /ready and /version of the research API are public.
HEALTH_CHECKS = (
    ("Research API", "/health", False),
    ("Research API", "/ready", False),
    ("Research API", "/version", False),
    ("Control API", "/control/health", False),
    ("Control API", "/control/settings", True),
)
HEALTH_DETAIL_FIELDS = ("status", "detail", "service", "app_name", "version", "environment")


def check_endpoint(
    service: str, base_url: str, path: str, *, token: str = "", timeout: float = 3.0, transport: httpx.BaseTransport | None = None
) -> dict[str, Any]:
    """GET one endpoint and summarize it. Only whitelisted scalar fields of the JSON body are kept
    (no raw bodies, URLs, or credentials), and a failure never raises."""

    started = time.monotonic()
    row: dict[str, Any] = {"service": service, "path": path, "ok": False, "code": None, "ms": None, "detail": ""}
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        with httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout, transport=transport) as http:
            resp = http.get(path, headers=headers)
    except httpx.HTTPError as exc:
        row["detail"] = f"not reachable ({type(exc).__name__})"
        return row
    row["code"] = resp.status_code
    row["ms"] = int((time.monotonic() - started) * 1000)
    row["ok"] = 200 <= resp.status_code < 300
    try:
        body = resp.json()
    except ValueError:
        body = None
    if isinstance(body, dict):
        parts = [f"{k}={shorten(str(body[k]), 60)}" for k in HEALTH_DETAIL_FIELDS if isinstance(body.get(k), (str, int, float, bool))]
        row["detail"] = " · ".join(parts)
    if not row["ok"] and not row["detail"]:
        row["detail"] = f"HTTP {resp.status_code}"
    return row


def health_report(
    research_url: str | None, control_url: str, token: str, *, transport: httpx.BaseTransport | None = None
) -> dict[str, Any]:
    """Run every health check; ``checked_at`` is shown in the display zone (IST by default)."""

    research = (research_url or os.environ.get("DEEP_RESEARCH_API_URL") or DEFAULT_RESEARCH_API_URL).rstrip("/")
    rows: list[dict[str, Any]] = [dict.fromkeys(("service", "path", "ok", "code", "ms", "detail")) for _ in HEALTH_CHECKS]

    def check(index: int) -> tuple[int, dict[str, Any]]:
        service, path, needs_token = HEALTH_CHECKS[index]
        base = research if service == "Research API" else control_url
        return index, check_endpoint(service, base, path, token=token if needs_token else "", transport=transport)

    # Checks are independent and time out individually: run them in parallel so a dead
    # endpoint costs one timeout, not five, and the Health page stays responsive.
    with ThreadPoolExecutor(max_workers=len(HEALTH_CHECKS)) as pool:
        for index, row in pool.map(check, range(len(HEALTH_CHECKS))):
            rows[index] = row
    return {
        "rows": rows,
        "ok": all(r["ok"] for r in rows),
        "checked_at": local_time(datetime.now().astimezone().isoformat()),
        "research_url": research,
        "control_url": control_url.rstrip("/"),
    }


def health_table(report: dict[str, Any]) -> list[dict[str, str]]:
    return [
        {
            "Status": "🟢 up" if r["ok"] else "🔴 down",
            "Service": r["service"],
            "Endpoint": r["path"],
            "HTTP": str(r["code"] if r["code"] is not None else "—"),
            "Latency": f"{r['ms']} ms" if r["ms"] is not None else "—",
            "Detail": r["detail"] or "—",
        }
        for r in report["rows"]
    ]


# ----- Schedules (scheduled research) -----------------------------------------------------------------


def safe_schedule_id(schedule_id: Any) -> str:
    """Schedule ids go into URL paths: allow only simple id characters."""

    text = str(schedule_id or "").strip()
    if not _SCHEDULE_ID.fullmatch(text):
        raise ValueError("invalid schedule id")
    return text


def _schedule_int(value: Any, label: str, low: int, high: int) -> int:
    problem = f"{label} must be a whole number from {low} to {high}"
    if isinstance(value, bool) or value is None or (isinstance(value, str) and not value.strip()):
        raise ValueError(problem)
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ValueError(problem) from None
    if isinstance(value, float) and value != number:
        raise ValueError(problem)
    if not low <= number <= high:
        raise ValueError(f"{label} must be between {low} and {high}")
    return number


def _schedule_timezone(value: Any) -> str:
    zone = str(value or "").strip() or DEFAULT_SCHEDULE_TZ
    try:
        ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise ValueError(f"unknown timezone: {shorten(zone, 40)}") from None
    return zone


def _schedule_name(value: Any) -> str:
    name = " ".join(str(value or "").split())
    if not name:
        raise ValueError("name is required")
    if len(name) > SCHEDULE_NAME_MAX:
        raise ValueError(f"name is too long (max {SCHEDULE_NAME_MAX} characters)")
    return name


def _schedule_query(value: Any) -> str:
    query = str(value or "").strip()
    if not query:
        raise ValueError("research question is required")
    if len(query) > SCHEDULE_QUERY_MAX:
        raise ValueError(f"research question is too long (max {SCHEDULE_QUERY_MAX} characters)")
    return query


def _schedule_frequency(value: Any) -> str:
    frequency = str(value or "").strip().lower()
    if frequency not in SCHEDULE_FREQUENCIES:
        raise ValueError("frequency must be hourly, daily or weekly")
    return frequency


def build_schedule_payload(
    *,
    name: Any,
    query: Any,
    frequency: Any,
    minute: Any,
    hour: Any = None,
    weekday: Any = None,
    timezone: Any = DEFAULT_SCHEDULE_TZ,
    enabled: Any = True,
) -> dict[str, Any]:
    """Validated ``POST /control/schedules`` body; raises ``ValueError`` (safe message) for bad input.

    ``hour`` is required (and only sent) for daily/weekly, ``weekday`` (Mon=0) only for weekly.
    """

    freq = _schedule_frequency(frequency)
    return {
        "name": _schedule_name(name),
        "query": _schedule_query(query),
        "frequency": freq,
        "minute": _schedule_int(minute, "minute", 0, 59),
        "hour": _schedule_int(hour, "hour", 0, 23) if freq in ("daily", "weekly") else None,
        "weekday": _schedule_int(weekday, "weekday", 0, 6) if freq == "weekly" else None,
        "timezone": _schedule_timezone(timezone),
        "enabled": bool(enabled),
    }


def _optional_int(label: str, low: int, high: int) -> Callable[[Any], int | None]:
    return lambda value: None if value is None else _schedule_int(value, label, low, high)


_SCHEDULE_PATCH_CHECKS: dict[str, Callable[[Any], Any]] = {
    "name": _schedule_name,
    "query": _schedule_query,
    "frequency": _schedule_frequency,
    "minute": lambda value: _schedule_int(value, "minute", 0, 59),
    "hour": _optional_int("hour", 0, 23),
    "weekday": _optional_int("weekday", 0, 6),
    "timezone": _schedule_timezone,
    "enabled": bool,
}


def build_schedule_patch(fields: dict[str, Any]) -> dict[str, Any]:
    """Validated ``PATCH /control/schedules/{id}`` body (any non-empty subset of the create fields)."""

    unknown = sorted(set(fields) - set(_SCHEDULE_PATCH_CHECKS))
    if unknown:
        raise ValueError(f"unknown schedule field: {unknown[0]}")
    if not fields:
        raise ValueError("nothing to update")
    return {key: _SCHEDULE_PATCH_CHECKS[key](value) for key, value in fields.items()}


def schedules_unavailable(exc: BaseException) -> bool:
    """True when ``exc`` means the server has no schedules routes."""

    return str(exc) == SCHEDULES_UNAVAILABLE


def _zone_label(zone: Any) -> str:
    name = str(zone or DEFAULT_SCHEDULE_TZ)
    return "IST" if name in ("Asia/Kolkata", "Asia/Calcutta") else name


def _small_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def frequency_text(item: dict[str, Any]) -> str:
    """Human-readable cadence, e.g. 'Daily at 08:00 IST', 'Weekly Mon 09:30 IST', 'Hourly at :15'."""

    freq = str(item.get("frequency") or "").lower()
    minute = _small_int(item.get("minute"))
    zone = _zone_label(item.get("timezone"))
    if freq == "hourly":
        return f"Hourly at :{minute:02d}"
    hour = _small_int(item.get("hour"))
    if freq == "daily":
        return f"Daily at {hour:02d}:{minute:02d} {zone}"
    if freq == "weekly":
        weekday = item.get("weekday")
        day = SCHEDULE_WEEKDAYS[weekday] if isinstance(weekday, int) and 0 <= weekday < 7 else "?"
        return f"Weekly {day} {hour:02d}:{minute:02d} {zone}"
    return freq or "\u2014"


def schedule_time(value: Any) -> str:
    """Next/last run in the display zone (IST by default); an em dash when never set."""

    return local_time(value) if value else "\u2014"


def schedule_rows(items: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Display rows for the Schedules table. ``Id`` and ``RunId`` serve the page's actions; hide them in the table."""

    rows = []
    for item in items:
        if not isinstance(item, dict):
            continue
        run_id = str(item.get("last_run_id") or "")
        enabled = bool(item.get("enabled"))
        rows.append(
            {
                "Id": str(item.get("id") or ""),
                "Name": shorten(str(item.get("name") or "\u2014"), 60),
                "Question": shorten(str(item.get("query") or ""), 80) or "\u2014",
                "When": frequency_text(item),
                "Enabled": "\U0001f7e2 on" if enabled else "\u26aa off",
                "Next run": schedule_time(item.get("next_run_at")) if enabled else "\u2014",
                "Last run": schedule_time(item.get("last_run_at")),
                "Last status": str(item.get("last_status") or "\u2014"),
                "Run": run_id[:12] or "\u2014",
                "RunId": run_id,
            }
        )
    return rows
