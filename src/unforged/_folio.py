from __future__ import annotations

import hashlib
import io
import os
import re
import tempfile
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timezone
from typing import (
    IO,
    Any,
    Dict,
    Iterator,
    List,
    Mapping,
    Optional,
    Sequence,
    Tuple,
    Union,
    overload,
)

from . import _files, errors
from ._files import FileInput
from ._http import Transport
from ._folio_storage import Exports, Imports, Link, Pins, Storage, Uploads
from ._model import build
from ._admin import Webhooks as ProductWebhooks
from .models import (
    Activity,
    Approval,
    Attention,
    CustodyReport,
    ErasureAssessment,
    ExtensionPreview,
    Folder,
    Hold,
    Integrity,
    LedgerEvent,
    LedgerPage,
    Move,
    QueuedFiling,
    Reason,
    Receipt,
    Record,
    RecordSummary,
    RetentionChange,
    RetentionClass,
    SearchResult,
    Standing,
    Verification,
    Webhook,
)

ReasonArg = Union[Reason, str, None]
When = Union[datetime, date, int, None]
Day = Union[date, str]
PathArg = Union[str, "os.PathLike[str]"]

MAX_DIRECT_BYTES = 50 * 1024 * 1024


def _seg(value: str, what: str = "id") -> str:
    if not value or not isinstance(value, str):
        raise ValueError(f"{what} must be a non-empty string")
    return urllib.parse.quote(value, safe="")


def _ms(v: When) -> Optional[int]:
    if v is None:
        return None
    if isinstance(v, datetime):
        return int(v.timestamp() * 1000)
    if isinstance(v, date):
        return int(datetime(v.year, v.month, v.day, tzinfo=timezone.utc).timestamp() * 1000)
    return int(v)


def _day_str(v: Optional[Day], what: str) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, date):
        return v.isoformat()[:10]
    try:
        return date.fromisoformat(str(v)).isoformat()
    except ValueError:
        raise ValueError(f"{what} must be a date, like 2031-03-31") from None


def _reason_headers(reason: ReasonArg, code: Optional[str], text: Optional[str]) -> Dict[str, str]:
    if reason is not None and code is not None:
        raise ValueError("pass reason= (an open reason) or reason_code=, not both")
    if reason is not None:
        return {"Unforged-Reason-Id": reason.id if isinstance(reason, Reason) else str(reason)}
    if code is None:
        if text is not None:
            raise ValueError("reason_text goes with reason_code")
        return {}
    out = {"Unforged-Reason-Code": code}
    if text:
        if not text.isascii() or any(c in text for c in "\r\n"):
            raise ValueError(
                "reason_text travels in a header here, so keep it to plain ASCII on one line; "
                "for anything longer, open a reason with folio.reasons.open() and pass it"
            )
        out["Unforged-Reason"] = text
    return out


def _why(code: str, text: Optional[str]) -> Dict[str, Any]:
    if not code:
        raise ValueError("reason_code is needed: say why, with one of your organisation's codes")
    return {"code": code, "text": text}


def _one_scope(**kinds: Any) -> Tuple[str, Any]:
    given = [(k, v) for k, v in kinds.items() if v is not None]
    if len(given) != 1:
        raise ValueError(f"pass exactly one of {', '.join(kinds)}")
    return given[0]


def _content(f: FileInput, timeout: float) -> Tuple[Optional[str], bytes]:
    if _files.is_url(f):
        url = _files.url_of(f)
        with urllib.request.urlopen(url, timeout=timeout) as r:
            data = r.read()
        name = os.path.basename(urllib.parse.urlsplit(url).path) or None
        return name, data
    return _files.read(f)


class _HashingSink:

    def __init__(self, out: IO[bytes]) -> None:
        self.out = out
        self.hash = hashlib.sha256()

    def write(self, data: bytes) -> int:
        self.hash.update(data)
        return self.out.write(data)

    def rewind(self) -> bool:
        try:
            self.out.seek(0)
            self.out.truncate()
        except (OSError, ValueError):
            return False
        self.hash = hashlib.sha256()
        return True


