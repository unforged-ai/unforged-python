from __future__ import annotations

import json
import os
import time
import uuid
from dataclasses import replace
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple, Union

from . import _files, errors
from ._admin import BucketKeys, Policies, Sessions, Settings, Templates, Webhooks
from ._files import FileInput
from ._http import Part, Transport, multipart
from .models import (
    CheckedItem,
    Confirmation,
    Enrolment,
    Job,
    SignerMatch,
    Subject,
    SubjectSummary,
    Usage,
    Verification,
)

Target = Union[Mapping[str, Any], str]
References = Union[Mapping[str, FileInput], Sequence[FileInput]]


class _Parts:

    def __init__(self) -> None:
        self.parts: List[Part] = []
        self._count: Dict[str, int] = {}

    def add(self, f: Any, hint: str) -> Any:
        if isinstance(f, _files.PartName):
            return f.name
        if _files.is_url(f):
            return {"url": _files.url_of(f)}
        filename, data = _files.read(f)
        n = self._count[hint] = self._count.get(hint, 0) + 1
        name = hint if n == 1 else f"{hint}-{n}"
        self.parts.append((name, filename or name, "application/octet-stream", data))
        return name


class Checks:
    """Check jobs."""

    def __init__(self, http: Transport) -> None:
        self._http = http

    def create(
        self,
        items: Sequence[Mapping[str, Any]],
        *,
        policy: Optional[str] = None,
        process: Optional[str] = None,
        metadata: Optional[Mapping[str, str]] = None,
        job_id: Optional[str] = None,
        wait: bool = False,
        timeout: float = 300.0,
    ) -> Job:
        """Check one document or a batch."""
        if not items:
            raise ValueError("items is empty")
        parts = _Parts()
        prepared = [_prepare_item(it, parts) for it in items]
        req: Dict[str, Any] = {"items": prepared}
        if policy is not None:
            req["policy"] = policy
        if process is not None:
            req["process"] = process
        if metadata is not None:
            req["metadata"] = dict(metadata)
        job_id = _files.check_id(job_id, "job_id") if job_id else str(uuid.uuid4())
        req["job_id"] = job_id
        if parts.parts:
            body, ctype = multipart(
                [("request", None, "application/json", json.dumps(req).encode())] + parts.parts
            )
        else:
            body, ctype = json.dumps(req).encode(), "application/json"
        try:
            resp = self._http.request(
                "POST", "/nib/checks", body=body, content_type=ctype, idempotency_key=job_id
            )
        except errors.APIError as e:
            if not e.problem.get("job_id"):
                raise
            resp, job_id = None, str(e.problem["job_id"])
        if resp is not None and resp.status == 200:
            result = Verification.from_hosted(resp.json(), job_id)
            return Job(job_id=job_id, status="completed", results=[result], items=1)
        if resp is not None:
            job_id = resp.json().get("job_id", job_id)
        if wait:
            return self.wait(job_id, timeout=timeout)
        return Job(job_id=job_id, status="queued", results=[], items=len(prepared))

    def get(
        self,
        job_id: str,
        *,
        cursor: Optional[str] = None,
        limit: Optional[int] = None,
        decision: Optional[str] = None,
    ) -> Job:
        """A job and one page of its results."""
        r = self._http.request(
            "GET",
            f"/nib/checks/{_path(job_id)}",
            params={"cursor": cursor, "limit": limit, "decision": decision},
        )
        return Job.from_dict(r.json())

    def results(self, job_id: str, *, decision: Optional[str] = None) -> Iterator[Verification]:
        """Every result of a job, page by page."""
        cursor = None
        while True:
            job = self.get(job_id, cursor=cursor, limit=500, decision=decision)
            yield from job.results
            if not job.next_cursor:
                return
            cursor = job.next_cursor

    def wait(self, job_id: str, *, timeout: float = 300.0, poll_interval: float = 1.0) -> Job:
        """Wait for a job to finish, then return it with all its results."""
        deadline = time.monotonic() + timeout
        delay = poll_interval
        while True:
            job = self.get(job_id, limit=500)
            if job.done:
                results = list(job.results)
                cursor = job.next_cursor
                while cursor:
                    page = self.get(job_id, cursor=cursor, limit=500)
                    results.extend(page.results)
                    cursor = page.next_cursor
                return replace(job, results=results, next_cursor=None)
            if time.monotonic() + delay > deadline:
                raise errors.CheckTimeoutError(
                    f"check {job_id} is still {job.status} after {timeout:g}s; "
                    "it carries on, so wait() for it again later",
                    job_id,
                )
            self._http._sleep(delay)
            delay = min(delay * 1.5, 5.0)

    def list(
        self,
        *,
        status: Optional[str] = None,
        source: Optional[str] = None,
        since: Optional[str] = None,
        until: Optional[str] = None,
        limit: int = 100,
    ) -> Iterator[Job]:
        """Jobs, newest first (without their results)."""
        params = {"view": "jobs", "status": status, "source": source, "since": since, "until": until}
        for d in self._pages("/nib/checks", "jobs", params, limit):
            yield Job.from_dict(d)

    def items(
        self,
        *,
        decision: Optional[str] = None,
        subject_reference: Optional[str] = None,
        reference: Optional[str] = None,
        process: Optional[str] = None,
        input_type: Optional[str] = None,
        q: Optional[str] = None,
        since: Optional[str] = None,
        until: Optional[str] = None,
        limit: int = 100,
    ) -> Iterator[CheckedItem]:
        """Checked items across jobs, newest first."""
        params = {
            "view": "items",
            "decision": decision,
            "subject_reference": subject_reference,
            "reference": reference,
            "process": process,
            "input_type": input_type,
            "q": q,
            "since": since,
            "until": until,
        }
        for d in self._pages("/nib/checks", "items", params, limit):
            yield CheckedItem.from_dict(d)

    def summary(self, **filters: Any) -> Dict[str, Any]:
        """Counts per decision, with the same filters as ``items()``."""
        r = self._http.request("GET", "/nib/checks", params={"view": "summary", **filters})
        return dict(r.json())

    def confirm(self, job_id: str, index: int = 0) -> Confirmation:
        """Confirm an item's signature as genuine (it may become a reference)."""
        r = self._http.request("POST", f"/nib/checks/{_path(job_id)}/items/{int(index)}/confirm")
        return Confirmation.from_dict(r.json())

    def image(self, job_id: str, index: int = 0, *, signature: Optional[int] = None) -> bytes:
        """The questioned signature, cropped, as PNG bytes."""
        r = self._http.request(
            "GET",
            f"/nib/checks/{_path(job_id)}/items/{int(index)}/image",
            params={"signature": signature},
            accept="image/png",
        )
        return r.body

    def specimen_image(self, job_id: str, index: int, n: int) -> bytes:
        """A signer match's ``n``-th specimen signature, as PNG bytes."""
        return self._http.request(
            "GET",
            f"/nib/checks/{_path(job_id)}/items/{int(index)}/specimens/{int(n)}/image",
            accept="image/png",
        ).body

    def specimen_page_image(self, job_id: str, index: int, n: int) -> bytes:
        """A signer match's ``n``-th specimen page, to mark a signature on, as PNG bytes."""
        return self._http.request(
            "GET",
            f"/nib/checks/{_path(job_id)}/items/{int(index)}/specimen-pages/{int(n)}/image",
            accept="image/png",
        ).body

    def document_signature_image(self, job_id: str, index: int, d: int, s: int) -> bytes:
        """Signature ``s`` found on document ``d`` of a signer match, as PNG bytes."""
        return self._http.request(
            "GET",
            f"/nib/checks/{_path(job_id)}/items/{int(index)}/documents/{int(d)}/signatures/{int(s)}/image",
            accept="image/png",
        ).body

    def _pages(self, path: str, key: str, params: Mapping[str, Any], limit: int) -> Iterator[Any]:
        cursor = None
        while True:
            r = self._http.request("GET", path, params={**params, "cursor": cursor, "limit": limit}).json()
            yield from r.get(key) or []
            cursor = r.get("next_cursor")
            if not cursor:
                return


