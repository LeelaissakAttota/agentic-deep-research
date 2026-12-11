"""A-11 dependency security gate tests (F1-F6 remediated)."""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_dependency_policy.py"
_spec = importlib.util.spec_from_file_location("dependency_gate", SCRIPT)
gate = importlib.util.module_from_spec(_spec)
sys.modules["dependency_gate"] = gate
assert _spec.loader is not None
_spec.loader.exec_module(gate)


def _report(vulns, name="pkg", version="1.0"):
    return {"dependencies": [{"name": name, "version": version, "vulns": vulns}]}


def _valid_exception(**overrides):
    today = date.today()
    exc = {
        "id": "CVE-2026-0001",
        "package": "pkg",
        "affected_version": "1.0",
        "severity": "HIGH",
        "technical_justification": "not reachable in production path",
        "business_justification": "accepted for this release window",
        "owner": "owner@example.com",
        "reviewer": "reviewer@example.com",
        "approval_date": today.isoformat(),
        "expires": (today + timedelta(days=30)).isoformat(),
        "mitigation": "network egress disabled in container",
        "evidence_ref": "internal-docs/security-scans/evidence.md",
    }
    exc.update(overrides)
    return exc


def _a08(vulns):
    return {
        "SchemaVersion": 2,
        "Trivy": {"Version": "0.76.2"},
        "CreatedAt": "2026-12-02T14:42:16Z",
        "ArtifactName": gate.A08_ARTIFACT,
        "Results": [{"Vulnerabilities": vulns}],
    }


# ---------- severity / scanner ----------


def test_severity_blocking():
    d = gate.evaluate_audit(_report([{"id": "CVE-1", "severity": "CRITICAL"}]), [])
    assert len(d.blocking) == 1 and d.blocking[0]["severity"] == "CRITICAL"
    d = gate.evaluate_audit(_report([{"id": "CVE-2", "severity": "HIGH"}]), [])
    assert len(d.blocking) == 1
    d = gate.evaluate_audit(_report([{"id": "CVE-3", "severity": "MEDIUM"}]), [])
    assert len(d.warned) == 1 and d.passed


def test_unknown_severity_fails_closed():
    d = gate.evaluate_audit(_report([{"id": "CVE-X", "severity": "UNKNOWN"}]), [])
    assert len(d.unknown) == 1 and not d.passed
    d = gate.evaluate_audit(_report([{"id": "CVE-Y"}]), [])
    assert len(d.unknown) == 1


def test_scanner_error():
    d = gate.evaluate_audit({"dependencies": [], "scanner_error": "audit failed"}, [])
    assert d.scanner_errors and not d.passed


# ---------- F2 null / type validation ----------


@pytest.mark.parametrize("key", ["owner", "reviewer", "evidence_ref"])
def test_null_identity_fields_rejected(key):
    exc = _valid_exception(**{key: None})
    ok, errors = gate.validate_exception(exc, date.today())
    assert not ok and any(key in e for e in errors)


@pytest.mark.parametrize("value", ["", "   ", 42, [], {}])
def test_empty_or_wrong_type_identity_rejected(value):
    exc = _valid_exception(owner=value)
    ok, errors = gate.validate_exception(exc, date.today())
    assert not ok


def test_valid_named_values():
    ok, errors = gate.validate_exception(_valid_exception(), date.today())
    assert ok, errors


def test_missing_owner_reviewer():
    for key in ("owner", "reviewer"):
        exc = _valid_exception()
        del exc[key]
        ok, errors = gate.validate_exception(exc, date.today())
        assert not ok and any(key in e for e in errors)


def test_insufficient_justification():
    ok, errors = gate.validate_exception(_valid_exception(technical_justification="short"), date.today())
    assert not ok and any("justification" in e for e in errors)


def test_expired_exception():
    exc = _valid_exception(expires=(date.today() - timedelta(days=1)).isoformat())
    ok, errors = gate.validate_exception(exc, date.today())
    assert not ok and any("expired" in e for e in errors)


def test_max_180_days():
    exc = _valid_exception(expires=(date.today() + timedelta(days=181)).isoformat())
    ok, errors = gate.validate_exception(exc, date.today())
    assert not ok and any("180" in e for e in errors)


