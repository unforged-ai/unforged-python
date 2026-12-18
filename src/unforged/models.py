"""What the SDK returns."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple


class Decision:
    """The decisions a check can reach."""

    AUTO_APPROVE = "AUTO_APPROVE"
    APPROVE = "APPROVE"
    FLAG = "FLAG"
    FAILED = "FAILED"
    UNREADABLE = "UNREADABLE"
    NO_SIGNATURE = "NO_SIGNATURE"

    ALL = (AUTO_APPROVE, APPROVE, FLAG, FAILED, UNREADABLE, NO_SIGNATURE)
    APPROVED = (AUTO_APPROVE, APPROVE)


Box = Tuple[int, int, int, int]


def _box(v: Any) -> Optional[Box]:
    if v is None:
        return None
    x, y, w, h = (int(n) for n in v)
    return (x, y, w, h)


@dataclass(frozen=True)
class Quality:
    ok: bool
    issues: List[str]
    effective_dpi: Optional[float] = None
    sharpness: Optional[float] = None
    contrast: Optional[float] = None

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Quality":
        return cls(
            ok=bool(d.get("ok")),
            issues=list(d.get("issues") or []),
            effective_dpi=d.get("effective_dpi"),
            sharpness=d.get("sharpness"),
            contrast=d.get("contrast"),
        )


@dataclass(frozen=True)
class ReferenceScore:
    """How well the signature matched one reference."""

    ref: Optional[str]
    probability: float


@dataclass(frozen=True)
class Signature:
    index: int
    page: int
    box: Box
    decision: str
    match_probability: Optional[float]
    band: Optional[Tuple[float, float]]
    per_reference: List[ReferenceScore]
    flags: List[str]
    reasons: List[str]
    best_match: bool
    quality: Quality
    located_by: Optional[str] = None
    crop: Optional[str] = None
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any], ref_names: Sequence[str] = ()) -> "Signature":
        scores = []
        for i, s in enumerate(d.get("per_reference") or []):
            if isinstance(s, Mapping):
                scores.append(ReferenceScore(s.get("ref"), float(s["probability"])))
            else:
                scores.append(ReferenceScore(ref_names[i] if i < len(ref_names) else None, float(s)))
        band = d.get("band")
        return cls(
            index=int(d.get("index", 0)),
            page=int(d.get("page", 1)),
            box=_box(d.get("bbox", d.get("box"))) or (0, 0, 0, 0),
            decision=d["decision"],
            match_probability=d.get("match_probability"),
            band=(float(band[0]), float(band[1])) if band else None,
            per_reference=scores,
            flags=list(d.get("flags") or []),
            reasons=list(d.get("reasons") or []),
            best_match=bool(d.get("best_match")),
            quality=Quality.from_dict(d.get("quality") or {}),
            located_by=d.get("located_by"),
            crop=d.get("crop"),
            raw=d,
        )


@dataclass(frozen=True)
class ItemError:
    type: str
    detail: str


@dataclass(frozen=True)
class Verification:
    """One document's result."""

    decision: Optional[str]
    signatures: List[Signature]
    input_type: Optional[str]
    pages: Optional[int]
    notes: List[str]
    model: Optional[str]
    policy: Optional[str]
    status: str = "completed"
    error: Optional[ItemError] = None
    id: Optional[str] = None
    job_id: Optional[str] = None
    item_index: Optional[int] = None
    subject_reference: Optional[str] = None
    reference: Optional[str] = None
    process: Optional[str] = None
    metadata: Optional[Dict[str, str]] = None
    licensed_to: Optional[str] = None
    trial: bool = False
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def approved(self) -> bool:
        """The decision is ``AUTO_APPROVE`` or ``APPROVE``."""
        return self.decision in Decision.APPROVED

    @property
    def best_match(self) -> Optional[Signature]:
        """The signature the decision is based on."""
        for s in self.signatures:
            if s.best_match:
                return s
        return self.signatures[0] if self.signatures else None

    @classmethod
    def from_hosted(cls, d: Mapping[str, Any], job_id: Optional[str] = None) -> "Verification":
        err = d.get("error")
        versions = d.get("versions") or {}
        return cls(
            decision=d.get("decision"),
            signatures=[Signature.from_dict(s) for s in d.get("signatures") or []],
            input_type=d.get("input_type"),
            pages=d.get("pages"),
            notes=list(d.get("notes") or []),
            model=versions.get("model"),
            policy=versions.get("policy"),
            status=d.get("status", "completed"),
            error=ItemError(err.get("type", ""), err.get("detail", "")) if err else None,
            id=d.get("id"),
            job_id=job_id,
            item_index=d.get("item_index"),
            subject_reference=d.get("subject_reference"),
            reference=d.get("reference"),
            process=d.get("process"),
            metadata=d.get("metadata"),
            raw=d,
        )

    @classmethod
    def from_offline(
        cls,
        d: Mapping[str, Any],
        *,
        subject_reference: Optional[str] = None,
        reference: Optional[str] = None,
        process: Optional[str] = None,
        metadata: Optional[Dict[str, str]] = None,
    ) -> "Verification":
        refs = [r.get("file") for r in d.get("references") or []]
        return cls(
            decision=d.get("decision"),
            signatures=[Signature.from_dict(s, refs) for s in d.get("signatures") or []],
            input_type=d.get("input_type"),
            pages=d.get("pages"),
            notes=list(d.get("notes") or []),
            model=d.get("model"),
            policy=d.get("policy"),
            subject_reference=subject_reference,
            reference=reference,
            process=process,
            metadata=metadata,
            licensed_to=d.get("licensed_to"),
            trial=bool(d.get("trial")),
            raw=d,
        )


@dataclass(frozen=True)
class Job:
    """A check job."""

    job_id: Optional[str]
    status: str
    results: List[Verification]
    items: int = 0
    source: Optional[str] = None
    created_at: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    summary: Optional[Mapping[str, Any]] = None
    next_cursor: Optional[str] = None
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def done(self) -> bool:
        return self.status in ("completed", "failed", "rejected")

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Job":
        job_id = d.get("job_id")
        return cls(
            job_id=job_id,
            status=d.get("status", ""),
            results=[Verification.from_hosted(r, job_id) for r in d.get("results") or []],
            items=int(d.get("items") or d.get("total") or 0),
            source=d.get("source"),
            created_at=d.get("created_at"),
            started_at=d.get("started_at"),
            completed_at=d.get("completed_at"),
            summary=d.get("summary"),
            next_cursor=d.get("next_cursor"),
            raw=d,
        )


