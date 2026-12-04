"""A-11/A-07 CI workflow contract tests."""

from __future__ import annotations

from pathlib import Path

WORKFLOW = Path(".github/workflows/quality.yml")


def test_workflow_yaml_parses_and_has_expected_jobs() -> None:
    yaml = __import__("yaml")
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert set(data["jobs"]) == {"validate", "dependency-audit", "optional-features", "release-audit"}
    on = data.get(True) or data.get("on")
    assert "workflow_dispatch" in on


def test_mandatory_job_has_no_audit_step_and_stays_offline() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    validate = text.split("  dependency-audit:")[0]
    assert "uv lock --check --offline" in validate
    assert "pip-audit" not in validate
    assert "Run tests" in validate and "Run Ruff" in validate and "Run MyPy" in validate


def test_audit_job_is_mandatory_and_runs_policy_gate() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    audit = text.split("  dependency-audit:")[1].split("  optional-features:")[0]
    assert "ADR_DEPENDENCY_AUDIT_ENABLED" not in audit
    assert "pip-audit==2.9.0" in audit
    assert "|| true" not in audit
    assert "check_dependency_policy.py audit" in audit
    assert "--production-only" in audit
    assert "--production-closure production-closure.json" in audit
    assert "requirements-prod.txt" in audit
    assert "upload-artifact" in audit


def test_release_audit_uses_digest_gate() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    release = text.split("  release-audit:")[1]
    assert "check_dependency_policy.py digest" in release
    assert "EXPECTED_DIGEST" in release and "ACTUAL_DIGEST" in release
    assert "exit 1" in release


def test_optional_features_job_installs_all_extras() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    optional = text.split("  optional-features:")[1].split("  release-audit:")[0]
    for extra in ("rag", "media", "ocr", "s3", "memory", "queue", "tracing", "graph", "export"):
        assert f"--extra {extra}" in optional
    assert "ADR_REQUIRE_PG" in optional
