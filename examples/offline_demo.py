"""A fictional bike shop choosing among fixed-price workshop promotions."""
import sys
from copy import deepcopy
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
from campaignpilot.evidence import Evidence
from campaignpilot.optimizer import Leg, Option, Safety, solve
from campaignpilot.validation import validate


def main():
    # Each row gives booking cost in cents, expected signups and cancellations
    # per 100 prior registrations. All inputs are synthetic.
    offers = {
        "search": (6000, 12, 4),
        "newsletter": (5000, 11, 5),
        "community": (4000, 7, 2),
        "display": (3000, 16, 9),
    }
    budget, shared = 12000, 9000
    group = frozenset(("search", "newsletter"))
    scope = "bike-workshop"
    rule = Safety("<=", Fraction(5))
    evidence = Evidence(dict(case_id="workshop", budget_usd=budget / 100))
    evidence.current["case_scopes"].append(
        dict(scope_id=scope, eligible=1, max_spend_usd=budget / 100)
    )
    evidence.current["shared_caps"].append(
        dict(ad_ids=sorted(group), max_spend_usd=shared / 100)
    )
    options = []
    for name, (price, signups, cancellations) in offers.items():
        evidence.current["ads"].append(dict(ad_id=name, ad_source="campaign"))
        evidence.current["delivery_report"].append(dict(scope_id=scope, ad_id=name))
        leg = Leg(scope, name, price, signups, cancellations, 100)
        options.append(Option(name, (leg,)))

    result = solve(options, budget, {group: shared}, [rule], "max_confirmed_outcomes")

    def booking(name):
        return dict(ad_variant_id=name, scope=dict(scope_id=scope),
                    allocation_usd=offers[name][0] / 100)

    plan = dict(case_id=evidence.request["case_id"],
                allocations_json=[booking(name) for name in result["selected"]],
                unallocated_budget_usd=result["unallocated"] / 100,
                decision_metrics_json=[], creative_recommendations_json=[],
                comparisons_json=[], evidence_refs_json=[],
                rationale="Maximize signups subject to cancellation and spending limits.")
    validate(plan, evidence)
    print("Synthetic workshop campaign | cancellation ceiling 5%")
    for name in result["selected"]:
        print(f"  {name}: ${offers[name][0] / 100:.2f}")
    for name in result["rejected"]:
        print(f"  Excluded {name}: {offers[name][2]}% cancellations")
    print(f"Projected signups: {result['score']}")
    print(f"Unspent: ${result['unallocated'] / 100:.2f}")
    print("Allocation validated.")

    # Keep the budget balanced but violate the shared spending cap.
    invalid = deepcopy(plan)
    invalid["allocations_json"] = [booking(name) for name in sorted(group)]
    invalid["unallocated_budget_usd"] = (budget - sum(offers[n][0] for n in group)) / 100
    try:
        validate(invalid, evidence)
    except ValueError as error:
        if str(error) != "Exceeded spending or capacity limit":
            raise
        print(f"Negative control rejected: {error}")
    else:
        raise AssertionError("Shared-cap violation went undetected")


if __name__ == "__main__":
    main()