@dataclass(frozen=True)
class CheckedItem:
    """A checked item as the checks list shows it."""

    job_id: str
    index: int
    decision: Optional[str]
    match_probability: Optional[float]
    subject_reference: Optional[str]
    reference: Optional[str]
    process: Optional[str]
    file: Optional[str]
    input_type: Optional[str]
    created_at: str
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "CheckedItem":
        return cls(
            job_id=d["job_id"],
            index=int(d["index"]),
            decision=d.get("decision"),
            match_probability=d.get("match_probability"),
            subject_reference=d.get("subject_reference"),
            reference=d.get("reference"),
            process=d.get("process"),
            file=d.get("file"),
            input_type=d.get("input_type"),
            created_at=d.get("created_at", ""),
            raw=d,
        )


@dataclass(frozen=True)
class Reference:
    """A reference signature enrolled for a subject."""

    ref_id: str
    source: str
    ref: Optional[str] = None
    anchor: bool = True
    created_at: Optional[str] = None
    file: Optional[str] = None
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Reference":
        return cls(
            ref_id=d["ref_id"],
            source=d.get("source", "unverified"),
            ref=d.get("ref"),
            anchor=bool(d.get("anchor", True)),
            created_at=d.get("created_at"),
            raw=d,
        )


@dataclass(frozen=True)
class Subject:
    """A person you check signatures for, and their references."""

    subject_reference: str
    references: List[Reference]
    created_at: Optional[str] = None
    checks_total: Optional[int] = None
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Subject":
        return cls(
            subject_reference=d["subject_reference"],
            references=[Reference.from_dict(r) for r in d.get("references") or []],
            created_at=d.get("created_at"),
            checks_total=(d.get("checks") or {}).get("total"),
            raw=d,
        )


@dataclass(frozen=True)
class SubjectSummary:
    """A subject as the subjects list shows it."""

    subject_reference: str
    reference_count: int
    created_at: Optional[str] = None
    last_checked_at: Optional[str] = None
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "SubjectSummary":
        refs = d.get("references") or {}
        return cls(
            subject_reference=d["subject_reference"],
            reference_count=int(refs.get("total", 0)),
            created_at=d.get("created_at"),
            last_checked_at=d.get("last_checked_at"),
            raw=d,
        )


@dataclass(frozen=True)
class EnrolledReference:
    ref_id: str
    status: str
    source: str
    ref: Optional[str] = None
    reason: Optional[str] = None
    detail: Optional[str] = None


@dataclass(frozen=True)
class Enrolment:
    subject_reference: str
    references: List[EnrolledReference]
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def rejected(self) -> List[EnrolledReference]:
        return [r for r in self.references if r.status == "rejected"]

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Enrolment":
        return cls(
            subject_reference=d["subject_reference"],
            references=[
                EnrolledReference(
                    ref_id=r["ref_id"],
                    status=r["status"],
                    source=r.get("source", "unverified"),
                    ref=r.get("ref"),
                    reason=r.get("reason"),
                    detail=r.get("detail"),
                )
                for r in d.get("references") or []
            ],
            raw=d,
        )


@dataclass(frozen=True)
class Confirmation:
    job_id: str
    item_index: int
    confirmed_at: str
    learning: str
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Confirmation":
        return cls(
            job_id=d["job_id"],
            item_index=int(d["item_index"]),
            confirmed_at=d.get("confirmed_at", ""),
            learning=d.get("learning", ""),
            raw=d,
        )


@dataclass(frozen=True)
class Usage:
    """This month's checks and the estimated charge."""

    period_start: str
    period_end: str
    checks: int
    billable_checks: int
    decisions: Mapping[str, int]
    unit_price: str
    estimated_charge: str
    currency: str
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Usage":
        return cls(
            period_start=d.get("period_start", ""),
            period_end=d.get("period_end", ""),
            checks=int(d.get("checks", 0)),
            billable_checks=int(d.get("billable_checks", 0)),
            decisions=dict(d.get("decisions") or {}),
            unit_price=str(d.get("unit_price", "")),
            estimated_charge=str(d.get("estimated_charge", "")),
            currency=d.get("currency", ""),
            raw=d,
        )


@dataclass(frozen=True)
class SignerMatch:
    """A signer match's answer: who signed which documents."""

    status: str
    people: List[Mapping[str, Any]]
    unmatched: List[Mapping[str, Any]]
    ambiguous: List[Mapping[str, Any]]
    documents: List[Mapping[str, Any]]
    job_id: Optional[str] = None
    item_index: Optional[int] = None
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_result(cls, v: Verification) -> "SignerMatch":
        m = v.raw.get("signer_match") or {}
        return cls(
            status=m.get("status", v.status),
            people=list(m.get("people") or []),
            unmatched=list(m.get("unmatched") or []),
            ambiguous=list(m.get("ambiguous") or []),
            documents=list(m.get("documents") or []),
            job_id=v.job_id,
            item_index=v.item_index,
            raw=v.raw,
        )


@dataclass(frozen=True)
class ExtractedSignature:
    page: int
    box: Box
    score: float
    crop: str


@dataclass(frozen=True)
class Extraction:
    """The signatures found in one file (offline ``extract_signatures``)."""

    file: str
    status: str
    input_type: str
    pages: int
    notes: List[str]
    signatures: List[ExtractedSignature]
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)


@dataclass(frozen=True)
class Licence:
    """Who an offline copy is licensed to, and until when."""

    customer: str
    id: str
    trial: bool
    commands: List[str]
    term_start: str
    term_end: str
    stops: str
    for_name: Optional[str] = None


def _when(ms: Any) -> Optional[datetime]:
    if ms is None:
        return None
    return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc)


def _day(v: Any) -> Optional[date]:
    if not v:
        return None
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


class Lock:
    """How firmly a retention class keeps its records."""

    RETAINED = "retained"
    LOCKED = "locked"


