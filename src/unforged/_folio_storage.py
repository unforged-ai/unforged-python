from __future__ import annotations

import base64
import hashlib
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from . import errors
from ._http import Transport
from ._model import build
from .models import Approval, HeadKey, Receipt


def _raw() -> Any:
    return field(default_factory=dict, repr=False, compare=False)


def _seg(value: str, what: str) -> str:
    from ._files import check_id

    return check_id(value, what)


@dataclass(frozen=True)
class Upload:
    """A large upload: ``uploading``, ``checking``, ``filed``, ``refused``, ``failed`` or ``aborted``."""

    id: str
    state: str
    size: int
    part_size: int
    part_count: int
    folder: Optional[str] = None
    name: Optional[str] = None
    bytes_received: Optional[int] = None
    record_id: Optional[str] = None
    error: Optional[str] = None
    raw: Mapping[str, Any] = _raw()

    @property
    def finished(self) -> bool:
        return self.state not in ("uploading", "checking")


@dataclass(frozen=True)
class Export:
    """An export: ``queued``, ``running``, ``ready``, ``failed`` or ``expired``."""

    id: str
    kind: str
    state: str
    records: int
    size: Optional[int] = None
    sha256: Optional[str] = None
    created_at_ms: int = 0
    ready_at_ms: Optional[int] = None
    expires_at_ms: Optional[int] = None
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class Link:
    id: str
    record_id: str
    url: str
    expires_at_ms: int
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class Pin:
    id: str
    scope_kind: str
    scope_value: str
    reason_code: str
    reason_text: Optional[str]
    pinned_by: str
    pinned_at_ms: int
    ended_at_ms: Optional[int] = None
    ended_by: Optional[str] = None
    raw: Mapping[str, Any] = _raw()


def _why(code: str, text: Optional[str]) -> Dict[str, Any]:
    if not code:
        raise ValueError("reason_code is needed: say why, with one of your organisation's codes")
    return {"code": code, "text": text}


