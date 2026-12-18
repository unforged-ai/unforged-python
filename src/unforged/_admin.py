from __future__ import annotations

import json
import urllib.parse
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Union

from . import _files
from ._files import FileInput
from ._http import Transport, multipart
from .models import (
    ApiKey,
    AuditEntry,
    BucketKey,
    HistorySettings,
    LearningSettings,
    Policy,
    Session,
    Template,
    Versions,
    Webhook,
    WebhookDelivery,
)


def _seg(value: str, what: str) -> str:
    if not value or not isinstance(value, str):
        raise ValueError(f"{what} must be a non-empty string")
    return urllib.parse.quote(value, safe="")


class Sessions:
    """Short-lived tokens that let your end-user app run one check for one person."""

    def __init__(self, http: Transport) -> None:
        self._http = http

    def create(self, subject_reference: str, *, ttl_seconds: int = 300) -> Session:
        """A token for one check against ``subject_reference``, valid for up to 15 minutes."""
        body = {
            "subject_reference": _files.check_id(subject_reference, "subject"),
            "scope": ["check"],
            "ttl_seconds": int(ttl_seconds),
        }
        return Session.from_dict(self._http.request("POST", "/nib/sessions", json_body=body).json())

    def revoke(self, session: Union[Session, str]) -> None:
        """End a session now; revoking one that has already ended is fine."""
        sid = session.id if isinstance(session, Session) else session
        self._http.request("DELETE", f"/nib/sessions/{_seg(sid, 'session')}")


class Policies:
    """Your saved decision policies, which checks name with ``policy=``."""

    def __init__(self, http: Transport) -> None:
        self._http = http

    def list(self) -> List[Policy]:
        r = self._http.request("GET", "/nib/policies").json()
        return [Policy.from_dict(p) for p in r.get("policies") or []]

    def get(self, name: str, *, version: Optional[int] = None) -> Policy:
        r = self._http.request("GET", f"/nib/policies/{_seg(name, 'name')}", params={"version": version})
        return Policy.from_dict(r.json())

    def save(
        self,
        name: str,
        *,
        approve_threshold: float,
        fail_threshold: float,
        auto_threshold: Optional[float] = None,
        auto_approve: bool = False,
        quality: Optional[Mapping[str, float]] = None,
    ) -> Policy:
        """Save a new version of a policy (an unchanged one comes back as it was)."""
        body: Dict[str, Any] = {
            "auto_approve_enabled": auto_approve,
            "auto_threshold": approve_threshold if auto_threshold is None else auto_threshold,
            "approve_threshold": approve_threshold,
            "fail_threshold": fail_threshold,
            "quality": dict(quality) if quality is not None else None,
        }
        r = self._http.request("PUT", f"/nib/policies/{_seg(name, 'name')}", json_body=body)
        return Policy.from_dict(r.json())


class Templates:
    """Form templates, so a check can look at one named box on a form."""

    def __init__(self, http: Transport) -> None:
        self._http = http

    def list(self) -> List[Template]:
        r = self._http.request("GET", "/nib/templates").json()
        return [Template.from_dict(t) for t in r.get("templates") or []]

    def get(self, template_id: str) -> Template:
        r = self._http.request("GET", f"/nib/templates/{_seg(template_id, 'template_id')}")
        return Template.from_dict(r.json())

    def create(
        self,
        template_id: str,
        blank: FileInput,
        boxes: Mapping[str, Sequence[int]],
        *,
        name: Optional[str] = None,
    ) -> Template:
        """Upload a blank form (PNG or PDF) with its boxes, given as ``{name: (x, y, w, h)}``."""
        spec: Dict[str, Any] = {
            "template_id": _files.check_id(template_id, "template_id"),
            "boxes": [
                {"name": n, "x": int(b[0]), "y": int(b[1]), "w": int(b[2]), "h": int(b[3])}
                for n, b in boxes.items()
            ],
        }
        if name is not None:
            spec["name"] = name
        filename, data = _files.read(blank)
        body, ctype = multipart(
            [
                ("template", None, "application/json", json.dumps(spec).encode()),
                ("blank", filename or "blank" + _files.extension(data), "application/octet-stream", data),
            ]
        )
        r = self._http.request("POST", "/nib/templates", body=body, content_type=ctype)
        return Template.from_dict(r.json())

    def delete(self, template_id: str) -> None:
        self._http.request("DELETE", f"/nib/templates/{_seg(template_id, 'template_id')}")


class BucketKeys:
    """Access keys for dropping documents into your own bucket for checking."""

    def __init__(self, http: Transport) -> None:
        self._http = http

    def list(self) -> List[BucketKey]:
        r = self._http.request("GET", "/nib/bucket-keys").json()
        return [BucketKey.from_dict(k) for k in r.get("bucket_keys") or []]

    def create(self) -> Optional[BucketKey]:
        """Issue a key, its secret shown once; None the first time, while access is set up (ask again in a minute)."""
        r = self._http.request("POST", "/nib/bucket-keys", json_body={})
        return None if r.status == 202 else BucketKey.from_dict(r.json())

    def revoke(self, key: Union[BucketKey, str]) -> None:
        kid = key.id if isinstance(key, BucketKey) else key
        self._http.request("DELETE", f"/nib/bucket-keys/{_seg(kid or '', 'key')}")