@dataclass(frozen=True)
class Receipt:
    """What you get back for a filed document."""

    record_id: str
    sha256: str
    size: Optional[int]
    class_id: Optional[str]
    lock: Optional[str]
    earliest_delete: Optional[date]
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Receipt":
        return cls(
            record_id=d["record_id"],
            sha256=d.get("sha256", ""),
            size=d.get("size"),
            class_id=d.get("class_id"),
            lock=d.get("lock"),
            earliest_delete=_day(d.get("earliest_delete")),
            raw=d,
        )


@dataclass(frozen=True)
class RecordSummary:
    """A record as a listing or a search shows it."""

    id: str
    folder: str
    name: str
    size: int
    class_id: str
    lock: str
    earliest_delete: Optional[date]
    filed_at: Optional[datetime]
    archived: bool = False
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def path(self) -> str:
        return f"{self.folder}/{self.name}" if self.folder else self.name

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "RecordSummary":
        return cls(
            id=d["id"],
            folder=d.get("folder", ""),
            name=d.get("name", ""),
            size=int(d.get("size") or 0),
            class_id=d.get("class_id", ""),
            lock=d.get("lock", ""),
            earliest_delete=_day(d.get("earliest_delete")),
            filed_at=_when(d.get("filed_at_ms")),
            archived=bool(d.get("archived")),
            raw=d,
        )


@dataclass(frozen=True)
class Record:
    """One record in full: where it is, how long it's kept, and its receipt."""

    id: str
    folder: str
    name: str
    size: int
    sha256: str
    class_id: str
    class_version: Optional[int]
    lock: str
    earliest_delete: Optional[date]
    state: str
    matter: Optional[str]
    subject: Optional[str]
    filed_at: Optional[datetime]
    nib_verdict: Optional[str]
    attachments: List[Mapping[str, Any]]
    receipt: Mapping[str, Any]
    filed_by: Optional[str] = field(default=None, repr=False)
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def path(self) -> str:
        return f"{self.folder}/{self.name}" if self.folder else self.name

    @property
    def readable_now(self) -> bool:
        """False while the document is archived and needs restoring first."""
        storage = self.raw.get("storage") or {}
        return bool(storage.get("readable_now", True))

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Record":
        return cls(
            id=d["id"],
            folder=d.get("folder", ""),
            name=d.get("name", ""),
            size=int(d.get("size") or 0),
            sha256=d.get("sha256", ""),
            class_id=d.get("class_id", ""),
            class_version=d.get("class_version"),
            lock=d.get("lock", ""),
            earliest_delete=_day(d.get("earliest_delete")),
            state=d.get("state", ""),
            matter=d.get("matter"),
            subject=d.get("subject"),
            filed_at=_when(d.get("filed_at_ms")),
            nib_verdict=d.get("nib_verdict"),
            attachments=list(d.get("attachments") or []),
            receipt=dict(d.get("receipt") or {}),
            filed_by=d.get("filed_by"),
            raw=d,
        )


@dataclass(frozen=True)
class QueuedFiling:
    """A document waiting to be filed."""

    id: str
    state: str
    folder: str
    name: str
    size: int
    sha256: str
    record_id: Optional[str]
    error: Optional[str]
    created_at: Optional[datetime]
    finished_at: Optional[datetime]
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def done(self) -> bool:
        return self.state != "queued"

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "QueuedFiling":
        return cls(
            id=d["id"],
            state=d.get("state", ""),
            folder=d.get("folder", ""),
            name=d.get("name", ""),
            size=int(d.get("size") or 0),
            sha256=d.get("sha256", ""),
            record_id=d.get("record_id"),
            error=d.get("error"),
            created_at=_when(d.get("created_at_ms")),
            finished_at=_when(d.get("finished_at_ms")),
            raw=d,
        )


@dataclass(frozen=True)
class Reason:
    """An open reason for looking at records."""

    id: str
    code: str
    text: Optional[str]
    matter: Optional[str]
    context: Mapping[str, Any]
    opened_at: Optional[datetime]
    expires_at: Optional[datetime]
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)
    _end: Optional[Callable[[str], None]] = field(default=None, repr=False, compare=False)

    def __enter__(self) -> "Reason":
        return self

    def __exit__(self, *exc: Any) -> None:
        if self._end is not None:
            self._end(self.id)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any], end: Optional[Callable[[str], None]] = None) -> "Reason":
        ctx = d.get("context")
        return cls(
            id=d["id"],
            code=d.get("code", ""),
            text=d.get("text"),
            matter=d.get("matter"),
            context=dict(ctx) if isinstance(ctx, Mapping) else {},
            opened_at=_when(d.get("opened_at_ms")),
            expires_at=_when(d.get("expires_at_ms")),
            raw=d,
            _end=end,
        )


@dataclass(frozen=True)
class Attention:
    """What needs looking at, as counts."""

    records_held: int
    pending_approvals: int
    my_pending_requests: int
    active_holds: int
    retention_due_7_days: int
    retention_due_30_days: int
    past_end: int
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Attention":
        due = d.get("retention_due") or {}
        return cls(
            records_held=int(d.get("records_held") or 0),
            pending_approvals=int(d.get("pending_approvals") or 0),
            my_pending_requests=int(d.get("my_pending_requests") or 0),
            active_holds=int(d.get("active_holds") or 0),
            retention_due_7_days=int(due.get("next_7_days") or 0),
            retention_due_30_days=int(due.get("next_30_days") or 0),
            past_end=int(due.get("past_end") or 0),
            raw=d,
        )


@dataclass(frozen=True)
class Standing:
    """Where your organisation stands with billing, and whether Folio is ready to use."""

    state: str
    overdue_since: Optional[date]
    suspends_on: Optional[date]
    setup: Optional[str]
    grant: Optional[Mapping[str, Any]]
    grant_requested: bool
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def ready(self) -> bool:
        return self.setup in (None, "ready")

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Standing":
        return cls(
            state=d.get("state", ""),
            overdue_since=_day(d.get("overdue_since")),
            suspends_on=_day(d.get("suspends_on")),
            setup=d.get("setup"),
            grant=d.get("grant"),
            grant_requested=bool(d.get("grant_requested")),
            raw=d,
        )


