from __future__ import annotations

import json
import os
import time
import warnings
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple, Union

from . import _files, errors
from ._files import FileInput, check_id
from ._http import Transport, multipart
from ._model import build
from ._offline import LicenceNotice, _licence, find_binary, licence_from, private_dir, run_binary
from .loupe_models import (
    Case,
    CaseAsk,
    DocumentRequest,
    Introducer,
    Introducers,
    LoupeCheck,
    LoupeReport,
    LoupeResult,
    Overview,
    Suggestion,
    Summary,
)
from .models import Licence

LOUPE_BINARY = "unforged-loupe"
DEFAULT_LOCAL_URL = "http://127.0.0.1:8471"
DEFAULT_WAIT = 300.0

Policy = Union[str, Mapping[str, Any], "os.PathLike[str]"]


@dataclass
class DepositSource:
    """Where part of the deposit comes from: ``savings``, ``gift``, ``inheritance``,
    ``property_sale``, ``investments``, ``lifetime_isa`` or ``other``. Amounts in pence."""

    kind: str
    amount: Optional[int] = None
    giver: Optional[str] = None


@dataclass
class Declared:
    """What the applicant told you, all optional. Amounts are in pence."""

    name: Optional[str] = None
    postcode: Optional[str] = None
    yearly_income: Optional[int] = None
    applicant_type: Optional[str] = None
    first_time_buyer: Optional[bool] = None
    employer: Optional[str] = None
    started_on: Optional[str] = None
    deposit: Optional[int] = None
    deposit_sources: List[DepositSource] = field(default_factory=list)
    monthly_commitments: Optional[int] = None
    yearly_turnover: Optional[int] = None
    properties: List[str] = field(default_factory=list)
    joint: Optional["Declared"] = None

    def to_dict(self) -> Dict[str, Any]:
        return _strip(asdict(self))


def _strip(v: Any) -> Any:
    if isinstance(v, dict):
        return {k: _strip(x) for k, x in v.items() if x is not None and x != []}
    if isinstance(v, list):
        return [_strip(x) for x in v]
    return v


def _declared(d: Union[Declared, Mapping[str, Any], None]) -> Optional[Dict[str, Any]]:
    if d is None:
        return None
    return d.to_dict() if isinstance(d, Declared) else _strip(dict(d))


def _introducer(i: Union[Introducer, Mapping[str, Any], str, None]) -> Optional[Dict[str, Any]]:
    if i is None:
        return None
    if isinstance(i, str):
        return {"id": i}
    if isinstance(i, Introducer):
        return _strip({"id": i.id, "name": i.name})
    return _strip(dict(i))


def _cid(v: str, what: str = "check id") -> str:
    return check_id(v, what)


def _parts(
    files: Sequence[FileInput],
    *,
    policy: Optional[Policy] = None,
    loupe_version: Optional[str] = None,
    applicant: Optional[str] = None,
    introducer: Any = None,
    declared: Any = None,
) -> List[Tuple[str, Optional[str], str, bytes]]:
    parts: List[Tuple[str, Optional[str], str, bytes]] = []
    for f in _files.expand(files):
        if _files.is_url(f) or isinstance(f, _files.PartName):
            raise ValueError("Loupe checks the documents you send: pass files or bytes")
        name, data = _files.read(f)
        name = name or f"document-{len(parts) + 1}{_files.extension(data)}"
        parts.append(("file", name, "application/octet-stream", data))
    if not parts:
        raise ValueError("there are no documents to check")
    if policy is not None:
        if isinstance(policy, Mapping):
            p: Any = dict(policy)
        elif isinstance(policy, str) and not os.path.isfile(policy):
            p = {"name": policy}
        else:
            with open(os.fspath(policy), "rb") as fh:
                p = json.load(fh)
        parts.append(("policy", None, "application/json", json.dumps(p).encode()))
    if loupe_version:
        parts.append(("loupe_version", None, "text/plain", loupe_version.encode()))
    if applicant:
        parts.append(("applicant", None, "text/plain", applicant.encode()))
    i = _introducer(introducer)
    if i:
        parts.append(("introducer", None, "application/json", json.dumps(i).encode()))
    d = _declared(declared)
    if d:
        parts.append(("declared", None, "application/json", json.dumps(d).encode()))
    return parts


