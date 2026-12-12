"""Trust panels: pure formatting of recorded run data, including the not-available state."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from deep_research.dashboard.trust import (
    OFFLINE_NOTICE,
    claim_panel,
    contradictions_panel,
    cost_card,
    cost_total,
    freshness_panel,
    load_test_counts,
    publication_gate_panel,
    read_system_health,
    render_system_html,
    render_trust_html,
    run_timeline,
    system_health_view,
    trust_bundle,
)

ROOT = Path(__file__).resolve().parents[2]
SECRET_KEY = "sk-or-v1-supersecretvalue"
SECRET_URL = "postgresql://127.0.0.1:9/trust-panel-fixture-db"
SECRET_TOKEN = "control-token-zz99-not-shown"
SECRET_BEARER = "bearer-body-zz99-not-shown"


def _run(**extra: object) -> dict[str, object]:
    report = {
        "publication": {
            "status": "blocked",
            "verified": False,
            "counts": {"claims_total": 1, "errors": 1, "warnings": 0},
            "errors": [{"code": "unsupported_claim", "message": f"see {SECRET_URL}"}],
            "warnings": [],
        },
        "verification": {
            "claims": [
                {
                    "claim": "The reactor design is licensed.",
                    "verdict": "supported",
                    "verified": True,
                    "method": "llm:openrouter/free",
                    "citations": [1],
                    "rationale": "The source states the licence.",
                }
            ],
        },
        "claim_evidence_map": {
            "claims": [
                {
                    "claim_id": "c1",
                    "claim_text": "The reactor design is licensed.",
                    "overall_status": "supported",
                    "evidence": [
                        {
                            "evidence_id": "e1",
                            "excerpt": f"Licence text {SECRET_KEY}",
                            "verdict": "supported",
                            "url": "https://example.com/licence",
                            "title": "Licence note",
                        }
                    ],
                }
            ],
        },
        "citations": [{"number": 1, "title": "Licence note", "url": "https://example.com/licence"}],
        "freshness": {
            "reference_time": "2026-01-01T00:00:00+00:00",
            "reference_basis": "newest report timestamp (offline default)",
            "summary": {"sources_reviewed": 1, "fresh": 1, "stale": 0, "undated": 0, "time_sensitive": 0},
            "sources": [{"title": "Licence note", "label": "fresh", "timestamp": "2026-01-01T00:00:00+00:00"}],
        },
        "contradiction_advisory": {
            "summary": {"conflict_count": 1},
            "items": [
                {
                    "kind": "cross_source",
                    "reason": "opposite direction",
                    "sides": [{"claim_text": "Output rose."}, {"claim_text": "Output fell."}],
                }
            ],
        },
        "token_usage": {
            "total_tokens": 120,
            "rows": [{"prompt_tokens": 80, "completion_tokens": 40, "total_tokens": 120, "cost_usd": 0.0}],
            "cost": {"status": "estimated", "total_usd": 0.0, "currency": "USD"},
        },
        "partial": True,
        "partial_reason": "timeout: reported the evidence gathered so far",
    }
    base: dict[str, object] = {
        "run_id": "run1",
        "status": "completed",
        "params": {"mode": "live"},
        "steps": [
            {
                "index": 0,
                "kind": "planning",
                "name": "Plan the question",
                "state": "succeeded",
                "created_at": "2026-12-01T10:00:00Z",
                "finished_at": "2026-12-01T10:00:02Z",
            },
            {
                "index": 1,
                "kind": "research_task",
                "name": "Search sources",
                "state": "failed",
                "error": f"TimeoutError: timed out token={SECRET_BEARER}",
                "created_at": "2026-12-01T10:00:02Z",
                "finished_at": "2026-12-01T10:00:08Z",
            },
        ],
        "result": {"report": report, "runtime": {"last_failure": {"failure_kind": "timeout"}, "usage": {"tokens": 120}}},
    }
    base.update(extra)
    return base


def _report_of(run: dict[str, object]) -> dict[str, object]:
    result = run["result"]
    assert isinstance(result, dict)
    report = result["report"]
    assert isinstance(report, dict)
    return report


def _rendered(run: dict[str, object] | None = None, runs: list[dict[str, object]] | None = None) -> str:
    selected = _run() if run is None else run
    bundle = trust_bundle(
        selected,
        runs if runs is not None else [selected],
        health=system_health_view(tenant_mode=True, restricted_role_guard=False, legacy_control_token=None),
        test_counts={"available": False, "reason": "no generated test-count file", "passed": None, "skipped": None, "failed": None},
    )
    return json.dumps(bundle) + render_trust_html(bundle, claim_index=0)


def test_publication_gate_passed_and_blocked() -> None:
    blocked = publication_gate_panel(_run())
    assert blocked["available"] is True
    assert blocked["result"] == "blocked"
    assert any("unsupported_claim" in line for line in blocked["reasons"])
    assert "trust-panel-fixture-db" not in " ".join(blocked["reasons"])
    assert "claims_total=1" in blocked["detail"]

    passed_run = _run()
    _report_of(passed_run)["publication"] = {
        "status": "verified",
        "verified": True,
        "counts": {"errors": 0},
        "errors": [],
        "warnings": [],
    }
    passed = publication_gate_panel(passed_run)
    assert passed["result"] == "passed"
    assert passed["reasons"] == ["not recorded"]


def test_publication_gate_not_available() -> None:
    panel = publication_gate_panel({"result": {"report": {"content": "hello"}}})
    assert panel["available"] is False
    assert panel["result"] == "not available"
    assert "no publication gate" in panel["reason"]
    failed = publication_gate_panel({"result": {"report": {"publication_gate_error": {"error_type": "RuntimeError"}}}})
    assert failed["available"] is False
    assert "RuntimeError" in failed["reason"]


def test_claim_viewer_verdict_evidence_and_source() -> None:
    panel = claim_panel(_run())
    assert panel["available"] is True
    item = panel["items"][0]
    assert item["verdict"] == "VERIFIED"
    assert item["verifier"] == "ai"
    assert item["method"] == "llm:openrouter/free"
    assert item["evidence"][0]["snippet"]
    assert "supersecretvalue" not in item["evidence"][0]["snippet"]
    assert item["sources"][0]["url"] == "https://example.com/licence"
    assert item["sources"][0]["citation"] == "1"


def test_claim_viewer_not_available_and_unverified() -> None:
    empty = claim_panel({"params": {"mode": "live"}, "result": {"report": {"content": "no claims"}}})
    assert empty["available"] is False
    assert empty["items"] == []

    run = _run()
    verification = _report_of(run)["verification"]
    assert isinstance(verification, dict)
    claims = verification["claims"]
    assert isinstance(claims, list)
    first = claims[0]
    assert isinstance(first, dict)
    first["verified"] = False
    first["verdict"] = "unverified"
    first["method"] = "heuristic"
    item = claim_panel(run)["items"][0]
    assert item["verdict"] == "UNVERIFIED"
    assert item["verifier"] == "offline"


def test_offline_mode_says_claims_are_not_ai_verified() -> None:
    run = _run()
    params = run["params"]
    assert isinstance(params, dict)
    params["mode"] = "offline"
    panel = claim_panel(run)
    assert panel["notice"] == OFFLINE_NOTICE
    assert panel["items"][0]["verifier"] == "offline"
    html = render_trust_html(
        trust_bundle(
            run,
            [run],
            health=system_health_view(tenant_mode=False, restricted_role_guard=False, legacy_control_token=None),
            test_counts={"available": False, "reason": "missing", "passed": None, "skipped": None, "failed": None},
        )
    )
    assert OFFLINE_NOTICE in html
    assert "AI judge" not in html


def test_timeline_durations_timeout_and_partial() -> None:
    panel = run_timeline(_run())
    assert panel["available"] is True
    assert panel["statuses"] == ["completed", "partial", "timeout"]
    assert panel["steps"][0]["status"] == "succeeded"
    assert panel["steps"][0]["duration"] == "2 s"
    assert panel["steps"][1]["status"] == "timeout"
    assert "bearer-body" not in panel["steps"][1]["name"]
    assert "timeout" in panel["partial_reason"]
    missing = run_timeline({"status": "completed"})
    assert missing["available"] is False
    assert "no step list" in missing["reason"]


def test_timeline_promotes_run_level_timeout() -> None:
    run = _run()
    steps = run["steps"]
    assert isinstance(steps, list)
    steps[1]["error"] = "provider failed"
    steps[1]["state"] = "failed"
    panel = run_timeline(run)
    assert panel["steps"][1]["status"] == "timeout"


def test_cost_card_and_total_from_recorded_usage() -> None:
    card = cost_card(_run())
    assert card["available"] is True
    assert card["tokens"] == 120
    assert card["prompt_tokens"] == 80
    assert card["cost_usd"] == 0.0
    assert card["source"] == "report.token_usage"
    offline = {"run_id": "off", "params": {"mode": "offline"}, "result": {"report": {}}}
    offline_card = cost_card(offline)
    assert offline_card["cost_label"] == "₹0 in offline mode"
    missing = cost_card({"params": {"mode": "live"}, "result": {"report": {}}})
    assert missing["available"] is False
    total = cost_total([_run(), offline, {"params": {"mode": "live"}, "result": {}}])
    assert total["available"] is True
    assert total["tokens"] == 120
    assert total["cost_usd"] == 0.0
    assert total["offline_runs"] == 1
    assert total["runs_not_recorded"] == 1
    assert cost_total([])["available"] is False


def test_cost_estimate_when_ledger_is_absent() -> None:
    run = {
        "params": {"mode": "live"},
        "result": {
            "runtime": {"usage": {"tokens": 40}, "cost_estimate": {"total": 1.5, "currency": "USD", "status": "estimated"}},
            "report": {},
        },
    }
    card = cost_card(run)
    assert card["source"] == "result.runtime.cost_estimate"
    assert card["tokens"] == 40
    assert card["cost_usd"] == 1.5
    assert "USD 1.5000" in card["cost_label"]


def test_freshness_and_contradictions_and_missing() -> None:
    fresh = freshness_panel(_run())
    assert fresh["available"] is True
    assert fresh["summary"]["fresh"] == 1
    assert fresh["sources"][0]["label"] == "fresh"
    conflicts = contradictions_panel(_run())
    assert conflicts["available"] is True
    assert conflicts["count"] == 1
    assert conflicts["items"][0]["sides"] == ["Output rose.", "Output fell."]

    bare = {"result": {"report": {}}}
    assert freshness_panel(bare)["available"] is False
    assert "no freshness" in freshness_panel(bare)["reason"]
    assert contradictions_panel(bare)["available"] is False
    listed = contradictions_panel(
        {
            "result": {
                "report": {
                    "contradictions": [
                        {"kind": "claim_vs_source", "reason": "source disagrees", "claims": ["A claim."]},
                    ]
                }
            }
        }
    )
    assert listed["source"] == "report.contradictions"
    assert listed["items"][0]["sides"] == ["A claim."]
    errored = freshness_panel({"result": {"report": {"freshness_error": {"error_type": "ValueError"}}}})
    assert errored["available"] is False
    assert "ValueError" in errored["reason"]


def test_system_health_flags_and_legacy_token_not_available() -> None:
    health = system_health_view(tenant_mode=True, restricted_role_guard=False, legacy_control_token=None)
    values = {row["name"]: row["value"] for row in health["rows"]}
    assert values == {
        "Tenant mode": "on",
        "DB restricted-role guard": "off",
        "Legacy control token": "not available",
    }
    refused = system_health_view(tenant_mode=False, restricted_role_guard=True, legacy_control_token="refused")
    refused_values = {row["name"]: row["value"] for row in refused["rows"]}
    assert refused_values["Legacy control token"] == "refused"
    assert refused_values["DB restricted-role guard"] == "on"
    unknown = system_health_view(tenant_mode=None, restricted_role_guard=None, legacy_control_token="maybe")
    assert all(row["value"] == "not available" for row in unknown["rows"])


def test_system_health_reader_never_renders_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEP_RESEARCH_DISABLE_DOTENV", "1")
    monkeypatch.setenv("ADR_DATABASE_URL", SECRET_URL)
    monkeypatch.setenv("ADR_DB_REQUIRE_RESTRICTED_ROLE", "true")
    monkeypatch.setenv("DEEP_RESEARCH_CONTROL_TOKEN", SECRET_TOKEN)
    monkeypatch.setenv(
        "DEEP_RESEARCH_API_TOKEN_TENANTS",
        json.dumps(
            {
                SECRET_TOKEN: {"tenant_id": "tenant-secret-id", "user_id": "user-secret-id"},
            }
        ),
    )
    health = read_system_health()
    rendered = json.dumps(health) + render_system_html(health, {"available": False, "reason": "no generated test-count file"})
    values = {row["name"]: row["value"] for row in health["rows"]}
    assert values["Tenant mode"] == "on"
    assert values["DB restricted-role guard"] == "on"
    assert values["Legacy control token"] == "refused"  # tenant token configured: fail closed, never the secret
    for secret in (SECRET_KEY, "trust-panel-fixture-db", SECRET_TOKEN, "tenant-secret-id", "user-secret-id"):
        assert secret not in rendered


def test_rendered_panels_drop_secret_like_values() -> None:
    run = _run()
    steps = run["steps"]
    assert isinstance(steps, list)
    steps[0]["name"] = f"Plan DEEP_RESEARCH_CONTROL_TOKEN={SECRET_TOKEN}"
    rendered = _rendered(run)
    for secret in ("trust-panel-fixture-db", "supersecretvalue", SECRET_TOKEN, SECRET_BEARER, SECRET_URL):
        assert secret not in rendered
    assert "not available" in rendered  # test counts and legacy token have no generated/setting source
    assert "[redacted-url]" in rendered
    assert "[redacted-key]" in rendered


def test_test_counts_file_and_not_available(tmp_path: Path) -> None:
    missing = load_test_counts(tmp_path / "absent.json")
    assert missing["available"] is False
    assert missing["passed"] is None
    assert "no generated" in missing["reason"]

    path = tmp_path / "test_counts.json"
    path.write_text(json.dumps({"passed": 3, "skipped": 1, "failed": 0, "generated_at": "2026-12-10T00:00:00Z"}), encoding="utf-8")
    loaded = load_test_counts(path)
    assert loaded == {
        "available": True,
        "reason": "",
        "passed": 3,
        "skipped": 1,
        "failed": 0,
        "generated_at": "2026-12-10T00:00:00Z",
        "source": "generated test-count file",
    }
    path.write_text(json.dumps({"passed": True, "skipped": 0, "failed": 0}), encoding="utf-8")
    assert load_test_counts(path)["available"] is False
    path.write_text("{", encoding="utf-8")
    assert "could not be read" in load_test_counts(path)["reason"]


def _script():
    path = ROOT / "scripts" / "write_test_counts.py"
    spec = importlib.util.spec_from_file_location("write_test_counts", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_write_test_counts_script(tmp_path: Path) -> None:
    junit = tmp_path / "junit.xml"
    junit.write_text(
        """<?xml version="1.0" ?>
        <testsuites>
          <testsuite name="a" tests="4" failures="1" errors="0" skipped="1"></testsuite>
          <testsuite name="b" tests="2" failures="0" errors="1" skipped="0"></testsuite>
        </testsuites>
        """,
        encoding="utf-8",
    )
    script = _script()
    output = tmp_path / "out" / "test_counts.json"
    assert script.main(["--junitxml", str(junit), "--output", str(output)]) == 0
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["passed"] == 3
    assert payload["skipped"] == 1
    assert payload["failed"] == 2
    assert payload["source"] == "pytest-junit"
    assert script.main(["--junitxml", str(tmp_path / "missing.xml"), "--output", str(output)]) == 2