@dataclass(frozen=True)
class Hold:
    """A legal hold; ``placed_by`` is an account reference, not a name."""

    id: str
    scope: Mapping[str, Any]
    reason_code: str
    reason_text: Optional[str]
    placed_at: Optional[datetime]
    released_at: Optional[datetime]
    records_covered: Optional[int]
    placed_by: Optional[str] = field(default=None, repr=False)
    released_by: Optional[str] = field(default=None, repr=False)
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def active(self) -> bool:
        return self.released_at is None

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Hold":
        scope = d.get("scope")
        return cls(
            id=d["id"],
            scope=dict(scope) if isinstance(scope, Mapping) else {},
            reason_code=d.get("reason_code", ""),
            reason_text=d.get("reason_text"),
            placed_at=_when(d.get("placed_at_ms")),
            released_at=_when(d.get("released_at_ms")),
            records_covered=d.get("records_covered"),
            placed_by=d.get("placed_by"),
            released_by=d.get("released_by"),
            raw=d,
        )


@dataclass(frozen=True)
class Approval:
    """A change that waits for a second person."""

    id: str
    action: str
    state: str
    target: Any
    request_code: Optional[str]
    request_text: Optional[str]
    requested_at: Optional[datetime]
    expires_at: Optional[datetime]
    decided_at: Optional[datetime]
    result: Any
    mine: Optional[bool] = None
    requested_by: Optional[str] = field(default=None, repr=False)
    approved_by: Optional[str] = field(default=None, repr=False)
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def pending(self) -> bool:
        return self.state == "pending"

    @property
    def approved(self) -> bool:
        return self.state == "done"

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Approval":
        return cls(
            id=d["id"],
            action=d.get("action", ""),
            state=d.get("state", ""),
            target=d.get("target"),
            request_code=d.get("request_code"),
            request_text=d.get("request_text"),
            requested_at=_when(d.get("requested_at_ms")),
            expires_at=_when(d.get("expires_at_ms")),
            decided_at=_when(d.get("decided_at_ms")),
            result=d.get("result"),
            mine=d.get("mine"),
            requested_by=d.get("requested_by"),
            approved_by=d.get("approved_by"),
            raw=d,
        )


@dataclass(frozen=True)
class RetentionChange:
    """A record's new end date, after extending its retention."""

    record_id: str
    earliest_delete: Optional[date]
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "RetentionChange":
        return cls(record_id=d["record_id"], earliest_delete=_day(d.get("earliest_delete")), raw=d)


@dataclass(frozen=True)
class Move:
    """A record moved from one folder to another."""

    record_id: str
    from_folder: str
    to_folder: str
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Move":
        return cls(record_id=d["record_id"], from_folder=d.get("from", ""), to_folder=d.get("to", ""), raw=d)


@dataclass(frozen=True)
class RetentionClass:
    """How long a kind of record is kept, and what happens at the end."""

    id: str
    name: str
    description: Optional[str]
    period: Mapping[str, Any]
    start: str
    lock: str
    profile: str
    end_action: Mapping[str, Any]
    version: int
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "RetentionClass":
        period, end = d.get("period"), d.get("end_action")
        return cls(
            id=d["id"],
            name=d.get("name", ""),
            description=d.get("description"),
            period=dict(period) if isinstance(period, Mapping) else {},
            start=d.get("start", ""),
            lock=d.get("lock", ""),
            profile=d.get("profile", ""),
            end_action=dict(end) if isinstance(end, Mapping) else {},
            version=int(d.get("version") or 0),
            raw=d,
        )


@dataclass(frozen=True)
class ExtensionPreview:
    """What applying a class's latest version to its older records would change."""

    class_id: str
    to_version: int
    records: int
    bytes: int
    earliest_new_end: Optional[date]
    latest_new_end: Optional[date]
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "ExtensionPreview":
        return cls(
            class_id=d.get("class_id", ""),
            to_version=int(d.get("to_version") or 0),
            records=int(d.get("records") or 0),
            bytes=int(d.get("bytes") or 0),
            earliest_new_end=_day(d.get("earliest_new_end")),
            latest_new_end=_day(d.get("latest_new_end")),
            raw=d,
        )


@dataclass(frozen=True)
class LedgerEvent:
    """One ledger entry, carrying the hash of the entry before it."""

    seq: int
    at: Optional[datetime]
    action: str
    target: str
    reason_code: Optional[str]
    reason_text: Optional[str]
    via: Optional[str]
    hash: str
    prev: Optional[str]
    head: Optional[Mapping[str, Any]] = None
    actor: Optional[str] = field(default=None, repr=False)
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "LedgerEvent":
        return cls(
            seq=int(d.get("seq") or 0),
            at=_when(d.get("at_ms")),
            action=d.get("action", ""),
            target=d.get("target", ""),
            reason_code=d.get("reason_code"),
            reason_text=d.get("reason_text"),
            via=d.get("via"),
            hash=d.get("hash", ""),
            prev=d.get("prev"),
            head=d.get("head"),
            actor=d.get("actor"),
            raw=d,
        )


@dataclass(frozen=True)
class HeadKey:
    """A public key that signed your ledger's heads."""

    key_id: str
    public_key: str
    region: str


@dataclass(frozen=True)
class LedgerPage:
    """One page of the ledger, newest first, with the keys that signed its heads."""

    events: List[LedgerEvent]
    head_keys: List[HeadKey]
    next_before: Optional[int]
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "LedgerPage":
        return cls(
            events=[LedgerEvent.from_dict(e) for e in d.get("entries") or []],
            head_keys=[
                HeadKey(k.get("key_id", ""), k.get("public_key", ""), k.get("region", ""))
                for k in d.get("head_keys") or []
            ],
            next_before=d.get("next_before"),
            raw=d,
        )


@dataclass(frozen=True)
class Activity:
    """One person's or one key's events per day, and their first and last."""

    days: List[Tuple[date, int]]
    total: int
    first_at: Optional[datetime]
    last_at: Optional[datetime]
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Activity":
        days = []
        for x in d.get("days") or []:
            day = _day(x.get("day"))
            if day is not None:
                days.append((day, int(x.get("count") or 0)))
        return cls(
            days=days,
            total=int(d.get("total") or 0),
            first_at=_when(d.get("first_at_ms")),
            last_at=_when(d.get("last_at_ms")),
            raw=d,
        )


