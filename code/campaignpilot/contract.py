"""Wire types for dataset/output_json.md. Forecast extensions are request-specific."""
from typing import Literal, NotRequired, TypedDict


class Scope(TypedDict):
    scope_id: str


class Placement(TypedDict):
    ad_variant_id: str
    scope: Scope


class Allocation(Placement):
    allocation_usd: float


class Metric(TypedDict):
    name: str
    value: float | None
    unit: str
    status: Literal["confirmed", "pending", "unavailable", "partial_window", "projected"]


class Secondary(Metric):
    operator: Literal["<=", ">="]
    limit: float
    meets_limit: bool | None


class Decision(Placement):
    primary: Metric
    secondary: Secondary
    spend_usd: NotRequired[float]
    qualifying_outcomes: NotRequired[int | None]


class Creative(TypedDict):
    ad_variant_id: str | None
    element: str
    proposed_change: str
    reference: NotRequired[str]
    reason: NotRequired[str]
    source_id: NotRequired[str]


class Comparison(TypedDict):
    arms: list[str]
    varied: list[str]
    held_fixed: list[str]


class Analyzed(Comparison):
    status: Literal["analyzed"]
    comparison_id: str
    finding: str


class Proposed(Comparison):
    status: Literal["proposed"]
    comparison_id: None
    decision_rule: str
    estimated_cost_usd: NotRequired[float]
    available_for_test_usd: NotRequired[float]
    fits_budget: NotRequired[bool]
    fits_deadline: NotRequired[bool]


class Reference(TypedDict):
    source_id: str
    detail: str


class Plan(TypedDict):
    case_id: str
    allocations_json: list[Allocation]
    unallocated_budget_usd: float
    decision_metrics_json: list[Decision]
    creative_recommendations_json: list[Creative]
    comparisons_json: list[Analyzed | Proposed]
    evidence_refs_json: list[Reference]
    rationale: str


HEADER = tuple(Plan.__annotations__)
