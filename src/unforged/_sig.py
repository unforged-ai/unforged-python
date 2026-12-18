from __future__ import annotations

import json
import urllib.parse
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple, Union

from . import _files
from ._files import FileInput
from ._admin import Webhooks as ProductWebhooks
from ._http import Transport, multipart
from .models import (
    SigCopyCheck,
    SigPackage,
    SigPackageSummary,
    SigSettings,
    SigUsage,
    Webhook,
)

PackageArg = Union[SigPackage, SigPackageSummary, str]
DocumentInput = Union[FileInput, Tuple[str, bytes]]

CONTENT_TYPES = {
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "tif": "image/tiff",
    "tiff": "image/tiff",
}


def _seg(value: str, what: str) -> str:
    if not value or not isinstance(value, str):
        raise ValueError(f"{what} must be a non-empty string")
    return urllib.parse.quote(value, safe="")


def _pid(package: PackageArg) -> str:
    return _seg(package if isinstance(package, str) else package.id, "package")


def _document(f: DocumentInput) -> Tuple[str, str, bytes]:
    if isinstance(f, tuple):
        name, data = f
    else:
        if _files.is_url(f):
            raise ValueError("sig takes the documents themselves, not a URL")
        name, data = _files.read(f)
        if not name:
            raise ValueError("pass bytes as (name, data) so the signer sees what the document is called")
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else _files.extension(data)
    return name, CONTENT_TYPES.get(ext, "application/octet-stream"), bytes(data)


def _signer(s: Mapping[str, Any]) -> Dict[str, Any]:
    if not s.get("name") or not s.get("email"):
        raise ValueError("each signer needs a name and an email")
    return {k: v for k, v in s.items() if v is not None}


class SigWebhooks:
    """Where sig tells you a signer viewed, signed or declined, and when signed copies are ready."""

    def __init__(self, http: Transport) -> None:
        self._http = http

    def list(self) -> List[Webhook]:
        r = self._http.request("GET", "/sig/webhooks").json()
        return [Webhook.from_dict(w) for w in r.get("webhooks") or []]

    def create(self, url: str, events: Sequence[str]) -> Webhook:
        """``secret`` on the result is shown this once."""
        r = self._http.request("POST", "/sig/webhooks", json_body={"url": url, "events": list(events)})
        return Webhook.from_dict(r.json())

    def delete(self, webhook: Union[Webhook, str]) -> None:
        wid = webhook.id if isinstance(webhook, Webhook) else webhook
        self._http.request("DELETE", f"/sig/webhooks/{_seg(wid, 'webhook')}")