@dataclass(frozen=True)
class Snippet:
    """Text around a match, as ``(text, is_match)`` parts."""

    page: int
    parts: List[Tuple[str, bool]]

    @property
    def text(self) -> str:
        return "".join(t for t, _ in self.parts)

    def marked(self, before: str = "[", after: str = "]") -> str:
        """The snippet with each match wrapped, as ``"the [lease] ends"``."""
        return "".join(f"{before}{t}{after}" if hit else t for t, hit in self.parts)


@dataclass(frozen=True)
class SearchHit:
    """A record that matched, with its pages and snippets in a content search."""

    record: RecordSummary
    pages: List[int]
    snippets: Optional[List[Snippet]]
    low_confidence: bool
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "SearchHit":
        snippets = d.get("snippets")
        return cls(
            record=RecordSummary.from_dict(d),
            pages=[int(p) for p in d.get("pages") or []],
            snippets=None
            if snippets is None
            else [
                Snippet(
                    page=int(s.get("page") or 0),
                    parts=[(str(p.get("text", "")), bool(p.get("hit"))) for p in s.get("parts") or []],
                )
                for s in snippets
            ],
            low_confidence=bool(d.get("low_confidence")),
            raw=d,
        )


@dataclass(frozen=True)
class SearchResult:
    """What a search found; ``not_searchable`` counts records whose text isn't read yet."""

    scope: str
    hits: List[SearchHit]
    matched_records: Optional[int]
    matched_pages: Optional[int]
    not_searchable: Optional[int]
    low_confidence: Optional[int]
    snippets: Optional[bool]
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    def __iter__(self) -> Iterator[SearchHit]:
        return iter(self.hits)

    def __len__(self) -> int:
        return len(self.hits)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "SearchResult":
        return cls(
            scope=d.get("scope", ""),
            hits=[SearchHit.from_dict(r) for r in d.get("records") or []],
            matched_records=d.get("matched_records"),
            matched_pages=d.get("matched_pages"),
            not_searchable=d.get("not_searchable"),
            low_confidence=d.get("low_confidence"),
            snippets=d.get("snippets"),
            raw=d,
        )


@dataclass(frozen=True)
class ErasureItem:
    """One of a subject's records, and whether it could be erased now."""

    record_id: str
    standing: str
    earliest_delete: Optional[date]
    explanation: Optional[str]
    holds: List[Mapping[str, Any]]
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "ErasureItem":
        return cls(
            record_id=d["record_id"],
            standing=d.get("standing", ""),
            earliest_delete=_day(d.get("earliest_delete")),
            explanation=d.get("explanation"),
            holds=list(d.get("holds") or []),
            raw=d,
        )


@dataclass(frozen=True)
class ErasureAssessment:
    """What erasing a subject's records would and wouldn't touch, and why."""

    subject: str
    items: List[ErasureItem]
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    def by_standing(self) -> Dict[str, List[ErasureItem]]:
        out: Dict[str, List[ErasureItem]] = {}
        for item in self.items:
            out.setdefault(item.standing, []).append(item)
        return out

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "ErasureAssessment":
        return cls(
            subject=d.get("subject", ""),
            items=[ErasureItem.from_dict(i) for i in d.get("items") or []],
            raw=d,
        )


@dataclass(frozen=True)
class Folder:
    path: str
    matter: Optional[str]
    subject: Optional[str]
    protected: bool
    created_at: Optional[datetime]
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Folder":
        return cls(
            path=d.get("path", ""),
            matter=d.get("matter"),
            subject=d.get("subject"),
            protected=bool(d.get("protected")),
            created_at=_when(d.get("created_at_ms")),
            raw=d,
        )


@dataclass(frozen=True)
class Integrity:
    """A fresh check of the stored bytes against the receipt."""

    record_id: str
    result: str
    expected: str
    found: Optional[str]
    checked_at: Optional[datetime]
    note: Optional[str] = None
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def ok(self) -> bool:
        return self.result == "ok"

    @classmethod
    def from_dict(cls, d: Mapping[str, Any], note: Optional[str] = None) -> "Integrity":
        return cls(
            record_id=d.get("record_id", ""),
            result=d.get("result", ""),
            expected=d.get("expected", ""),
            found=d.get("found"),
            checked_at=_when(d.get("checked_at_ms")),
            note=note,
            raw=d,
        )


@dataclass(frozen=True)
class CustodyReport:
    """Everything that has happened to a record since it was filed, in order, with a fresh integrity check."""

    record_id: str
    folder: str
    name: str
    sha256: str
    events: List[LedgerEvent]
    integrity: Integrity
    note: str
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "CustodyReport":
        return cls(
            record_id=d.get("record_id", ""),
            folder=d.get("folder", ""),
            name=d.get("name", ""),
            sha256=d.get("sha256", ""),
            events=[LedgerEvent.from_dict(e) for e in d.get("events") or []],
            integrity=Integrity.from_dict(d.get("integrity") or {}),
            note=d.get("note", ""),
            raw=d,
        )


@dataclass(frozen=True)
class Session:
    """A short-lived token for your end-user app; ``token`` is shown only once."""

    id: str
    token: str = field(repr=False)
    subject_reference: str = ""
    expires_at: str = ""
    max_checks: int = 1
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Session":
        return cls(
            id=d["id"],
            token=d.get("token", ""),
            subject_reference=d.get("subject_reference", ""),
            expires_at=d.get("expires_at", ""),
            max_checks=int(d.get("max_checks") or 1),
            raw=d,
        )


@dataclass(frozen=True)
class Policy:
    """A saved decision policy, at one version."""

    name: str
    version: int
    id: str
    auto_approve_enabled: bool
    auto_threshold: float
    approve_threshold: float
    fail_threshold: float
    quality: Optional[Mapping[str, Any]]
    created_at: str
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Policy":
        return cls(
            name=d.get("name", ""),
            version=int(d.get("version") or 0),
            id=d.get("id", ""),
            auto_approve_enabled=bool(d.get("auto_approve_enabled")),
            auto_threshold=float(d.get("auto_threshold") or 0),
            approve_threshold=float(d.get("approve_threshold") or 0),
            fail_threshold=float(d.get("fail_threshold") or 0),
            quality=d.get("quality"),
            created_at=d.get("created_at", ""),
            raw=d,
        )


