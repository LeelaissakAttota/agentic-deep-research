"""Supervised run control: human-in-the-loop gates, pause/stop, audit log.

The engine calls :meth:`ControlRun.gate` immediately *before* a step executes.
When approval mode is on the call blocks the worker thread until an operator
approves (optionally overriding inputs), rejects, or stops the run. With
``auto_approve_low_risk`` on, steps classified LOW are approved automatically;
HIGH-risk steps always wait for an explicit human decision.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from .risk import HIGH_RISK_KINDS, RiskLevel, classify_step
from deep_research.core.orchestration.supervisor import CancellationToken
from deep_research.observability.redaction import redact_text, redact_value

MAX_LOG_LINES = 2000


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    PAUSED = "paused"
    WAITING_APPROVAL = "waiting_approval"
    STOPPING = "stopping"
    STOPPED = "stopped"
    CANCELING = "canceling"
    CANCELED = "canceled"
    COMPLETED = "completed"
    FAILED = "failed"


class StepState(StrEnum):
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"


class DecisionKind(StrEnum):
    AUTO = "auto"  # auto-approved low-risk step
    MANUAL = "manual"  # explicit human approval
    REJECTED = "rejected"
    NOT_REQUIRED = "not_required"  # approval mode off
    STOPPED = "stopped"


@dataclass
class GateResult:
    approved: bool
    inputs: dict[str, Any]
    stopped: bool = False
    note: str | None = None


@dataclass
class Step:
    step_id: str
    index: int
    kind: str
    name: str
    inputs: dict[str, Any]
    risk: RiskLevel
    #: SEC-04: explicitly marked high-risk steps always need a human decision,
    #: even when the run's approval mode is off or auto-approval is enabled.
    high_risk: bool = False
    state: StepState = StepState.PENDING_APPROVAL
    decision: DecisionKind | None = None
    decided_by: str | None = None
    decided_at: str | None = None
    note: str | None = None
    overridden: bool = False
    output: Any = None
    error: str | None = None
    attempts: int = 0
    created_at: str = field(default_factory=_now)
    finished_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "step_id": self.step_id,
            "index": self.index,
            "kind": self.kind,
            "name": self.name,
            "inputs": _redact_attachments(self.inputs),
            "risk": self.risk.value,
            "high_risk": self.high_risk,
            "state": self.state.value,
            "decision": self.decision.value if self.decision else None,
            "decided_by": self.decided_by,
            "decided_at": self.decided_at,
            "note": self.note,
            "overridden": self.overridden,
            "output": _redact_attachments(self.output),
            "error": self.error,
            "attempts": self.attempts,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
        }


#: Optional env default for "Step-by-step approval" used until it is saved in control_settings.json.
APPROVAL_ENV = "DEEP_RESEARCH_APPROVAL_MODE"


def env_approval_default() -> bool:
    """``DEEP_RESEARCH_APPROVAL_MODE`` from the environment or ``.env``, read like the main ``Settings``.

    Same pydantic-settings rules: ``DEEP_RESEARCH_`` prefix, case-insensitive, real env vars beat ``.env``,
    ``DEEP_RESEARCH_ENV_FILE`` picks the file (evaluated per call, so tests can point at a tmp file).
    """
    from pydantic import ValidationError
    from pydantic_settings import BaseSettings, SettingsConfigDict

    class _ApprovalEnv(BaseSettings):
        model_config = SettingsConfigDict(env_prefix="DEEP_RESEARCH_", case_sensitive=False, extra="ignore",
                                          env_file=os.environ.get("DEEP_RESEARCH_ENV_FILE") or ".env",
                                          env_file_encoding="utf-8")
        approval_mode: bool = False

    try:
        return _ApprovalEnv().approval_mode
    except ValidationError:  # unparsable value: stay safe and use the default (off)
        return False


_TRUE = frozenset({"true", "1", "yes", "on"})
_FALSE = frozenset({"false", "0", "no", "off"})


def _strict_bool(value: Any) -> bool | None:
    """JSON bool as-is; "true"/"false" (also 1/0, yes/no, on/off, any case) from hand edits; else None (= invalid)."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if text in _TRUE:
            return True
        if text in _FALSE:
            return False
    return None