class Settings:
    """How long check history is kept, and whether Nib learns from confirmed signatures."""

    def __init__(self, http: Transport) -> None:
        self._http = http

    def history(self) -> HistorySettings:
        return HistorySettings.from_dict(self._http.request("GET", "/nib/settings/retention").json())

    def set_history(self, keep: Union[int, str]) -> HistorySettings:
        """Keep finished checks for ``keep`` days (1 to 3650), ``"30m"`` or ``"indefinite"``."""
        r = self._http.request("PUT", "/nib/settings/retention", json_body={"history_retention": keep})
        return HistorySettings.from_dict(r.json())

    def learning(self) -> LearningSettings:
        return LearningSettings.from_dict(self._http.request("GET", "/nib/settings/learning").json())

    def set_learning(
        self,
        reference_learning: str,
        *,
        learn_min_band_lo: float = 0.90,
        learn_min_probability: Optional[float] = None,
        max_learned: int = 10,
    ) -> LearningSettings:
        """``off``, ``confirmed_only`` or ``confirmed_and_auto``, with the bar a signature must clear."""
        body: Dict[str, Any] = {
            "reference_learning": reference_learning,
            "learn_min_band_lo": learn_min_band_lo,
            "max_learned": max_learned,
        }
        if learn_min_probability is not None:
            body["learn_min_probability"] = learn_min_probability
        r = self._http.request("PUT", "/nib/settings/learning", json_body=body)
        return LearningSettings.from_dict(r.json())


class Webhooks:
    """Where we send a product's events as they happen."""

    def __init__(self, http: Transport, base: str = "/nib/webhooks") -> None:
        self._http = http
        self._base = base

    def list(self) -> List[Webhook]:
        r = self._http.request("GET", self._base).json()
        return [Webhook.from_dict(w) for w in r.get("webhooks") or []]

    def create(self, url: str, events: Sequence[str]) -> Webhook:
        """Add an endpoint; we send it a test event first, and its ``secret`` is shown only now."""
        r = self._http.request("POST", self._base, json_body={"url": url, "events": list(events)})
        return Webhook.from_dict(r.json())

    def delete(self, webhook: Union[Webhook, str]) -> None:
        self._http.request("DELETE", f"{self._base}/{_seg(_wid(webhook), 'webhook')}")

    def roll_secret(self, webhook: Union[Webhook, str]) -> Webhook:
        """Replace the signing secret; the new one is shown only now."""
        r = self._http.request("POST", f"{self._base}/{_seg(_wid(webhook), 'webhook')}/secret/roll")
        return Webhook.from_dict(r.json())

    def deliveries(self, webhook: Union[Webhook, str], *, limit: int = 50) -> Iterator[WebhookDelivery]:
        """Delivery attempts from the last 30 days, newest first."""
        cursor: Optional[str] = None
        while True:
            r = self._http.request(
                "GET",
                f"{self._base}/{_seg(_wid(webhook), 'webhook')}/deliveries",
                params={"cursor": cursor, "limit": limit},
            ).json()
            for d in r.get("deliveries") or []:
                yield WebhookDelivery.from_dict(d)
            cursor = r.get("next_cursor")
            if not cursor:
                return

    def test(self, webhook: Union[Webhook, str]) -> Dict[str, Any]:
        """Send the endpoint a test event and say how it answered."""
        return self._http.request("POST", f"{self._base}/{_seg(_wid(webhook), 'webhook')}/test").json()

    def redeliver(self, webhook: Union[Webhook, str], delivery: Union[WebhookDelivery, str]) -> None:
        """Send a delivery's event again."""
        did = delivery.id if isinstance(delivery, WebhookDelivery) else delivery
        self._http.request(
            "POST",
            f"{self._base}/{_seg(_wid(webhook), 'webhook')}/deliveries/{_seg(did, 'delivery')}/redeliver",
        )


def _wid(w: Union[Webhook, str]) -> str:
    return w.id if isinstance(w, Webhook) else w


class Keys:
    """Your organisation's API keys."""

    def __init__(self, http: Transport) -> None:
        self._http = http

    def list(self, *, org_id: Optional[str] = None) -> List[ApiKey]:
        r = self._http.request("GET", "/keys", params={"org_id": org_id}).json()
        return [ApiKey.from_dict(k) for k in r.get("api_keys") or []]

    def create(self, name: str, permissions: Sequence[str], *, org_id: Optional[str] = None) -> ApiKey:
        """Issue a key with some of your own permissions; ``key`` is shown only now."""
        body: Dict[str, Any] = {"name": name, "permissions": list(permissions)}
        if org_id is not None:
            body["org_id"] = org_id
        return ApiKey.from_dict(self._http.request("POST", "/keys", json_body=body).json())

    def revoke(self, key: Union[ApiKey, str]) -> None:
        kid = key.id if isinstance(key, ApiKey) else key
        self._http.request("DELETE", f"/keys/{_seg(kid, 'key')}")


class Platform:
    """Your organisation's keys and audit log, and the API's own status."""

    def __init__(self, http: Transport) -> None:
        self._http = http
        self.keys = Keys(http)

    def audit(self, *, action: Optional[str] = None, limit: int = 100) -> Iterator[AuditEntry]:
        """The audit log, newest first; ``action`` is an exact action or a prefix ending in ``*``."""
        cursor: Optional[str] = None
        while True:
            r = self._http.request(
                "GET", "/audit", params={"action": action, "cursor": cursor, "limit": limit}
            ).json()
            for d in r.get("entries") or []:
                yield AuditEntry.from_dict(d)
            cursor = r.get("next_cursor")
            if not cursor:
                return

    def health(self) -> bool:
        """True while the API is serving requests."""
        return bool(self._http.request("GET", "/health").json().get("status") == "ok")

    def ready(self) -> str:
        """``ready``, or ``degraded`` (checks still complete)."""
        r = self._http.request("GET", "/ready", ok=(503,))
        return str((r.json() or {}).get("status") or "unavailable")

    def versions(self) -> Versions:
        return Versions.from_dict(self._http.request("GET", "/version").json())
