"""Regression tests for A-03: secret-like metadata detection gaps."""

from __future__ import annotations

from uuid import uuid4

import pytest
from pydantic import ValidationError

from deep_research.api.research_service import ResearchSubmission
from deep_research.domain.research.research_state import ResearchState
from deep_research.domain.research_request import ResearchRequest
from deep_research.persistence.contracts import (
    ResearchSessionSnapshot,
    SecretDataError,
)
from deep_research.persistence.rules import serialize_snapshot
from deep_research.security import find_sensitive_data_path

SECRET = "secret-bearer-value-9f7c"


def test_exact_token_key_is_detected() -> None:
    assert find_sensitive_data_path({"token": SECRET}, "metadata") == "metadata.token"
    assert find_sensitive_data_path({"password": SECRET}, "metadata") == "metadata.password"
    assert find_sensitive_data_path({"secret": SECRET}, "metadata") == "metadata.secret"


def test_nested_token_values_are_detected() -> None:
    payload = {"outer": {"inner": [{"token": SECRET}]}}
    path = find_sensitive_data_path(payload, "metadata")
    assert path == "metadata.outer.inner[0].token"
    assert SECRET not in path


def test_bearer_authorization_text_is_detected() -> None:
    assert (
        find_sensitive_data_path({"note": f"Authorization: Bearer {SECRET}"}, "metadata")
        == "metadata.note"
    )
    assert find_sensitive_data_path({"note": f"Bearer {SECRET}"}, "metadata") == (
        "metadata.note"
    )


@pytest.mark.parametrize("name", ["api_key", "access_token", "token", "password", "secret"])
def test_sensitive_url_query_parameters_are_detected(name: str) -> None:
    url = f"https://example.com/callback?{name}={SECRET}"
    assert find_sensitive_data_path({"callback": url}, "metadata") == "metadata.callback"


def test_scheme_less_url_query_parameter_is_detected() -> None:
    assert find_sensitive_data_path(
        {"callback": f"example.com/cb?api_key={SECRET}"}, "metadata"
    ) == "metadata.callback"


def test_multiple_nested_credential_formats_are_detected() -> None:
    payload = {
        "items": [
            {"session_token": SECRET},
            {"client_secret": SECRET},
            {"credentials": {"refresh_token": SECRET}},
            {"jwt": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.SflKxwRJSMeKKF2QT4fwpMe"},
            {"aws": f"AKIA{'A' * 16}"},
        ]
    }
    assert find_sensitive_data_path(payload, "metadata") == "metadata.items[0].session_token"


def test_safe_non_secret_metadata_remains_usable() -> None:
    safe = {
        "objective": "Compare solar battery storage reliability",
        "score": 0.95,
        "count": 3,
        "enabled": True,
        "tag": "solar-storage",
        "source": "https://example.com/docs/article?lang=en&page=2",
        "note": "Token usage was discussed in the meeting notes.",
        "public_key": "a public signing key identifier",
    }
    assert find_sensitive_data_path(safe, "metadata") is None
    submission = ResearchSubmission(objective="safe objective", metadata=safe)
    assert submission.metadata == safe


def test_api_validation_error_does_not_leak_secret_value() -> None:
    with pytest.raises(ValidationError) as excinfo:
        ResearchSubmission(objective="safe objective", metadata={"token": SECRET})
    message = str(excinfo.value)
    assert "secret-like" in message
    assert SECRET not in message


def test_submission_model_hides_input_in_errors() -> None:
    """D5: without ``hide_input_in_errors`` pydantic echoes the raw input dict.

    Proven during P0-1 remediation: the same validation with ``hide_input_in_errors=False``
    contains ``SECRET`` verbatim, which would break A-03 and leak credentials into logs.
    """
    assert ResearchSubmission.model_config.get("hide_input_in_errors") is True


def test_persistence_error_does_not_leak_secret_value() -> None:
    request_id = uuid4()
    snapshot = ResearchSessionSnapshot(
        request=ResearchRequest(
            id=request_id,
            objective="safe objective",
            metadata={"callback": f"https://example.com/?api_key={SECRET}"},
        ),
        state=ResearchState(request_id=request_id),
    )
    with pytest.raises(SecretDataError) as excinfo:
        serialize_snapshot(snapshot)
    message = str(excinfo.value)
    assert "secret-like field" in message
    assert SECRET not in message
    assert "api_key" not in message


def test_prose_with_example_credentials_is_not_rejected() -> None:
    """Legitimate text quoting example secrets (e.g. redaction tests) stays usable."""
    objective = (
        "What are the health benefits of green tea? "
        "api_key=EXAMPLE-VALUE-123 password EXAMPLE-VALUE-456"
    )
    assert find_sensitive_data_path({"objective": objective}, "snapshot") is None
    assert ResearchSubmission(objective=objective).objective == objective


def test_report_prose_with_url_and_example_credential_is_not_rejected() -> None:
    """A paragraph containing a URL must not be parsed as one giant URL query."""
    content = (
        "## Findings\n\nSee https://example.com/docs for details. "
        "Context: green tea? api_key=EXAMPLE-VALUE-123 password EXAMPLE-VALUE-456\n"
    )
    assert find_sensitive_data_path({"state": {"metadata": {"report": {"content": content}}}}, "snapshot") is None


def test_camel_case_sensitive_keys_are_detected() -> None:
    assert find_sensitive_data_path({"accessToken": SECRET}, "metadata") == (
        "metadata.accessToken"
    )
    assert find_sensitive_data_path({"apiKey": SECRET}, "metadata") == "metadata.apiKey"


def test_userinfo_url_credentials_are_still_detected() -> None:
    assert find_sensitive_data_path(
        {"source": "https://user:password@example.com/resource"}, "snapshot"
    ) == "snapshot.source"


def test_credential_like_key_is_redacted_in_diagnostic_path() -> None:
    path = find_sensitive_data_path(
        {f"Authorization: Bearer {SECRET}": "safe value"}, "metadata"
    )
    assert path == "metadata.<redacted-key>"
    assert SECRET not in path