class LoupeChecks:
    """Checks: queue, history, evidence packs and decisions. Offline, through your local API."""

    def __init__(self, http: Transport) -> None:
        self._http = http

    def create(
        self, files: Sequence[FileInput], *, idempotency_key: Optional[str] = None, **options: Any
    ) -> LoupeCheck:
        body, ctype = multipart(_parts(files, **options))
        r = self._http.request(
            "POST", "/loupe/checks", body=body, content_type=ctype, idempotency_key=idempotency_key
        )
        return LoupeCheck.from_dict(r.json())

    def get(self, check: str) -> LoupeCheck:
        return LoupeCheck.from_dict(self._http.request("GET", f"/loupe/checks/{_cid(check)}").json())

    def wait(self, check: str, timeout: float = DEFAULT_WAIT, poll: float = 1.0) -> LoupeCheck:
        deadline = time.monotonic() + timeout
        while True:
            c = self.get(check)
            if c.done:
                return c
            if time.monotonic() + poll > deadline:
                raise errors.CheckTimeoutError(
                    f"check {check} is still {c.status} after {timeout:.0f}s; it carries on, so wait for it again later",
                    job_id=check,
                )
            time.sleep(poll)
            poll = min(poll * 1.5, 5.0)

    def list(
        self,
        *,
        queue: Optional[str] = None,
        assigned_to: Optional[str] = None,
        q: Optional[str] = None,
        limit: int = 50,
    ) -> Iterator[LoupeCheck]:
        """Checks, newest first, page by page as you read them."""
        cursor: Optional[str] = None
        while True:
            items, cursor = self.page(queue=queue, assigned_to=assigned_to, q=q, cursor=cursor, limit=limit)
            yield from items
            if not cursor:
                return

    def page(
        self,
        *,
        queue: Optional[str] = None,
        assigned_to: Optional[str] = None,
        q: Optional[str] = None,
        cursor: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> Tuple[List[LoupeCheck], Optional[str]]:
        """One page of checks and the cursor for the next, if there is one."""
        r = self._http.request(
            "GET",
            "/loupe/checks",
            params={"queue": queue, "assigned_to": assigned_to, "q": q, "cursor": cursor, "limit": limit},
        ).json()
        return [LoupeCheck.from_dict(d) for d in r.get("checks") or []], r.get("next_cursor")

    def evidence(self, check: str) -> bytes:
        """The evidence pack, as a PDF."""
        return self._http.request("GET", f"/loupe/checks/{_cid(check)}/evidence", accept="application/pdf").body

    def review(self, check: str, outcome: str, note: str) -> LoupeCheck:
        r = self._http.request(
            "POST", f"/loupe/checks/{_cid(check)}/review", json_body={"outcome": outcome, "note": note}
        )
        return LoupeCheck.from_dict(r.json())

    def assign(self, check: str, to: Optional[str]) -> LoupeCheck:
        r = self._http.request("POST", f"/loupe/checks/{_cid(check)}/assign", json_body={"to": to})
        return LoupeCheck.from_dict(r.json())


class Cases:
    """Fraud cases: open one, add rounds of documents, ask for more and decide."""

    def __init__(self, http: Transport) -> None:
        self._http = http

    def open(
        self,
        name: str,
        fraud_type: str,
        *,
        email: Optional[str] = None,
        reference: Optional[str] = None,
        introducer: Any = None,
        matter_id: Optional[str] = None,
    ) -> Case:
        if not name.strip():
            raise ValueError("a case needs the applicant's name")
        if not fraud_type.strip():
            raise ValueError("a case needs its fraud type, such as mortgages or personal_lending")
        body = _strip(
            {
                "applicant": {"name": name, "email": email, "reference": reference},
                "introducer": _introducer(introducer),
                "fraud_type": fraud_type,
                "matter_id": matter_id,
            }
        )
        return build(Case, self._http.request("POST", "/loupe/cases", json_body=body).json())

    def list(
        self, *, status: Optional[str] = None, matter_id: Optional[str] = None, limit: int = 50
    ) -> Iterator[Case]:
        cursor: Optional[str] = None
        while True:
            items, cursor = self.page(status=status, matter_id=matter_id, cursor=cursor, limit=limit)
            yield from items
            if not cursor:
                return

    def page(
        self,
        *,
        status: Optional[str] = None,
        matter_id: Optional[str] = None,
        cursor: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> Tuple[List[Case], Optional[str]]:
        """One page of cases and the cursor for the next, if there is one."""
        r = self._http.request(
            "GET",
            "/loupe/cases",
            params={"status": status, "matter_id": matter_id, "cursor": cursor, "limit": limit},
        ).json()
        return [build(Case, d) for d in r.get("cases") or []], r.get("next_cursor")

    def get(self, case: str) -> Case:
        return build(Case, self._http.request("GET", f"/loupe/cases/{_cid(case, 'case id')}").json())

    def add_round(
        self,
        case: str,
        files: Sequence[FileInput],
        *,
        replaces: Sequence[Optional[Tuple[int, int]]] = (),
        **options: Any,
    ) -> LoupeCheck:
        """Add documents as the next round. ``replaces`` gives, for each document, the
        ``(round, index)`` it takes the place of, or None for a new one."""
        parts = _parts(files, **options)
        if replaces:
            sent = sum(1 for p in parts if p[0] == "file")
            if len(replaces) != sent:
                raise ValueError(
                    f"replaces has {len(replaces)} entries but the round has {sent} documents: "
                    "give one per document, None for a new one"
                )
            v = [{"round": r[0], "index": r[1]} if r else None for r in replaces]
            parts.append(("replaces", None, "application/json", json.dumps(v).encode()))
        body, ctype = multipart(parts)
        r = self._http.request(
            "POST", f"/loupe/cases/{_cid(case, 'case id')}/rounds", body=body, content_type=ctype
        )
        return LoupeCheck.from_dict(r.json())

    def ask_for_more(
        self,
        case: str,
        asks: Sequence[str],
        *,
        note: Optional[str] = None,
        days: Optional[int] = None,
        send: bool = True,
    ) -> CaseAsk:
        """Ask the applicant for more; with ``send`` we email them a link (online)."""
        if not asks:
            raise ValueError("say what you'd like the applicant to send")
        if days is not None and not 1 <= days <= 7:
            raise ValueError("days is from 1 to 7")
        body = _strip({"asks": list(asks), "note": note, "days": days, "send": send})
        r = self._http.request("POST", f"/loupe/cases/{_cid(case, 'case id')}/requests", json_body=body)
        return build(CaseAsk, r.json())

    def suggestions(self, case: str) -> List[Suggestion]:
        r = self._http.request("GET", f"/loupe/cases/{_cid(case, 'case id')}/suggestions").json()
        return [build(Suggestion, s) for s in r.get("suggestions") or []]

    def review(self, case: str, outcome: str, note: str) -> Case:
        r = self._http.request(
            "POST", f"/loupe/cases/{_cid(case, 'case id')}/review", json_body={"outcome": outcome, "note": note}
        )
        return build(Case, r.json())


def _giver(giver_name: str, giver_email: Optional[str], applicant_name: Optional[str], days: Optional[int]) -> Dict[str, Any]:
    if not giver_name.strip():
        raise ValueError("a giver's link needs the giver's name")
    return _strip(
        {"giver_name": giver_name, "giver_email": giver_email, "applicant_name": applicant_name, "days": days}
    )


class Requests:
    """Upload links to send applicants (online only)."""

    def __init__(self, http: Transport) -> None:
        self._http = http

    def create(
        self,
        applicant_name: str,
        *,
        applicant_email: Optional[str] = None,
        asks: Sequence[str] = (),
        note: Optional[str] = None,
        days: Optional[int] = None,
        introducer: Any = None,
        applicant: Optional[str] = None,
        declared: Any = None,
    ) -> DocumentRequest:
        if not applicant_name.strip():
            raise ValueError("an upload link needs the applicant's name")
        body = _strip(
            {
                "applicant_name": applicant_name,
                "applicant_email": applicant_email,
                "asks": list(asks),
                "note": note,
                "days": days,
                "applicant": applicant,
                "introducer": _introducer(introducer),
                "declared": _declared(declared),
            }
        )
        return build(DocumentRequest, self._http.request("POST", "/loupe/requests", json_body=body).json())

    def list(self, *, limit: Optional[int] = None) -> List[DocumentRequest]:
        r = self._http.request("GET", "/loupe/requests", params={"limit": limit}).json()
        return [build(DocumentRequest, d) for d in r.get("requests") or []]

    def ask_giver(
        self,
        request: str,
        giver_name: str,
        *,
        giver_email: Optional[str] = None,
        applicant_name: Optional[str] = None,
        days: Optional[int] = None,
    ) -> Dict[str, Any]:
        """A link for the person giving part of the deposit, for their statements and gift letter."""
        body = _giver(giver_name, giver_email, applicant_name, days)
        return self._http.request("POST", f"/loupe/requests/{_cid(request, 'request id')}/givers", json_body=body).json()


class Network:
    """The fraud network: matches with other members' checks, challenges, conversations, alerts."""

    def __init__(self, http: Transport) -> None:
        self._http = http

    def _conv(self, conversation: str, rest: str = "") -> str:
        return f"/loupe/network/conversations/{_cid(conversation, 'conversation id')}{rest}"

    def settings(self) -> Dict[str, Any]:
        return self._http.request("GET", "/loupe/network/settings").json()

    def set_mode(self, mode: str, *, contact_name: Optional[str] = None, contact_email: Optional[str] = None) -> Dict[str, Any]:
        """Take part ``off``, ``anonymous`` or ``known``."""
        body = _strip({"mode": mode, "contact_name": contact_name, "contact_email": contact_email})
        return self._http.request("PUT", "/loupe/network/settings", json_body=body).json()

    def matches(self, *, decided: bool = False, limit: Optional[int] = None) -> List[Dict[str, Any]]:
        params = {"decided": True if decided else None, "limit": limit}
        return self._http.request("GET", "/loupe/network/matches", params=params).json().get("matches") or []

    def challenge(self, check: str, mark: str, reason: str, detail: str, *, decide_genuine: bool = False) -> Dict[str, Any]:
        """Tell us a match is wrong: ``genuine``, ``different`` or ``other``, and how you know."""
        body = {"mark": mark, "reason": reason, "detail": detail, "decide_genuine": decide_genuine}
        return self._http.request("POST", f"/loupe/checks/{_cid(check)}/network/challenge", json_body=body).json()

    def answer_challenge(self, challenge: str, check: str, answer: str, reason: str) -> LoupeCheck:
        """``confirmed``, ``genuine`` or ``inconclusive``."""
        body = {"check_id": check, "answer": answer, "reason": reason}
        r = self._http.request(
            "POST", f"/loupe/network/challenges/{_cid(challenge, 'challenge id')}/answer", json_body=body
        )
        return LoupeCheck.from_dict(r.json())

    def conversations(self) -> Dict[str, Any]:
        return self._http.request("GET", "/loupe/network/conversations").json()

    def conversation(self, conversation: str) -> Dict[str, Any]:
        return self._http.request("GET", self._conv(conversation)).json()

    def start_conversation(self, check: str, mark: str, to: str, message: str) -> Dict[str, Any]:
        body = {"check_id": check, "mark": mark, "to": to, "message": message}
        return self._http.request("POST", "/loupe/network/conversations", json_body=body).json()

    def write(self, conversation: str, message: str) -> Dict[str, Any]:
        return self._http.request("POST", self._conv(conversation, "/messages"), json_body={"message": message}).json()

    def share(
        self, conversation: str, basis: str, details: str, *, document: Optional[Tuple[str, int]] = None
    ) -> Dict[str, Any]:
        """Share your case: what it rests on, and optionally a check's document by index."""
        body: Dict[str, Any] = {"basis": basis, "details": details}
        if document:
            body["check_id"], body["index"] = document
        return self._http.request("POST", self._conv(conversation, "/messages"), json_body=body).json()

    def act(self, conversation: str, action: str, reason: Optional[str] = None) -> Dict[str, Any]:
        """``accept``, ``decline``, ``close`` or ``report``."""
        body = _strip({"action": action, "reason": reason})
        return self._http.request("POST", self._conv(conversation, "/action"), json_body=body).json()

    def shared_page(self, conversation: str, message: int, page: int) -> bytes:
        path = self._conv(conversation, f"/messages/{int(message)}/pages/{int(page)}")
        return self._http.request("GET", path, accept="image/png").body

    def alerts(self) -> List[Dict[str, Any]]:
        return self._http.request("GET", "/loupe/network/alerts").json().get("alerts") or []

    def reply_to_alert(self, alert: str, message: str) -> Dict[str, Any]:
        path = f"/loupe/network/alerts/{_cid(alert, 'alert id')}/reply"
        return self._http.request("POST", path, json_body={"message": message}).json()


class LoupeAccount:
    """Settings, policies, a check's documents, Folio, embeds, givers and webhooks (online only)."""

    def __init__(self, http: Transport) -> None:
        self._http = http

    def settings(self) -> Dict[str, Any]:
        return self._http.request("GET", "/loupe/settings").json()

    def save_settings(self, settings: Mapping[str, Any]) -> Dict[str, Any]:
        return self._http.request("PUT", "/loupe/settings", json_body=dict(settings)).json()

    def document_policy(self) -> Dict[str, Any]:
        return self._http.request("GET", "/loupe/document-policy").json()

    def save_document_policy(self, rules: Any) -> Dict[str, Any]:
        return self._http.request("PUT", "/loupe/document-policy", json_body={"rules": rules}).json()

    def policies(self) -> List[Dict[str, Any]]:
        return self._http.request("GET", "/loupe/policies").json().get("policies") or []

    def policy(self, name: str, version: Optional[int] = None) -> Dict[str, Any]:
        path = f"/loupe/policies/{_cid(name, 'policy name')}"
        return self._http.request("GET", path, params={"version": version}).json()

    def save_policy(self, policy: Mapping[str, Any]) -> Dict[str, Any]:
        return self._http.request("POST", "/loupe/policies", json_body=dict(policy)).json()

    def try_rules(self, rules: Any) -> Dict[str, Any]:
        """How rules would have changed your recent checks, without saving them."""
        return self._http.request("POST", "/loupe/rules/try", json_body={"rules": rules}).json()

    def document(self, check: str, index: int) -> bytes:
        return self._http.request("GET", f"/loupe/checks/{_cid(check)}/documents/{int(index)}", accept="*/*").body

    def page(self, check: str, index: int, page: int) -> bytes:
        path = f"/loupe/checks/{_cid(check)}/documents/{int(index)}/pages/{int(page)}"
        return self._http.request("GET", path, accept="image/png").body

    def keep_in_folio(self, check: str, folder: str, *, class_id: Optional[str] = None, name: Optional[str] = None) -> LoupeCheck:
        body = {"folder": folder, "class": class_id, "name": name}
        return LoupeCheck.from_dict(self._http.request("POST", f"/loupe/checks/{_cid(check)}/folio", json_body=body).json())

    def audit_file(self, checks: Sequence[str], folder: str) -> Dict[str, Any]:
        body = {"checks": list(checks), "folder": folder}
        return self._http.request("POST", "/loupe/audit-files", json_body=body).json()

    def embed(self, check: str, origin: str, *, minutes: Optional[int] = None, can_decide: bool = False) -> Dict[str, Any]:
        """A short-lived link that shows the check inside your own system."""
        body = {"origin": origin, "minutes": minutes, "can_decide": can_decide}
        return self._http.request("POST", f"/loupe/checks/{_cid(check)}/embed", json_body=body).json()

    def overview_csv(self, days: Optional[int] = None) -> bytes:
        return self._http.request("GET", "/loupe/overview.csv", params={"days": days}, accept="text/csv").body

    def ask(self, check: str, question: str) -> str:
        """A question about a check's sums, answered from its documents."""
        r = self._http.request("POST", f"/loupe/checks/{_cid(check)}/ask", json_body={"question": question})
        return r.json().get("answer") or ""

    def ask_giver(
        self,
        check: str,
        giver_name: str,
        *,
        giver_email: Optional[str] = None,
        applicant_name: Optional[str] = None,
        days: Optional[int] = None,
    ) -> Dict[str, Any]:
        """A link for the person giving part of the deposit; what they send joins this check."""
        body = _giver(giver_name, giver_email, applicant_name, days)
        return self._http.request("POST", f"/loupe/checks/{_cid(check)}/givers", json_body=body).json()

    def personal_data(self, check: str, person: Optional[str] = None) -> bytes:
        """What a check holds about the ``applicant`` or the ``giver``, as a zip."""
        path = f"/loupe/checks/{_cid(check)}/personal-data"
        return self._http.request("GET", path, params={"for": person}, accept="application/zip").body


class _OnlineOnly:
    def __init__(self, what: str) -> None:
        self._what = what

    def __getattr__(self, name: str) -> Any:
        raise errors.NotSupportedError(self._what)


class Loupe:
    """Loupe, online or offline: the same calls either way."""

    def __init__(
        self,
        *,
        http: Optional[Transport] = None,
        local: Optional[Transport] = None,
        binary: Optional[str] = None,
        licence: Optional[str] = None,
        temp_dir: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> None:
        self._http = http
        api = http or local
        assert api is not None
        self.binary = binary
        self._licence = licence
        self._temp_dir = temp_dir
        self._timeout = timeout
        self.checks = LoupeChecks(api)
        self.cases = Cases(api)
        if http:
            self.requests: Union[Requests, Any] = Requests(http)
            self.account: Union[LoupeAccount, Any] = LoupeAccount(http)
            self.network: Union[Network, Any] = Network(http)
        else:
            self.requests = _OnlineOnly(
                "upload links are pages we host, so they're online only: ask for the documents yourself and check them with check()"
            )
            self.account = _OnlineOnly(
                "Loupe's settings and policies live in your Unforged account, so they're online only"
            )
            self.network = _OnlineOnly("the fraud network is shared between members online, so it's online only")

    @property
    def online(self) -> bool:
        return self._http is not None

    def check(
        self,
        files: Union[FileInput, Sequence[FileInput]],
        *,
        policy: Optional[Policy] = None,
        loupe_version: Optional[str] = None,
        lookups: bool = False,
        timeout: Optional[float] = None,
        applicant: Optional[str] = None,
        introducer: Any = None,
        declared: Union[Declared, Mapping[str, Any], None] = None,
        idempotency_key: Optional[str] = None,
    ) -> LoupeReport:
        """Check documents sent together and wait for what the check found."""
        items = [files] if _files.is_one(files) else list(files)
        if not items:
            raise ValueError("there are no documents to check")
        if self._http is None:
            return self._check_offline(items, policy, loupe_version, lookups, timeout)
        created = self.checks.create(
            items,
            idempotency_key=idempotency_key,
            policy=policy,
            loupe_version=loupe_version,
            applicant=applicant,
            introducer=introducer,
            declared=declared,
        )
        done = self.checks.wait(created.id, timeout or DEFAULT_WAIT)
        if done.status == "failed":
            raise errors.CheckFailedError("failed", done.error or "the documents couldn't be checked", job_id=done.id)
        if done.result is None:
            raise errors.APIError(f"check {done.id} finished without a result")
        return LoupeReport(result=done.result, check_id=done.id)

    def _check_offline(
        self, items: List[FileInput], policy: Optional[Policy], version: Optional[str], lookups: bool, timeout: Optional[float]
    ) -> LoupeReport:
        if version:
            raise errors.NotSupportedError("offline, checks use the version of unforged-loupe you run")
        licence_file, licence_text = _licence(self._licence)
        with private_dir(self._temp_dir) as tmp:
            args: List[str] = []
            env = None
            if licence_file:
                args += ["--license-file", licence_file]
            elif licence_text:
                env = {**os.environ, "UNFORGED_LICENSE": licence_text}
            args.append("check")
            for i, f in enumerate(items):
                path = _files.local_path(f)
                if _files.is_url(f):
                    raise errors.NotSupportedError("offline checks read local files only; download the file first")
                if path is None:
                    name, data = _files.read(f)
                    d = os.path.join(tmp, str(i + 1))
                    os.mkdir(d, 0o700)
                    path = os.path.join(d, (name or f"document-{i + 1}{_files.extension(data)}").replace("/", "-"))
                    with open(path, "wb") as fh:
                        fh.write(data)
                args.append(path)
            if policy is not None:
                if isinstance(policy, Mapping):
                    p = os.path.join(tmp, "policy.json")
                    with open(p, "w") as fh:
                        json.dump(dict(policy), fh)
                elif isinstance(policy, str) and not os.path.isfile(policy):
                    raise ValueError("offline, the policy is a JSON file or value; saved policies live in your Unforged account")
                else:
                    p = os.fspath(policy)
                args += ["--policy", p]
            if lookups:
                args.append("--lookups")
            out, stderr = run_binary(
                find_binary(self.binary, env="UNFORGED_LOUPE_BINARY", name=LOUPE_BINARY, option="loupe_binary"),
                LOUPE_BINARY,
                args,
                env=env,
                timeout=timeout or self._timeout,
            )
        notices = [line for line in stderr.splitlines() if line.strip()]
        for line in notices:
            warnings.warn(line, LicenceNotice, stacklevel=3)
        try:
            v = json.loads(out)
        except ValueError:
            raise errors.OfflineError("the offline binary's answer wasn't JSON") from None
        return LoupeReport(
            result=LoupeResult.from_dict(v),
            licensed_to=v.get("licensed_to"),
            trial=bool(v.get("trial")),
            text_read=bool(v.get("text_read")),
            register_lookups=bool(v.get("register_lookups")),
            notices=notices,
        )

    def review(self, check: str, outcome: str, note: str) -> LoupeCheck:
        """Record what your team decided. Offline, through your local API."""
        return self.checks.review(check, outcome, note)

    def summary(self, check: str) -> Optional[Summary]:
        """A short write-up for the person deciding, or None when summaries are off."""
        api = self.checks._http
        s = api.request("POST", f"/loupe/checks/{_cid(check)}/summary").json().get("summary")
        return build(Summary, s) if isinstance(s, Mapping) else None

    def introducers(self, days: Optional[int] = None) -> Introducers:
        """How each broker's documents compare (online only)."""
        if not self._http:
            raise errors.NotSupportedError("introducer figures come from all your checks online, so they're online only")
        return build(Introducers, self._http.request("GET", "/loupe/introducers", params={"days": days}).json())

    def overview(self, days: Optional[int] = None) -> Overview:
        """Your checks by kind, issuer, channel and introducer (online only)."""
        if not self._http:
            raise errors.NotSupportedError("the overview comes from all your checks online, so it's online only")
        return build(Overview, self._http.request("GET", "/loupe/overview", params={"days": days}).json())

    def licence(self) -> Licence:
        """Who this offline copy is licensed to, and until when (offline only)."""
        if self._http:
            raise errors.NotSupportedError("licence is for the offline binary")
        licence_file, licence_text = _licence(self._licence)
        args: List[str] = []
        env = None
        if licence_file:
            args += ["--license-file", licence_file]
        elif licence_text:
            env = {**os.environ, "UNFORGED_LICENSE": licence_text}
        out, _ = run_binary(
            find_binary(self.binary, env="UNFORGED_LOUPE_BINARY", name=LOUPE_BINARY, option="loupe_binary"),
            LOUPE_BINARY,
            [*args, "licence", "--json"],
            env=env,
            timeout=self._timeout,
        )
        return licence_from(json.loads(out))
