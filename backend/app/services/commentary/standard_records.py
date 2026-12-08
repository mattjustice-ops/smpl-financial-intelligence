"""Five stored record types for evidence-only close commentary (the standard).

Commentary is written only from these records. Anything else becomes an owner
question, never a guessed cause.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ComparisonKind = Literal["mom", "budget", "forecast", "yoy", "qoq", "qtd", "ytd", ""]
Recurrence = Literal["one-time", "timing", "run-rate", "unknown", ""]
EventStatus = Literal["confirmed", "waiting", ""]
QuestionStatus = Literal["open", "answered", "dismissed", ""]
DiscoveryMethod = Literal[
    "matching_amount",
    "tag",
    "entry_reference",
    "headcount",
    "operational",
    "owner_answer",
    "gl_child",
    "flux_vendor",
    "flux_payroll",
    "customer_arr",
    "labor_bridge",
    "volume_rate",
    "",
]


class LineChange(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = ""
    account: str = ""
    account_number: str = ""
    department: str = ""
    period: str = ""
    comparison: str = ""
    comparison_kind: ComparisonKind | str = ""
    amount: float | None = None
    current: float | None = None
    comparison_amount: float | None = None
    owner: str = ""
    section_id: str = ""
    relevant: bool = True
    blocked: bool = False
    held: bool = False
    block_reason: str = ""
    ready: bool = True
    # m2-g6: silence | ledger | web. Ledger = Campfire txn comment is enough.
    escalation: str = ""


class Driver(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = ""
    name: str = ""
    unit: str = ""
    measure: str = "variance_dollars"
    actual: float | None = None
    plan: float | None = None
    amount: float | None = None
    accounts: list[str] = Field(default_factory=list)
    formula: str = ""
    source: str = ""
    recurrence: Recurrence | str = "unknown"
    volume: float | None = None
    rate: float | None = None
    timing: float | None = None


class Event(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = ""
    description: str = ""
    discovery: DiscoveryMethod | str = ""
    periods: list[str] = Field(default_factory=list)
    driver_ids: list[str] = Field(default_factory=list)
    recurrence: Recurrence | str = "unknown"
    evidence: list[str] = Field(default_factory=list)
    status: EventStatus | str = "confirmed"
    amount: float | None = None
    bucket: str = ""
    counterparty: str = ""
    department: str = ""
    account_number: str = ""
    account_label: str = ""
    placeholder: bool = False
    # m1-g3: journal/counterparty comparison (new/gone/up/down/credit)
    prior_amount: float | None = None
    current_amount: float | None = None
    move_label: str = ""
    tx_count: int | None = None
    prior_tx_count: int | None = None
    entry_type: str = ""
    event_kind: str = ""
    tag: str = ""
    uncoded: bool = False


class Link(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = ""
    line_change_id: str = ""
    driver_id: str = ""
    event_id: str = ""
    amount: float | None = None
    how_found: str = ""
    share: float | None = None


class OwnerQuestion(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = ""
    line_change_id: str = ""
    owner: str = ""
    question: str = ""
    status: QuestionStatus | str = "open"
    answer: str = ""
    event_id: str = ""


class ReviewerFlag(BaseModel):
    model_config = ConfigDict(extra="ignore")

    kind: str = ""
    line_change_id: str = ""
    message: str = ""
    amount: float | None = None


class StandardPackage(BaseModel):
    """Evidence stamp: only these records may appear in prose."""

    model_config = ConfigDict(extra="ignore")

    line_changes: list[LineChange] = Field(default_factory=list)
    drivers: list[Driver] = Field(default_factory=list)
    events: list[Event] = Field(default_factory=list)
    links: list[Link] = Field(default_factory=list)
    owner_questions: list[OwnerQuestion] = Field(default_factory=list)
    reviewer_flags: list[ReviewerFlag] = Field(default_factory=list)
    settings: dict[str, Any] = Field(default_factory=dict)

    def model_dump_jsonable(self) -> dict[str, Any]:
        return self.model_dump(mode="python")