def _clean(d: Mapping[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in d.items() if v is not None and v != []}


def _local_file(path: Union[str, "os.PathLike[str]"]) -> Path:
    try:
        local = Path(os.fspath(path)).resolve(strict=True)
    except (OSError, RuntimeError):
        raise errors.InvalidRequestError("couldn't find the file to upload", code="file_not_found") from None
    if not local.is_file():
        raise errors.InvalidRequestError("only a single file can be uploaded, not a folder", code="not_a_file")
    return local


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


class Uploads:
    """Files over 50 MB, sent in parts straight to storage."""

    def __init__(self, http: Transport) -> None:
        self._http = http
        self._opener = urllib.request.build_opener(_NoRedirect())

    def file(
        self,
        path: Union[str, "os.PathLike[str]"],
        *,
        name: Optional[str] = None,
        folder: str = "",
        retention_class: Optional[str] = None,
        matter: Optional[str] = None,
        subject: Optional[str] = None,
        source_system: Optional[str] = None,
        source_ref: Optional[str] = None,
        original_date: Optional[str] = None,
        idempotency_key: Optional[str] = None,
        timeout: float = 600.0,
    ) -> Receipt:
        """File a large document from disk in parts, and wait until it's filed."""
        local = _local_file(path)
        size = local.stat().st_size
        body = _clean(
            {
                "folder": folder,
                "name": name or local.name,
                "class": retention_class,
                "matter": matter,
                "subject": subject,
                "source_system": source_system,
                "source_ref": source_ref,
                "original_date": str(original_date) if original_date else None,
                "size": size,
            }
        )
        up = build(
            Upload,
            self._http.request("POST", "/folio/uploads", json_body=body, idempotency_key=idempotency_key).json(),
        )
        try:
            parts, whole = self._send_parts(up, local)
        except BaseException:
            try:
                self.stop(up.id)
            except errors.UnforgedError:
                pass
            raise
        done = self._http.request(
            "POST", f"/folio/uploads/{_seg(up.id, 'upload id')}/complete", json_body={"parts": parts}
        ).json()
        up = build(Upload, done)
        deadline = time.monotonic() + timeout
        while not up.finished:
            if time.monotonic() >= deadline:
                raise errors.CheckTimeoutError(
                    "the upload is still being checked; look it up later by its id", job_id=up.id
                )
            time.sleep(1.0)
            up = self.get(up.id)
        if up.state != "filed" or not up.record_id:
            raise errors.InvalidRequestError(up.error or "the upload wasn't filed; please try again", code=up.state)
        return Receipt.from_dict({"record_id": up.record_id, "sha256": whole, "size": size})

    def _send_parts(self, up: Upload, local: Path) -> Tuple[List[Dict[str, Any]], str]:
        whole = hashlib.sha256()
        done: List[Dict[str, Any]] = []
        with local.open("rb") as fh:
            for number in range(1, max(up.part_count, 1) + 1):
                data = fh.read(max(up.part_size, 1))
                whole.update(data)
                sha = base64.b64encode(hashlib.sha256(data).digest()).decode()
                signed = self._http.request(
                    "POST",
                    f"/folio/uploads/{_seg(up.id, 'upload id')}/parts",
                    json_body={"parts": [{"number": number, "size": len(data), "sha256": sha}]},
                ).json()
                part = (signed.get("parts") or [{}])[0]
                self._put(part.get("url") or "", part.get("headers") or {}, data)
                done.append({"number": number, "sha256": sha})
        return done, whole.hexdigest()

    def _put(self, url: str, headers: Mapping[str, str], data: bytes) -> None:
        if not url.startswith(("https://", "http://")):
            raise errors.APIError("the upload link was missing")
        for attempt in range(self._http.max_retries + 1):
            req = urllib.request.Request(url, data=data, method="PUT", headers=dict(headers))
            try:
                with self._opener.open(req, timeout=self._http.timeout):
                    return
            except urllib.error.HTTPError as e:
                if e.code < 500 and e.code != 429 or attempt == self._http.max_retries:
                    raise errors.APIError(f"storage refused part of the upload (HTTP {e.code})", status=e.code) from None
            except OSError:
                if attempt == self._http.max_retries:
                    raise errors.APIConnectionError("couldn't reach storage to upload a part") from None
            time.sleep(min(2 ** attempt, 8))

    def get(self, upload: str) -> Upload:
        return build(Upload, self._http.request("GET", f"/folio/uploads/{_seg(upload, 'upload id')}").json())

    def list(self) -> List[Upload]:
        return [build(Upload, d) for d in self._http.request("GET", "/folio/uploads").json().get("items") or []]

    def stop(self, upload: str) -> Upload:
        return build(Upload, self._http.request("DELETE", f"/folio/uploads/{_seg(upload, 'upload id')}").json())


class Exports:
    """Exports of records, custody reports, integrity checks or the ledger, as a zip."""

    def __init__(self, http: Transport, reason_headers: Any) -> None:
        self._http = http
        self._reason_headers = reason_headers

    def create(
        self,
        kind: str,
        *,
        records: Sequence[str] = (),
        folder: Optional[str] = None,
        recursive: bool = False,
        matter: Optional[str] = None,
        subject: Optional[str] = None,
        reason: Any = None,
        reason_code: Optional[str] = None,
        reason_text: Optional[str] = None,
    ) -> Export:
        """``kind`` is ``records``, ``custody``, ``integrity`` or ``ledger``."""
        body: Dict[str, Any] = _clean({"kind": kind, "records": list(records), "matter": matter, "subject": subject})
        if folder is not None:
            body["folder"] = folder
            body["recursive"] = recursive
        r = self._http.request(
            "POST", "/folio/exports", json_body=body, headers=self._reason_headers(reason, reason_code, reason_text)
        )
        return build(Export, r.json())

    def get(self, export: str) -> Export:
        return build(Export, self._http.request("GET", f"/folio/exports/{_seg(export, 'export id')}").json())

    def wait(self, export: str, timeout: float = 600.0) -> Export:
        deadline = time.monotonic() + timeout
        while True:
            e = self.get(export)
            if e.state not in ("queued", "running"):
                return e
            if time.monotonic() >= deadline:
                raise errors.CheckTimeoutError("the export is still being built; look it up later by its id", job_id=e.id)
            time.sleep(1.0)

    def download(self, export: str) -> bytes:
        path = f"/folio/exports/{_seg(export, 'export id')}/download"
        return self._http.request("GET", path, accept="application/zip").body


class Pins:
    """Records and folders kept out of colder storage."""

    def __init__(self, http: Transport) -> None:
        self._http = http

    def pin(self, kind: str, value: str, *, reason_code: str, reason_text: Optional[str] = None) -> Pin:
        """Pin a ``record`` or a ``folder`` by its id or path."""
        body = {"kind": kind, "value": value, **_why(reason_code, reason_text)}
        return build(Pin, self._http.request("POST", "/folio/pins", json_body=body).json())

    def list(self, *, include_ended: bool = False) -> List[Pin]:
        params = {"include_ended": True if include_ended else None}
        return [build(Pin, d) for d in self._http.request("GET", "/folio/pins", params=params).json().get("pins") or []]

    def end(self, pin: str, *, reason_code: str, reason_text: Optional[str] = None) -> Pin:
        r = self._http.request(
            "POST", f"/folio/pins/{_seg(pin, 'pin id')}/end", json_body=_why(reason_code, reason_text)
        )
        return build(Pin, r.json())


class Imports:
    """Imports from another system: the lines first, then each line's file."""

    def __init__(self, http: Transport) -> None:
        self._http = http

    def _path(self, imp: str, rest: str = "") -> str:
        return f"/folio/imports/{_seg(imp, 'import id')}{rest}"

    def add(self, reference: str, source_system: str, items: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        """Start an import, or add lines to the one with this reference. Each line has at least
        ``reference``, ``folder`` and ``name``."""
        body = {"reference": reference, "source_system": source_system, "items": [dict(i) for i in items]}
        return self._http.request("POST", "/folio/imports", json_body=body).json()

    def add_csv(self, reference: str, source_system: str, csv: bytes) -> Dict[str, Any]:
        params = {"reference": reference, "source_system": source_system}
        return self._http.request("POST", "/folio/imports", params=params, body=csv, content_type="text/csv").json()

    def list(self) -> List[Dict[str, Any]]:
        return self._http.request("GET", "/folio/imports").json().get("imports") or []

    def get(self, imp: str) -> Dict[str, Any]:
        return self._http.request("GET", self._path(imp)).json()

    def send(self, imp: str, line: str, data: bytes) -> Dict[str, Any]:
        """Send the file for the line with this reference."""
        return self._http.request(
            "POST", self._path(imp, "/content"), params={"reference": line}, body=data,
            content_type="application/octet-stream",
        ).json()

    def items(self, imp: str, *, state: Optional[str] = None, after: Optional[int] = None, limit: Optional[int] = None) -> Dict[str, Any]:
        return self._http.request("GET", self._path(imp, "/items"), params={"state": state, "after": after, "limit": limit}).json()

    def close(self, imp: str) -> Dict[str, Any]:
        return self._http.request("POST", self._path(imp, "/close")).json()

    def report(self, imp: str) -> Dict[str, Any]:
        return self._http.request("GET", self._path(imp, "/report")).json()

    def manifest_csv(self, imp: str) -> bytes:
        return self._http.request("GET", self._path(imp, "/manifest.csv"), accept="text/csv").body


class Storage:
    """Usage, storage profiles, residency, the head key, grants and restores."""

    def __init__(self, http: Transport) -> None:
        self._http = http

    def usage(self) -> Dict[str, Any]:
        return self._http.request("GET", "/folio/usage").json()

    def usage_csv(self) -> bytes:
        return self._http.request("GET", "/folio/usage.csv", accept="text/csv").body

    def profiles(self) -> Dict[str, Any]:
        return self._http.request("GET", "/folio/profiles").json()

    def residency(self) -> Dict[str, Any]:
        return self._http.request("GET", "/folio/residency").json()

    def head_key(self) -> HeadKey:
        d = self._http.request("GET", "/folio/head-key").json()
        return HeadKey(key_id=d.get("key_id", ""), public_key=d.get("public_key", ""), region=d.get("region", ""))

    def request_grant(
        self,
        regulator: str,
        reference: str,
        people: Sequence[str],
        declaration: str,
        *,
        folders: Sequence[str] = (),
        matters: Sequence[str] = (),
        subjects: Sequence[str] = (),
        hours: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Ask for short-lived regulator access; a colleague approves it."""
        body = _clean(
            {
                "regulator": regulator, "reference": reference, "people": list(people),
                "declaration": declaration, "folders": list(folders), "matters": list(matters),
                "subjects": list(subjects), "hours": hours,
            }
        )
        return self._http.request("POST", "/folio/grants", json_body=body).json()

    def grants(self) -> Dict[str, Any]:
        return self._http.request("GET", "/folio/grants").json()

    def restores(self, *, open_only: bool = False, limit: Optional[int] = None) -> Dict[str, Any]:
        params = {"open": True if open_only else None, "limit": limit}
        return self._http.request("GET", "/folio/restores", params=params).json()


def approval(d: Mapping[str, Any]) -> Approval:
    return Approval.from_dict(d)
