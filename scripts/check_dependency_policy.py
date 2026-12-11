#!/usr/bin/env python
"""A-11 dependency audit and release security gate (remediated F1-F6).

Subcommands:
  audit     Evaluate a pip-audit JSON report against the severity/exception policy.
  digest    Verify an immutable image digest and its scan evidence.
  release   Reusable pre-flight gate (digest + evidence + findings). NOT an
            automatic release gate: no release workflow exists in this repo.
  a08       Interpret and authenticate the A-08 Trivy evidence baseline.
  classify  Classify pip-audit findings by production vs non-production dependency.

Exit codes: 0 = pass, 1 = blocked by policy, 2 = usage/parse/scanner/evidence error.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

BLOCKING = {"CRITICAL", "HIGH"}
KNOWN_SEVERITIES = {"CRITICAL", "HIGH", "MEDIUM", "LOW", "UNKNOWN"}
MAX_EXCEPTION_DAYS = 180
EXCEPTION_FIELDS = {
    "id",
    "package",
    "affected_version",
    "severity",
    "technical_justification",
    "business_justification",
    "owner",
    "reviewer",
    "approval_date",
    "expires",
    "mitigation",
    "evidence_ref",
}
_STRING_FIELDS = EXCEPTION_FIELDS
_DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
A08_ARTIFACT = "sha256:f7ffadecd71ae5bb0be6895686f4de38e7b9b2193680f51955277b98f3dfbdbc"


class GateError(Exception):
    """Usage / scanner / evidence error (exit 2)."""


@dataclass
class Decision:
    blocking: list[dict[str, str]] = field(default_factory=list)
    warned: list[dict[str, str]] = field(default_factory=list)
    unknown: list[dict[str, str]] = field(default_factory=list)
    scanner_errors: list[str] = field(default_factory=list)
    used_exceptions: list[str] = field(default_factory=list)
    invalid_exceptions: list[str] = field(default_factory=list)
    excluded_nonprod: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.blocking and not self.unknown and not self.scanner_errors and not self.invalid_exceptions


def _load_json(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    if not p.exists():
        raise GateError(f"file not found: {p}")
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise GateError(f"cannot parse {p}: {exc}") from exc
    if not isinstance(data, dict):
        raise GateError(f"expected JSON object in {p}")
    return data


def _nonempty_str(value: Any) -> bool:
    """Reject None, non-str types, empty and whitespace-only strings (F2)."""
    return isinstance(value, str) and bool(value.strip())


def validate_exception(exc: dict[str, Any], today: date) -> tuple[bool, list[str]]:  # noqa: C901 - policy checks
    """Return (valid, errors). Critical findings never get automatic waivers."""
    errors: list[str] = []
    if not isinstance(exc, dict):
        return False, ["exception is not an object"]
    missing = EXCEPTION_FIELDS - set(exc)
    if missing:
        errors.append("missing fields: " + ", ".join(sorted(missing)))
    for key in _STRING_FIELDS:
        if key in exc and not _nonempty_str(exc[key]):
            errors.append(f"invalid {key}: must be a non-empty string (null/empty/wrong type rejected)")
    if not errors:
        severity = str(exc["severity"]).upper()
        if severity not in BLOCKING:
            errors.append(f"severity {severity!r} is not waiver-eligible")
        if severity == "CRITICAL":
            errors.append("Critical vulnerabilities cannot be waived automatically")
        if "*" in exc["id"] or "*" in exc["package"]:
            errors.append("wildcard exceptions are not allowed")
        for key in ("technical_justification", "business_justification", "mitigation"):
            if len(exc[key].strip()) < 10:
                errors.append(f"insufficient {key}")
        try:
            expires = datetime.fromisoformat(exc["expires"]).date()
        except ValueError:
            errors.append("invalid expires date")
            expires = None
        try:
            approved = datetime.fromisoformat(exc["approval_date"]).date()
        except ValueError:
            errors.append("invalid approval_date")
            approved = None
        if expires and approved:
            if expires < today:
                errors.append("exception expired")
            if (expires - approved).days > MAX_EXCEPTION_DAYS:
                errors.append(f"exception exceeds {MAX_EXCEPTION_DAYS} days")
    return (not errors), errors


def _version_matches(spec: str, version: str) -> bool:  # noqa: C901 - version policy
    """Conservative exact / PEP 440 range matching (F3). Never substring-match."""
    if not _nonempty_str(spec) or not _nonempty_str(version):
        return False
    spec = spec.strip()
    if spec in {"*", "any", "all"} or "*" in spec:
        return False
    try:
        if re.fullmatch(r"[<>=!~0-9a-zA-Z.\-+, ]+", spec) and any(op in spec for op in ("<", ">", "=", "!")):
            from packaging.specifiers import SpecifierSet
            from packaging.version import Version

            parsed = Version(version)
            return bool(SpecifierSet(spec).contains(parsed))
    except Exception:  # noqa: BLE001 - fail closed on any parse error
        return False
    # Exact match only; normalise case-free but no prefix/substring matching.
    return spec == version


def exception_matches(exc: dict[str, Any], name: str, vid: str, version: str) -> bool:
    return (
        str(exc["package"]).lower() == name.lower()
        and str(exc["id"]).upper() == vid.upper()
        and _version_matches(str(exc["affected_version"]), version)
    )


def load_exceptions(path: str | Path, today: date) -> tuple[list[dict[str, Any]], list[str]]:  # noqa: C901 - duplicate detection
    data = _load_json(path)
    active: list[dict[str, Any]] = []
    invalid: list[str] = []
    seen: dict[tuple[str, str], dict[str, Any]] = {}
    for exc in data.get("exceptions", []):
        ok, errors = validate_exception(exc, today)
        vid = str(exc.get("id", "<unknown>")) if isinstance(exc, dict) else "<unknown>"
        if not ok:
            invalid.append(f"{vid}: {'; '.join(errors)}")
            continue
        key = (str(exc["package"]).lower(), str(exc["id"]).upper())
        if key in seen:
            # F6: never silently overwrite; preserve both records in diagnostics.
            invalid.append(
                f"duplicate exception key {key}: first affected_version="
                f"{seen[key]['affected_version']!r}, duplicate affected_version={exc['affected_version']!r}"
            )
            continue
        seen[key] = exc
        active.append(exc)
    return active, invalid


def evaluate_audit(  # noqa: C901 - policy evaluation
    report: dict[str, Any],
    exceptions: list[dict[str, Any]],
    *,
    production_only: bool = False,
    production_closure: set[str] | None = None,
    production_packages: set[str] | None = None,
) -> Decision:
    d = Decision()
    deps = report.get("dependencies", [])
    if not isinstance(deps, list):
        raise GateError("pip-audit dependencies must be a list")
    if report.get("scanner_error"):
        d.scanner_errors.append(str(report["scanner_error"]))
    closure = production_closure if production_closure is not None else production_packages
    if production_only and closure is None:
        # F1: ambiguous provenance fails closed.
        raise GateError("production-only audit requires an authoritative production closure")
    if production_only and not closure:
        raise GateError("production closure is empty; refusing silent exclusion of all packages")
    for dep in deps:
        if not isinstance(dep, dict):
            raise GateError("pip-audit dependency entry is not an object")
        name = str(dep.get("name", "")).lower()
        version = str(dep.get("version", ""))
        if not name or not version:
            raise GateError("pip-audit dependency has missing name/version; failing closed")
        if production_only:
            if name not in closure:
                d.excluded_nonprod.append(f"{name} {version}")
                continue
        for vuln in dep.get("vulns", []) or []:
            if not isinstance(vuln, dict):
                raise GateError("vulnerability entry is not an object")
            vid = str(vuln.get("id", ""))
            raw_sev = str(vuln.get("severity") or "UNKNOWN").upper()
            sev = raw_sev if raw_sev in KNOWN_SEVERITIES else "UNKNOWN"
            item = {"package": name, "version": version, "id": vid, "severity": sev}
            if sev == "UNKNOWN":
                d.unknown.append(item)
                continue
            if sev in {"MEDIUM", "LOW"}:
                d.warned.append(item)
                continue
            matching = [e for e in exceptions if exception_matches(e, name, vid, version)]
            if len(matching) > 1:
                d.invalid_exceptions.append(f"ambiguous overlapping exceptions for {name} {vid} {version}")
                d.blocking.append(item)
                continue
            if matching:
                d.used_exceptions.append(vid)
                continue
            d.blocking.append(item)
    return d


def verify_digest(expected: str, actual: str, evidence: dict[str, Any] | None = None) -> tuple[bool, list[str]]:
    errors: list[str] = []
    if not _DIGEST_RE.match(expected or ""):
        errors.append("expected digest is missing or not sha256:<64 hex>")
    if not _DIGEST_RE.match(actual or ""):
        errors.append("actual digest is missing or not sha256:<64 hex>")
    if not errors and expected != actual:
        errors.append("digest mismatch: scanned artifact is not the release artifact")
    if evidence is not None:
        for key in ("scanner_version", "scan_timestamp", "command", "raw_result_ref"):
            if not _nonempty_str(evidence.get(key)):
                errors.append(f"scan evidence missing {key}")
    return (not errors), errors


def interpret_a08(scan: dict[str, Any], *, expected_artifact: str = A08_ARTIFACT) -> dict[str, Any]:  # noqa: C901 - evidence validation
    """F4: authenticate evidence; never produce a clean result from empty data."""
    if not isinstance(scan.get("Results"), list) or not scan["Results"]:
        raise GateError("A-08 evidence missing required Results structure")
    if not _nonempty_str(scan.get("ArtifactName")) or scan["ArtifactName"] != expected_artifact:
        raise GateError("A-08 evidence artifact does not match expected assessed image digest")
    if not _nonempty_str(scan.get("CreatedAt")) or not isinstance(scan.get("Trivy"), dict):
        raise GateError("A-08 evidence missing scanner/timestamp metadata")
    vulns: list[dict[str, Any]] = []
    for result in scan["Results"]:
        if not isinstance(result, dict):
            raise GateError("A-08 Results entry is not an object")
        found = result.get("Vulnerabilities") or []
        if not isinstance(found, list):
            raise GateError("A-08 Vulnerabilities must be a list")
        vulns.extend(v for v in found if isinstance(v, dict))
    if not vulns:
        raise GateError("A-08 evidence contains no vulnerability records; refusing empty clean result")
    severity_counts = {
        sev: sum(1 for v in vulns if str(v.get("Severity", "")).upper() == sev) for sev in ("CRITICAL", "HIGH", "MEDIUM", "LOW", "UNKNOWN")
    }
    if sum(severity_counts.values()) > len(vulns):
        raise GateError("A-08 evidence has inconsistent severity counts")
    high = [v for v in vulns if str(v.get("Severity", "")).upper() == "HIGH"]
    critical = [v for v in vulns if str(v.get("Severity", "")).upper() == "CRITICAL"]
    high_ids = sorted({str(v.get("VulnerabilityID", "")) for v in high})
    return {
        "total_records": len(vulns),
        "unique_advisories": len({str(v.get("VulnerabilityID", "")) for v in vulns}),
        "critical_records": len(critical),
        "high_records": len(high),
        "unique_high_advisories": len(high_ids),
        "high_advisories": high_ids,
        "fix_available_high": sum(1 for v in high if v.get("FixedVersion")),
        "cve_2026_124709_present": any("CVE-2026-124709" in str(v.get("VulnerabilityID", "")) for v in vulns),
        "cve_2026_85091_present": any("CVE-2026-85091" in str(v.get("VulnerabilityID", "")) for v in vulns),
    }


def classify_dependencies(manifest: dict[str, Any]) -> dict[str, list[str]]:
    runtime = list(manifest.get("project", {}).get("dependencies", []))
    optional = manifest.get("project", {}).get("optional-dependencies", {})
    groups: dict[str, list[str]] = {"production": runtime}
    known = {"test", "dashboard", "rag", "media", "ocr", "s3", "memory", "queue", "tracing", "graph", "export"}
    for name, deps in optional.items():
        group = name if name in known else "other-optional"
        groups[group] = list(deps)
    groups["build"] = list(manifest.get("build-system", {}).get("requires", []))
    return groups


def _print_decision(d: Decision) -> None:
    if d.blocking:
        print("BLOCKING findings:")
        for item in d.blocking:
            print(f"  - {item['severity']} {item['package']} {item['version']}: {item['id']}")
    if d.unknown:
        print(f"UNKNOWN severity findings (fail closed): {len(d.unknown)}")
    if d.scanner_errors:
        print("Scanner errors:")
        for err in d.scanner_errors:
            print(f"  - {err}")
    if d.invalid_exceptions:
        print("Invalid exceptions:")
        for err in d.invalid_exceptions:
            print(f"  - {err}")
    if d.excluded_nonprod:
        print(f"Excluded (authoritative non-production closure): {len(d.excluded_nonprod)}")
    print(f"Blocking: {len(d.blocking)} | Unknown: {len(d.unknown)} | Warned: {len(d.warned)} | Exceptions used: {len(d.used_exceptions)}")
    print("PASS" if d.passed else "BLOCKED")


def main() -> int:  # noqa: C901 - CLI subcommand dispatch
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command")
    audit = sub.add_parser("audit")
    audit.add_argument("--report", required=True)
    audit.add_argument("--exceptions", default="internal-docs/security-scans/dependency_exceptions.json")
    audit.add_argument("--production-only", action="store_true")
    audit.add_argument(
        "--production-closure",
        help="JSON with {'packages': [...]} from the resolved production lockfile (includes transitive deps)",
    )
    digest = sub.add_parser("digest")
    digest.add_argument("--expected", required=True)
    digest.add_argument("--actual", required=True)
    digest.add_argument("--evidence")
    release = sub.add_parser("release")
    release.add_argument("--expected", required=True)
    release.add_argument("--actual", required=True)
    release.add_argument("--evidence", required=True)
    release.add_argument("--report", required=True)
    release.add_argument("--exceptions", default="internal-docs/security-scans/dependency_exceptions.json")
    a08 = sub.add_parser("a08")
    a08.add_argument("--scan", required=True)
    a08.add_argument("--expected-artifact", default=A08_ARTIFACT)
    classify = sub.add_parser("classify")
    classify.add_argument("--manifest", required=True)

    args = parser.parse_args()
    cmd = args.command or "audit"
    try:
        today = date.today()
        if cmd == "audit":
            report = _load_json(args.report)
            exceptions, invalid = load_exceptions(args.exceptions, today)
            closure: set[str] | None = None
            if args.production_only:
                if not args.production_closure:
                    raise GateError("--production-only requires --production-closure (full resolved production closure)")
                closure_data = _load_json(args.production_closure)
                packages = closure_data.get("packages")
                if not isinstance(packages, list) or not packages:
                    raise GateError("production closure packages missing or empty")
                closure = {str(p).lower() for p in packages}
            d = evaluate_audit(report, exceptions, production_only=args.production_only, production_closure=closure)
            d.invalid_exceptions = invalid
            _print_decision(d)
            return 0 if d.passed else 1
        if cmd == "digest":
            evidence = _load_json(args.evidence) if args.evidence else None
            ok, errors = verify_digest(args.expected, args.actual, evidence)
            for err in errors:
                print(f"  - {err}")
            print("PASS" if ok else "BLOCKED")
            return 0 if ok else 1
        if cmd == "release":
            evidence = _load_json(args.evidence)
            ok, errors = verify_digest(args.expected, args.actual, evidence)
            if not ok:
                for err in errors:
                    print(f"  - {err}")
                print("BLOCKED")
                return 1
            report = _load_json(args.report)
            exceptions, invalid = load_exceptions(args.exceptions, today)
            d = evaluate_audit(report, exceptions)
            d.invalid_exceptions = invalid
            _print_decision(d)
            return 0 if d.passed else 1
        if cmd == "a08":
            summary = interpret_a08(_load_json(args.scan), expected_artifact=args.expected_artifact)
            print(json.dumps(summary, indent=2))
            return 0
        if cmd == "classify":
            groups = classify_dependencies(_load_json(args.manifest))
            print(json.dumps(groups, indent=2))
            return 0
        raise GateError(f"unknown command: {cmd}")
    except GateError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
