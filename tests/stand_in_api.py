from __future__ import annotations

import email.parser
import email.policy
import hashlib
import json
import re
import threading
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlsplit

PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x00\x00\x00\x00:~\x9bU"
    b"\x00\x00\x00\nIDATx\x9cc\xf8\x0f\x00\x01\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class State:
    def __init__(self) -> None:
        self.subjects: Dict[str, Dict[str, Any]] = {}
        self.jobs: Dict[str, Dict[str, Any]] = {}
        self.check_files: Dict[Tuple[str, int], Tuple[str, bytes]] = {}
        self.folio = Folio(self)
        self.admin = Admin()
        self.loupe = LoupeStandIn()
        self.lock = threading.Lock()


def _decision(name: str) -> Tuple[str, float]:
    n = name.lower()
    if "forged" in n:
        return "FAILED", 0.08
    if "blank" in n or "unsigned" in n:
        return "NO_SIGNATURE", 0.0
    if "hurried" in n or "flag" in n:
        return "FLAG", 0.71
    return "APPROVE", 0.94


def _result(state: State, job: str, index: int, item: Dict[str, Any], names: Dict[str, str]) -> Dict[str, Any]:
    if item.get("kind") == "signer_match":
        people = [p["label"] for p in item.get("people", [])]
        return {
            "id": f"ver_{uuid.uuid4().hex[:12]}", "item_index": index, "kind": "signer_match",
            "file": None, "subject_reference": None, "reference": item.get("reference"),
            "process": item.get("process"), "metadata": item.get("metadata"), "status": "completed",
            "error": None, "decision": None, "input_type": None, "pages": None, "notes": [],
            "signatures": [], "anchor_probability": None,
            "signer_match": {
                "status": "checked",
                "people": [{"label": p, "signed": [{"document": 0, "page": 1, "match_probability": 0.93}]} for p in people],
                "unmatched": [], "ambiguous": [],
                "documents": [{"document": i, "signatures": 1} for i, _ in enumerate(item.get("documents", []))],
            },
            "versions": {"model": "nib-2.5", "policy": None, "api_version": "2026-10-05"},
            "input_hashes": None, "timings_ms": {"total": 900},
        }
    f = item.get("file")
    shown = f["url"] if isinstance(f, dict) else names.get(f, f)
    subject = item.get("subject_reference")
    refs: List[str] = []
    if subject:
        if subject not in state.subjects:
            return _failed(index, item, "no_usable_references",
                           "no usable references: the subject has no enrolled references and the item names none")
        refs = [r["ref"] for r in state.subjects[subject]["references"]]
    refs += [r["url"] if isinstance(r, dict) else names.get(r, r) for r in item.get("references", [])]
    decision, p = _decision(str(shown))
    sigs = [] if decision == "NO_SIGNATURE" else [{
        "index": 0, "page": int((item.get("target") or {}).get("page", 1)),
        "bbox": (item.get("target") or {}).get("bbox", [412, 1880, 498, 160]),
        "located_by": "target" if item.get("target") else "detector",
        "quality": {"ok": True, "effective_dpi": 300, "sharpness": 0.8, "contrast": 0.9, "issues": []},
        "match_probability": p, "band": [max(0, p - 0.04), min(1, p + 0.03)],
        "reference_count": len(refs),
        "per_reference": [{"ref": r, "probability": round(p - i / 100, 2)} for i, r in enumerate(refs)],
        "flags": ["unsteady_strokes"] if decision == "FLAG" else [],
        "decision": decision,
        "reasons": {"APPROVE": ["closely matches the references"],
                    "FLAG": ["the strokes are less steady than the references"],
                    "FAILED": ["the letter shapes differ from the references"]}[decision],
        "best_match": True,
    }]
    return {
        "id": f"ver_{uuid.uuid4().hex[:12]}", "item_index": index, "kind": "check", "file": shown,
        "subject_reference": subject, "reference": item.get("reference"), "process": item.get("process"),
        "metadata": item.get("metadata"), "status": "completed", "error": None, "decision": decision,
        "input_type": "scan", "pages": 1, "notes": [], "signatures": sigs, "anchor_probability": None,
        "signer_match": None,
        "versions": {"model": "nib-2.5", "policy": "default@1", "api_version": "2026-10-05"},
        "input_hashes": None, "timings_ms": {"total": 640},
    }


def _failed(index: int, item: Dict[str, Any], kind: str, detail: str) -> Dict[str, Any]:
    return {
        "id": f"ver_{uuid.uuid4().hex[:12]}", "item_index": index, "kind": "check", "file": None,
        "subject_reference": item.get("subject_reference"), "reference": item.get("reference"),
        "process": item.get("process"), "metadata": item.get("metadata"), "status": "failed",
        "error": {"type": kind, "detail": detail}, "decision": None, "input_type": None, "pages": None,
        "notes": [], "signatures": [], "anchor_probability": None, "signer_match": None,
        "versions": {"model": "nib-2.5", "policy": None, "api_version": "2026-10-05"},
        "input_hashes": None, "timings_ms": {"total": 0},
    }