class Subjects:
    """The people you check, and their reference signatures."""

    def __init__(self, http: Transport) -> None:
        self._http = http

    def list(self, *, q: Optional[str] = None, limit: int = 100) -> Iterator[SubjectSummary]:
        cursor = None
        while True:
            r = self._http.request(
                "GET", "/nib/subjects", params={"q": q, "cursor": cursor, "limit": limit}
            ).json()
            for d in r.get("subjects") or []:
                yield SubjectSummary.from_dict(d)
            cursor = r.get("next_cursor")
            if not cursor:
                return

    def get(self, subject_reference: str) -> Subject:
        r = self._http.request("GET", f"/nib/subjects/{_id(subject_reference)}")
        return Subject.from_dict(r.json())

    def enrol(
        self,
        subject_reference: str,
        references: References,
        *,
        source: str = "unverified",
    ) -> Enrolment:
        """Add reference signatures, creating the subject if it's new."""
        path = f"/nib/subjects/{_id(subject_reference)}/references"
        named = _name_references(references)
        by_url = [(rid, f) for rid, f in named if _files.is_url(f)]
        local = [(rid, f) for rid, f in named if not _files.is_url(f)]
        results: List[Mapping[str, Any]] = []
        raw: Dict[str, Any] = {"subject_reference": subject_reference}
        if local:
            parts: List[Part] = []
            for rid, f in local:
                filename, data = _files.read(f)
                parts.append((rid, filename or rid, "application/octet-stream", data))
                parts.append((f"source.{rid}", None, "text/plain", source.encode()))
            body, ctype = multipart(parts)
            raw = self._http.request("PUT", path, body=body, content_type=ctype).json()
            results.extend(raw.get("references") or [])
        if by_url:
            refs = [{"ref_id": rid, "url": _files.url_of(f), "source": source} for rid, f in by_url]
            raw = self._http.request("PUT", path, json_body={"references": refs}).json()
            results.extend(raw.get("references") or [])
        return Enrolment.from_dict({**raw, "references": results})

    def delete(self, subject_reference: str) -> None:
        """Permanently delete a subject and its references."""
        self._http.request("DELETE", f"/nib/subjects/{_id(subject_reference)}")

    def delete_reference(self, subject_reference: str, ref_id: str) -> None:
        """Permanently delete one reference."""
        self._http.request(
            "DELETE", f"/nib/subjects/{_id(subject_reference)}/references/{_id(ref_id, 'ref_id')}"
        )

    def reference_image(self, subject_reference: str, ref_id: str) -> bytes:
        """A reference's thumbnail, as PNG bytes."""
        return self._http.request(
            "GET",
            f"/nib/subjects/{_id(subject_reference)}/references/{_id(ref_id, 'ref_id')}/image",
            accept="image/png",
        ).body

    def unlearn(
        self, subject_reference: str, *, since: Optional[str] = None, check: Optional[str] = None
    ) -> List[str]:
        """Remove learned references, from ``since`` (RFC 3339) or one ``check`` (``job/index``)."""
        if (since is None) == (check is None):
            raise ValueError("pass exactly one of since or check")
        body: Dict[str, Any] = {"since": since} if since is not None else {"check": check}
        r = self._http.request(
            "POST", f"/nib/subjects/{_id(subject_reference)}/references/unlearn", json_body=body
        )
        return list(r.json().get("unlearned") or [])