class HostedSig:
    """sig: send documents to be signed, follow them, and download the signed copies."""

    def __init__(self, http: Transport) -> None:
        self._http = http
        self.webhooks = ProductWebhooks(http, "/sig/webhooks")

    def create_package(
        self,
        files: Sequence[DocumentInput],
        signers: Sequence[Mapping[str, Any]],
        *,
        title: Optional[str] = None,
        message: Optional[str] = None,
        reference: Optional[str] = None,
        require_location: Optional[bool] = None,
        require_camera: Optional[bool] = None,
        file_to_folio: Optional[bool] = None,
        check_with_nib: Optional[bool] = None,
        folio_folder: Optional[str] = None,
        folio_class: Optional[str] = None,
        expires_in_days: Optional[int] = None,
        fields: Optional[Sequence[Mapping[str, Any]]] = None,
        send: bool = True,
        idempotency_key: Optional[str] = None,
    ) -> SigPackage:
        """Upload documents and the people who sign them; with ``send=False`` it stays a draft.

        Each signer is a mapping with ``name`` and ``email``, and optionally ``mobile``,
        ``order``, ``role`` and ``nib_reference``.
        """
        if not files:
            raise ValueError("a package needs at least one document")
        if not signers:
            raise ValueError("a package needs at least one signer")
        req: Dict[str, Any] = {
            "title": title,
            "message": message,
            "reference": reference,
            "signers": [_signer(s) for s in signers],
            "require_location": require_location,
            "require_camera": require_camera,
            "file_to_folio": file_to_folio,
            "check_with_nib": check_with_nib,
            "folio_folder": folio_folder,
            "folio_class": folio_class,
            "expires_in_days": expires_in_days,
            "fields": [dict(f) for f in fields] if fields is not None else None,
            "send": send,
        }
        req = {k: v for k, v in req.items() if v is not None}
        parts = [("package", None, "application/json", json.dumps(req).encode())]
        for f in files:
            name, ctype, data = _document(f)
            parts.append(("file", name, ctype, data))
        body, ctype = multipart(parts)
        r = self._http.request(
            "POST", "/sig/packages", body=body, content_type=ctype, idempotency_key=idempotency_key
        )
        return SigPackage.from_dict(r.json())

    def list_packages(
        self, *, status: Optional[str] = None, limit: int = 50
    ) -> Iterator[SigPackageSummary]:
        """Packages, newest first, page by page as you read them."""
        cursor: Optional[str] = None
        while True:
            r = self._http.request(
                "GET", "/sig/packages", params={"status": status, "cursor": cursor, "limit": limit}
            ).json()
            for d in r.get("packages") or []:
                yield SigPackageSummary.from_dict(d)
            cursor = r.get("next_cursor")
            if not cursor:
                return

    def get_package(self, package: PackageArg) -> SigPackage:
        return SigPackage.from_dict(self._http.request("GET", f"/sig/packages/{_pid(package)}").json())

    def send_package(self, package: PackageArg, *, idempotency_key: Optional[str] = None) -> SigPackage:
        r = self._http.request(
            "POST", f"/sig/packages/{_pid(package)}/send", idempotency_key=idempotency_key
        )
        return SigPackage.from_dict(r.json())

    def remind(self, package: PackageArg) -> SigPackage:
        """Email everyone who still has to sign."""
        return SigPackage.from_dict(self._http.request("POST", f"/sig/packages/{_pid(package)}/remind").json())

    def void_package(self, package: PackageArg, *, reason: Optional[str] = None) -> SigPackage:
        body = {"reason": reason} if reason else {}
        r = self._http.request("POST", f"/sig/packages/{_pid(package)}/void", json_body=body)
        return SigPackage.from_dict(r.json())

    def set_fields(self, package: PackageArg, fields: Sequence[Mapping[str, Any]]) -> SigPackage:
        """Replace where people sign on a draft."""
        r = self._http.request(
            "PUT", f"/sig/packages/{_pid(package)}/fields", json_body={"fields": [dict(f) for f in fields]}
        )
        return SigPackage.from_dict(r.json())

    def correct_signer(
        self,
        package: PackageArg,
        signer_id: str,
        *,
        name: Optional[str] = None,
        email: Optional[str] = None,
        mobile: Optional[str] = None,
    ) -> SigPackage:
        body = {k: v for k, v in {"name": name, "email": email, "mobile": mobile}.items() if v is not None}
        if not body:
            raise ValueError("pass name, email or mobile to correct")
        r = self._http.request(
            "PATCH", f"/sig/packages/{_pid(package)}/signers/{_seg(signer_id, 'signer')}", json_body=body
        )
        return SigPackage.from_dict(r.json())

    def _bytes(self, path: str) -> bytes:
        return self._http.request("GET", path, accept="application/pdf").body

    def download_document(self, package: PackageArg, document_id: str) -> bytes:
        """The document as it was uploaded."""
        return self._bytes(f"/sig/packages/{_pid(package)}/documents/{_seg(document_id, 'document')}/content")

    def download_signed(self, package: PackageArg, document_id: str) -> bytes:
        """The signed copy, once everyone has signed."""
        return self._bytes(f"/sig/packages/{_pid(package)}/documents/{_seg(document_id, 'document')}/signed")

    def download_certificate(self, package: PackageArg) -> bytes:
        return self._bytes(f"/sig/packages/{_pid(package)}/certificate")

    def check_copy(self, pdf: FileInput) -> SigCopyCheck:
        """Whether a signed copy has changed since it was signed."""
        _, data = _files.read(pdf)
        r = self._http.request("POST", "/sig/check", body=data, content_type="application/pdf")
        return SigCopyCheck.from_dict(r.json())

    def get_settings(self) -> SigSettings:
        return SigSettings.from_dict(self._http.request("GET", "/sig/settings").json())

    def set_settings(
        self,
        *,
        file_to_folio: Optional[bool] = None,
        check_with_nib: Optional[bool] = None,
        folio_folder: Optional[str] = None,
        folio_class: Optional[str] = None,
        folio_sender_chooses: Optional[bool] = None,
    ) -> SigSettings:
        """Change some settings; anything you leave out stays as it is."""
        now = self.get_settings()
        body: Dict[str, Any] = {
            "file_to_folio": now.file_to_folio if file_to_folio is None else file_to_folio,
            "check_with_nib": now.check_with_nib if check_with_nib is None else check_with_nib,
            "folio_folder": now.folio_folder if folio_folder is None else folio_folder,
            "folio_sender_chooses": now.folio_sender_chooses if folio_sender_chooses is None else folio_sender_chooses,
        }
        cls = now.folio_class if folio_class is None else folio_class
        if cls:
            body["folio_class"] = cls
        return SigSettings.from_dict(self._http.request("PUT", "/sig/settings", json_body=body).json())

    def copy_package(self, package: PackageArg) -> SigPackage:
        """Start a new draft from a package, with its documents, signers and fields."""
        return SigPackage.from_dict(self._http.request("POST", f"/sig/packages/{_pid(package)}/copy").json())

    def save_draft(self, package: PackageArg, **draft: Any) -> SigPackage:
        """Save a draft's ``title``, ``message``, ``signers``, ``fields`` and the rest; ``send=True`` sends it."""
        r = self._http.request("PUT", f"/sig/packages/{_pid(package)}/draft", json_body=draft)
        return SigPackage.from_dict(r.json())

    def counts(self) -> Dict[str, Any]:
        """Packages with signers, waiting for review, drafts, and signed this month."""
        return self._http.request("GET", "/sig/counts").json()

    def return_settings(self) -> Dict[str, Any]:
        """Where signers go once they've finished, and the sites allowed to send them back."""
        return self._http.request("GET", "/sig/settings/return").json()

    def set_return_settings(self, *, default_url: Optional[str], origins: Sequence[str] = ()) -> Dict[str, Any]:
        body = {"default_url": default_url, "origins": list(origins)}
        return self._http.request("PUT", "/sig/settings/return", json_body=body).json()

    def usage(self, period: str = "current") -> SigUsage:
        """Documents signed and the charge so far, for ``current`` or a month like ``2026-10``."""
        return SigUsage.from_dict(self._http.request("GET", "/sig/usage", params={"period": period}).json())