def make_handler(state: State) -> type:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:
            pass

        def send(self, status: int, payload: Any = None, headers: Optional[Dict[str, str]] = None,
                 ctype: Optional[str] = None) -> None:
            if isinstance(payload, bytes):
                data, ctype = payload, ctype or "image/png"
            else:
                data = b"" if payload is None else json.dumps(payload).encode()
                ctype = "application/problem+json" if status >= 400 else "application/json"
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Request-Id", "req_" + uuid.uuid4().hex[:12])
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def problem(self, status: int, code: str, detail: str) -> None:
            self.send(status, {"type": f"https://unforged.sh/problems/{code}", "title": code,
                               "status": status, "detail": detail, "code": code})

        def body(self) -> bytes:
            if not hasattr(self, "_raw"):
                n = int(self.headers.get("Content-Length") or 0)
                self._raw = self.rfile.read(n) if n else b""
            return self._raw

        def parts(self, raw: bytes) -> Dict[str, Tuple[Optional[str], bytes]]:
            msg = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(
                b"Content-Type: " + self.headers["Content-Type"].encode() + b"\r\n\r\n" + raw)
            return {p.get_param("name", header="content-disposition"): (p.get_filename(), p.get_payload(decode=True))
                    for p in msg.iter_parts()}

        def part_list(self, raw: bytes) -> List[Tuple[str, Optional[str], bytes]]:
            msg = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(
                b"Content-Type: " + self.headers["Content-Type"].encode() + b"\r\n\r\n" + raw)
            return [(p.get_param("name", header="content-disposition"), p.get_filename(), p.get_payload(decode=True))
                    for p in msg.iter_parts()]

        def route(self) -> None:
            if self.headers.get("Authorization", "") in ("", "Bearer "):
                return self.problem(401, "unauthorized", "send your API key as a bearer token")
            u = urlsplit(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            m, p = self.command, u.path
            with state.lock:
                a = state.admin.handle(m, p, q, {k.lower(): v for k, v in self.headers.items()}, self.body())
                if a is not None:
                    return self.send(a.status, a.payload, a.headers, a.ctype)
                if p.startswith("/loupe/"):
                    raw = self.body()
                    multi = "multipart" in self.headers.get("Content-Type", "")
                    a = state.loupe.handle(m, p, q, b"" if multi else raw, self.part_list(raw) if multi else [])
                    return self.send(a.status, a.payload, a.headers, a.ctype)
                if p.startswith("/folio/"):
                    a = state.folio.handle(m, p, q, {k.lower(): v for k, v in self.headers.items()}, self.body())
                    return self.send(a.status, a.payload, a.headers, a.ctype)
                if m == "POST" and p == "/nib/checks":
                    return self.create_check()
                if m == "GET" and p == "/nib/checks":
                    return self.list_checks(q)
                if mm := re.fullmatch(r"/nib/checks/([^/]+)", p):
                    job = state.jobs.get(mm[1])
                    if not job:
                        return self.problem(404, "not_found", "job not found")
                    return self.send(200, job)
                if re.fullmatch(r"/nib/checks/[^/]+/items/\d+(/specimens/\d+)?/image", p):
                    return self.send(200, PNG)
                if mm := re.fullmatch(r"/nib/checks/([^/]+)/items/(\d+)/confirm", p):
                    return self.send(200, {"job_id": mm[1], "item_index": int(mm[2]),
                                           "confirmed_by": "api_key:key_test", "confirmed_at": now(),
                                           "learning": "queued"})
                if m == "GET" and p == "/nib/subjects":
                    pre = q.get("q", "")
                    return self.send(200, {"subjects": [
                        {"subject_reference": k, "created_at": v["created_at"], "last_checked_at": None,
                         "references": {"total": len(v["references"]), "anchors": len(v["references"]), "learned": 0}}
                        for k, v in sorted(state.subjects.items()) if k.startswith(pre)], "next_cursor": None})
                if mm := re.fullmatch(r"/nib/subjects/([^/]+)/references", p):
                    return self.enrol(mm[1])
                if mm := re.fullmatch(r"/nib/subjects/([^/]+)/references/unlearn", p):
                    return self.send(200, {"subject_reference": mm[1], "unlearned": []})
                if mm := re.fullmatch(r"/nib/subjects/([^/]+)/references/([^/]+)(/image)?", p):
                    s = state.subjects.get(mm[1])
                    refs = [r for r in (s or {}).get("references", []) if r["ref_id"] == mm[2]]
                    if not refs:
                        return self.problem(404, "not_found", "reference not found")
                    if mm[3]:
                        return self.send(200, PNG)
                    s["references"] = [r for r in s["references"] if r["ref_id"] != mm[2]]  # type: ignore[index]
                    return self.send(204)
                if mm := re.fullmatch(r"/nib/subjects/([^/]+)", p):
                    s = state.subjects.get(mm[1])
                    if not s:
                        return self.problem(404, "not_found", "subject not found")
                    if m == "DELETE":
                        del state.subjects[mm[1]]
                        return self.send(204)
                    return self.send(200, {"subject_reference": mm[1], **s,
                                           "checks": {"recent": [], "total": 0, "next": ""}})
                if p == "/nib/usage":
                    n = sum(len(j["results"]) for j in state.jobs.values())
                    return self.send(200, {
                        "period_start": "2026-10-01T00:00:00Z", "period_end": "2026-11-01T00:00:00Z",
                        "checks": n, "billable_checks": n, "decisions": {},
                        "not_charged": {"UNREADABLE": 0, "NO_SIGNATURE": 0, "errors": 0},
                        "unit_price": "0.50", "estimated_charge": f"{n * 0.5:.2f}", "currency": "gbp",
                        "daily": [], "billing": {"mode": "invoice", "status": "active"}})
            return self.problem(404, "not_found", f"no route {m} {p}")

        def create_check(self) -> None:
            raw = self.body()
            if self.headers.get("Content-Type", "").startswith("multipart/"):
                parts = self.parts(raw)
                req = json.loads(parts.pop("request")[1])
                names = {k: (v[0] or k) for k, v in parts.items()}
                files = {k: v[1] for k, v in parts.items()}
            else:
                req, names, files = json.loads(raw), {}, {}
            job = req.get("job_id") or self.headers.get("Idempotency-Key") or uuid.uuid4().hex
            results = [_result(state, job, i, it, names) for i, it in enumerate(req["items"])]
            for i, it in enumerate(req["items"]):
                f = it.get("file")
                if isinstance(f, str) and f in files:
                    state.check_files[(job, i)] = (names[f], files[f])
                elif isinstance(f, dict):
                    state.check_files[(job, i)] = (f["url"].rsplit("/", 1)[-1], b"%PDF stand-in")
            counts: Dict[str, int] = {}
            for r in results:
                if r["decision"]:
                    counts[r["decision"]] = counts.get(r["decision"], 0) + 1
            state.jobs[job] = {
                "job_id": job, "status": "completed", "source": "api", "items": len(results),
                "created_at": now(), "started_at": now(), "completed_at": now(),
                "status_url": f"/nib/checks/{job}", "summary": None, "results": results,
                "next_cursor": None, "counts": counts,
            }
            queued = len(results) > 1 or any(it.get("kind") == "signer_match" for it in req["items"])
            if queued:
                return self.send(202, {"job_id": job, "status_url": f"/nib/checks/{job}"},
                                 {"Location": f"/nib/checks/{job}"})
            return self.send(200, results[0])

        def list_checks(self, q: Dict[str, str]) -> None:
            view = q.get("view", "jobs")
            jobs = sorted(state.jobs.values(), key=lambda j: j["created_at"], reverse=True)
            if view == "jobs":
                return self.send(200, {"jobs": [
                    {"job_id": j["job_id"], "source": "api", "status": j["status"], "total": j["items"],
                     "counts": j["counts"], "created_at": j["created_at"], "completed_at": j["completed_at"]}
                    for j in jobs], "next_cursor": None})
            items = []
            for j in jobs:
                for r in j["results"]:
                    if r["kind"] != "check":
                        continue
                    if q.get("decision") and r["decision"] not in q["decision"].split(","):
                        continue
                    if q.get("subject_reference") and r["subject_reference"] != q["subject_reference"]:
                        continue
                    best = r["signatures"][0]["match_probability"] if r["signatures"] else None
                    items.append({"job_id": j["job_id"], "index": r["item_index"], "reference": r["reference"],
                                  "process": r["process"], "subject_reference": r["subject_reference"],
                                  "file": r["file"], "input_type": r["input_type"], "decision": r["decision"],
                                  "match_probability": best, "created_at": j["created_at"]})
            if view == "summary":
                counts: Dict[str, int] = {}
                for it in items:
                    counts[it["decision"] or "ERROR"] = counts.get(it["decision"] or "ERROR", 0) + 1
                return self.send(200, {"total": len(items), "counts": counts})
            return self.send(200, {"items": items, "next_cursor": None})

        def enrol(self, subject: str) -> None:
            raw = self.body()
            out = []
            if self.headers.get("Content-Type", "").startswith("multipart/"):
                parts = self.parts(raw)
                sources = {k[7:]: v[1].decode() for k, v in parts.items() if k.startswith("source.")}
                entries = [(k, sources.get(k, "unverified")) for k in parts if not k.startswith("source.")]
            else:
                entries = [(r["ref_id"], r.get("source", "unverified")) for r in json.loads(raw)["references"]]
            s = state.subjects.setdefault(subject, {"created_at": now(), "references": []})
            for ref_id, source in entries:
                ref = f"ref_{uuid.uuid4().hex[:12]}"
                s["references"] = [r for r in s["references"] if r["ref_id"] != ref_id]
                s["references"].append({
                    "ref_id": ref_id, "ref": ref, "source": source, "anchor": True, "learned_from": None,
                    "confirmed_by": None, "content_hash": None, "quality": {"ok": True},
                    "versions": {"model": "nib-2.5"}, "created_at": now(), "unlearned_at": None})
                out.append({"ref_id": ref_id, "source": source, "status": "enrolled", "ref": ref})
            return self.send(200, {"subject_reference": subject, "references": out})

        do_GET = do_POST = do_PUT = do_DELETE = route

    return Handler


DAY_MS = 24 * 3600 * 1000
FOLIO_EVENTS = ["folio.record.filed", "folio.hold.applied", "folio.hold.released", "folio.record.disposed",
                "folio.integrity.alert"]
HEAD_KEY = {"key_id": "stand-in-1", "public_key": "-----BEGIN PUBLIC KEY-----\nstand-in\n-----END PUBLIC KEY-----\n",
            "region": "stand-in"}


def now_ms() -> int:
    return int(time.time() * 1000)


def _today() -> date:
    return datetime.now(timezone.utc).date()


def _add(d: date, period: Dict[str, Any]) -> Optional[date]:
    unit, n = period.get("unit"), int(period.get("n") or 0)
    if unit == "no_end":
        return None
    if unit == "days":
        return d + timedelta(days=n)
    months = n * 12 if unit == "years" else n
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    day = min(d.day, [31, 29 if year % 4 == 0 and (year % 100 or year % 400 == 0) else 28,
                      31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1])
    return date(year, month, day)


def _days(period: Dict[str, Any]) -> float:
    unit, n = period.get("unit"), int(period.get("n") or 0)
    return float("inf") if unit == "no_end" else n * {"days": 1, "months": 30.4, "years": 365.25}[str(unit)]


class Answer(Exception):
    def __init__(self, status: int, payload: Any = None, headers: Optional[Dict[str, str]] = None,
                 ctype: Optional[str] = None) -> None:
        super().__init__(status)
        self.status, self.payload, self.headers, self.ctype = status, payload, headers or {}, ctype


def _problem(status: int, code: str, detail: str) -> Answer:
    return Answer(status, {"type": f"https://unforged.sh/problems/{code}", "title": code,
                           "status": status, "detail": detail, "code": code})


class Folio:
    def __init__(self, state: "State") -> None:
        self.state = state
        self.records: Dict[str, Dict[str, Any]] = {}
        self.content: Dict[str, bytes] = {}
        self.folders: Dict[str, Dict[str, Any]] = {}
        self.classes: Dict[str, List[Dict[str, Any]]] = {"standard": [{
            "id": "standard", "name": "Standard", "description": "Kept for seven years.",
            "period": {"unit": "years", "n": 7}, "start": "filing", "lock": "retained",
            "profile": "reference", "end_action": {"action": "ask_first"}, "version": 1}]}
        self.holds: Dict[str, Dict[str, Any]] = {}
        self.approvals: Dict[str, Dict[str, Any]] = {}
        self.reasons: Dict[str, Dict[str, Any]] = {}
        self.filings: Dict[str, Dict[str, Any]] = {}
        self.pending: Dict[str, Tuple[Dict[str, Any], bytes]] = {}
        self.ledger: List[Dict[str, Any]] = []
        self.replays: Dict[Tuple[str, str, str], Answer] = {}
        self.webhooks: Dict[str, Dict[str, Any]] = {}
        self.n = 0


    def new_id(self, prefix: str) -> str:
        self.n += 1
        return f"{prefix}_{self.n:06d}{uuid.uuid4().hex[:8]}"

    def log(self, actor: str, action: str, target: str, reason: Optional[Dict[str, Any]] = None,
            detail: Any = None) -> int:
        prev = self.ledger[-1]["hash"] if self.ledger else "0" * 64
        e = {"seq": len(self.ledger) + 1, "at_ms": now_ms(), "actor": actor, "action": action,
             "target": target, "reason_id": (reason or {}).get("id"),
             "reason_code": (reason or {}).get("code"), "reason_text": (reason or {}).get("text"),
             "via": "api", "rule": "", "prev": prev, "request_id": None,
             "head": None, "detail": detail}
        e["hash"] = hashlib.sha256((prev + json.dumps(e, sort_keys=True)).encode()).hexdigest()
        self.ledger.append(e)
        return int(e["seq"])

    def cls(self, class_id: Optional[str]) -> Dict[str, Any]:
        versions = self.classes.get(class_id or "standard")
        if not versions:
            raise _problem(400, "invalid_request", f"there's no retention class called {class_id!r}")
        return versions[-1]

    def end_date(self, c: Dict[str, Any], filed: date, original: Optional[str]) -> Optional[date]:
        base = filed
        if c["start"] in ("event", "supplied") and original:
            base = date.fromisoformat(original)
        return _add(base, c["period"])

    def filed(self) -> List[Dict[str, Any]]:
        return [r for r in self.records.values() if r["state"] == "filed"]

    def holds_on(self, rec: Dict[str, Any]) -> List[Dict[str, Any]]:
        out = []
        for h in self.holds.values():
            if h["released_at_ms"] is not None:
                continue
            kind, value = h["scope"]["kind"], h["scope"]["value"]
            if (kind == "record" and rec["id"] == value
                    or kind == "folder" and (rec["folder"] == value or rec["folder"].startswith(value + "/"))
                    or kind == "matter" and rec.get("matter") == value
                    or kind == "subject" and rec.get("subject") == value):
                out.append(h)
        return out

    def protected(self, folder: str) -> bool:
        return "confidential" in folder or any(
            f["protected"] and (folder == p or folder.startswith(p + "/")) for p, f in self.folders.items())

    def make_folder(self, path: str, actor: str, matter: Optional[str] = None, subject: Optional[str] = None) -> None:
        parts = [p for p in path.split("/") if p]
        for i in range(1, len(parts) + 1):
            p = "/".join(parts[:i])
            if p not in self.folders:
                self.folders[p] = {"path": p, "matter": matter if i == len(parts) else None,
                                   "subject": subject if i == len(parts) else None,
                                   "protected": False, "created_at_ms": now_ms()}
                self.log(actor, "folder.created", p)

    @staticmethod
    def summary(r: Dict[str, Any]) -> Dict[str, Any]:
        return {k: r[k] for k in ("id", "folder", "name", "size", "class_id", "lock", "earliest_delete",
                                  "filed_at_ms")} | {"archived": False}

    def record(self, rid: str) -> Dict[str, Any]:
        r = self.records.get(rid)
        if not r or r["state"] != "filed":
            raise _problem(404, "not_found", "record not found")
        return r

    def approval(self, actor: str, action: str, target: Any, why: Dict[str, Any]) -> Dict[str, Any]:
        a = {"id": self.new_id("apr"), "action": action, "target": target, "requested_by": actor,
             "request_code": why["code"], "request_text": why.get("text"), "requested_at_ms": now_ms(),
             "expires_at_ms": now_ms() + 7 * DAY_MS, "state": "pending", "approved_by": None,
             "result": None, "decided_at_ms": None}
        self.approvals[a["id"]] = a
        self.log(actor, "approval.requested", a["id"], {"code": why["code"], "text": why.get("text")},
                 {"action": action})
        return a


    def file(self, actor: str, q: Dict[str, Any], data: bytes, attachments: Optional[List[Any]] = None,
             verdict: Optional[str] = None) -> Dict[str, Any]:
        name, folder = (q.get("name") or "").strip(), (q.get("folder") or "").strip("/")
        if not name or "/" in name:
            raise _problem(400, "invalid_request", "name is required, without a '/'")
        if (q.get("source_ref") or q.get("original_date")) and not q.get("source_system"):
            raise _problem(400, "invalid_request", "source_ref and original_date need source_system")
        sha = hashlib.sha256(data).hexdigest()
        for r in self.filed():
            if r["folder"] == folder and r["name"] == name:
                if r["sha256"] == sha:
                    return dict(r["receipt"])
                raise _problem(409, "conflict", f"{folder}/{name} already holds a different document")
        c = self.cls(q.get("class"))
        self.make_folder(folder, actor)
        f = self.folders.get(folder, {})
        rid = self.new_id("rec")
        end = self.end_date(c, _today(), q.get("original_date"))
        rec = {"id": rid, "folder": folder, "name": name, "size": len(data), "sha256": sha,
               "class_id": c["id"], "class_version": c["version"], "lock": c["lock"],
               "earliest_delete": end.isoformat() if end else None, "state": "filed",
               "matter": q.get("matter") or f.get("matter"), "subject": q.get("subject") or f.get("subject"),
               "metadata": None, "filed_by": actor, "filed_at_ms": now_ms(),
               "attachments": attachments or [], "nib_verdict": verdict or "no verdict recorded",
               "original_date": q.get("original_date"), "storage": {
                   "tier": c["profile"], "storage_class": "standard", "readable_now": True,
                   "archived": False, "pin_id": None, "restore": None}}
        seq = self.log(actor, "record.imported" if q.get("source_system") else "record.filed", rid)
        rec["receipt"] = {"v": 1, "record_id": rid, "sha256": sha, "sha512": hashlib.sha512(data).hexdigest(),
                          "size": len(data), "ingest_at_ms": rec["filed_at_ms"], "class_id": c["id"],
                          "class_version": c["version"], "lock": c["lock"],
                          "earliest_delete": rec["earliest_delete"], "ledger_seq": seq}
        self.records[rid] = rec
        self.content[rid] = data
        return dict(rec["receipt"])

    def dispose(self, actor: str, rec: Dict[str, Any], why: str) -> None:
        rec["state"] = "disposed"
        self.content.pop(rec["id"], None)
        self.log(actor, "record.disposed", rec["id"], None, {"why": why})


    def view_reason(self, actor: str, rec: Dict[str, Any], h: Dict[str, str]) -> Optional[Dict[str, Any]]:
        rid = h.get("unforged-reason-id")
        if rid:
            r = self.reasons.get(rid)
            if not r or r["expires_at_ms"] < now_ms() or r["actor"] != actor:
                raise _problem(428, "reason_required", "that reason has ended; open a new one")
            kind, value = r["context"]["kind"], r["context"]["value"]
            covers = (kind == "folder" and (rec["folder"] == value or rec["folder"].startswith(str(value) + "/"))
                      or kind == "matter" and rec.get("matter") == value
                      or kind == "subject" and rec.get("subject") == value
                      or kind == "records" and rec["id"] in value)
            if not covers:
                raise _problem(428, "reason_required", "that reason doesn't cover this record")
            return r
        code = (h.get("unforged-reason-code") or "").strip()
        if code:
            r = {"id": self.new_id("rsn"), "code": code, "text": h.get("unforged-reason") or None,
                 "matter": None, "context": {"kind": "records", "value": [rec["id"]]}, "actor": actor,
                 "opened_at_ms": now_ms(), "expires_at_ms": now_ms() + 60_000}
            self.reasons[r["id"]] = r
            self.log(actor, "reason.opened", rec["id"], r)
            return r
        if self.protected(rec["folder"]):
            raise _problem(428, "reason_required",
                           "this record is in a protected folder, so opening it needs a reason")
        return None


    def handle(self, m: str, p: str, q: Dict[str, str], h: Dict[str, str], raw: bytes) -> Answer:
        actor = "api_key:key_" + hashlib.sha256(h.get("authorization", "").encode()).hexdigest()[:12]
        key = (actor, m + p, h.get("idempotency-key", ""))
        if m == "POST" and key in self.replays:
            return self.replays[key]
        try:
            a = self.route(m, p, q, h, raw, actor)
        except Answer as e:
            a = e
        if m == "POST" and a.status < 300 and h.get("idempotency-key"):
            self.replays[key] = a
        return a

    def body(self, raw: bytes) -> Dict[str, Any]:
        try:
            b = json.loads(raw or b"{}")
        except ValueError:
            raise _problem(400, "invalid_request", "the body isn't JSON") from None
        if not isinstance(b, dict):
            raise _problem(400, "invalid_request", "the body must be a JSON object")
        return b

    def why(self, b: Dict[str, Any], code: str = "code", text: str = "text") -> Dict[str, Any]:
        if not b.get(code):
            raise _problem(400, "invalid_request", f"{code} is required")
        return {"code": b[code], "text": b.get(text)}

    def route(self, m: str, p: str, q: Dict[str, str], h: Dict[str, str], raw: bytes, actor: str) -> Answer:
        if m == "POST" and p == "/folio/records":
            return Answer(201, self.file(actor, q, raw))
        if m == "GET" and p == "/folio/records":
            folder, rec = q.get("folder", "").strip("/"), q.get("recursive") == "true"
            limit = int(q.get("limit", 50))
            rows = sorted((r for r in self.filed() if r["folder"] == folder
                           or rec and (not folder or r["folder"].startswith(folder + "/"))), key=lambda r: r["id"])
            if q.get("after"):
                rows = [r for r in rows if r["id"] > q["after"]]
            page = rows[:limit]
            self.log(actor, "records.listed", folder, None, {"shown": [r["id"] for r in page]})
            nxt = page[-1]["id"] if len(page) == limit and len(rows) > limit else None
            return Answer(200, {"records": [self.summary(r) for r in page], "next_after": nxt})
        if m == "POST" and p == "/folio/records/from-check":
            return self.from_check(actor, self.body(raw))
        if mm := re.fullmatch(r"/folio/records/([^/]+)(/[a-z-]+)?", p):
            return self.record_route(m, mm[1], mm[2] or "", q, h, raw, actor)
        if m == "POST" and p == "/folio/filings":
            data_q = dict(q)
            if not (data_q.get("name") or "").strip():
                raise _problem(400, "invalid_request", "name is required")
            fid = self.new_id("fil")
            f = {"id": fid, "state": "queued", "folder": data_q.get("folder", ""), "name": data_q["name"],
                 "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest(), "record_id": None,
                 "error": None, "created_at_ms": now_ms(), "finished_at_ms": None, "_actor": actor}
            self.filings[fid] = f
            self.pending[fid] = (data_q, raw)
            return Answer(202, {k: v for k, v in f.items() if not k.startswith("_")})
        if mm := re.fullmatch(r"/folio/filings/([^/]+)", p):
            f = self.filings.get(mm[1])
            if not f or f["_actor"] != actor:
                raise _problem(404, "not_found", "filing not found")
            if f["state"] == "queued" and mm[1] in self.pending:
                data_q, data = self.pending.pop(mm[1])
                try:
                    f["record_id"] = self.file(actor, data_q, data)["record_id"]
                    f["state"] = "filed"
                except Answer as e:
                    f["state"], f["error"] = "refused", e.payload["detail"]
                f["finished_at_ms"] = now_ms()
            return Answer(200, {k: v for k, v in f.items() if not k.startswith("_")})
        if m == "POST" and p == "/folio/reasons":
            b = self.body(raw)
            why = self.why(b)
            ctx = b.get("context") or {}
            if ctx.get("kind") not in ("folder", "matter", "subject", "records") or not ctx.get("value"):
                raise _problem(400, "invalid_request", "context needs a kind and a value")
            secs = min(int(b.get("seconds") or 600), 1200)
            r = {"id": self.new_id("rsn"), **why, "matter": b.get("matter"), "context": ctx, "actor": actor,
                 "opened_at_ms": now_ms(), "expires_at_ms": now_ms() + secs * 1000}
            self.reasons[r["id"]] = r
            self.log(actor, "reason.opened", str(ctx.get("value")), r)
            return Answer(201, r)
        if m == "DELETE" and (mm := re.fullmatch(r"/folio/reasons/([^/]+)", p)):
            if self.reasons.pop(mm[1], None):
                self.log(actor, "reason.ended", mm[1])
            return Answer(204)
        if p == "/folio/attention":
            today = _today()
            due = [r for r in self.filed() if r["earliest_delete"] and not self.holds_on(r)]
            left = [(date.fromisoformat(r["earliest_delete"]) - today).days for r in due]
            pending = [a for a in self.approvals.values() if a["state"] == "pending"]
            return Answer(200, {
                "records_held": len(self.filed()),
                "pending_approvals": sum(a["requested_by"] != actor for a in pending),
                "my_pending_requests": sum(a["requested_by"] == actor for a in pending),
                "active_holds": sum(h["released_at_ms"] is None for h in self.holds.values()),
                "retention_due": {"next_7_days": sum(0 <= d <= 7 for d in left),
                                  "next_30_days": sum(0 <= d <= 30 for d in left),
                                  "past_end": sum(d < 0 for d in left)}})
        if p == "/folio/standing":
            return Answer(200, {"state": "good", "overdue_since": None, "suspends_on": None, "grant": None,
                                "grant_requested": False, "setup": "ready"})
        if m == "POST" and p == "/folio/holds":
            b = self.body(raw)
            why = self.why(b)
            scope = b.get("scope") or {}
            if scope.get("kind") not in ("record", "folder", "matter", "subject") or not scope.get("value"):
                raise _problem(400, "invalid_request", "scope needs a kind and a value")
            if scope["kind"] == "record":
                self.record(scope["value"])
            hold = {"id": self.new_id("hld"), "scope": scope, "reason_code": why["code"],
                    "reason_text": why["text"], "placed_by": actor, "placed_at_ms": now_ms(),
                    "released_at_ms": None, "released_by": None}
            self.holds[hold["id"]] = hold
            covered = [r for r in self.filed() if hold in self.holds_on(r)]
            hold["records_covered"] = len(covered)
            for r in covered:
                self.log(actor, "hold.placed", r["id"], why, {"hold": hold["id"]})
            return Answer(201, hold)
        if m == "GET" and p == "/folio/holds":
            rows = [hh for hh in self.holds.values() if q.get("include_released") == "true"
                    or hh["released_at_ms"] is None]
            return Answer(200, {"holds": sorted(rows, key=lambda x: x["placed_at_ms"], reverse=True)})
        if mm := re.fullmatch(r"/folio/holds/([^/]+)/release", p):
            hold = self.holds.get(mm[1])
            if not hold:
                raise _problem(404, "not_found", "hold not found")
            if hold["released_at_ms"] is not None:
                raise _problem(409, "conflict", "that hold has already been released")
            return Answer(201, self.approval(actor, "release_hold", {"hold": hold["id"]}, self.why(self.body(raw))))
        if m == "GET" and p == "/folio/approvals":
            want = {"pending": "pending", "approved": "done", "refused": "refused"}.get(q.get("state", "pending"))
            whose = "mine" if q.get("mine") == "true" else q.get("whose", "all")
            rows = [dict(a, mine=a["requested_by"] == actor) for a in self.approvals.values()
                    if a["state"] == want and (whose == "all" or (whose == "mine") == (a["requested_by"] == actor))]
            rows.sort(key=lambda a: a["id"], reverse=True)
            if q.get("before"):
                rows = [a for a in rows if a["id"] < q["before"]]
            limit = int(q.get("limit", 50))
            nxt = rows[limit - 1]["id"] if len(rows) > limit else None
            return Answer(200, {"approvals": rows[:limit], "next_before": nxt})
        if mm := re.fullmatch(r"/folio/approvals/([^/]+)/(approve|refuse)", p):
            return self.decide(actor, mm[1], mm[2], self.why(self.body(raw)))
        if m == "GET" and p == "/folio/classes":
            return Answer(200, {"classes": [v[-1] for v in self.classes.values()]})
        if m == "POST" and p == "/folio/classes":
            return self.save_class(actor, self.body(raw))
        if mm := re.fullmatch(r"/folio/classes/([^/]+)/(extension|extend)", p):
            if mm[1] not in self.classes:
                raise _problem(404, "not_found", "class not found")
            preview = self.preview(mm[1])
            if mm[2] == "extension":
                return Answer(200, preview)
            return Answer(201, self.approval(actor, "apply_class", {"class": mm[1], "preview": preview},
                                             self.why(self.body(raw))))
        if p == "/folio/erasure":
            if m == "GET":
                if not (q.get("subject") or "").strip():
                    raise _problem(400, "invalid_request", "subject is required")
                self.log(actor, "erasure.assessed", q["subject"])
                return Answer(200, self.assess(q["subject"]))
            b = self.body(raw)
            why = self.why(b)
            if not (b.get("subject") or "").strip():
                raise _problem(400, "invalid_request", "subject is required")
            a = self.assess(b["subject"])
            ok = {"due", "retained"} if b.get("include_retained") else {"due"}
            if not any(i["standing"] in ok for i in a["items"]):
                raise _problem(409, "conflict", "none of this subject's records can be erased now")
            return Answer(201, self.approval(actor, "erase_subject", {
                "subject": b["subject"], "include_retained": bool(b.get("include_retained"))}, why))
        if p == "/folio/ledger":
            return self.read_ledger(actor, q)
        if p == "/folio/ledger/activity":
            who = (q.get("actor") or "").strip()
            if not who:
                raise _problem(400, "invalid_request", "actor is required")
            since = now_ms() - int(q.get("days", 30)) * DAY_MS
            rows = [e for e in self.ledger if e["actor"] == who and e["at_ms"] >= since]
            days: Dict[str, int] = {}
            for e in rows:
                d = datetime.fromtimestamp(e["at_ms"] / 1000, tz=timezone.utc).date().isoformat()
                days[d] = days.get(d, 0) + 1
            self.log(actor, "ledger.read", who)
            return Answer(200, {"days": [{"day": d, "count": n} for d, n in sorted(days.items())],
                                "total": len(rows), "first_at_ms": rows[0]["at_ms"] if rows else None,
                                "last_at_ms": rows[-1]["at_ms"] if rows else None})
        if p == "/folio/search":
            return self.search(actor, q)
        if p == "/folio/folders":
            if m == "GET":
                parent = q.get("parent", "").strip("/")
                rows = sorted((f for path, f in self.folders.items()
                               if path.rpartition("/")[0] == parent), key=lambda f: f["path"])
                if q.get("after"):
                    rows = [f for f in rows if f["path"] > q["after"]]
                limit = int(q.get("limit", 100))
                nxt = rows[limit - 1]["path"] if len(rows) > limit else None
                return Answer(200, {"folders": rows[:limit], "next_after": nxt})
            b = self.body(raw)
            path = (b.get("path") or "").strip("/")
            if not path:
                raise _problem(400, "invalid_request", "path is required")
            if path in self.folders:
                raise _problem(409, "conflict", "that folder already exists")
            self.make_folder(path, actor, b.get("matter"), b.get("subject"))
            return Answer(201, self.folders[path])
        if p == "/folio/webhooks":
            if m == "GET":
                return Answer(200, {"webhooks": [{k: v for k, v in w.items() if k != "secret"}
                                                 for w in self.webhooks.values()]})
            b = self.body(raw)
            events = b.get("events") or []
            unknown = [e for e in events if e not in FOLIO_EVENTS]
            if not events or unknown:
                raise _problem(400, "invalid_request", f"unknown event {unknown[0]!r}" if unknown
                               else "events must name at least one event")
            if not str(b.get("url", "")).startswith("https://"):
                raise _problem(400, "webhook_test_failed", "the URL must be public https")
            if len(self.webhooks) + len(self.state.admin.webhooks) >= 20:
                raise _problem(409, "conflict", "at most 20 webhook endpoints; delete one first")
            w = {"id": "wh_" + uuid.uuid4().hex[:12], "url": b["url"],
                 "events": [e for e in FOLIO_EVENTS if e in events], "created_at": now(),
                 "secret": "whsec_" + uuid.uuid4().hex}
            self.webhooks[w["id"]] = w
            return Answer(201, w, {"Cache-Control": "no-store"})
        if mm := re.fullmatch(r"/folio/webhooks/([^/]+)", p):
            if m != "DELETE" or mm[1] not in self.webhooks:
                raise _problem(404, "not_found", "webhook not found")
            del self.webhooks[mm[1]]
            return Answer(204)
        raise _problem(404, "not_found", f"no route {m} {p}")

    def record_route(self, m: str, rid: str, sub: str, q: Dict[str, str], h: Dict[str, str], raw: bytes,
                     actor: str) -> Answer:
        rec = self.record(rid)
        if m == "GET" and sub == "":
            reason = self.view_reason(actor, rec, h)
            self.log(actor, "record.viewed", rid, reason)
            out = {k: v for k, v in rec.items() if k not in ("original_date",)}
            out["text"] = {"state": "extracted"}
            return Answer(200, out)
        if m == "GET" and sub == "/content":
            reason = self.view_reason(actor, rec, h)
            data = self.content[rid]
            self.log(actor, "record.downloaded", rid, reason)
            if "tampered" in rec["name"]:
                data = data[:-1] + bytes([data[-1] ^ 1]) if data else b"x"
            headers = {"Digest": f"sha-256={rec['sha256']}", "Accept-Ranges": "bytes",
                       "ETag": f'"{rec["sha256"]}"',
                       "Content-Disposition": f'attachment; filename="{rec["name"]}"'}
            rng = re.fullmatch(r"bytes=(\d+)-(\d*)", h.get("range", ""))
            if rng:
                first = int(rng[1])
                last = min(int(rng[2]) if rng[2] else len(data) - 1, len(data) - 1)
                if first >= len(data):
                    raise _problem(416, "invalid_request",
                                   f"That range starts past the end of the document, which is {len(data)} bytes long.")
                headers["Content-Range"] = f"bytes {first}-{last}/{len(data)}"
                return Answer(206, data[first:last + 1], headers, "application/octet-stream")
            return Answer(200, data, headers, "application/octet-stream")
        if m == "POST" and sub == "/move":
            b = self.body(raw)
            why = self.why(b)
            to = (b.get("folder") or "").strip("/")
            if self.holds_on(rec):
                raise _problem(409, "conflict", "this record is under a legal hold, so it can't be moved")
            if any(r["folder"] == to and r["name"] == rec["name"] for r in self.filed()):
                raise _problem(409, "conflict", "that folder already has a file of that name")
            if self.protected(rec["folder"]):
                return Answer(202, self.approval(actor, "move_record", {"record": rid, "to": to}, why))
            return Answer(200, self.move(actor, rec, to, why))
        if m == "POST" and sub == "/retention":
            b = self.body(raw)
            why = self.why(b)
            try:
                new = date.fromisoformat(b.get("earliest_delete") or "")
            except ValueError:
                raise _problem(400, "invalid_request", "earliest_delete must be a date, YYYY-MM-DD") from None
            if rec["earliest_delete"] and new <= date.fromisoformat(rec["earliest_delete"]):
                raise _problem(400, "invalid_request", "retention only moves later")
            rec["earliest_delete"] = new.isoformat()
            self.log(actor, "retention.extended", rid, why, {"to": new.isoformat()})
            return Answer(200, {"record_id": rid, "earliest_delete": new.isoformat()})
        if m == "POST" and sub == "/early-delete":
            why = self.why(self.body(raw))
            if rec["lock"] == "locked":
                raise _problem(409, "conflict", "a record in a Locked class can't be deleted before its end date")
            return Answer(201, self.approval(actor, "early_delete", {"record": rid}, why))
        if m == "GET" and sub == "/custody":
            events = [{k: e[k] for k in ("seq", "at_ms", "actor", "action", "target", "reason_code",
                                          "reason_text", "prev", "hash")} for e in self.ledger if e["target"] == rid]
            self.log(actor, "record.custody_reported", rid)
            return Answer(200, {"record_id": rid, "folder": rec["folder"], "name": rec["name"],
                                "sha256": rec["sha256"], "events": events, "integrity": self.integrity(rec),
                                "note": "A clean result means the stored bytes are the ones filed. "
                                        "It does not say the document is genuine."})
        if m == "GET" and sub == "/integrity":
            i = self.integrity(rec)
            self.log(actor, "record.integrity_checked", rid, None, {"result": i["result"]})
            return Answer(200, {"integrity": i, "note": "A clean result means the stored bytes are the ones "
                                                         "filed. It does not say the document is genuine."})
        raise _problem(404, "not_found", f"no route {m} /folio/records/{rid}{sub}")

    def integrity(self, rec: Dict[str, Any]) -> Dict[str, Any]:
        bad = "tampered" in rec["name"]
        return {"record_id": rec["id"], "expected": rec["sha256"],
                "found": hashlib.sha256(b"changed").hexdigest() if bad else rec["sha256"],
                "result": "mismatch" if bad else "ok", "checked_at_ms": now_ms()}

    def move(self, actor: str, rec: Dict[str, Any], to: str, why: Dict[str, Any]) -> Dict[str, Any]:
        before = rec["folder"]
        self.make_folder(to, actor)
        rec["folder"] = to
        self.log(actor, "record.moved", rec["id"], why, {"from": before, "to": to})
        return {"record_id": rec["id"], "from": before, "to": to}

    def from_check(self, actor: str, b: Dict[str, Any]) -> Answer:
        job = self.state.jobs.get(str(b.get("job_id")))
        index = int(b.get("item_index") or 0)
        if not job or index >= len(job["results"]):
            raise _problem(404, "not_found", "check not found")
        result = job["results"][index]
        name, data = self.state.check_files.get((job["job_id"], index), (None, None))
        if data is None:
            raise _problem(409, "conflict", "we no longer keep the document from that check")
        body = json.dumps(result, sort_keys=True).encode()
        attachments = [{"kind": "nib_result", "sha256": hashlib.sha256(body).hexdigest(), "body": result}]
        q = {"folder": b.get("folder", ""), "name": b.get("name") or name, "class": b.get("class"),
             "matter": b.get("matter"), "subject": b.get("subject")}
        return Answer(201, self.file(actor, q, data, attachments, result.get("decision")))

    def decide(self, actor: str, aid: str, verb: str, why: Dict[str, Any]) -> Answer:
        a = self.approvals.get(aid)
        if not a:
            raise _problem(404, "not_found", "request not found")
        if a["state"] != "pending":
            raise _problem(409, "conflict", f"that request has already been {'approved' if a['state'] == 'done' else 'refused'}")
        if a["requested_by"] == actor:
            raise _problem(409, "conflict", "you asked for this, so a colleague needs to decide it")
        if verb == "approve":
            a["result"] = self.carry_out(actor, a, why)
        a["state"] = "done" if verb == "approve" else "refused"
        a["approved_by"], a["decided_at_ms"] = actor, now_ms()
        self.log(actor, f"approval.{'approved' if verb == 'approve' else 'refused'}", aid, why)
        return Answer(200, a)

    def carry_out(self, actor: str, a: Dict[str, Any], why: Dict[str, Any]) -> Any:
        t = a["target"]
        if a["action"] == "release_hold":
            hold = self.holds[t["hold"]]
            covered = [r for r in self.filed() if hold in self.holds_on(r)]
            hold["released_at_ms"], hold["released_by"] = now_ms(), actor
            for r in covered:
                self.log(actor, "hold.released", r["id"], why, {"hold": hold["id"]})
            return None
        if a["action"] == "early_delete":
            rec = self.record(t["record"])
            if self.holds_on(rec):
                raise _problem(409, "conflict", "the record is under a legal hold; release the hold first")
            self.dispose(actor, rec, "early")
            return {"deleted": rec["id"]}
        if a["action"] == "move_record":
            return self.move(actor, self.record(t["record"]), t["to"], why)
        if a["action"] == "class_change":
            spec = dict(t["spec"], version=self.classes[t["spec"]["id"]][-1]["version"] + 1)
            self.classes[spec["id"]].append(spec)
            self.log(actor, "class.saved", spec["id"], why)
            return spec
        if a["action"] == "apply_class":
            c = self.cls(t["class"])
            moved = 0
            for r in self.filed():
                if r["class_id"] == c["id"] and r["class_version"] < c["version"]:
                    new = self.end_date(c, datetime.fromtimestamp(r["filed_at_ms"] / 1000, tz=timezone.utc).date(),
                                        r.get("original_date"))
                    if r["earliest_delete"] and (new is None or new.isoformat() > r["earliest_delete"]):
                        r["earliest_delete"] = new.isoformat() if new else None
                    r["class_version"] = c["version"]
                    moved += 1
            return {"records": moved}
        if a["action"] == "erase_subject":
            ok = {"due", "retained"} if t["include_retained"] else {"due"}
            erased, kept = [], []
            for item in self.assess(t["subject"])["items"]:
                if item["standing"] in ok:
                    self.dispose(actor, self.records[item["record_id"]], "erasure")
                    erased.append(item["record_id"])
                else:
                    kept.append({"record_id": item["record_id"], "standing": item["standing"],
                                 "explanation": item["explanation"]})
            return {"erased": erased, "kept": kept}
        return None

    def save_class(self, actor: str, b: Dict[str, Any]) -> Answer:
        why = self.why(b, "reason_code", "reason_text")
        cid = b.get("id") or ""
        if not re.fullmatch(r"[a-z0-9_-]{1,63}", cid):
            raise _problem(400, "invalid_request", "id must be a-z, 0-9, hyphen and underscore, up to 63 characters")
        for k in ("name", "period", "start", "lock", "profile", "end_action"):
            if not b.get(k):
                raise _problem(400, "invalid_request", f"{k} is required")
        spec = {k: b.get(k) for k in ("id", "name", "period", "start", "lock", "profile", "end_action")}
        spec["description"] = b.get("description") or ""
        old = self.classes.get(cid)
        if old:
            cur = old[-1]
            less = (cur["lock"] == "locked" and spec["lock"] == "retained"
                    or _days(spec["period"]) < _days(cur["period"])
                    or cur["end_action"].get("action") == "ask_first"
                    and spec["end_action"].get("action") != "ask_first")
            if less:
                return Answer(202, self.approval(actor, "class_change", {"spec": spec}, why))
            spec["version"] = cur["version"] + 1
            old.append(spec)
        else:
            spec["version"] = 1
            self.classes[cid] = [spec]
        self.log(actor, "class.saved", cid, why)
        return Answer(201, spec)

    def preview(self, cid: str) -> Dict[str, Any]:
        c = self.cls(cid)
        rows = [r for r in self.filed() if r["class_id"] == cid and r["class_version"] < c["version"]]
        ends = [self.end_date(c, datetime.fromtimestamp(r["filed_at_ms"] / 1000, tz=timezone.utc).date(),
                              r.get("original_date")) for r in rows]
        dates = sorted(e.isoformat() for e in ends if e)
        return {"class_id": cid, "to_version": c["version"], "records": len(rows),
                "bytes": sum(r["size"] for r in rows),
                "earliest_new_end": dates[0] if dates else None, "latest_new_end": dates[-1] if dates else None}

    def assess(self, subject: str) -> Dict[str, Any]:
        items = []
        today = _today().isoformat()
        for r in sorted(self.filed(), key=lambda r: r["id"]):
            if r.get("subject") != subject:
                continue
            holds = self.holds_on(r)
            if holds:
                standing, why = "held", f"under a legal hold ({holds[0]['reason_code']})"
            elif r["earliest_delete"] and r["earliest_delete"] <= today:
                standing, why = "due", "its retention has ended"
            elif r["lock"] == "locked":
                standing, why = "locked", f"kept until {r['earliest_delete']} by a Locked class"
            else:
                standing, why = "retained", f"kept until {r['earliest_delete'] or 'no end date'} by its class"
            items.append({"record_id": r["id"], "standing": standing, "earliest_delete": r["earliest_delete"],
                          "explanation": why,
                          "holds": [{"hold": x["id"], "reason_code": x["reason_code"],
                                     "reason_text": x["reason_text"]} for x in holds]})
        return {"subject": subject, "items": items}

    def read_ledger(self, actor: str, q: Dict[str, str]) -> Answer:
        rows = list(reversed(self.ledger))
        if q.get("actor"):
            rows = [e for e in rows if e["actor"] == q["actor"]]
        if q.get("action"):
            rows = [e for e in rows if e["action"].startswith(q["action"])]
        if q.get("target"):
            t = q["target"]
            rows = [e for e in rows if e["target"] == t or e["target"].startswith(t + "/")
                    or (self.records.get(e["target"]) or {}).get("folder", "\0").startswith(t)]
        if q.get("from"):
            rows = [e for e in rows if e["at_ms"] >= int(q["from"])]
        if q.get("to"):
            rows = [e for e in rows if e["at_ms"] < int(q["to"])]
        if q.get("before"):
            rows = [e for e in rows if e["seq"] < int(q["before"])]
        limit = int(q.get("limit", 50))
        page = rows[:limit]
        nxt = page[-1]["seq"] if len(rows) > limit else None
        self.log(actor, "ledger.read", q.get("target") or "")
        return Answer(200, {"entries": page, "next_before": nxt, "head_keys": [HEAD_KEY]})

    def search(self, actor: str, q: Dict[str, str]) -> Answer:
        text = (q.get("q") or "").strip()
        if not text:
            raise _problem(400, "invalid_request", "q is required")
        folder = q.get("folder", "").strip("/")
        rows = [r for r in self.filed() if not folder or r["folder"] == folder or r["folder"].startswith(folder + "/")]
        if q.get("scope", "names") == "names":
            t = text.lower()
            hits = [self.summary(r) for r in rows
                    if any(t in (v or "").lower() for v in (r["name"], r.get("matter"), r.get("subject")))]
            hits = hits[:int(q.get("limit", 50))]
            self.log(actor, "search.run", folder, None, {"scope": "names", "shown": [x["id"] for x in hits]})
            return Answer(200, {"scope": "names", "records": hits})
        for k, f in (("matter", "matter"), ("subject", "subject"), ("class", "class_id"), ("lock", "lock")):
            if q.get(k):
                rows = [r for r in rows if r.get(f) == q[k]]
        if q.get("from"):
            rows = [r for r in rows if r["filed_at_ms"] >= int(q["from"])]
        if q.get("to"):
            rows = [r for r in rows if r["filed_at_ms"] < int(q["to"])]
        if q.get("held"):
            rows = [r for r in rows if bool(self.holds_on(r)) == (q["held"] == "true")]
        phrase = re.fullmatch(r'"(.+)"', text)
        words = [phrase[1].lower()] if phrase else [w.lower() for w in text.split() if w not in ("AND",)]
        hits = []
        for r in rows:
            body = self.content.get(r["id"], b"").decode("utf-8", "ignore")
            low = body.lower()
            if words and all(w in low for w in words):
                at = low.index(words[0])
                start, end = max(0, at - 30), at + len(words[0])
                parts = [{"text": body[start:at], "hit": False}, {"text": body[at:end], "hit": True},
                         {"text": body[end:end + 30], "hit": False}]
                hits.append(dict(self.summary(r), pages=[1], low_confidence=False,
                                 snippets=[{"page": 1, "parts": [x for x in parts if x["text"]]}]))
        hits = hits[:int(q.get("limit", 20))]
        self.log(actor, "search.run", folder, None, {"scope": "content", "shown": [x["id"] for x in hits]})
        return Answer(200, {"scope": "content", "records": hits, "matched_records": len(hits),
                            "matched_pages": len(hits), "not_searchable": 0, "low_confidence": 0,
                            "snippets": True})


class Admin:
    """Sessions, policies, templates, bucket keys, settings, webhooks, API keys and the audit log."""

    def __init__(self) -> None:
        self.policies: Dict[str, List[Dict[str, Any]]] = {}
        self.templates: Dict[str, Dict[str, Any]] = {}
        self.bucket_keys: List[Dict[str, Any]] = []
        self.bucket_ready = False
        self.history: Any = 90
        self.learning = {"reference_learning": "off", "learn_min_band_lo": 0.9, "learn_min_probability": 0.95,
                         "max_learned": 10, "terms_accepted": None}
        self.webhooks: Dict[str, Dict[str, Any]] = {}
        self.deliveries: Dict[str, List[Dict[str, Any]]] = {}
        self.licences: List[Dict[str, Any]] = []
        self.keys: Dict[str, Dict[str, Any]] = {}
        self.audit: List[Dict[str, Any]] = []
        self.fail_next: Dict[Tuple[str, str], int] = {}
        self.seen: List[Tuple[str, str, Dict[str, str]]] = []

    def log(self, action: str, target: Optional[str]) -> None:
        self.audit.append({"id": len(self.audit) + 1, "actor": "api_key:key_test", "action": action,
                           "target": target, "detail": {}, "at": now()})

    def handle(self, m: str, p: str, q: Dict[str, str], h: Dict[str, str], raw: bytes) -> Optional[Answer]:
        self.seen.append((m, p, h))
        if self.fail_next.get((m, p)):
            self.fail_next[(m, p)] -= 1
            return _problem(503, "busy", "busy; try again shortly")
        try:
            return self.route(m, p, q, h, raw)
        except Answer as e:
            return e

    def route(self, m: str, p: str, q: Dict[str, str], h: Dict[str, str], raw: bytes) -> Optional[Answer]:
        body = (lambda: json.loads(raw or b"{}"))
        if p == "/health":
            return Answer(200, {"status": "ok"})
        if p == "/ready":
            return Answer(200, {"status": "ready"})
        if p == "/version":
            return Answer(200, {"model": "nib-2.5", "api_version": "2026-10-05", "region": "stand-in"})
        if m == "POST" and p == "/nib/sessions":
            b = body()
            ttl = int(b.get("ttl_seconds", 300))
            if not 1 <= ttl <= 900:
                raise _problem(400, "invalid_request", "ttl_seconds must be 1..=900")
            return Answer(201, {"id": "ses_" + uuid.uuid4().hex[:12], "token": "unf_ses_" + uuid.uuid4().hex,
                                "expires_at": now(), "max_checks": 1, "subject_reference": b["subject_reference"]})
        if m == "DELETE" and p.startswith("/nib/sessions/"):
            return Answer(204)
        if p == "/nib/policies":
            return Answer(200, {"policies": [v[-1] for v in self.policies.values()]})
        if mm := re.fullmatch(r"/nib/policies/([^/]+)", p):
            name = mm[1]
            if m == "PUT":
                b = body()
                if not b.get("fail_threshold", 0) < b.get("auto_threshold", 0):
                    raise _problem(400, "invalid_request", "auto_threshold must be above fail_threshold")
                spec = {k: b.get(k) for k in ("auto_approve_enabled", "auto_threshold", "approve_threshold",
                                              "fail_threshold", "quality")}
                versions = self.policies.setdefault(name, [])
                if versions and {k: versions[-1][k] for k in spec} == spec:
                    return Answer(200, versions[-1])
                v = len(versions) + 1
                versions.append({"name": name, "version": v, "id": f"{name}@{v}", **spec,
                                 "created_by": "api_key:key_test", "created_at": now()})
                self.log("policy.create", f"{name}@{v}")
                return Answer(201, versions[-1])
            versions = self.policies.get(name)
            if not versions:
                raise _problem(404, "not_found", "policy not found")
            if q.get("version"):
                found = [x for x in versions if x["version"] == int(q["version"])]
                if not found:
                    raise _problem(404, "not_found", "policy version not found")
                return Answer(200, found[0])
            return Answer(200, versions[-1])
        if p == "/nib/templates":
            if m == "GET":
                return Answer(200, {"templates": list(self.templates.values())})
            msg = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(
                b"Content-Type: " + h["content-type"].encode() + b"\r\n\r\n" + raw)
            parts = {x.get_param("name", header="content-disposition"): x.get_payload(decode=True)
                     for x in msg.iter_parts()}
            spec = json.loads(parts["template"])
            if spec["template_id"] in self.templates:
                raise _problem(409, "conflict", "a template with that id already exists")
            blank = parts.get("blank") or b""
            t = {"template_id": spec["template_id"], "name": spec.get("name") or spec["template_id"],
                 "boxes": spec["boxes"], "blank_type": "pdf" if blank.startswith(b"%PDF") else "png",
                 "feature_hash": "sha256:" + hashlib.sha256(blank).hexdigest(), "created_at": now()}
            self.templates[t["template_id"]] = t
            self.log("template.create", t["template_id"])
            return Answer(201, t)
        if mm := re.fullmatch(r"/nib/templates/([^/]+)", p):
            if mm[1] not in self.templates:
                raise _problem(404, "not_found", "template not found")
            if m == "DELETE":
                del self.templates[mm[1]]
                return Answer(204)
            return Answer(200, self.templates[mm[1]])
        if p == "/nib/bucket-keys":
            if m == "GET":
                return Answer(200, {"iam_user": "stand-in" if self.bucket_ready else None,
                                    "bucket_keys": [{k: v for k, v in x.items() if k != "secret_access_key"}
                                                    for x in self.bucket_keys]})
            if not self.bucket_ready:
                self.bucket_ready = True
                return Answer(202, {"status": "setting_up"})
            if sum(k["status"] == "active" for k in self.bucket_keys) >= 2:
                raise _problem(409, "conflict", "you already have two active bucket keys")
            k = {"id": "bkt_" + uuid.uuid4().hex[:12], "access_key_id": "STANDIN" + uuid.uuid4().hex[:12].upper(),
                 "status": "active", "created_at": now(), "reissue_required": False}
            self.bucket_keys.append(k)
            return Answer(201, dict(k, secret_access_key=uuid.uuid4().hex, iam_user="stand-in"))
        if mm := re.fullmatch(r"/nib/bucket-keys/([^/]+)", p):
            self.bucket_keys = [k for k in self.bucket_keys if k["id"] != mm[1]]
            return Answer(204)
        if p == "/nib/settings/retention":
            if m == "PUT":
                self.history = body()["history_retention"]
            return Answer(200, {"history_retention": self.history, "default": self.history == 90,
                                "results_lifecycle_days": self.history if isinstance(self.history, int) else None,
                                "audit_log_retention_days": 400})
        if p == "/nib/settings/learning":
            if m == "PUT":
                b = body()
                if b.get("reference_learning") != "off" and not self.learning["terms_accepted"]:
                    raise _problem(409, "learning_terms_required",
                                   "turning learning on needs the terms accepted in the dashboard first")
                self.learning.update(b)
            return Answer(200, self.learning)
        if p == "/nib/webhooks":
            if m == "GET":
                return Answer(200, {"webhooks": [{k: v for k, v in w.items() if k != "secret"}
                                                 for w in self.webhooks.values()]})
            b = body()
            if not str(b.get("url", "")).startswith("https://"):
                raise _problem(400, "webhook_test_failed", "the URL must be public https")
            w = {"id": "whk_" + uuid.uuid4().hex[:12], "url": b["url"], "events": b["events"],
                 "created_at": now(), "secret": "whsec_" + uuid.uuid4().hex}
            self.webhooks[w["id"]] = w
            self.deliveries[w["id"]] = [{"id": "whd_" + uuid.uuid4().hex[:12], "event_id": "evt_test",
                                         "event_type": "job.completed", "attempt": 1, "status": "failed",
                                         "response_status": 500, "latency_ms": 120, "error": "http_status",
                                         "created_at": now(), "delivered_at": None}]
            return Answer(201, w)
        if mm := re.fullmatch(r"/nib/webhooks/([^/]+)(/.*)?", p):
            w = self.webhooks.get(mm[1])
            if not w:
                raise _problem(404, "not_found", "webhook not found")
            rest = mm[2] or ""
            if m == "DELETE" and not rest:
                del self.webhooks[mm[1]]
                return Answer(204)
            if rest == "/secret/roll":
                w["secret"] = "whsec_" + uuid.uuid4().hex
                return Answer(200, w)
            if rest == "/deliveries":
                return Answer(200, {"deliveries": list(reversed(self.deliveries[mm[1]])), "next_cursor": None})
            if dm := re.fullmatch(r"/deliveries/([^/]+)/redeliver", rest):
                old = [d for d in self.deliveries[mm[1]] if d["id"] == dm[1]]
                if not old:
                    raise _problem(404, "not_found", "delivery not found")
                self.deliveries[mm[1]].append(dict(old[0], id="whd_" + uuid.uuid4().hex[:12],
                                                   attempt=old[0]["attempt"] + 1, status="succeeded",
                                                   response_status=200, error=None, delivered_at=now()))
                return Answer(202, {"status": "queued", "redelivery_of": dm[1]})
        if p == "/keys":
            if m == "GET":
                return Answer(200, {"api_keys": [{k: v for k, v in x.items() if k != "key"}
                                                 for x in self.keys.values()]})
            b = body()
            if not b.get("name") or not b.get("permissions"):
                raise _problem(400, "invalid_request", "name and permissions are required")
            secret = "unf_test_" + uuid.uuid4().hex
            k = {"id": "key_" + uuid.uuid4().hex[:26], "display_prefix": secret[:17], "name": b["name"],
                 "permissions": b["permissions"], "created_at": now(), "last_used_at": None, "revoked_at": None,
                 "created_by": "api_key:key_test", "key": secret}
            self.keys[k["id"]] = k
            self.log("key.create", k["id"])
            return Answer(201, k)
        if mm := re.fullmatch(r"/keys/([^/]+)", p):
            if mm[1] in self.keys:
                self.keys[mm[1]]["revoked_at"] = now()
                self.log("key.revoke", mm[1])
            return Answer(204)
        if m == "GET" and p == "/licensing":
            return Answer(200, {"id": "lic_main", "kind": "licence", "issued_to": "Stand-in Ltd", "licence_server": True,
                                "includes": ["verify", "extract", "loupe"], "valid_until": "2099-12-31",
                                "short_lived": {"at_once": 10, "longest_days": 30, "until": "2099-12-31",
                                                "counted": len(self.licences), "includes": ["verify", "extract", "loupe"]}})
        if p == "/licensing/licences":
            if m == "GET":
                return Answer(200, {"licences": [{k: v for k, v in x.items() if k != "token"} for x in self.licences]})
            given = {**body(), "id": "sll_" + uuid.uuid4().hex[:12], "status": "active", "token": "stand.in." + uuid.uuid4().hex}
            self.licences.append(given)
            return Answer(201, given)
        if p == "/audit":
            rows = list(reversed(self.audit))
            act = q.get("action")
            if act:
                rows = [e for e in rows if (e["action"].startswith(act[:-1]) if act.endswith("*") else e["action"] == act)]
            return Answer(200, {"entries": rows, "next_cursor": None})
        return None


class LoupeStandIn:
    """Loupe checks, cases and upload links. A document whose bytes say "edited" is found to be fraud."""

    def __init__(self) -> None:
        self.checks: Dict[str, Dict[str, Any]] = {}
        self.cases: Dict[str, Dict[str, Any]] = {}

    @staticmethod
    def new_id(prefix: str) -> str:
        return prefix + uuid.uuid4().hex[:26]

    def handle(self, m: str, p: str, q: Dict[str, str], raw: bytes, parts: List[Tuple[str, Optional[str], bytes]]) -> Answer:
        try:
            return self.route(m, p, q, raw, parts)
        except Answer as e:
            return e

    def run(self, docs: List[Tuple[Optional[str], bytes]], case: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        fraud = any(b"edited" in d for _, d in docs)
        result = {
            "verdict": "REJECT" if fraud else "AUTO_APPROVE",
            "probability": 0.97 if fraud else 0.03,
            "top_reasons": ["The closing balance doesn't follow from the transactions"] if fraud else [],
            "documents": [{"index": i, "name": n, "kind": "bank_statement", "verdict": "REJECT" if b"edited" in d else "AUTO_APPROVE"}
                          for i, (n, d) in enumerate(docs)],
            "signals": [{"name": "balance_continuity", "severity": "high"}] if fraud else [],
        }
        c = {
            "id": self.new_id("lck_"), "status": "completed", "created_at": now(), "completed_at": now(),
            "documents": [{"index": i, "name": n or f"document-{i + 1}", "size_bytes": len(d)} for i, (n, d) in enumerate(docs)],
            "result": result, "review": None, "summary": None,
            "case": {"case_id": case["id"], "round": len(case["rounds"]) + 1} if case else None,
        }
        self.checks[c["id"]] = c
        return c

    def route(self, m: str, p: str, q: Dict[str, str], raw: bytes, parts: List[Tuple[str, Optional[str], bytes]]) -> Answer:
        body = (lambda: json.loads(raw or b"{}"))
        docs = [(n, d) for k, n, d in parts if k == "file"]
        if m == "POST" and p == "/loupe/checks":
            return Answer(202, self.run(docs))
        if m == "GET" and p == "/loupe/checks":
            return Answer(200, {"checks": list(reversed(self.checks.values()))[: int(q.get("limit", 50))], "next_cursor": None})
        if mm := re.fullmatch(r"/loupe/checks/([^/]+)(/review|/summary)?", p):
            c = self.checks.get(mm[1])
            if not c:
                raise _problem(404, "not_found", "check not found")
            if mm[2] == "/review":
                c["review"] = {**body(), "by": "api_key:key_test", "at": now()}
            if mm[2] == "/summary":
                return Answer(200, {"summary": {"wrong": "Nothing stands out.", "fine": "The sums add up and the dates run on.",
                                                "questions": [], "written_at": now()}})
            return Answer(200, c)
        if m == "POST" and p == "/loupe/cases":
            b = body()
            case = {"id": self.new_id("cas_"), "object": "loupe.case", "status": "to_decide", "applicant": b.get("applicant"),
                    "introducer": None, "fraud_type": b.get("fraud_type"), "nothing_back": False, "chase_on": None,
                    "matter_id": None, "rounds": [], "requests": [], "review": None, "created_by": "api_key:key_test",
                    "created_at": now(), "history": []}
            self.cases[case["id"]] = case
            return Answer(201, case)
        if m == "GET" and p == "/loupe/cases":
            return Answer(200, {"cases": list(self.cases.values()), "next_cursor": None})
        if mm := re.fullmatch(r"/loupe/cases/([^/]+)(/rounds|/requests|/review|/suggestions)?", p):
            case = self.cases.get(mm[1])
            if not case:
                raise _problem(404, "not_found", "case not found")
            if mm[2] == "/rounds":
                c = self.run(docs, case)
                case["rounds"].append({"round": len(case["rounds"]) + 1, "check_id": c["id"], "status": "completed",
                                       "created_at": now(), "channel": "api", "replaces": [], "replaced": []})
                return Answer(202, c)
            if mm[2] == "/requests":
                ask = {**body(), "id": self.new_id("lrq_"), "url": "https://unforged.ai/u/standin", "sent": True,
                       "created_at": now(), "chase_on": None, "answered": False}
                case["requests"].append(ask)
                return Answer(201, ask)
            if mm[2] == "/review":
                case["status"] = "decided"
                case["review"] = {**body(), "by": "api_key:key_test", "at": now()}
            if mm[2] == "/suggestions":
                return Answer(200, {"suggestions": [{"ask": "three_months_statements", "why": "Only one month came in"}]})
            return Answer(200, case)
        if m == "POST" and p == "/loupe/requests":
            return Answer(201, {**body(), "id": self.new_id("lrq_"), "url": "https://unforged.ai/u/standin", "status": "open"})
        raise _problem(404, "not_found", f"no route {m} {p}")


def serve(port: int = 0) -> Tuple[ThreadingHTTPServer, str]:
    state = State()
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(state))
    server.state = state  # type: ignore[attr-defined]
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


if __name__ == "__main__":
    import sys
    import time

    server, url = serve(int(sys.argv[1]) if len(sys.argv) > 1 else 8765)
    print(f"stand-in API on {url}\n  export UNFORGED_BASE_URL={url} UNFORGED_API_KEY=test", flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        server.shutdown()