class HostedNib:
    """Nib through the API."""

    mode = "hosted"

    def __init__(self, http: Transport) -> None:
        self._http = http
        self.checks = Checks(http)
        self.subjects = Subjects(http)
        self.sessions = Sessions(http)
        self.policies = Policies(http)
        self.templates = Templates(http)
        self.bucket_keys = BucketKeys(http)
        self.settings = Settings(http)
        self.webhooks = Webhooks(http)

    def verify(
        self,
        file: FileInput,
        *,
        subject: Optional[str] = None,
        references: Optional[Union[FileInput, Sequence[FileInput]]] = None,
        target: Optional[Target] = None,
        template_id: Optional[str] = None,
        policy: Optional[str] = None,
        reference: Optional[str] = None,
        process: Optional[str] = None,
        metadata: Optional[Mapping[str, str]] = None,
        save_crops: Optional[str] = None,
        timeout: float = 300.0,
    ) -> Verification:
        """Check the signature on a document against a subject's references or files you pass, and wait for the answer."""
        if not subject and references is None:
            raise ValueError("pass subject= or references=")
        item: Dict[str, Any] = {"file": file}
        if subject:
            item["subject_reference"] = _files.check_id(subject, "subject")
        if references is not None:
            item["references"] = _files.expand(references)
        if target is not None:
            item["target"] = parse_target(target)
        for k, v in (
            ("template_id", template_id),
            ("reference", reference),
            ("process", process),
            ("metadata", metadata),
        ):
            if v is not None:
                item[k] = v
        job = self.checks.create([item], policy=policy, wait=True, timeout=timeout)
        result = _one(job)
        if save_crops and result.signatures:
            result = _save_crops(self.checks, result, file, save_crops)
        return result

    def enrol(self, subject: str, references: References, *, source: str = "unverified") -> Enrolment:
        """Add reference signatures for a subject (see ``subjects.enrol``)."""
        return self.subjects.enrol(subject, references, source=source)

    def signer_match(
        self,
        people: Mapping[str, Sequence[Any]],
        documents: Sequence[FileInput],
        *,
        reference: Optional[str] = None,
        process: Optional[str] = None,
        metadata: Optional[Mapping[str, str]] = None,
        timeout: float = 600.0,
    ) -> SignerMatch:
        """Did these people sign these documents?"""
        item: Dict[str, Any] = {
            "kind": "signer_match",
            "people": [{"label": label, "specimens": list(s)} for label, s in people.items()],
            "documents": list(documents),
        }
        for k, v in (("reference", reference), ("process", process), ("metadata", metadata)):
            if v is not None:
                item[k] = v
        job = self.checks.create([item], wait=True, timeout=timeout)
        return SignerMatch.from_result(_one(job, raise_failed=True))

    def usage(self) -> Usage:
        """This month's checks and the estimated charge."""
        return Usage.from_dict(self._http.request("GET", "/nib/usage").json())

    def extract_signatures(self, *args: Any, **kwargs: Any) -> Any:
        raise errors.NotSupportedError(
            "extract_signatures runs offline; online, verify() with save_crops= saves each signature"
        )

    def licence(self) -> Any:
        raise errors.NotSupportedError("licence() is for the offline binary")