#: SEC-04: process-wide floor. When set, no run may lower approval_mode below ON.
HITL_REQUIRED_ENV = "ADR_HITL_REQUIRED"


def hitl_required() -> bool:
    """``ADR_HITL_REQUIRED`` (true/1/yes/on, case-insensitive); off when unset or invalid."""
    return (os.environ.get(HITL_REQUIRED_ENV) or "").strip().lower() in _TRUE


def explicitly_high_risk(kind: str | None) -> bool:
    """Whether a step kind is *marked* high-risk (destructive/external side effects).

    Unknown kinds are classified HIGH by :func:`classify_step` but are not marked:
    the research pipeline's own ``research_task``/phase steps must not turn the
    default single-user flow into a blocking approval gate. Kinds in
    ``HIGH_RISK_KINDS`` (send/delete/spend/publish/key changes, ...) are.
    """
    if not kind:
        return False
    return kind.strip().lower() in HIGH_RISK_KINDS


def _attachment_metadata(item: Any) -> dict[str, Any]:
    """Project an attachment to ``name``/``size``/``type``/``id`` metadata only.

    The data URL, decoded bytes and any file path are never included. ``id`` is
    caller supplied when present, otherwise a stable digest of the payload.
    """
    if not isinstance(item, dict):
        return {"name": None, "size": 0, "type": None, "id": None}
    data = item.get("data")
    text = data if isinstance(data, str) else ""
    is_data_url = text.lower().startswith("data:")
    if not is_data_url:
        payload = ""
    elif "," in text:
        payload = text.split(",", 1)[1]
    else:
        payload = ""
    # Four base64 characters encode three bytes (minus '=' padding). No decoding needed.
    size = max(0, (len(payload) * 3) // 4 - payload.count("=")) if is_data_url else 0
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest() if text else ""
    # A display name is not a place to smuggle a path or a data URL back out.
    name = item.get("name")
    if not isinstance(name, str) or not name.strip() or name.lower().startswith("data:"):
        name = None
    else:
        name = name.replace("\\", "/").rsplit("/", 1)[-1].strip()[:200] or None
    kind = item.get("kind", item.get("type"))
    identifier = item.get("id")
    return {
        "name": name,
        "size": size,
        "type": str(kind)[:64] if isinstance(kind, str) and kind else None,
        "id": str(identifier)[:128] if isinstance(identifier, str) and identifier else (
            f"att-{digest[:16]}" if digest else None
        ),
    }


def _redact_attachments(value: Any) -> Any:
    """Recursively replace embedded attachment payloads with metadata.

    Only dicts that actually carry a base64 data URL are replaced; ordinary
    report sections and other params keep their structure. The gate returns the
    *raw* inputs to the worker, so redaction is serialization-only.
    """
    if isinstance(value, dict):
        text = value.get("data")
        if isinstance(text, str) and text.lower().startswith("data:"):
            return _attachment_metadata(value)
        return {key: _redact_attachments(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact_attachments(item) for item in value]
    return value


class ControlSettings:
    """Persisted per-project control toggles (default OFF), stored as JSON in the control config dir.

    ``approval_mode`` ("Step-by-step approval") precedence: saved value in this file, then
    ``DEEP_RESEARCH_APPROVAL_MODE`` from env/.env (:func:`env_approval_default`), then off.
    """

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()

    def load(self) -> dict[str, bool]:
        data: Any = {}
        with contextlib.suppress(FileNotFoundError, ValueError):
            data = json.loads(self._path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):  # valid JSON but not an object (42, true, null, [], "x"): ignore it
            data = {}
        approval = _strict_bool(data.get("approval_mode"))
        auto = _strict_bool(data.get("auto_approve_low_risk"))
        return {
            "approval_mode": env_approval_default() if approval is None else approval,
            "auto_approve_low_risk": False if auto is None else auto,
        }

    def update(self, **changes: bool | None) -> dict[str, bool]:
        with self._lock:
            current = self.load()
            for key, value in changes.items():
                if value is not None and key in current:
                    current[key] = bool(value)
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(current), encoding="utf-8")
            return current


class AuditLog:
    """Append-only JSONL audit of approval decisions and key changes (never values)."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()

    def record(self, event: dict[str, Any]) -> dict[str, Any]:
        entry = {"at": _now(), **event}
        if "tenant_id" not in entry:
            # D-2: stamp the verified tenant (JSONL only, no DB schema) so tenant-bound
            # audit reads can filter; unbound/background writers stay unstamped.
            from deep_research.tenancy.context import get_tenant_context

            ctx = get_tenant_context()
            if ctx is not None:
                entry["tenant_id"] = ctx.tenant_id
        with self._lock:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, default=str) + "\n")
        return entry

    def tail(self, limit: int = 200, run_id: str | None = None) -> list[dict[str, Any]]:
        try:
            lines = self._path.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return []
        out: list[dict[str, Any]] = []
        for line in reversed(lines):
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if run_id and item.get("run_id") != run_id:
                continue
            out.append(item)
            if len(out) >= limit:
                break
        return out


class RunStopped(Exception):
    """Raised inside a worker when the operator stopped the run."""


class ControlRun:
    def __init__(
        self,
        run_id: str,
        params: dict[str, Any],
        *,
        settings: dict[str, bool],
        audit: AuditLog,
        approval_mode: bool | None = None,
        tenant_id: str | None = None,
        owner_user_id: str | None = None,
    ) -> None:
        self.run_id = run_id
        self.params = params
        #: SEC-05: tenant identity captured at request time and propagated into
        #: the worker thread. ``None`` means legacy unbound operator mode.
        self.tenant_id: str | None = tenant_id
        self.owner_user_id: str | None = owner_user_id
        #: Per-run override wins over the saved setting; ``approval_source`` says which one applied.
        #: SEC-04: ADR_HITL_REQUIRED is a process-wide floor -- a run cannot lower it.
        if hitl_required():
            self.approval_mode = True
            self.approval_source = f"policy:{HITL_REQUIRED_ENV}"
            # Auto-approval would lower the same human-review floor.
            self.auto_approve_low_risk = False
        else:
            self.approval_mode = settings["approval_mode"] if approval_mode is None else bool(approval_mode)
            self.approval_source = "settings" if approval_mode is None else "run"
            self.auto_approve_low_risk = settings["auto_approve_low_risk"]
        self.audit = audit
        self.status = RunStatus.QUEUED
        self.steps: list[Step] = []
        self.logs: list[dict[str, Any]] = []
        self.result: Any = None
        self.error: str | None = None
        self.created_at = _now()
        self.finished_at: str | None = None
        self._cond = threading.Condition()
        self._paused = False
        self._stopped = False
        self._cancelled = False
        #: P8-06: cooperative cancellation surface shared with the supervisor layer.
        self.token = CancellationToken()
        self._decisions: dict[str, GateResult] = {}

    # ----- logging -------------------------------------------------------------
    def log(self, message: str, level: str = "info", **extra: Any) -> None:
        safe_extra = {key: redact_value(key, value) for key, value in extra.items()}
        with self._cond:
            self.logs.append(
                {
                    "seq": len(self.logs),
                    "at": _now(),
                    "level": level,
                    "message": redact_text(message),
                    **safe_extra,
                }
            )
            if len(self.logs) > MAX_LOG_LINES:
                del self.logs[: len(self.logs) - MAX_LOG_LINES]
            self._cond.notify_all()

    # ----- lifecycle ------------------------------------------------------------
    @property
    def stopped(self) -> bool:
        return self._stopped

    def pause(self) -> None:
        with self._cond:
            if self.status in _TERMINAL:
                raise ValueError("run is finished")
            self._paused = True
            if self.status is not RunStatus.WAITING_APPROVAL:
                self.status = RunStatus.PAUSED
            self._cond.notify_all()
        self.log("run paused by operator")

    def resume(self) -> None:
        with self._cond:
            if self.status in _TERMINAL:
                raise ValueError("run is finished")
            self._paused = False
            if self.status is RunStatus.PAUSED:
                self.status = RunStatus.RUNNING
            self._cond.notify_all()
        self.log("run resumed by operator")

    def stop(self) -> None:
        with self._cond:
            if self.status in _TERMINAL:
                return
            self._stopped = True
            self._paused = False
            self.status = RunStatus.STOPPING
            self._cond.notify_all()
        self.log("stop requested by operator", level="warning")

    @property
    def cancelled(self) -> bool:
        return self._cancelled

    def check_cancellation(self) -> None:
        """Honor the run's cancellation token at a control boundary (P8-06)."""
        self.token.check()

    def cancel(self) -> None:
        """Request cooperative cancellation via the shared cancellation token.

        A terminal run cannot be cancelled (the API maps this to HTTP 409). The
        existing cooperative stop signal is also set so a worker blocked in a
        gate or queue poll unwinds promptly; ``finish`` records CANCELED.
        """
        with self._cond:
            if self.status in _TERMINAL:
                raise ValueError("run is finished")
            if self._cancelled:
                return
            self._cancelled = True
            self._stopped = True
            self._paused = False
            self.status = RunStatus.CANCELING
            self.token.cancel()
            self._cond.notify_all()
        self.log("cancel requested by operator", level="warning")

    def finish(self, *, result: Any = None, error: str | None = None) -> None:
        with self._cond:
            self.result = result
            self.error = error
            if self._cancelled:
                self.status = RunStatus.CANCELED
            elif self._stopped:
                self.status = RunStatus.STOPPED
            elif error:
                self.status = RunStatus.FAILED
            else:
                self.status = RunStatus.COMPLETED
            self.finished_at = _now()
            self._cond.notify_all()
        self.log(f"run finished: {self.status.value}", level="error" if error else "info")

    # ----- gates ---------------------------------------------------------------
    def gate(
        self, kind: str, name: str, inputs: dict[str, Any], *, high_risk: bool | None = None
    ) -> tuple[Step, GateResult]:
        """Register a step and block until it may execute (or is rejected/stopped).

        ``high_risk`` marks a step explicitly (``None`` = infer from ``HIGH_RISK_KINDS``).
        A marked step always waits for a human, whatever the run's approval flags.
        """

        with self._cond:
            while self._paused and not self._stopped:
                self.status = RunStatus.PAUSED
                self._cond.wait(timeout=0.5)
            if high_risk is not None:
                marked = bool(high_risk)
            elif explicitly_high_risk(kind):
                marked = True
            else:
                # Under the global floor, everything the classifier calls HIGH
                # (including unknown/destructive kinds) needs a human decision.
                marked = hitl_required() and classify_step(kind) is RiskLevel.HIGH
            step = Step(
                step_id=uuid.uuid4().hex[:12],
                index=len(self.steps),
                kind=kind,
                name=name,
                inputs=dict(inputs),
                risk=classify_step(kind),
                high_risk=marked,
            )
            self.steps.append(step)
            if self._stopped:
                self._decide(step, DecisionKind.STOPPED, "system", None)
                return step, GateResult(False, step.inputs, stopped=True)
            if not self.approval_mode and not step.high_risk:
                self._decide(step, DecisionKind.NOT_REQUIRED, "policy:approval_mode_off", None)
                return step, GateResult(True, step.inputs)
            if self.auto_approve_low_risk and step.risk is RiskLevel.LOW and not step.high_risk:
                self._decide(step, DecisionKind.AUTO, "policy:auto_approve_low_risk", None)
                return step, GateResult(True, step.inputs)
            self.status = RunStatus.WAITING_APPROVAL
            self._cond.notify_all()
        self.log(f"step {step.index} '{name}' ({step.risk.value} risk) awaiting approval", step_id=step.step_id)
        with self._cond:
            while step.step_id not in self._decisions and not self._stopped:
                self._cond.wait(timeout=0.5)
            if step.step_id not in self._decisions:
                self._decide(step, DecisionKind.STOPPED, "system", None)
                return step, GateResult(False, step.inputs, stopped=True)
            decision = self._decisions.pop(step.step_id)
            self.status = RunStatus.PAUSED if self._paused else RunStatus.RUNNING
            return step, decision

    def _decide(self, step: Step, kind: DecisionKind, who: str, note: str | None) -> None:
        step.decision = kind
        step.decided_by = who
        step.decided_at = _now()
        step.note = note
        if kind in (DecisionKind.REJECTED, DecisionKind.STOPPED):
            step.state = StepState.REJECTED if kind is DecisionKind.REJECTED else StepState.SKIPPED
        else:
            step.state = StepState.APPROVED
        if kind is not DecisionKind.NOT_REQUIRED:
            self.audit.record(
                {
                    "event": "step_decision",
                    "run_id": self.run_id,
                    "step_id": step.step_id,
                    "step_index": step.index,
                    "step_name": step.name,
                    "kind": step.kind,
                    "risk": step.risk.value,
                    "decision": kind.value,
                    "by": who,
                    "note": note,
                    "overridden": step.overridden,
                }
            )

    def _pending(self, step_id: str) -> Step:
        for step in self.steps:
            if step.step_id == step_id:
                if step.state is not StepState.PENDING_APPROVAL:
                    raise ValueError("step is not awaiting approval")
                return step
        raise KeyError(step_id)

    def approve(
        self, step_id: str, *, by: str, note: str | None = None, inputs: dict[str, Any] | None = None
    ) -> Step:
        with self._cond:
            step = self._pending(step_id)
            if inputs is not None:
                step.inputs = {**step.inputs, **inputs}
                step.overridden = True
            self._decide(step, DecisionKind.MANUAL, by, note)
            self._decisions[step_id] = GateResult(True, dict(step.inputs), note=note)
            self._cond.notify_all()
        self.log(f"step {step.index} approved by {by}" + (" (inputs overridden)" if step.overridden else ""))
        return step

    def reject(self, step_id: str, *, by: str, note: str | None = None) -> Step:
        with self._cond:
            step = self._pending(step_id)
            self._decide(step, DecisionKind.REJECTED, by, note)
            self._decisions[step_id] = GateResult(False, dict(step.inputs), note=note)
            self._cond.notify_all()
        self.log(f"step {step.index} rejected by {by}", level="warning")
        return step

    def step_started(self, step: Step) -> None:
        step.state = StepState.RUNNING
        step.attempts += 1
        self.log(f"step {step.index} '{step.name}' running", step_id=step.step_id)

    def step_finished(self, step: Step, *, ok: bool, output: Any = None, error: str | None = None) -> None:
        step.state = StepState.SUCCEEDED if ok else StepState.FAILED
        step.output = output
        step.error = error
        step.finished_at = _now()
        self.log(
            f"step {step.index} '{step.name}' {'succeeded' if ok else 'failed'}" + (f": {error}" if error else ""),
            level="info" if ok else "error",
            step_id=step.step_id,
        )

    def find(self, step_id: str) -> Step:
        for step in self.steps:
            if step.step_id == step_id:
                return step
        raise KeyError(step_id)

    def wait_for_logs(self, after: int, timeout: float) -> list[dict[str, Any]]:
        with self._cond:
            if not [x for x in self.logs if x["seq"] >= after] and self.status not in _TERMINAL:
                self._cond.wait(timeout=timeout)
            return [x for x in self.logs if x["seq"] >= after]

    def to_dict(self, *, include_steps: bool = True) -> dict[str, Any]:
        data: dict[str, Any] = {
            "run_id": self.run_id,
            "status": self.status.value,
            "params": _redact_attachments(self.params),
            "approval_mode": self.approval_mode,
            "approval_source": self.approval_source,
            "auto_approve_low_risk": self.auto_approve_low_risk,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
            "error": self.error,
            "pending_approvals": [s.step_id for s in self.steps if s.state is StepState.PENDING_APPROVAL],
            "step_count": len(self.steps),
        }
        if include_steps:
            data["steps"] = [s.to_dict() for s in self.steps]
            data["result"] = _redact_attachments(self.result)
        return data


_TERMINAL = frozenset({RunStatus.STOPPED, RunStatus.CANCELED, RunStatus.COMPLETED, RunStatus.FAILED})

Worker = Callable[[ControlRun], Any]
Rerunner = Callable[[ControlRun, Step, dict[str, Any]], tuple[bool, Any, str | None]]


class RunManager:
    """Owns runs; each run executes in its own daemon thread."""

    def __init__(
        self,
        worker: Worker,
        rerunner: Rerunner,
        settings: ControlSettings,
        audit: AuditLog,
        *,
        max_runs: int = 50,
    ) -> None:
        self._worker = worker
        self._rerunner = rerunner
        self.settings = settings
        self.audit = audit
        self._runs: dict[str, ControlRun] = {}
        self._max_runs = max_runs
        self._lock = threading.Lock()

    def create(
        self,
        params: dict[str, Any],
        *,
        approval_mode: bool | None = None,
        tenant_id: str | None = None,
        owner_user_id: str | None = None,
    ) -> ControlRun:
        """Start a run. ``approval_mode`` overrides the saved "Step-by-step approval" setting for this run only.

        SEC-05: ``tenant_id``/``owner_user_id`` are captured at request time and
        propagated into the worker thread via :meth:`_execute`.
        """
        run = ControlRun(
            uuid.uuid4().hex[:16],
            params,
            settings=self.settings.load(),
            audit=self.audit,
            approval_mode=approval_mode,
            tenant_id=tenant_id,
            owner_user_id=owner_user_id,
        )
        with self._lock:
            self._runs[run.run_id] = run
            while len(self._runs) > self._max_runs:
                oldest = next(iter(self._runs))
                if self._runs[oldest].status not in _TERMINAL:
                    break
                del self._runs[oldest]
        self.audit.record({"event": "run_created", "run_id": run.run_id,
                           "approval_mode": run.approval_mode, "approval_source": run.approval_source,
                           "auto_approve_low_risk": run.auto_approve_low_risk})
        thread = threading.Thread(target=self._execute, args=(run,), daemon=True, name=f"run-{run.run_id}")
        thread.start()
        return run

    def _execute(self, run: ControlRun) -> None:
        run.status = RunStatus.RUNNING
        run.log("run started")
        # SEC-05: propagate tenant context into worker thread. Threads do not
        # inherit ContextVars, so we must explicitly set/reset here.
        binding = None
        if run.tenant_id is not None:
            from deep_research.tenancy.context import TenantContext, bind_tenant_context, reset_tenant_context

            ctx = TenantContext(tenant_id=run.tenant_id, user_id=run.owner_user_id)
            binding = bind_tenant_context(ctx)
        try:
            result = self._worker(run)
        except RunStopped:
            run.finish(result=None)
        except Exception as exc:  # surfaced to the dashboard, never re-raised
            run.finish(error=f"{type(exc).__name__}: {exc}")
        else:
            failed = isinstance(result, dict) and result.get("status") == "failed"
            run.finish(result=result, error=str(result.get("error") or "research failed") if failed else None)
        finally:
            if binding is not None:
                from deep_research.tenancy.context import reset_tenant_context

                reset_tenant_context(binding)

    def get(self, run_id: str) -> ControlRun:
        return self._runs[run_id]

    def list(self) -> list[ControlRun]:
        return list(reversed(list(self._runs.values())))

    def retry(self, run_id: str, step_id: str, *, by: str, inputs: dict[str, Any] | None) -> Step:
        run = self.get(run_id)
        original = run.find(step_id)
        if original.state in (StepState.PENDING_APPROVAL, StepState.RUNNING):
            raise ValueError("step is not finished")
        merged = {**original.inputs, **(inputs or {})}
        with run._cond:
            step = Step(
                step_id=uuid.uuid4().hex[:12],
                index=len(run.steps),
                kind=original.kind,
                name=f"{original.name} (re-run of #{original.index})",
                inputs=merged,
                risk=original.risk,
                high_risk=original.high_risk,
                overridden=bool(inputs),
            )
            run.steps.append(step)
            run._decide(step, DecisionKind.MANUAL, by, f"re-run of step {original.step_id}")
        run.step_started(step)
        # SEC-05: retry executes in caller's thread; ensure run's tenant context
        # is active (not caller's) for the rerunner.
        binding = None
        if run.tenant_id is not None:
            from deep_research.tenancy.context import TenantContext, bind_tenant_context, reset_tenant_context

            ctx = TenantContext(tenant_id=run.tenant_id, user_id=run.owner_user_id)
            binding = bind_tenant_context(ctx)
        try:
            ok, output, error = self._rerunner(run, step, merged)
        except Exception as exc:
            ok, output, error = False, None, f"{type(exc).__name__}: {exc}"
        finally:
            if binding is not None:
                from deep_research.tenancy.context import reset_tenant_context

                reset_tenant_context(binding)
        run.step_finished(step, ok=ok, output=output, error=error)
        return step