@dataclass(frozen=True)
class Template:
    """A form template: a blank form and the boxes where signatures go."""

    template_id: str
    name: str
    boxes: List[Mapping[str, Any]]
    blank_type: str
    created_at: str
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Template":
        return cls(
            template_id=d.get("template_id", ""),
            name=d.get("name", ""),
            boxes=list(d.get("boxes") or []),
            blank_type=d.get("blank_type", ""),
            created_at=d.get("created_at", ""),
            raw=d,
        )


@dataclass(frozen=True)
class BucketKey:
    """An access key for your document bucket; ``secret`` is set only when it's issued."""

    id: Optional[str]
    access_key_id: str
    status: str
    created_at: Optional[str]
    reissue_required: bool = False
    secret: Optional[str] = field(default=None, repr=False)
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "BucketKey":
        return cls(
            id=d.get("id"),
            access_key_id=d.get("access_key_id", ""),
            status=d.get("status", "active"),
            created_at=d.get("created_at"),
            reissue_required=bool(d.get("reissue_required")),
            secret=d.get("secret_access_key"),
            raw=d,
        )


@dataclass(frozen=True)
class HistorySettings:
    """How long finished checks and their files are kept."""

    history_retention: Any
    default: bool
    audit_log_retention_days: Optional[int]
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "HistorySettings":
        return cls(
            history_retention=d.get("history_retention"),
            default=bool(d.get("default")),
            audit_log_retention_days=d.get("audit_log_retention_days"),
            raw=d,
        )


@dataclass(frozen=True)
class LearningSettings:
    """Whether confirmed signatures become references, and how good they must be."""

    reference_learning: str
    learn_min_band_lo: float
    learn_min_probability: float
    max_learned: int
    terms_accepted: bool
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "LearningSettings":
        return cls(
            reference_learning=d.get("reference_learning", "off"),
            learn_min_band_lo=float(d.get("learn_min_band_lo") or 0),
            learn_min_probability=float(d.get("learn_min_probability") or 0),
            max_learned=int(d.get("max_learned") or 0),
            terms_accepted=bool(d.get("terms_accepted")),
            raw=d,
        )


@dataclass(frozen=True)
class Webhook:
    """A webhook endpoint; ``secret`` is set only when it's created or rolled."""

    id: str
    url: str
    events: List[str]
    created_at: str
    secret: Optional[str] = field(default=None, repr=False)
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Webhook":
        return cls(
            id=d["id"],
            url=d.get("url", ""),
            events=list(d.get("events") or []),
            created_at=d.get("created_at", ""),
            secret=d.get("secret"),
            raw=d,
        )


@dataclass(frozen=True)
class WebhookDelivery:
    """One attempt to deliver an event."""

    id: str
    event_id: str
    event_type: str
    attempt: int
    status: str
    response_status: Optional[int]
    latency_ms: Optional[int]
    error: Optional[str]
    created_at: str
    delivered_at: Optional[str]
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def succeeded(self) -> bool:
        return self.status == "succeeded"

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "WebhookDelivery":
        return cls(
            id=d["id"],
            event_id=d.get("event_id", ""),
            event_type=d.get("event_type", ""),
            attempt=int(d.get("attempt") or 1),
            status=d.get("status", ""),
            response_status=d.get("response_status"),
            latency_ms=d.get("latency_ms"),
            error=d.get("error"),
            created_at=d.get("created_at", ""),
            delivered_at=d.get("delivered_at"),
            raw=d,
        )


@dataclass(frozen=True)
class ApiKey:
    """An API key; ``key`` is set only when it's issued."""

    id: str
    name: str
    display_prefix: str
    permissions: List[str]
    created_at: str
    last_used_at: Optional[str]
    revoked_at: Optional[str]
    owner: Optional[Mapping[str, Any]] = None
    key: Optional[str] = field(default=None, repr=False)
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def active(self) -> bool:
        return self.revoked_at is None

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "ApiKey":
        return cls(
            id=d["id"],
            name=d.get("name", ""),
            display_prefix=d.get("display_prefix", ""),
            permissions=list(d.get("permissions") or []),
            created_at=d.get("created_at", ""),
            last_used_at=d.get("last_used_at"),
            revoked_at=d.get("revoked_at"),
            owner=d.get("owner"),
            key=d.get("key"),
            raw=d,
        )


@dataclass(frozen=True)
class AuditEntry:
    """One change to your organisation's settings, keys or team."""

    id: int
    action: str
    target: Optional[str]
    detail: Any
    at: str
    actor: Optional[str] = field(default=None, repr=False)
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "AuditEntry":
        return cls(
            id=int(d.get("id") or 0),
            action=d.get("action", ""),
            target=d.get("target"),
            detail=d.get("detail"),
            at=d.get("at", ""),
            actor=d.get("actor"),
            raw=d,
        )


@dataclass(frozen=True)
class Versions:
    """The current model, the latest API version, and the region this host serves."""

    model: str
    api_version: str
    region: str
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Versions":
        return cls(
            model=d.get("model", ""),
            api_version=d.get("api_version", ""),
            region=d.get("region", ""),
            raw=d,
        )


@dataclass(frozen=True)
class SigDocument:
    id: str
    name: str
    content_type: str
    bytes: int
    sha256: str
    pages: Optional[int] = None
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "SigDocument":
        return cls(
            id=d["id"],
            name=d.get("name", ""),
            content_type=d.get("content_type", ""),
            bytes=int(d.get("bytes") or 0),
            sha256=d.get("sha256", ""),
            pages=d.get("pages"),
            raw=d,
        )


@dataclass(frozen=True)
class SigNibCheck:
    """How a signature compared with the signer's signatures in Nib."""

    outcome: str
    tries: int
    decision: Optional[str] = None
    probability: Optional[float] = None
    reference: Optional[str] = None
    desk_item: Optional[str] = None

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "SigNibCheck":
        return cls(
            outcome=d.get("outcome", ""),
            tries=int(d.get("tries") or 0),
            decision=d.get("decision"),
            probability=d.get("probability"),
            reference=d.get("reference"),
            desk_item=d.get("desk_item"),
        )