def test_critical_not_waivable():
    ok, errors = gate.validate_exception(_valid_exception(severity="CRITICAL"), date.today())
    assert not ok and any("Critical" in e for e in errors)


def test_wildcard_rejected():
    ok, errors = gate.validate_exception(_valid_exception(id="CVE-*"), date.today())
    assert not ok and any("wildcard" in e for e in errors)


# ---------- F3 version matching ----------


def test_exact_version_match():
    assert gate.exception_matches(_valid_exception(), "pkg", "CVE-2026-0001", "1.0")
    assert not gate.exception_matches(_valid_exception(), "pkg", "CVE-2026-0001", "9.9")


def test_version_range_match_and_boundaries():
    exc = _valid_exception(affected_version=">=1.0,<2.0")
    assert gate.exception_matches(exc, "pkg", "CVE-2026-0001", "1.5")
    assert gate.exception_matches(exc, "pkg", "CVE-2026-0001", "1.0")
    assert not gate.exception_matches(exc, "pkg", "CVE-2026-0001", "2.0")
    assert not gate.exception_matches(exc, "pkg", "CVE-2026-0001", "0.9")


def test_prerelease_and_ambiguous_versions():
    assert not gate.exception_matches(_valid_exception(affected_version=">=1.0,<2.0"), "pkg", "CVE-2026-0001", "2.0rc1")
    assert not gate.exception_matches(_valid_exception(affected_version="*"), "pkg", "CVE-2026-0001", "1.0")
    assert not gate.exception_matches(_valid_exception(affected_version="1.*"), "pkg", "CVE-2026-0001", "1.0")


def test_package_and_advisory_mismatch():
    assert not gate.exception_matches(_valid_exception(), "other", "CVE-2026-0001", "1.0")
    assert not gate.exception_matches(_valid_exception(), "pkg", "CVE-2026-9999", "1.0")


def test_exception_applies_to_finding(tmp_path):
    exc_file = tmp_path / "exceptions.json"
    exc_file.write_text(json.dumps({"exceptions": [_valid_exception(id="CVE-2")]}))
    exceptions, invalid = gate.load_exceptions(exc_file, date.today())
    assert not invalid
    d = gate.evaluate_audit(_report([{"id": "CVE-2", "severity": "HIGH"}]), exceptions)
    assert d.passed and d.used_exceptions == ["CVE-2"]


# ---------- F1 transitive closure ----------


def test_direct_and_transitive_production_critical_block():
    report = {
        "dependencies": [
            {"name": "urllib3", "version": "2.0", "vulns": [{"id": "CVE-T", "severity": "CRITICAL"}]},
            {"name": "pydantic", "version": "2.0", "vulns": [{"id": "CVE-D", "severity": "CRITICAL"}]},
        ]
    }
    closure = {"urllib3", "pydantic"}
    d = gate.evaluate_audit(report, [], production_only=True, production_closure=closure)
    assert {b["id"] for b in d.blocking} == {"CVE-T", "CVE-D"}
    assert not d.excluded_nonprod


def test_direct_and_transitive_production_high_block():
    report = {
        "dependencies": [
            {"name": "urllib3", "version": "2.0", "vulns": [{"id": "CVE-T2", "severity": "HIGH"}]},
            {"name": "pydantic", "version": "2.0", "vulns": [{"id": "CVE-D2", "severity": "HIGH"}]},
        ]
    }
    d = gate.evaluate_audit(report, [], production_only=True, production_closure={"urllib3", "pydantic"})
    assert {b["id"] for b in d.blocking} == {"CVE-T2", "CVE-D2"}


def test_dev_only_dependency_excluded_and_reported():
    report = _report([{"id": "CVE-DEV", "severity": "HIGH"}], name="pytest")
    d = gate.evaluate_audit(report, [], production_only=True, production_closure={"pydantic"})
    assert not d.blocking and d.excluded_nonprod


def test_missing_or_ambiguous_provenance_fails_closed():
    report = _report([{"id": "CVE-1", "severity": "HIGH"}])
    with pytest.raises(gate.GateError):
        gate.evaluate_audit(report, [], production_only=True)
    with pytest.raises(gate.GateError):
        gate.evaluate_audit(report, [], production_only=True, production_closure=set())