def parse_target(t: Target) -> Dict[str, Any]:
    """``{page, box}`` or ``{page, bbox}`` from either form."""
    if isinstance(t, Mapping):
        return dict(t)
    s = str(t).strip()
    if s.startswith("box:"):
        return {"page": 1, "box": s[4:]}
    page, _, rest = s.partition(":")
    try:
        bbox = [int(n) for n in rest.split(",")]
        if len(bbox) != 4:
            raise ValueError
        return {"page": int(page), "bbox": bbox}
    except ValueError:
        raise ValueError(f"target {t!r} must be 'box:NAME' or 'PAGE:X,Y,W,H'") from None


def _prepare_item(item: Mapping[str, Any], parts: _Parts) -> Dict[str, Any]:
    out = dict(item)
    if "file" in out:
        out["file"] = parts.add(out["file"], "questioned")
    if "references" in out:
        out["references"] = [parts.add(f, "reference") for f in out["references"]]
    if "documents" in out:
        out["documents"] = [parts.add(f, "document") for f in out["documents"]]
    if "people" in out:
        people = []
        for p in out["people"]:
            p = dict(p)
            specs = []
            for s in p.get("specimens") or []:
                if isinstance(s, Mapping) and "file" in s:
                    specs.append({**s, "file": parts.add(s["file"], "specimen")})
                else:
                    specs.append(parts.add(s, "specimen"))
            p["specimens"] = specs
            people.append(p)
        out["people"] = people
    return out


def _name_references(refs: References) -> List[Tuple[str, FileInput]]:
    if isinstance(refs, Mapping):
        return [(_id(k, "ref_id"), v) for k, v in refs.items()]
    files: Sequence[FileInput] = [refs] if _files.is_one(refs) else refs  # type: ignore[list-item]
    named: List[Tuple[str, FileInput]] = []
    seen = set()
    for i, f in enumerate(files):
        stem = None
        path = _files.local_path(f)
        if path:
            base = os.path.splitext(os.path.basename(path))[0]
            stem = "".join(c if c.isascii() and (c.isalnum() or c in "._-") else "-" for c in base)
        rid = (stem or f"ref-{i + 1}")[:120]
        if rid in seen or rid.startswith("learned-") or rid in (".", ".."):
            rid = f"{rid}-{i + 1}"
        seen.add(rid)
        named.append((rid, f))
    return named


def _one(job: Job, raise_failed: bool = True) -> Verification:
    if not job.results:
        raise errors.APIError(f"check {job.job_id} finished without a result", code=job.status)
    v = job.results[0]
    if raise_failed and v.status == "failed":
        e = v.error
        if e and e.type == "no_usable_references":
            raise errors.NotFoundError(e.detail, code=e.type)
        raise errors.CheckFailedError(
            e.type if e else "failed", e.detail if e else "the check failed", job_id=job.job_id
        )
    return v


def _save_crops(checks: Checks, v: Verification, file: Any, out_dir: str) -> Verification:
    os.makedirs(out_dir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(_files.local_path(file) or "signature"))[0]
    sigs = []
    for s in v.signatures:
        png = checks.image(v.job_id or "", v.item_index or 0, signature=s.index)
        path = os.path.join(out_dir, f"{stem}-p{s.page}-{s.index + 1}.png")
        with open(path, "wb") as fh:
            fh.write(png)
        sigs.append(replace(s, crop=path))
    return replace(v, signatures=sigs)


def _id(value: str, what: str = "subject") -> str:
    return _files.check_id(value, what)


def _path(value: str) -> str:
    return _files.check_id(value, "job_id")
