"""Opt-in, keyless SEC EDGAR connector for structured filings data (P6-02).

Justifying research question: **"Compare recent filings for two companies."**
The public ``data.sec.gov`` submissions endpoint returns JSON with real accession
numbers, forms and filing dates. This connector needs no API key, makes at most
two bounded GETs, and never invents a filing: every row is copied from the API
response, and a missing/malformed field makes that filing unusable.

Opt-in boundary: the tool is **disabled by default** (``enabled=False``) and is
not registered by ``default_registry()`` unless a caller explicitly opts in via
``build_connector_tools(["sec_filings"])``. A disabled instance fails closed and
makes no network call.

Fetching reuses the existing SSRF guard (``web_tools.is_public_http_url``) with a
no-DNS resolver that only accepts the fixed ``data.sec.gov`` host, plus the same
per-redirect re-validation pattern as ``WebFetchTool``. ``WebFetchTool`` itself
cannot be used because it rejects JSON content types. The SEC filing URLs put in
results are never fetched by this tool.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any
from urllib.parse import urljoin

import httpx
from pydantic import Field, ValidationError, field_validator, model_validator

from deep_research.domain.modality import Modality
from deep_research.tools.definition import ToolCapability, ToolDefinition, ToolInput
from deep_research.tools.source_common import (
    USER_AGENT,
    SourceSearchOutput,
    clean,
    error_kind,
    fail,
    hit,
    ok,
)
from deep_research.tools.tool import Tool, ToolRequest, ToolResult
from deep_research.tools.web_tools import is_public_http_url, peer_is_public

SEC_CONNECTOR_ID = "sec_filings"
DATA_SEC_SUBMISSIONS = "https://data.sec.gov/submissions/CIK"
FILING_INDEX_ROOT = "https://www.sec.gov/Archives/edgar/data/"
JUSTIFYING_QUESTION = "Compare recent filings for two companies."
logger = logging.getLogger(__name__)


class _FetchFailure(Exception):
    """Internal bounded failure with a stable, log-safe kind."""

    def __init__(self, kind: str, message: str) -> None:
        self.kind = kind
        self.message = message
        super().__init__(message)


def _static_resolver(host: str) -> list[str]:
    """No-DNS SSRF resolver: only the fixed SEC data host is considered public."""
    return ["93.184.216.34"] if host.lower().rstrip(".") == "data.sec.gov" else []


def is_sec_data_url(url: Any) -> bool:
    """SSRF guard for the only host this connector is allowed to fetch."""
    text = str(url or "").strip()
    return bool(text.startswith(DATA_SEC_SUBMISSIONS)) and is_public_http_url(text, resolver=_static_resolver)


class SecFilingsInput(ToolInput):
    """Two distinct CIKs, optional form filter and bounded per-company limit."""

    cik_a: str
    cik_b: str
    form: str | None = Field(default=None, max_length=12)
    limit: int = Field(default=3, ge=1, le=10)

    @field_validator("cik_a", "cik_b")
    @classmethod
    def _normalize_cik(cls, value: str) -> str:
        text = str(value or "").strip()
        if not text.isdigit() or not 1 <= len(text) <= 10:
            raise ValueError("CIK must be 1-10 digits")
        return text.zfill(10)

    @field_validator("form")
    @classmethod
    def _normalize_form(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = "".join(ch for ch in value.upper() if ch.isalnum() or ch == "-")
        return text[:12] or None

    @model_validator(mode="after")
    def _distinct_companies(self) -> SecFilingsInput:
        if self.cik_a == self.cik_b:
            raise ValueError("two distinct CIKs are required to compare companies")
        return self


def submissions_url(cik: str) -> str:
    """Fixed-host URL for one CIK (CIK is digit-only after validation)."""
    return f"{DATA_SEC_SUBMISSIONS}{cik}.json"


async def fetch_json(
    url: str,
    client: httpx.AsyncClient,
    *,
    timeout: float = 15.0,
    max_bytes: int = 2_000_000,
    max_redirects: int = 2,
    url_validator: Any = is_sec_data_url,
) -> Any:
    """GET JSON through the SEC-only SSRF guard, re-validating every redirect."""
    for _ in range(max_redirects + 1):
        if not url_validator(url):
            raise _FetchFailure("blocked_url", "SEC data URL rejected by the SSRF guard")
        async with client.stream("GET", url, headers={"User-Agent": USER_AGENT}, timeout=timeout, follow_redirects=False) as response:
            if not peer_is_public(response):
                raise _FetchFailure("blocked_peer", "connected peer is not a public address")
            if response.is_redirect:
                url = urljoin(url, response.headers.get("location", ""))
                continue
            if response.status_code >= 400:
                raise _FetchFailure(f"http_{response.status_code}", f"SEC EDGAR returned HTTP {response.status_code}")
            ctype = response.headers.get("content-type", "").lower()
            if "json" not in ctype:
                raise _FetchFailure("unsupported_type", "SEC EDGAR returned a non-JSON response")
            body = await response.aread()
            if len(body) > max_bytes:
                raise _FetchFailure("too_large", "SEC EDGAR response exceeds the maximum size")
            try:
                return json.loads(body.decode("utf-8", errors="replace"))
            except (ValueError, UnicodeError) as exc:
                raise _FetchFailure("malformed_response", "SEC EDGAR returned invalid JSON") from exc
    raise _FetchFailure("too_many_redirects", "SEC EDGAR response redirected too many times")


def _filings(body: Any, cik: str, form: str | None, limit: int) -> list[dict[str, str]]:
    """Map only real filing fields from an EDGAR submission payload to hits."""
    if not isinstance(body, dict):
        raise _FetchFailure("malformed_response", "SEC EDGAR returned a non-object response")
    company = clean(body.get("name") or "", 200)
    filings = body.get("filings")
    recent = filings.get("recent") if isinstance(filings, dict) else None
    if not isinstance(recent, dict):
        raise _FetchFailure("malformed_response", "SEC EDGAR response has no recent filings")
    arrays: list[list[Any]] = []
    for key in ("accessionNumber", "filingDate", "form", "primaryDocument"):
        value = recent.get(key)
        if not isinstance(value, list):
            raise _FetchFailure("malformed_response", "SEC EDGAR filing arrays are incomplete")
        arrays.append(value)
    numbers, dates, forms, docs = arrays
    rows: list[dict[str, str]] = []
    for i in range(min(len(numbers), len(dates), len(forms), len(docs))):
        accession = clean(numbers[i], 40)
        filing_form = clean(forms[i], 20)
        filing_date = clean(dates[i], 20)
        document = clean(docs[i], 200)
        if not (accession and filing_form and filing_date and document):
            continue  # never synthesize a missing field
        if form and filing_form.upper() != form:
            continue
        url = f"{FILING_INDEX_ROOT}{int(cik)}/{accession.replace('-', '')}/{document}"
        rows.append(
            hit(
                title=f"{company or cik} - {filing_form} filed {filing_date}",
                url=url,
                snippet=f"{filing_form} filing submitted {filing_date} (accession {accession}).",
                content=(
                    f"{company or cik} filed form {filing_form} on {filing_date}; accession {accession}; primary document {document}."
                ),
                source_type="structured_data",
                provider="sec_edgar",
                cik=cik,
                company=company,
                form=filing_form,
                filing_date=filing_date,
                accession_number=accession,
                primary_document=document,
            )
        )
        if len(rows) >= limit:
            break
    if not rows:
        raise _FetchFailure("no_filings", "SEC EDGAR returned no usable filings for this question")
    return rows


class SecFilingsConnectorTool(Tool):
    """Keyless, opt-in question-driven connector; off unless ``enabled=True``."""

    def __init__(
        self,
        *,
        enabled: bool = False,
        http_client: httpx.AsyncClient | None = None,
        timeout: float = 15.0,
        max_bytes: int = 2_000_000,
        max_redirects: int = 2,
        url_validator: Any = is_sec_data_url,
    ) -> None:
        self._enabled = enabled
        self._client = http_client
        self._timeout = timeout
        self._max_bytes = max_bytes
        self._max_redirects = max_redirects
        self._validate = url_validator

    @property
    def name(self) -> str:
        return SEC_CONNECTOR_ID

    def get_definition(self) -> ToolDefinition:
        return ToolDefinition(
            identifier=SEC_CONNECTOR_ID,
            name="SEC EDGAR Filings",
            description=(
                f"{JUSTIFYING_QUESTION} Reads recent filings for two companies from the "
                "keyless public SEC submissions API; no invented data."
            ),
            modality=Modality.STRUCTURED_DATA,
            capabilities=[ToolCapability.SEARCH, ToolCapability.READ],
            input_schema=SecFilingsInput,
            output_schema=SourceSearchOutput,
            cost_class="FREE",
            network_required=True,
            auth_required=False,
            reliability="HIGH",
            metadata={
                "source_type": "structured_data",
                "justification_question": JUSTIFYING_QUESTION,
                "opt_in": True,
                "keyless": True,
                "enabled": self._enabled,
            },
        )

    async def health_check(self) -> bool:
        """Disabled-by-default is reported as not healthy so the planner skips it."""
        return self._enabled

    async def execute(self, request: ToolRequest) -> ToolResult:
        start = time.monotonic()
        if not self._enabled:
            return fail(SEC_CONNECTOR_ID, start, "SEC EDGAR connector is disabled; opt in explicitly to enable it.", "disabled")
        try:
            params = SecFilingsInput.model_validate(request.parameters)
        except ValidationError as exc:
            return fail(SEC_CONNECTOR_ID, start, f"Invalid SEC connector input: {exc.errors()[0]['msg']}", "invalid_input")
        client = self._client or httpx.AsyncClient()
        rows: list[dict[str, str]] = []
        errors: dict[str, str] = {}
        try:
            for cik in (params.cik_a, params.cik_b):
                try:
                    body = await fetch_json(
                        submissions_url(cik),
                        client,
                        timeout=self._timeout,
                        max_bytes=self._max_bytes,
                        max_redirects=self._max_redirects,
                        url_validator=self._validate,
                    )
                    rows.extend(_filings(body, cik, params.form, params.limit))
                except _FetchFailure as exc:
                    errors[cik] = exc.kind
                    logger.warning("SEC EDGAR lookup for %s failed (%s)", cik, exc.kind)
                except httpx.HTTPError as exc:
                    errors[cik] = error_kind(exc)
                    logger.warning("SEC EDGAR lookup for %s failed (%s)", cik, error_kind(exc))
                except (ValueError, TypeError) as exc:
                    errors[cik] = "malformed_response"
                    logger.warning("SEC EDGAR lookup for %s failed (%s)", cik, type(exc).__name__)
        finally:
            if self._client is None:
                await client.aclose()
        if not rows:
            kind = next(iter(errors.values()), "unavailable")
            return fail(
                SEC_CONNECTOR_ID,
                start,
                "SEC EDGAR returned no usable filings; no data was fabricated.",
                kind,
                provider="sec_edgar",
                provider_errors=errors,
            )
        return ok(SEC_CONNECTOR_ID, start, rows, "sec_edgar", errors)


class EnabledSecFilingsConnectorTool(SecFilingsConnectorTool):
    """Registry-facing subclass with the opt-in already applied (no-arg constructor)."""

    def __init__(self) -> None:
        super().__init__(enabled=True)
