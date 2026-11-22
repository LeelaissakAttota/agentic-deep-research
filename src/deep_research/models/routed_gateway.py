"""Provider-neutral bounded model routing and fallback."""

from __future__ import annotations

from dataclasses import dataclass

from deep_research.errors.base import ModelError
from deep_research.models.model_gateway import ModelGateway, ModelRequest, ModelResponse
from deep_research.models.provider_recovery import (
    FallbackPolicy,
    FallbackRecord,
    FailureLedger,
    ProviderFailure,
    RequestRecoveryOutcome,
    failure_reason,
)
from deep_research.runtime.contracts import RuntimeControlError
from deep_research.runtime.harness import ExecutionHarness


@dataclass(frozen=True)
class ModelRoute:
    """Named model provider route without provider-specific imports."""

    name: str
    gateway: ModelGateway


class RoutedModelGateway(ModelGateway):
    """Try ordered provider routes after bounded transient failures only.

    Failures are recorded (with a redacted reason) rather than invented into a
    response. ``fallback_policy`` and ``failure_ledger`` are optional: with
    their defaults the routing behaviour is unchanged. An explicit
    ``FallbackPolicy.chain`` restricts attempts to the named providers in that
    exact order, which makes a multi-provider chain deterministic.
    """

    def __init__(
        self,
        routes: list[ModelRoute],
        harness: ExecutionHarness,
        *,
        fallback_policy: FallbackPolicy | None = None,
        failure_ledger: FailureLedger | None = None,
    ) -> None:
        if not routes:
            raise ValueError("At least one model route is required")
        names = [route.name for route in routes]
        if any(not name.strip() for name in names):
            raise ValueError("Model route names cannot be blank")
        if len(names) != len(set(names)):
            raise ValueError("Model route names must be unique")
        self.routes = list(routes)
        self.harness = harness
        self.fallback_policy = fallback_policy or FallbackPolicy()
        self.failure_ledger = failure_ledger or FailureLedger()
        self._routes = self._ordered_routes()
        self.last_outcome = RequestRecoveryOutcome(partial=False, successful_provider=None)

    def _ordered_routes(self) -> list[ModelRoute]:
        chain = self.fallback_policy.chain
        if not chain:
            return list(self.routes)
        by_name = {route.name: route for route in self.routes}
        missing = [name for name in chain if name not in by_name]
        if missing:
            raise ValueError(f"Unknown fallback chain providers: {', '.join(missing)}")
        return [by_name[name] for name in chain]

    async def generate(self, request: ModelRequest) -> ModelResponse:
        requested_tokens = request.parameters.get("max_tokens", 0)
        if not isinstance(requested_tokens, int) or requested_tokens < 0:
            raise ModelError(
                "Model max_tokens must be a non-negative integer",
                error_code="invalid_model_request",
            )

        request_failures: list[ProviderFailure] = []
        fallbacks: list[FallbackRecord] = []
        self.last_outcome = RequestRecoveryOutcome(partial=False, successful_provider=None)

        for index, route in enumerate(self._routes):
            async def provider_call() -> ModelResponse:
                return await route.gateway.generate(request)

            try:
                response = await self.harness.execute_model(
                    f"model:{route.name}",
                    provider_call,
                    requested_tokens=requested_tokens,
                )
            except RuntimeControlError as exc:
                kind, reason, attempts = failure_reason(exc)
                request_failures.append(
                    self.failure_ledger.record(
                        route.name,
                        failure_kind=kind,
                        reason=reason,
                        attempts=attempts,
                    )
                )
                can_fallback = self.fallback_policy.allows(exc.failure_kind)
                within_cap = (
                    self.fallback_policy.max_fallbacks is None
                    or len(fallbacks) < self.fallback_policy.max_fallbacks
                )
                if can_fallback and within_cap and index + 1 < len(self._routes):
                    next_route = self._routes[index + 1]
                    fallbacks.append(
                        FallbackRecord(
                            failed_provider=route.name,
                            next_provider=next_route.name,
                            failure_kind=kind,
                            reason=reason,
                            attempts=attempts,
                        )
                    )
                    self.harness.emit(
                        "model_fallback",
                        operation=f"model:{route.name}",
                        failure_kind=exc.failure_kind,
                        metadata={
                            "next_route": next_route.name,
                            "failed_provider": route.name,
                            "failure_kind": kind,
                            "reason": reason,
                            "attempts": attempts,
                        },
                    )
                    continue
                self.last_outcome = RequestRecoveryOutcome(
                    partial=bool(request_failures),
                    successful_provider=None,
                    failures=tuple(request_failures),
                    fallbacks=tuple(fallbacks),
                )
                raise ModelError(
                    "All eligible model routes failed",
                    error_code="model_routes_exhausted",
                    details={
                        "routes": [
                            {
                                "route": failure.provider,
                                "failure_kind": failure.failure_kind,
                                "reason": failure.reason,
                                "attempts": failure.attempts,
                            }
                            for failure in request_failures
                        ],
                        "partial": self.last_outcome.partial,
                        "fallback_count": len(fallbacks),
                    },
                ) from exc

            self.last_outcome = RequestRecoveryOutcome(
                partial=bool(request_failures),
                successful_provider=route.name,
                failures=tuple(request_failures),
                fallbacks=tuple(fallbacks),
            )
            if request_failures:
                self.harness.emit(
                    "model_partial_result",
                    operation=f"model:{route.name}",
                    metadata=self.last_outcome.metadata(),
                )
            return response

        raise AssertionError("Model routing exited without a response or failure")

    async def health_check(self) -> bool:
        """Ready when at least one route reports healthy."""
        for route in self.routes:
            try:
                async def provider_health_check() -> bool:
                    return await route.gateway.health_check()

                if await self.harness.execute_model(
                    f"model_health:{route.name}", provider_health_check
                ):
                    return True
            except RuntimeControlError:
                continue
        return False
