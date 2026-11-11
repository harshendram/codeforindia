from __future__ import annotations


class SurakshaError(Exception):
    """Base error with a patient-safe message."""

    status = 500
    code = "suraksha_error"

    def __init__(self, message: str, *, detail: str = "") -> None:
        super().__init__(message)
        self.detail = detail


class LLMError(SurakshaError):
    status = 503
    code = "llm_unavailable"


class NotConfigured(SurakshaError):
    status = 503
    code = "not_configured"


class Forbidden(SurakshaError):
    status = 403
    code = "forbidden"


class Conflict(SurakshaError):
    status = 409
    code = "conflict"


class NotFound(SurakshaError):
    status = 404
    code = "not_found"
