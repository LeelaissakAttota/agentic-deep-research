"""P4-05 — opt-in non-blocking dependency audit; mandatory gates stay offline."""

from __future__ import annotations

from pathlib import Path

WORKFLOW = Path(".github/workflows/quality.yml")


def test_workflow_yaml_parses_and_has_two_jobs() -> None:
    yaml = __import__("yaml")
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert set(data["jobs"]) == {"validate", "dependency-audit"}
    assert "workflow_dispatch" in data[True] or "workflow_dispatch" in data.get("on", {})


def test_mandatory_job_has_no_audit_step_and_stays_offline() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    validate = text.split("  dependency-audit:")[0]
    assert "uv lock --check --offline" in validate
    assert "pip-audit" not in validate
    assert "Run tests" in validate and "Run Ruff" in validate and "Run MyPy" in validate


def test_audit_job_is_non_blocking_and_opt_in() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    audit = text.split("  dependency-audit:")[1]
    assert "continue-on-error: true" in audit
    assert "ADR_DEPENDENCY_AUDIT_ENABLED" in audit
    assert "workflow_dispatch" in audit
    assert "pip-audit" in audit


def test_security_guidelines_document_opt_in_boundary() -> None:
    text = Path("docs/SECURITY_GUIDELINES.md").read_text(encoding="utf-8")
    assert "Production operations (P4-05)" in text
    assert "continue-on-error: true" in text
    assert "offline and $0" in text
