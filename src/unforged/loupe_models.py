"""What Loupe returns."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional

from ._model import build

def _raw() -> Any:
    return field(default_factory=dict, repr=False, compare=False)


class Outcome:
    """What the person who looked at a check or case decided."""

    GENUINE = "genuine"
    FRAUD = "fraud"
    INCONCLUSIVE = "inconclusive"


@dataclass(frozen=True)
class Signal:
    detector: str
    code: str
    strength: float
    reason: str
    evidence: List[Any]
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class Assurance:
    detector: str
    code: str
    reason: str
    evidence: List[Any]
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class DocumentResult:
    name: str
    pages: int
    document_type: Optional[str]
    verdict: Optional[str]
    probability: float
    top_reasons: List[str]
    rating: Optional[str]
    trusted_because: List[Assurance]
    not_checked: List[str]
    signals: List[Signal]
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class Figure:
    """An amount in pence, with the document lines it came from."""

    label: str
    pence: int
    declared: bool
    lines: List[Any]
    findings: List[str]
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class StoryNote:
    code: str
    text: str
    lines: List[Any]
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class ApplicantKind:
    kind: str
    suggested: bool
    first_time_buyer: bool
    joint: bool
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class PayMonth:
    month: str
    payslip: Optional[Figure]
    paid_in: Optional[Figure]
    variable: Optional[Figure]
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class IncomeSource:
    source: str
    payer: Optional[str]
    yearly: Optional[Figure]
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class Income:
    declared: Optional[Figure]
    payslips: Optional[Figure]
    supported: Optional[Figure]
    by_source: List[IncomeSource]
    covers_months: int
    months: List[PayMonth]
    notes: List[StoryNote]
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class Job:
    employer: Optional[str]
    declared_start: Optional[str]
    earliest_start: Optional[str]
    earliest_lines: List[Any]
    months_this_tax_year: Optional[int]
    notes: List[StoryNote]
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class DepositPart:
    kind: str
    figure: Optional[Figure]
    payer: Optional[str]
    on: Optional[str]
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class Deposit:
    declared: Optional[Figure]
    total: Optional[Figure]
    parts: List[DepositPart]
    traced_back_to: Optional[str]
    sentence: str
    notes: List[StoryNote]
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class Commitments:
    declared: Optional[Figure]
    monthly_in: Optional[Figure]
    monthly_out: Optional[Figure]
    spending_monthly: Optional[Figure]
    essentials_monthly: Optional[Figure]
    seen: List[Figure]
    notes: List[StoryNote]
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class Unconfirmed:
    text: str
    question: str
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class PayRow:
    month: str
    payslip_pence: Optional[int]
    paid_in_pence: Optional[int]
    variable_pence: Optional[int]


@dataclass(frozen=True)
class MoneyStory:
    """One applicant's money: income, job, deposit and what goes out, every figure in pence."""

    applicant: Optional[str]
    kind: Optional[ApplicantKind]
    headline: str
    income: Optional[Income]
    job: Optional[Job]
    deposit: Optional[Deposit]
    commitments: Optional[Commitments]
    unconfirmed: List[Unconfirmed]
    notes: List[StoryNote]
    raw: Mapping[str, Any] = _raw()

    def monthly_table(self) -> List[PayRow]:
        """Each month's payslip, what was paid in, and variable pay, in pence."""
        if not self.income:
            return []
        return [
            PayRow(
                m.month,
                m.payslip.pence if m.payslip else None,
                m.paid_in.pence if m.paid_in else None,
                m.variable.pence if m.variable else None,
            )
            for m in self.income.months
        ]


@dataclass(frozen=True)
class LoupeResult:
    verdict: Optional[str]
    probability: float
    top_reasons: List[str]
    rating: Optional[str]
    trusted_because: List[Assurance]
    documents: List[DocumentResult]
    signals: List[Signal]
    versions: Dict[str, Any]
    money_story: List[MoneyStory]
    route: Optional[Dict[str, Any]]
    raw: Mapping[str, Any] = _raw()

    @property
    def approved(self) -> bool:
        return self.verdict in ("AUTO_APPROVE", "APPROVE")

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "LoupeResult":
        if d.get("kind") == "document":
            doc = build(DocumentResult, d)
            r = build(cls, {**d, "documents": [], "signals": []})
            return LoupeResult(
                doc.verdict, doc.probability, doc.top_reasons, doc.rating, doc.trusted_because,
                [doc], [], r.versions or {}, r.money_story, r.route, d,
            )
        r = build(cls, d)
        return r if r.versions is not None else build(cls, {**d, "versions": {}})