def test_unknown_package_not_silently_dropped():
    report = _report([{"id": "CVE-U", "severity": "CRITICAL"}], name="mystery")
    d = gate.evaluate_audit(report, [], production_only=True, production_closure={"known-pkg"})
    assert d.excluded_nonprod and not d.blocking
    # Ambiguous provenance never silently drops the package.
    with pytest.raises(gate.GateError):
        gate.evaluate_audit(report, [], production_only=True)


# ---------- digest ----------


def test_digest_verification():
    d = "sha256:" + "a" * 64
    ok, errors = gate.verify_digest(d, d)
    assert ok
    ok, errors = gate.verify_digest(d, "sha256:" + "b" * 64)
    assert not ok and any("mismatch" in e for e in errors)
    ok, errors = gate.verify_digest("", d)
    assert not ok
    ok, errors = gate.verify_digest(d, d, {"scanner_version": "1", "scan_timestamp": "t", "command": "c", "raw_result_ref": "r"})
    assert ok
    ok, errors = gate.verify_digest(d, d, {"scanner_version": "1"})
    assert not ok and any("evidence missing" in e for e in errors)


# ---------- F4 A-08 evidence ----------


def test_a08_real_evidence_counts():
    path = SCRIPT.parent.parent / "internal-docs/security-scans/trivy_2026-12-02_adr-f05-after_remediated_f7ffadec_native.json"
    summary = gate.interpret_a08(json.loads(path.read_text(encoding="utf-8")))
    assert summary["total_records"] == 237
    assert summary["unique_advisories"] == 105
    assert summary["critical_records"] == 0
    assert summary["high_records"] == 53
    assert summary["unique_high_advisories"] == 13
    assert summary["fix_available_high"] == 0
    assert summary["cve_2026_124709_present"] is True
    assert summary["cve_2026_85091_present"] is False


@pytest.mark.parametrize(
    "bad",
    [
        {},
        {"Results": []},
        {"Results": [{"Vulnerabilities": []}]},
        {"Results": [{"Vulnerabilities": [{"Severity": "HIGH", "VulnerabilityID": "CVE-1"}]}], "ArtifactName": "wrong"},
        {"Results": [{"Vulnerabilities": [{"Severity": "HIGH", "VulnerabilityID": "CVE-1"}]}], "ArtifactName": gate.A08_ARTIFACT},
    ],
)
def test_a08_empty_or_unauthenticated_evidence_rejected(bad):
    with pytest.raises(gate.GateError):
        gate.interpret_a08(bad)


# ---------- F6 duplicate exceptions ----------


def test_duplicate_exception_keys_rejected(tmp_path):
    exc_file = tmp_path / "exceptions.json"
    e1 = _valid_exception(affected_version="1.0")
    e2 = _valid_exception(affected_version="2.0", owner="other@example.com")
    exc_file.write_text(json.dumps({"exceptions": [e1, e2]}))
    exceptions, invalid = gate.load_exceptions(exc_file, date.today())
    assert len(exceptions) == 1
    assert any("duplicate" in e and "1.0" in e and "2.0" in e for e in invalid)


def test_conflicting_scope_duplicate_rejected(tmp_path):
    exc_file = tmp_path / "exceptions.json"
    e1 = _valid_exception(id="CVE-A", package="pkg", affected_version="1.0")
    e2 = _valid_exception(id="CVE-A", package="pkg", affected_version="2.0", reviewer="other@example.com")
    exc_file.write_text(json.dumps({"exceptions": [e1, e2]}))
    _, invalid = gate.load_exceptions(exc_file, date.today())
    assert any("duplicate" in e for e in invalid)


# ---------- classification ----------


def test_dependency_classification():
    manifest = {
        "build-system": {"requires": ["setuptools"]},
        "project": {"dependencies": ["pydantic", "sqlalchemy"], "optional-dependencies": {"test": ["pytest"], "rag": ["faiss-cpu"]}},
    }
    groups = gate.classify_dependencies(manifest)
    assert groups["production"] == ["pydantic", "sqlalchemy"]
    assert groups["test"] == ["pytest"]
    assert groups["rag"] == ["faiss-cpu"]
    assert groups["build"] == ["setuptools"]
