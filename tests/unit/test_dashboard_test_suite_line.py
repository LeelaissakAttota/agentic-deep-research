"""The dashboard must not present a stale hardcoded test-suite count."""

from __future__ import annotations

from deep_research.dashboard import core


def test_test_suite_line_has_no_hardcoded_count() -> None:
    assert core.TEST_SUITE_LINE == "Full suite: see README.md (test results table)"
    for stale in ("1674", "1798", "1747", "58 skipped"):
        assert stale not in core.TEST_SUITE_LINE


def test_verification_stats_has_no_hardcoded_count() -> None:
    stats = core.verification_stats({})
    assert stats["test_suite"] == core.TEST_SUITE_LINE
    for stale in ("1674", "1798", "1747", "58 skipped"):
        assert stale not in stats["test_suite"]