@dataclass(frozen=True)
class CheckedDocument:
    index: int
    name: str
    sha256: str
    size_bytes: int
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class Review:
    outcome: str
    note: Optional[str]
    by: str
    at: str
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class Introducer:
    id: str
    name: Optional[str] = None
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class LoupeCheck:
    id: str
    status: str
    created_at: str
    completed_at: Optional[str]
    documents_deleted_at: Optional[str]
    documents: List[CheckedDocument]
    result: Optional[LoupeResult]
    error: Optional[str]
    review: Optional[Review]
    assigned_to: Optional[str]
    assigned_at: Optional[str]
    case_id: Optional[str]
    round: Optional[int]
    applicant: Optional[str]
    introducer: Optional[Introducer]
    raw: Mapping[str, Any] = _raw()

    @property
    def done(self) -> bool:
        return self.status in ("completed", "failed")

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "LoupeCheck":
        case = d.get("case") if isinstance(d.get("case"), Mapping) else {}
        applicant = d.get("applicant")
        if isinstance(applicant, Mapping):
            applicant = applicant.get("reference")
        flat = {
            **d,
            "result": None,
            "case_id": case.get("case_id", d.get("case_id")),
            "round": case.get("round", d.get("round")),
            "applicant": applicant,
        }
        c = build(cls, flat)
        result = d.get("result")
        if isinstance(result, Mapping):
            object.__setattr__(c, "result", LoupeResult.from_dict(result))
        object.__setattr__(c, "raw", d)
        return c


@dataclass(frozen=True)
class LoupeReport:
    """What a check found, online or offline."""

    result: LoupeResult
    check_id: Optional[str] = None
    licensed_to: Optional[str] = None
    trial: bool = False
    text_read: bool = True
    register_lookups: bool = True
    notices: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class CaseApplicant:
    name: str
    email: Optional[str]
    reference: Optional[str]
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class Comparison:
    same: List[str]
    differ: List[str]
    unread: List[str]
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class Replacement:
    index: int
    replaces_round: int
    replaces_index: int
    comparison: Optional[Comparison]
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class CaseRound:
    round: int
    check_id: str
    status: str
    created_at: str
    channel: str
    replaces: List[Replacement]
    replaced: List[int]
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class CaseReview:
    outcome: str
    note: Optional[str]
    round: int
    by: str
    at: str
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class CaseAsk:
    id: str
    asks: List[str]
    note: Optional[str]
    sent: bool
    created_at: str
    chase_on: Optional[str]
    answered: bool
    url: Optional[str]
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class Suggestion:
    ask: str
    why: str
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class CaseEvent:
    action: str
    by: str
    round: Optional[int]
    detail: Any
    at: str
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class Case:
    id: str
    applicant: Optional[CaseApplicant]
    introducer: Optional[Introducer]
    fraud_type: str
    status: str
    nothing_back: bool
    chase_on: Optional[str]
    rounds: List[CaseRound]
    requests: List[CaseAsk]
    review: Optional[CaseReview]
    matter_id: Optional[str]
    created_by: str
    created_at: str
    history: List[CaseEvent]
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class DocumentRequest:
    id: str
    url: Optional[str]
    asks: List[str]
    note: Optional[str]
    applicant_name: Optional[str]
    applicant_email: Optional[str]
    created_at: str
    expires_at: Optional[str]
    sent_at: Optional[str]
    check_id: Optional[str]
    files: int
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class Summary:
    wrong: str
    fine: str
    questions: List[str]
    written_at: str
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class IntroducerFigures:
    id: Optional[str]
    name: Optional[str]
    checks: int
    flagged: int
    flagged_share: float
    forged: int
    template_families: int
    few: bool
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class Introducers:
    days: int
    organisation: Optional[IntroducerFigures]
    introducers: List[IntroducerFigures]
    alert_share: Optional[float]
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class OverviewCount:
    key: str
    name: Optional[str]
    checks: int
    flagged: int
    flagged_share: float
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class OverviewFinding:
    code: str
    checks: int
    decided: int
    overruled: int
    overruled_share: float
    raw: Mapping[str, Any] = _raw()


@dataclass(frozen=True)
class Overview:
    days: int
    bucket: str
    totals: Dict[str, Any]
    over_time: List[OverviewCount]
    by_kind: List[OverviewCount]
    by_issuer: List[OverviewCount]
    by_channel: List[OverviewCount]
    by_introducer: List[OverviewCount]
    findings: List[OverviewFinding]
    raw: Mapping[str, Any] = _raw()