def _filename(disposition: Optional[str]) -> Optional[str]:
    if not disposition:
        return None
    m = re.search(r"filename\*=UTF-8''([^;]+)", disposition, re.I)
    name = urllib.parse.unquote(m.group(1)) if m else None
    if name is None:
        m = re.search(r'filename="((?:[^"\\]|\\.)*)"', disposition) or re.search(
            r"filename=([^;]+)", disposition
        )
        name = m.group(1).replace('\\"', '"').strip() if m else None
    if not name:
        return None
    name = os.path.basename(name.replace("\\", "/"))
    return None if name in ("", ".", "..") else name


class Records:
    """Filing documents, reading them back, and the changes a record allows."""

    def __init__(self, http: Transport) -> None:
        self._http = http

    def file(
        self,
        file: FileInput,
        *,
        name: Optional[str] = None,
        folder: str = "",
        retention_class: Optional[str] = None,
        matter: Optional[str] = None,
        subject: Optional[str] = None,
        source_system: Optional[str] = None,
        source_ref: Optional[str] = None,
        original_date: Optional[Day] = None,
        idempotency_key: Optional[str] = None,
    ) -> Receipt:
        """File a document and return its receipt once it's safely kept."""
        own_name, data = _content(file, self._http.timeout)
        params = self._filing_params(
            name or own_name, folder, retention_class, matter, subject,
            source_system, source_ref, original_date,
        )
        if len(data) > MAX_DIRECT_BYTES:
            raise errors.InvalidRequestError(
                "this file is over 50 MB, the most we take in one request; file it with "
                "folio.uploads.file(path, ...) instead",
                code="too_large",
            )
        r = self._http.request(
            "POST",
            "/folio/records",
            params=params,
            body=data,
            content_type="application/octet-stream",
            idempotency_key=idempotency_key,
        )
        return Receipt.from_dict(r.json())

    def file_from_check(
        self,
        check: Union[Verification, str],
        item_index: Optional[int] = None,
        *,
        folder: Optional[str] = None,
        name: Optional[str] = None,
        retention_class: Optional[str] = None,
        matter: Optional[str] = None,
        subject: Optional[str] = None,
        idempotency_key: Optional[str] = None,
    ) -> Receipt:
        """File the document from a signature check, with the check's result kept alongside it."""
        if isinstance(check, Verification):
            job_id = check.job_id
            index = check.item_index if item_index is None else item_index
        else:
            job_id, index = check, item_index
        if not job_id:
            raise ValueError("this result has no job id; pass the check's job id instead")
        body: Dict[str, Any] = {"job_id": job_id, "item_index": int(index or 0)}
        for k, v in (
            ("folder", folder),
            ("name", name),
            ("class", retention_class),
            ("matter", matter),
            ("subject", subject),
        ):
            if v is not None:
                body[k] = v
        r = self._http.request(
            "POST", "/folio/records/from-check", json_body=body, idempotency_key=idempotency_key
        )
        return Receipt.from_dict(r.json())

    def list(
        self, folder: str = "", *, recursive: bool = False, limit: int = 50
    ) -> Iterator[RecordSummary]:
        """The records in a folder (and the folders below it, with ``recursive=True``), page by page as you read them."""
        after: Optional[str] = None
        while True:
            r = self._http.request(
                "GET",
                "/folio/records",
                params={"folder": folder, "recursive": recursive, "after": after, "limit": limit},
            ).json()
            for d in r.get("records") or []:
                yield RecordSummary.from_dict(d)
            after = r.get("next_after")
            if not after:
                return

    def get(
        self,
        record_id: str,
        *,
        reason: ReasonArg = None,
        reason_code: Optional[str] = None,
        reason_text: Optional[str] = None,
    ) -> Record:
        """A record's details and receipt; pass ``reason=`` or ``reason_code=`` where opening needs a reason."""
        r = self._http.request(
            "GET",
            f"/folio/records/{_seg(record_id, 'record_id')}",
            headers=_reason_headers(reason, reason_code, reason_text),
        )
        return Record.from_dict(r.json())

    @overload
    def download(
        self,
        record_id: str,
        to: None = None,
        *,
        reason: ReasonArg = None,
        reason_code: Optional[str] = None,
        reason_text: Optional[str] = None,
        byte_range: Optional[Tuple[int, Optional[int]]] = None,
    ) -> bytes: ...

    @overload
    def download(
        self,
        record_id: str,
        to: PathArg,
        *,
        reason: ReasonArg = None,
        reason_code: Optional[str] = None,
        reason_text: Optional[str] = None,
        byte_range: Optional[Tuple[int, Optional[int]]] = None,
    ) -> str: ...

    def download(
        self,
        record_id: str,
        to: Optional[PathArg] = None,
        *,
        reason: ReasonArg = None,
        reason_code: Optional[str] = None,
        reason_text: Optional[str] = None,
        byte_range: Optional[Tuple[int, Optional[int]]] = None,
    ) -> Union[bytes, str]:
        """The document as bytes, or saved to ``to`` (a file or a folder), checked against its receipt as it arrives."""
        headers = _reason_headers(reason, reason_code, reason_text)
        if byte_range is not None:
            first, last = byte_range
            headers["Range"] = f"bytes={int(first)}-{'' if last is None else int(last)}"
        path = f"/folio/records/{_seg(record_id, 'record_id')}/content"

        if to is None:
            buf = io.BytesIO()
            sink = _HashingSink(buf)
            resp = self._http.request(
                "GET", path, headers=headers, accept="application/octet-stream", sink=sink
            )
            self._verify(resp.status, resp.headers, sink, record_id)
            return buf.getvalue()

        target = os.fspath(to)
        folder = target if os.path.isdir(target) else os.path.dirname(target) or "."
        fd, tmp = tempfile.mkstemp(prefix=".unforged-", dir=folder)
        try:
            with os.fdopen(fd, "w+b") as fh:
                sink = _HashingSink(fh)
                resp = self._http.request(
                    "GET", path, headers=headers, accept="application/octet-stream", sink=sink
                )
                self._verify(resp.status, resp.headers, sink, record_id)
            if os.path.isdir(target):
                name = _filename(resp.headers.get("content-disposition")) or record_id
                target = os.path.join(target, name)
            os.replace(tmp, target)
            return target
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise

    @staticmethod
    def _verify(status: int, headers: Mapping[str, str], sink: _HashingSink, record_id: str) -> None:
        if status != 200:
            return
        digest = headers.get("digest", "")
        want = digest.split("=", 1)[1].strip().lower() if digest.lower().startswith("sha-256=") else ""
        if want and sink.hash.hexdigest() != want:
            raise errors.IntegrityError(
                f"the copy of {record_id} we received doesn't match its receipt, so it wasn't "
                "kept. Please try again, and if it happens twice, let us know",
                record_id=record_id,
            )

    def move(
        self, record_id: str, folder: str, *, reason_code: str, reason_text: Optional[str] = None
    ) -> Union[Move, Approval]:
        """Move a record to another folder; leaving a protected folder returns a pending ``Approval``."""
        r = self._http.request(
            "POST",
            f"/folio/records/{_seg(record_id, 'record_id')}/move",
            json_body={"folder": folder, **_why(reason_code, reason_text)},
        )
        d = r.json()
        return Approval.from_dict(d) if r.status == 202 else Move.from_dict(d)

    def extend_retention(
        self,
        record_id: str,
        until: Day,
        *,
        reason_code: str,
        reason_text: Optional[str] = None,
    ) -> RetentionChange:
        """Keep a record until at least ``until``; retention only ever moves later."""
        r = self._http.request(
            "POST",
            f"/folio/records/{_seg(record_id, 'record_id')}/retention",
            json_body={"earliest_delete": _day_str(until, "until"), **_why(reason_code, reason_text)},
        )
        return RetentionChange.from_dict(r.json())

    def request_early_delete(
        self, record_id: str, *, reason_code: str, reason_text: Optional[str] = None
    ) -> Approval:
        """Ask to delete a record before its retention ends; a colleague must approve."""
        r = self._http.request(
            "POST",
            f"/folio/records/{_seg(record_id, 'record_id')}/early-delete",
            json_body=_why(reason_code, reason_text),
        )
        return Approval.from_dict(r.json())

    def link(
        self,
        record_id: str,
        *,
        seconds: Optional[int] = None,
        reason: ReasonArg = None,
        reason_code: Optional[str] = None,
        reason_text: Optional[str] = None,
    ) -> Link:
        """A link anyone holding it can download the record through, for ``seconds``."""
        r = self._http.request(
            "POST",
            f"/folio/records/{_seg(record_id, 'record_id')}/link",
            json_body={k: v for k, v in {"seconds": seconds}.items() if v is not None},
            headers=_reason_headers(reason, reason_code, reason_text),
        )
        return build(Link, r.json())

    def restore(
        self,
        record_id: str,
        *,
        speed: Optional[str] = None,
        days: Optional[int] = None,
        notify_email: Optional[str] = None,
        reason: ReasonArg = None,
        reason_code: Optional[str] = None,
        reason_text: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Bring an archived record back so it can be read."""
        body = {k: v for k, v in {"speed": speed, "days": days, "notify_email": notify_email}.items() if v is not None}
        r = self._http.request(
            "POST",
            f"/folio/records/{_seg(record_id, 'record_id')}/restore",
            json_body=body,
            headers=_reason_headers(reason, reason_code, reason_text),
        )
        return r.json()

    def restore_status(self, record_id: str) -> Dict[str, Any]:
        """Where the record is kept, and how its restore is going."""
        return self._http.request("GET", f"/folio/records/{_seg(record_id, 'record_id')}/restore").json()

    def custody(self, record_id: str) -> CustodyReport:
        """Everything that has happened to the record since it was filed, with a fresh integrity check."""
        r = self._http.request("GET", f"/folio/records/{_seg(record_id, 'record_id')}/custody")
        return CustodyReport.from_dict(r.json())

    def check_integrity(self, record_id: str) -> Integrity:
        """Read the stored document now and compare it with its receipt."""
        d = self._http.request(
            "GET", f"/folio/records/{_seg(record_id, 'record_id')}/integrity"
        ).json()
        return Integrity.from_dict(d.get("integrity") or {}, note=d.get("note"))

    @staticmethod
    def _filing_params(
        name: Optional[str],
        folder: str,
        retention_class: Optional[str],
        matter: Optional[str],
        subject: Optional[str],
        source_system: Optional[str],
        source_ref: Optional[str],
        original_date: Optional[Day],
    ) -> Dict[str, Any]:
        if not name:
            raise ValueError("pass name= to say what to call this file")
        if (source_ref is not None or original_date is not None) and source_system is None:
            raise ValueError("source_ref and original_date go with source_system")
        return {
            "folder": folder,
            "name": name,
            "class": retention_class,
            "matter": matter,
            "subject": subject,
            "source_system": source_system,
            "source_ref": source_ref,
            "original_date": _day_str(original_date, "original_date"),
        }


class Filings:
    """Queued filing, for big batches."""

    def __init__(self, http: Transport) -> None:
        self._http = http

    def queue(
        self,
        file: FileInput,
        *,
        name: Optional[str] = None,
        folder: str = "",
        retention_class: Optional[str] = None,
        matter: Optional[str] = None,
        subject: Optional[str] = None,
        source_system: Optional[str] = None,
        source_ref: Optional[str] = None,
        original_date: Optional[Day] = None,
        idempotency_key: Optional[str] = None,
    ) -> QueuedFiling:
        """Hand over a document to be filed shortly, with the same arguments as ``records.file``."""
        own_name, data = _content(file, self._http.timeout)
        params = Records._filing_params(
            name or own_name, folder, retention_class, matter, subject,
            source_system, source_ref, original_date,
        )
        r = self._http.request(
            "POST",
            "/folio/filings",
            params=params,
            body=data,
            content_type="application/octet-stream",
            idempotency_key=idempotency_key,
        )
        return QueuedFiling.from_dict(r.json())

    def get(self, filing_id: str) -> QueuedFiling:
        """A queued filing."""
        r = self._http.request("GET", f"/folio/filings/{_seg(filing_id, 'filing_id')}")
        return QueuedFiling.from_dict(r.json())

    def wait(
        self, filing_id: str, *, timeout: float = 300.0, poll_interval: float = 1.0
    ) -> QueuedFiling:
        """Wait until a queued filing has been filed (or refused, or failed)."""
        deadline = time.monotonic() + timeout
        delay = poll_interval
        while True:
            f = self.get(filing_id)
            if f.done:
                return f
            if time.monotonic() + delay > deadline:
                raise errors.CheckTimeoutError(
                    f"{f.name} is still waiting to be filed after {timeout:g}s; it carries on, "
                    f"so check on it again later with filings.get({filing_id!r})",
                    filing_id,
                )
            self._http._sleep(delay)
            delay = min(delay * 1.5, 5.0)

    def wait_all(
        self, filings: Sequence[Union[QueuedFiling, str]], *, timeout: float = 600.0
    ) -> List[QueuedFiling]:
        """Wait for several queued filings, returning each one's outcome in the same order."""
        deadline = time.monotonic() + timeout
        out: List[QueuedFiling] = []
        for f in filings:
            fid = f.id if isinstance(f, QueuedFiling) else f
            out.append(self.wait(fid, timeout=max(0.0, deadline - time.monotonic())))
        return out


class Reasons:
    """Reasons for opening records, given once for a folder, matter, subject or list of records."""

    def __init__(self, http: Transport) -> None:
        self._http = http

    def open(
        self,
        code: str,
        *,
        folder: Optional[str] = None,
        matter: Optional[str] = None,
        subject: Optional[str] = None,
        records: Optional[Sequence[str]] = None,
        text: Optional[str] = None,
        seconds: Optional[int] = None,
    ) -> Reason:
        """Open a reason for a ``folder``, ``matter``, ``subject`` or ``records``; use it as ``reason=`` or in a ``with`` block."""
        kind, value = _one_scope(folder=folder, matter=matter, subject=subject, records=records)
        if kind == "records":
            value = list(value)
        body: Dict[str, Any] = {"code": code, "text": text, "context": {"kind": kind, "value": value}}
        if seconds is not None:
            body["seconds"] = int(seconds)
        r = self._http.request("POST", "/folio/reasons", json_body=body)
        return Reason.from_dict(r.json(), end=self.end)

    def end(self, reason: Union[Reason, str]) -> None:
        """End a reason now."""
        rid = reason.id if isinstance(reason, Reason) else reason
        self._http.request("DELETE", f"/folio/reasons/{_seg(rid, 'reason')}")


class Holds:
    """Legal holds: nothing in a hold's scope is deleted until it's released."""

    def __init__(self, http: Transport) -> None:
        self._http = http

    def place(
        self,
        *,
        record: Optional[str] = None,
        folder: Optional[str] = None,
        matter: Optional[str] = None,
        subject: Optional[str] = None,
        reason_code: str,
        reason_text: Optional[str] = None,
    ) -> Hold:
        """Place a hold on one record, a folder (and everything below it), a matter or a subject."""
        kind, value = _one_scope(record=record, folder=folder, matter=matter, subject=subject)
        r = self._http.request(
            "POST",
            "/folio/holds",
            json_body={"scope": {"kind": kind, "value": value}, **_why(reason_code, reason_text)},
        )
        return Hold.from_dict(r.json())

    def list(self, *, include_released: bool = False) -> List[Hold]:
        """Holds, newest first."""
        r = self._http.request(
            "GET", "/folio/holds", params={"include_released": include_released}
        ).json()
        return [Hold.from_dict(h) for h in r.get("holds") or []]

    def request_release(
        self, hold: Union[Hold, str], *, reason_code: str, reason_text: Optional[str] = None
    ) -> Approval:
        """Ask to release a hold; it stays until a colleague approves."""
        hid = hold.id if isinstance(hold, Hold) else hold
        r = self._http.request(
            "POST",
            f"/folio/holds/{_seg(hid, 'hold')}/release",
            json_body=_why(reason_code, reason_text),
        )
        return Approval.from_dict(r.json())


class Approvals:
    """Changes waiting for a second person."""

    def __init__(self, http: Transport) -> None:
        self._http = http

    def list(
        self, *, whose: str = "all", state: str = "pending", limit: int = 50
    ) -> Iterator[Approval]:
        """Requests, newest first, by ``whose`` (``mine``, ``others``, ``all``) and ``state``."""
        before: Optional[str] = None
        while True:
            r = self._http.request(
                "GET",
                "/folio/approvals",
                params={"whose": whose, "state": state, "before": before, "limit": limit},
            ).json()
            for d in r.get("approvals") or []:
                yield Approval.from_dict(d)
            before = r.get("next_before")
            if not before:
                return

    def approve(
        self, approval: Union[Approval, str], *, reason_code: str, reason_text: Optional[str] = None
    ) -> Approval:
        """Approve a request; what it asked for is carried out straight away."""
        return self._decide(approval, "approve", reason_code, reason_text)

    def refuse(
        self, approval: Union[Approval, str], *, reason_code: str, reason_text: Optional[str] = None
    ) -> Approval:
        """Refuse a request; nothing it asked for happens."""
        return self._decide(approval, "refuse", reason_code, reason_text)

    def _decide(
        self, approval: Union[Approval, str], verb: str, code: str, text: Optional[str]
    ) -> Approval:
        aid = approval.id if isinstance(approval, Approval) else approval
        r = self._http.request(
            "POST", f"/folio/approvals/{_seg(aid, 'approval')}/{verb}", json_body=_why(code, text)
        )
        return Approval.from_dict(r.json())


_PERIOD = re.compile(r"^\s*(\d+)\s*(day|month|year)s?\s*$", re.I)


def _period(p: Union[str, Mapping[str, Any]]) -> Dict[str, Any]:
    if isinstance(p, Mapping):
        return dict(p)
    if p.strip().lower().replace("_", " ") == "no end":
        return {"unit": "no_end"}
    m = _PERIOD.match(p)
    if not m:
        raise ValueError(f"period {p!r} should look like '7 years', '18 months', '90 days' or 'no end'")
    return {"unit": m.group(2).lower() + "s", "n": int(m.group(1))}


class Classes:
    """Retention classes."""

    def __init__(self, http: Transport) -> None:
        self._http = http

    def list(self) -> List[RetentionClass]:
        """Every class, at its current version."""
        r = self._http.request("GET", "/folio/classes").json()
        return [RetentionClass.from_dict(c) for c in r.get("classes") or []]

    def get(self, class_id: str) -> RetentionClass:
        for c in self.list():
            if c.id == class_id:
                return c
        raise errors.NotFoundError(f"there's no retention class called {class_id!r}", code="not_found")

    def save(
        self,
        class_id: str,
        *,
        name: str,
        period: Union[str, Mapping[str, Any]],
        lock: str = "retained",
        start: str = "filing",
        profile: str = "reference",
        end_action: Optional[Mapping[str, Any]] = None,
        notice_days: Optional[int] = None,
        description: Optional[str] = None,
        reason_code: str,
        reason_text: Optional[str] = None,
    ) -> Union[RetentionClass, Approval]:
        """Create a class or a new version (``period`` like ``"7 years"``); one that protects less returns a pending ``Approval``."""
        if end_action is None:
            end_action = (
                {"action": "ask_first"}
                if notice_days is None
                else {"action": "delete_after_notice", "notice_days": int(notice_days)}
            )
        body: Dict[str, Any] = {
            "id": class_id,
            "name": name,
            "period": _period(period),
            "start": start,
            "lock": lock,
            "profile": profile,
            "end_action": dict(end_action),
            "reason_code": reason_code,
            "reason_text": reason_text,
        }
        if not reason_code:
            raise ValueError("reason_code is needed: say why, with one of your organisation's codes")
        if description is not None:
            body["description"] = description
        r = self._http.request("POST", "/folio/classes", json_body=body)
        d = r.json()
        return Approval.from_dict(d) if r.status == 202 else RetentionClass.from_dict(d)

    def preview_extension(self, class_id: str) -> ExtensionPreview:
        """What applying the class's latest version to its older records would change."""
        r = self._http.request("GET", f"/folio/classes/{_seg(class_id, 'class_id')}/extension")
        return ExtensionPreview.from_dict(r.json())

    def request_extension(
        self, class_id: str, *, reason_code: str, reason_text: Optional[str] = None
    ) -> Approval:
        """Ask to apply the class's latest version to the records filed under older ones."""
        r = self._http.request(
            "POST",
            f"/folio/classes/{_seg(class_id, 'class_id')}/extend",
            json_body=_why(reason_code, reason_text),
        )
        return Approval.from_dict(r.json())


class Folders:
    def __init__(self, http: Transport) -> None:
        self._http = http

    def list(self, parent: str = "", *, limit: int = 100) -> Iterator[Folder]:
        """The folders directly inside ``parent`` (the top level by default)."""
        after: Optional[str] = None
        while True:
            r = self._http.request(
                "GET", "/folio/folders", params={"parent": parent, "after": after, "limit": limit}
            ).json()
            for d in r.get("folders") or []:
                yield Folder.from_dict(d)
            after = r.get("next_after")
            if not after:
                return

    def create(
        self, path: str, *, matter: Optional[str] = None, subject: Optional[str] = None
    ) -> Folder:
        """Create a folder (and any missing folders above it)."""
        body: Dict[str, Any] = {"path": path}
        if matter is not None:
            body["matter"] = matter
        if subject is not None:
            body["subject"] = subject
        return Folder.from_dict(self._http.request("POST", "/folio/folders", json_body=body).json())

    def get(self, path: str) -> Dict[str, Any]:
        """A folder, with its protection, holds and counts."""
        return self._http.request("GET", "/folio/folders/detail", params={"path": path}).json()

    def protect(self, folder: str, *, reason_code: str, reason_text: Optional[str] = None) -> Dict[str, Any]:
        """Protect a folder, so moving records out or deleting needs a second person."""
        body = {"folder": folder, **_why(reason_code, reason_text)}
        return self._http.request("POST", "/folio/folders/protect", json_body=body).json()

    def unprotect(self, folder: str, *, reason_code: str, reason_text: Optional[str] = None) -> Approval:
        """Ask to take a folder's protection off; a colleague approves it."""
        body = {"folder": folder, **_why(reason_code, reason_text)}
        return Approval.from_dict(self._http.request("POST", "/folio/folders/unprotect", json_body=body).json())

    def rename(
        self, path: str, name: str, *, reason_code: str, reason_text: Optional[str] = None
    ) -> Union[Dict[str, Any], Approval]:
        """Rename a folder; a protected one returns a pending ``Approval``."""
        body = {"path": path, "name": name, **_why(reason_code, reason_text)}
        r = self._http.request("POST", "/folio/folders/rename", json_body=body)
        return Approval.from_dict(r.json()) if r.status == 202 else r.json()


class Ledger:
    """The ledger: every filing, view, change and refusal, chained by hash."""

    def __init__(self, http: Transport) -> None:
        self._http = http

    def page(
        self,
        *,
        actor: Optional[str] = None,
        action: Optional[str] = None,
        target: Optional[str] = None,
        since: When = None,
        until: When = None,
        before: Optional[int] = None,
        limit: int = 50,
    ) -> LedgerPage:
        """One page, newest first, with the keys that signed the ledger's heads."""
        r = self._http.request(
            "GET",
            "/folio/ledger",
            params={
                "actor": actor,
                "action": action,
                "target": target,
                "from": _ms(since),
                "to": _ms(until),
                "before": before,
                "limit": limit,
            },
        )
        return LedgerPage.from_dict(r.json())

    def list(
        self,
        *,
        actor: Optional[str] = None,
        action: Optional[str] = None,
        target: Optional[str] = None,
        since: When = None,
        until: When = None,
        limit: int = 50,
    ) -> Iterator[LedgerEvent]:
        """Ledger events, newest first, page by page as you read them."""
        before: Optional[int] = None
        while True:
            page = self.page(
                actor=actor, action=action, target=target, since=since, until=until,
                before=before, limit=limit,
            )
            yield from page.events
            if page.next_before is None:
                return
            before = page.next_before

    def activity(self, actor: str, *, days: int = 30) -> Activity:
        """One person's or one key's events per day over the last ``days`` days."""
        r = self._http.request(
            "GET", "/folio/ledger/activity", params={"actor": actor, "days": days}
        )
        return Activity.from_dict(r.json())


class Erasure:
    """Requests to erase a person's records."""

    def __init__(self, http: Transport) -> None:
        self._http = http

    def assess(self, subject: str) -> ErasureAssessment:
        """The subject's records, and for each, whether it could be erased now and why not."""
        r = self._http.request("GET", "/folio/erasure", params={"subject": subject})
        return ErasureAssessment.from_dict(r.json())

    def request(
        self,
        subject: str,
        *,
        reason_code: str,
        reason_text: Optional[str] = None,
        include_retained: bool = False,
    ) -> Approval:
        """Ask to erase the subject's records; once a colleague approves, ``result`` says what was erased and kept."""
        r = self._http.request(
            "POST",
            "/folio/erasure",
            json_body={
                "subject": subject,
                "include_retained": include_retained,
                **_why(reason_code, reason_text),
            },
        )
        return Approval.from_dict(r.json())


class Webhooks:
    """Where we send Folio's events as they happen."""

    def __init__(self, http: Transport) -> None:
        self._http = http

    def list(self) -> List[Webhook]:
        r = self._http.request("GET", "/folio/webhooks").json()
        return [Webhook.from_dict(w) for w in r.get("webhooks") or []]

    def create(self, url: str, events: Sequence[str]) -> Webhook:
        """Add an endpoint; we send it a test event first, and its ``secret`` is shown only now."""
        r = self._http.request("POST", "/folio/webhooks", json_body={"url": url, "events": list(events)})
        return Webhook.from_dict(r.json())

    def delete(self, webhook: Union[Webhook, str]) -> None:
        wid = webhook.id if isinstance(webhook, Webhook) else webhook
        self._http.request("DELETE", f"/folio/webhooks/{_seg(wid, 'webhook')}")


class HostedFolio(Storage):
    """Folio through the API."""

    def __init__(self, http: Transport) -> None:
        self._http = http
        self.uploads = Uploads(http)
        self.exports = Exports(http, _reason_headers)
        self.pins = Pins(http)
        self.imports = Imports(http)
        self.records = Records(http)
        self.filings = Filings(http)
        self.reasons = Reasons(http)
        self.holds = Holds(http)
        self.approvals = Approvals(http)
        self.classes = Classes(http)
        self.folders = Folders(http)
        self.ledger = Ledger(http)
        self.erasure = Erasure(http)
        self.webhooks = ProductWebhooks(http, "/folio/webhooks")

    def search(
        self,
        q: str,
        *,
        content: bool = False,
        folder: str = "",
        matter: Optional[str] = None,
        subject: Optional[str] = None,
        retention_class: Optional[str] = None,
        lock: Optional[str] = None,
        since: When = None,
        until: When = None,
        held: Optional[bool] = None,
        limit: Optional[int] = None,
    ) -> SearchResult:
        """Find records by name, or with ``content=True`` by the words inside them."""
        if not content and any(
            v is not None for v in (matter, subject, retention_class, lock, since, until, held)
        ):
            raise ValueError(
                "matter, subject, retention_class, lock, since, until and held narrow a search "
                "inside documents; pass content=True with them"
            )
        params: Dict[str, Any] = {
            "q": q,
            "scope": "content" if content else "names",
            "folder": folder,
            "matter": matter,
            "subject": subject,
            "class": retention_class,
            "lock": lock,
            "from": _ms(since),
            "to": _ms(until),
            "held": held,
            "limit": limit,
        }
        return SearchResult.from_dict(self._http.request("GET", "/folio/search", params=params).json())

    def attention(self) -> Attention:
        """What needs looking at, as counts."""
        return Attention.from_dict(self._http.request("GET", "/folio/attention").json())

    def standing(self) -> Standing:
        """Whether Folio is ready for you, and where your account stands."""
        return Standing.from_dict(self._http.request("GET", "/folio/standing").json())


OFFLINE_MESSAGE = (
    "Folio keeps your records for you, so it works online only: create the client with your "
    "API key (mode='hosted') to use it"
)