@dataclass(frozen=True)
class SigSigner:
    id: str
    name: str
    email: str
    order: int
    status: str
    mobile: Optional[str] = None
    role: Optional[str] = None
    sent_at: Optional[str] = None
    viewed_at: Optional[str] = None
    signed_at: Optional[str] = None
    declined_at: Optional[str] = None
    decline_reason: Optional[str] = None
    nib_reference: Optional[str] = None
    nib: Optional[SigNibCheck] = None
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def signed(self) -> bool:
        return self.status == "signed"

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "SigSigner":
        return cls(
            id=d["id"],
            name=d.get("name", ""),
            email=d.get("email", ""),
            order=int(d.get("order") or 0),
            status=d.get("status", ""),
            mobile=d.get("mobile"),
            role=d.get("role"),
            sent_at=d.get("sent_at"),
            viewed_at=d.get("viewed_at"),
            signed_at=d.get("signed_at"),
            declined_at=d.get("declined_at"),
            decline_reason=d.get("decline_reason"),
            nib_reference=d.get("nib_reference"),
            nib=SigNibCheck.from_dict(d["nib"]) if d.get("nib") else None,
            raw=d,
        )


@dataclass(frozen=True)
class SigEvent:
    id: str
    kind: str
    at: str
    signer_id: Optional[str] = None
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "SigEvent":
        return cls(id=d["id"], kind=d.get("kind", ""), at=d.get("at", ""), signer_id=d.get("signer_id"), raw=d)


@dataclass(frozen=True)
class SigPackage:
    """A package: the documents, the people signing them, and where it has got to."""

    id: str
    title: str
    status: str
    expires_at: str
    created_at: str
    documents: List[SigDocument]
    signers: List[SigSigner]
    reference: Optional[str] = None
    message: Optional[str] = None
    sent_at: Optional[str] = None
    completed_at: Optional[str] = None
    voided_at: Optional[str] = None
    void_reason: Optional[str] = None
    events: List[SigEvent] = field(default_factory=list)
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def completed(self) -> bool:
        return self.status == "completed"

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "SigPackage":
        return cls(
            id=d["id"],
            title=d.get("title", ""),
            status=d.get("status", ""),
            expires_at=d.get("expires_at", ""),
            created_at=d.get("created_at", ""),
            documents=[SigDocument.from_dict(x) for x in d.get("documents") or []],
            signers=[SigSigner.from_dict(x) for x in d.get("signers") or []],
            reference=d.get("reference"),
            message=d.get("message"),
            sent_at=d.get("sent_at"),
            completed_at=d.get("completed_at"),
            voided_at=d.get("voided_at"),
            void_reason=d.get("void_reason"),
            events=[SigEvent.from_dict(x) for x in d.get("events") or []],
            raw=d,
        )


@dataclass(frozen=True)
class SigPackageSummary:
    id: str
    title: str
    status: str
    signers: int
    signed: int
    expires_at: str
    created_at: str
    reference: Optional[str] = None
    completed_at: Optional[str] = None
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "SigPackageSummary":
        return cls(
            id=d["id"],
            title=d.get("title", ""),
            status=d.get("status", ""),
            signers=int(d.get("signers") or 0),
            signed=int(d.get("signed") or 0),
            expires_at=d.get("expires_at", ""),
            created_at=d.get("created_at", ""),
            reference=d.get("reference"),
            completed_at=d.get("completed_at"),
            raw=d,
        )


@dataclass(frozen=True)
class SigCopyCheck:
    """Whether a signed copy is exactly as it left us."""

    intact: bool
    sha256: str
    sealed_by: Optional[str] = None
    time_stamped_at: Optional[str] = None
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "SigCopyCheck":
        return cls(
            intact=bool(d.get("intact")),
            sha256=d.get("sha256", ""),
            sealed_by=d.get("sealed_by"),
            time_stamped_at=d.get("time_stamped_at"),
            raw=d,
        )


@dataclass(frozen=True)
class SigSettings:
    file_to_folio: bool
    check_with_nib: bool
    folio_folder: str
    folio_class: Optional[str]
    folio_sender_chooses: bool
    updated_at: Optional[str] = None

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "SigSettings":
        return cls(
            file_to_folio=bool(d.get("file_to_folio")),
            check_with_nib=bool(d.get("check_with_nib")),
            folio_folder=d.get("folio_folder", ""),
            folio_class=d.get("folio_class"),
            folio_sender_chooses=bool(d.get("folio_sender_chooses")),
            updated_at=d.get("updated_at"),
        )


@dataclass(frozen=True)
class SigUsage:
    period_start: str
    period_end: str
    packages_sent: int
    packages_completed: int
    documents_signed: int
    unit_price: Optional[str]
    estimated_charge: str
    currency: str
    pricing: str

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "SigUsage":
        return cls(
            period_start=d.get("period_start", ""),
            period_end=d.get("period_end", ""),
            packages_sent=int(d.get("packages_sent") or 0),
            packages_completed=int(d.get("packages_completed") or 0),
            documents_signed=int(d.get("documents_signed") or 0),
            unit_price=d.get("unit_price"),
            estimated_charge=d.get("estimated_charge", ""),
            currency=d.get("currency", ""),
            pricing=d.get("pricing", ""),
        )


def _status_from_dates(start: Optional[date], end: Optional[date]) -> str:
    if not start or not end:
        return ""
    today = datetime.now(timezone.utc).date()
    if today < start:
        return "scheduled"
    return "ended" if today > end else "active"


@dataclass(frozen=True)
class ShortLivedLicence:
    """A short-lived licence you gave; ``token`` is its text, from ``give`` and ``licence`` only."""

    id: str
    for_name: str = ""
    includes: List[str] = field(default_factory=list)
    valid_from: Optional[date] = None
    valid_until: Optional[date] = None
    status: str = ""
    token: Optional[str] = field(default=None, repr=False)
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "ShortLivedLicence":
        start, end = _day(d.get("valid_from")), _day(d.get("valid_until"))
        return cls(
            id=d.get("id", ""),
            for_name=d.get("for", ""),
            includes=list(d.get("includes") or []),
            valid_from=start,
            valid_until=end,
            status=d.get("status") or _status_from_dates(start, end),
            token=d.get("token") or d.get("licence"),
            raw=d,
        )


