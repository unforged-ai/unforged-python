"""Errors raised by the SDK."""

from __future__ import annotations

from typing import Any, Mapping, Optional


class UnforgedError(Exception):
    """Base class for every error the SDK raises."""


class NotSupportedError(UnforgedError):
    """The call isn't available in this mode (for example, usage figures when offline)."""


class APIError(UnforgedError):
    """An error answer; ``code`` is the stable error code and ``detail`` says what went wrong."""

    def __init__(
        self,
        detail: str,
        *,
        status: Optional[int] = None,
        code: Optional[str] = None,
        request_id: Optional[str] = None,
        problem: Optional[Mapping[str, Any]] = None,
        headers: Optional[Mapping[str, str]] = None,
    ) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status = status
        self.code = code
        self.request_id = request_id
        self.problem: Mapping[str, Any] = problem or {}
        self.headers: Mapping[str, str] = headers or {}

    def __str__(self) -> str:
        bits = [self.detail]
        if self.code:
            bits.append(f"[{self.code}]")
        if self.request_id:
            bits.append(f"(request {self.request_id})")
        return " ".join(bits)


class InvalidRequestError(APIError):
    """The request or one of its files can't be used (400, 413, 415, 416 or 422)."""


class AuthenticationError(APIError):
    """The API key is missing, wrong or revoked (401)."""


class BillingRequiredError(APIError):
    """This needs active billing on the organisation (402)."""


class PermissionDeniedError(APIError):
    """The key doesn't have the permission this call needs (403)."""


class NotFoundError(APIError):
    """No such check, subject, reference or record (404)."""


class ConflictError(APIError):
    """The request clashes with how things stand now (409)."""


class ReasonRequiredError(APIError):
    """Opening this record needs a reason (428)."""


class WrongRegionError(APIError):
    """The organisation lives in another region; ``api_host`` is the host to call (421)."""

    @property
    def api_host(self) -> Optional[str]:
        return self.problem.get("api_host")


class RateLimitError(APIError):
    """Too many requests, or the month's quota is used up (429)."""

    @property
    def retry_after(self) -> Optional[float]:
        return _retry_after(self.headers)


class ServerError(APIError):
    """Something failed on our side; safe to retry later (5xx)."""


class CheckFailedError(UnforgedError):
    """The document couldn't be checked (for example, a URL we couldn't fetch, or a file that isn't a document)."""

    def __init__(self, type: str, detail: str, *, job_id: Optional[str] = None) -> None:
        super().__init__(f"{detail} [{type}]")
        self.type = type
        self.detail = detail
        self.job_id = job_id


class CheckTimeoutError(UnforgedError):
    """A check didn't finish within the time you allowed."""

    def __init__(self, message: str, job_id: Optional[str]) -> None:
        super().__init__(message)
        self.job_id = job_id


class APIConnectionError(UnforgedError):
    """The API couldn't be reached."""

    def __init__(self, message: str, *, sent: bool = True) -> None:
        super().__init__(message)
        self.sent = sent


class OfflineError(UnforgedError):
    """The offline binary failed."""

    def __init__(self, message: str, *, exit_code: Optional[int] = None, stderr: str = "") -> None:
        super().__init__(message)
        self.exit_code = exit_code
        self.stderr = stderr


class LicenceError(OfflineError):
    """The offline licence is missing, invalid or expired."""


class NotLicensedError(LicenceError):
    """The offline licence doesn't include this command."""


class IntegrityError(UnforgedError):
    """A downloaded document didn't match its receipt's hash, so it wasn't kept."""

    def __init__(self, message: str, *, record_id: Optional[str] = None) -> None:
        super().__init__(message)
        self.record_id = record_id


class WebhookSignatureError(UnforgedError):
    """A webhook's signature didn't verify, or its timestamp is too old."""


_BY_STATUS = {
    400: InvalidRequestError,
    401: AuthenticationError,
    402: BillingRequiredError,
    403: PermissionDeniedError,
    404: NotFoundError,
    409: ConflictError,
    413: InvalidRequestError,
    415: InvalidRequestError,
    416: InvalidRequestError,
    421: WrongRegionError,
    422: InvalidRequestError,
    428: ReasonRequiredError,
    429: RateLimitError,
}


def error_for(
    status: int, problem: Mapping[str, Any], headers: Mapping[str, str]
) -> APIError:
    """The error class for an answer's status (and code, where the status is ambiguous)."""
    code = problem.get("code")
    cls: "type[APIError]"
    if code in ("rate_limited", "quota_exceeded"):
        cls = RateLimitError
    elif status >= 500:
        cls = ServerError
    else:
        cls = _BY_STATUS.get(status, APIError)
    detail = problem.get("detail") or problem.get("title") or f"HTTP {status}"
    return cls(
        str(detail),
        status=status,
        code=code,
        request_id=problem.get("request_id") or headers.get("x-request-id"),
        problem=problem,
        headers=headers,
    )


def _retry_after(headers: Mapping[str, str]) -> Optional[float]:
    value = headers.get("retry-after")
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        return None
