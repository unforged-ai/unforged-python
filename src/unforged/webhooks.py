"""Check that a webhook really came from Unforged, then read it."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional, Union

from .errors import WebhookSignatureError

DEFAULT_TOLERANCE = 300


@dataclass(frozen=True)
class WebhookEvent:
    id: str
    type: str
    created_at: str
    data: Mapping[str, Any]
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)


def verify_signature(
    payload: Union[bytes, str],
    header: Optional[str],
    secret: str,
    *,
    tolerance: int = DEFAULT_TOLERANCE,
    now: Optional[float] = None,
) -> None:
    """Raise ``WebhookSignatureError`` unless the ``Unforged-Signature`` header matches."""
    if not header:
        raise WebhookSignatureError("the Unforged-Signature header is missing")
    body = payload.encode() if isinstance(payload, str) else bytes(payload)
    t: Optional[str] = None
    sigs = []
    for part in header.split(","):
        k, sep, v = part.strip().partition("=")
        if not sep:
            continue
        if k == "t":
            t = v
        elif k == "v1":
            sigs.append(v)
    if t is None or not t.isdigit():
        raise WebhookSignatureError("the Unforged-Signature header has no timestamp")
    if not sigs:
        raise WebhookSignatureError("the Unforged-Signature header has no signature")
    # A v1 value is the lowercase hex of an HMAC-SHA256: 64 hex digits. Anything else can't be a
    # signature we issued, so it's refused here rather than reaching the comparison (which would
    # raise TypeError on non-ASCII input instead of WebhookSignatureError).
    if not all(len(s) == 64 and all(c in "0123456789abcdef" for c in s) for s in sigs):
        raise WebhookSignatureError("the Unforged-Signature header's signature isn't well formed")
    if abs((time.time() if now is None else now) - int(t)) > tolerance:
        raise WebhookSignatureError("the webhook's timestamp is too far from now")
    expected = hmac.new(secret.encode(), t.encode() + b"." + body, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(expected, s) for s in sigs):
        raise WebhookSignatureError("the webhook's signature doesn't match the secret")


def construct_event(
    payload: Union[bytes, str],
    header: Optional[str],
    secret: str,
    *,
    tolerance: int = DEFAULT_TOLERANCE,
) -> WebhookEvent:
    """Verify the signature, then parse the event."""
    verify_signature(payload, header, secret, tolerance=tolerance)
    d = json.loads(payload)
    return WebhookEvent(
        id=d.get("id", ""),
        type=d.get("type", ""),
        created_at=d.get("created_at", ""),
        data=d.get("data") or {},
        raw=d,
    )