@dataclass(frozen=True)
class ShortLivedTerms:
    """What you may give your own clients."""

    at_once: int = 0
    longest_days: int = 0
    includes: List[str] = field(default_factory=list)
    until: Optional[date] = None
    counted: int = 0
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "ShortLivedTerms":
        return cls(
            at_once=int(d.get("at_once") or 0),
            longest_days=int(d.get("longest_days") or 0),
            includes=list(d.get("includes") or []),
            until=_day(d.get("until")),
            counted=int(d.get("counted") or 0),
            raw=d,
        )


@dataclass(frozen=True)
class MainLicence:
    """Your main licence; ``token`` is its text, from ``master`` only."""

    id: str
    kind: str = ""
    issued_to: str = ""
    issued_by: str = ""
    issued_on: Optional[date] = None
    valid_from: Optional[date] = None
    valid_until: Optional[date] = None
    works_until: Optional[date] = None
    includes: List[str] = field(default_factory=list)
    licence_server: bool = False
    short_lived: Optional[ShortLivedTerms] = None
    token: Optional[str] = field(default=None, repr=False)
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "MainLicence":
        terms = d.get("short_lived")
        return cls(
            id=d.get("id", ""),
            kind=d.get("kind", ""),
            issued_to=d.get("issued_to", ""),
            issued_by=d.get("issued_by", ""),
            issued_on=_day(d.get("issued_on")),
            valid_from=_day(d.get("valid_from")),
            valid_until=_day(d.get("valid_until")),
            works_until=_day(d.get("works_until")),
            includes=list(d.get("includes") or []),
            licence_server=bool(d.get("licence_server")),
            short_lived=ShortLivedTerms.from_dict(terms) if terms else None,
            token=d.get("token"),
            raw=d,
        )


@dataclass(frozen=True)
class DownloadLink:
    """A link your client opens to download the binaries for their licence; ``token`` is shown only now."""

    id: str
    licence_id: str = ""
    for_name: str = ""
    version: str = ""
    platform: str = ""
    expires_at: str = ""
    url: Optional[str] = field(default=None, repr=False)
    token: Optional[str] = field(default=None, repr=False)
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "DownloadLink":
        return cls(
            id=d.get("id", ""),
            licence_id=d.get("licence_id", ""),
            for_name=d.get("for", ""),
            version=d.get("version", ""),
            platform=d.get("platform", ""),
            expires_at=d.get("expires_at", ""),
            url=d.get("url"),
            token=d.get("token"),
            raw=d,
        )


@dataclass(frozen=True)
class ReleaseFile:
    """One file of a release; ``program`` and ``platform`` are ``None`` for ``SHA256SUMS``."""

    name: str
    program: Optional[str] = None
    platform: Optional[str] = None
    size: int = 0
    sha256: Optional[str] = None
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "ReleaseFile":
        return cls(
            name=d.get("name", ""),
            program=d.get("program"),
            platform=d.get("platform"),
            size=int(d.get("size") or 0),
            sha256=d.get("sha256"),
            raw=d,
        )


@dataclass(frozen=True)
class Release:
    """One version of the offline binaries."""

    version: str
    published_at: Optional[str] = None
    notes: Optional[str] = None
    platforms: List[str] = field(default_factory=list)
    files: List[ReleaseFile] = field(default_factory=list)
    licence_server: List[str] = field(default_factory=list)
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Release":
        return cls(
            version=d.get("version", ""),
            published_at=d.get("published_at"),
            notes=d.get("notes"),
            platforms=list(d.get("platforms") or []),
            files=[ReleaseFile.from_dict(f) for f in d.get("files") or []],
            licence_server=list(d.get("licence_server") or []),
            raw=d,
        )


@dataclass(frozen=True)
class Releases:
    """The versions you can download; ``open`` is false while your main licence doesn't work."""

    open: bool = False
    new_version: Optional[str] = None
    releases: List[Release] = field(default_factory=list)
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Releases":
        return cls(
            open=bool(d.get("open")),
            new_version=d.get("new_version"),
            releases=[Release.from_dict(r) for r in d.get("releases") or []],
            raw=d,
        )


@dataclass(frozen=True)
class ReleaseFileLink:
    """A short-lived link to one file of a release."""

    version: str
    file_name: str = ""
    expires_in_seconds: int = 0
    url: str = field(default="", repr=False)
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "ReleaseFileLink":
        return cls(
            version=d.get("version", ""),
            file_name=d.get("file_name", ""),
            expires_in_seconds=int(d.get("expires_in_seconds") or 0),
            url=d.get("url", ""),
            raw=d,
        )


@dataclass(frozen=True)
class ServerStatus:
    """What your licence server has loaded, and what it can give today; ``message`` says why not."""

    ready: bool = False
    customer: Optional[str] = None
    label: Optional[str] = None
    main_licence_until: Optional[date] = None
    approval_until: Optional[date] = None
    last_day: Optional[date] = None
    longest_days: Optional[int] = None
    message: Optional[str] = None
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "ServerStatus":
        return cls(
            ready=bool(d.get("ready")),
            customer=d.get("customer"),
            label=d.get("label"),
            main_licence_until=_day(d.get("main_licence_until")),
            approval_until=_day(d.get("approval_until")),
            last_day=_day(d.get("last_day")),
            longest_days=d.get("longest_days"),
            message=d.get("message"),
            raw=d,
        )


@dataclass(frozen=True)
class LicenceTest:
    """What a licence is, and whether it works on this computer today."""

    works: bool = False
    state: str = ""
    kind: str = ""
    made_by: str = ""
    id: str = ""
    for_name: Optional[str] = None
    issued_to: str = ""
    valid_from: Optional[date] = None
    valid_until: Optional[date] = None
    works_until: Optional[date] = None
    includes: List[str] = field(default_factory=list)
    message: Optional[str] = None
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "LicenceTest":
        return cls(
            works=bool(d.get("works")),
            state=d.get("state", ""),
            kind=d.get("is", ""),
            made_by=d.get("made_by", ""),
            id=d.get("id", ""),
            for_name=d.get("for"),
            issued_to=d.get("issued_to", ""),
            valid_from=_day(d.get("valid_from")),
            valid_until=_day(d.get("valid_until")),
            works_until=_day(d.get("works_until")),
            includes=list(d.get("includes") or []),
            message=d.get("message"),
            raw=d,
        )
