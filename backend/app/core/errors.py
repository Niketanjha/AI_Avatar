"""Typed error hierarchy. Routers map these centrally; provider/internal error
details never reach the client (architecture.md §13, never-do list)."""


class BrainError(Exception):
    """Base for all domain errors."""

    code: str = "internal_error"
    http_status: int = 500
    retryable: bool = False
    client_message: str = "Something went wrong."

    def __init__(self, detail: str | None = None) -> None:
        # detail is for logs only, never for the client.
        self.detail = detail or self.client_message
        super().__init__(self.detail)


class AuthError(BrainError):
    code = "auth_failed"
    http_status = 401
    client_message = "Authentication failed."


class RefreshReuseError(AuthError):
    code = "refresh_reused"
    client_message = "Session revoked. Re-authenticate."


class NotFoundError(BrainError):
    code = "not_found"
    http_status = 404
    client_message = "Not found."


class ValidationRejected(BrainError):
    code = "invalid_request"
    http_status = 400
    client_message = "Invalid request."


class MessageTooLarge(ValidationRejected):
    code = "message_too_large"
    http_status = 413
    client_message = "Message too large."


class RateLimited(BrainError):
    code = "rate_limited"
    http_status = 429
    retryable = True
    client_message = "Too many requests. Slow down a little."


class BudgetExceeded(BrainError):
    code = "budget_exceeded"
    http_status = 429
    client_message = "Daily usage limit reached. Try again tomorrow."


class TurnInFlight(BrainError):
    code = "turn_in_flight"
    http_status = 409
    retryable = True
    client_message = "This turn is already being processed."


class UpstreamUnavailable(BrainError):
    code = "upstream_unavailable"
    http_status = 503
    retryable = True
    client_message = "I'm having trouble thinking right now. Please try again."


class ModelRefused(UpstreamUnavailable):
    """The model's own safety classifiers declined the request (HTTP 200,
    `stop_reason: "refusal"`). A subclass of UpstreamUnavailable so every
    existing call site degrades as it does for an outage; call sites that can
    do better (guardrail checks retry on another model) catch this first."""

    code = "upstream_unavailable"


class GuardrailBlocked(BrainError):
    """Input rejected by guardrails; carries the category for auditing."""

    code = "guardrail_blocked"
    http_status = 200  # delivered as a normal SSE flow with a refusal reply
    client_message = "I can't help with that."

    def __init__(self, category: str, detail: str | None = None) -> None:
        self.category = category
        super().__init__(detail)
