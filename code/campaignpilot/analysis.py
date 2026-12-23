from collections import defaultdict
from datetime import timedelta
from fractions import Fraction as F

from .metrics import cost_per_outcome, number, ratio, net, secondary, status


def bounds(observed, unresolved, denominator):
    """Rate interval only for a fixed cohort with known outstanding reviews."""
    if None in (observed, unresolved, denominator) or denominator <= 0:
        return None
    if min(observed, unresolved) < 0 or observed+unresolved > denominator:
        raise ValueError("Invalid outstanding reviews")
    return (F(100*observed, denominator), F(100*(observed+unresolved), denominator))


def capacity_cents(capacity, spend, outcomes):
    if capacity is None or not outcomes or spend <= 0:
        return None
    return number(spend)*100*capacity // outcomes


def pool(ev, ids, *, days=None, value=None, incentive=None):
    ids = tuple(ids)
    if not ids or len(set(ids)) != len(ids):
        raise ValueError("Empty or duplicated delivery")
    deliveries = {d["delivery_id"]: d for d in ev.current["delivery_report"]}
    spend = sum(number(deliveries[i]["spend_usd"]) for i in ids)
    outcomes = [ev.report(i)["row"] for i in ids]
    reviews = [ev.report(i, True)["row"] for i in ids]
    for rows, fields in ((outcomes, ("event", "measurement_definition")), (reviews, ("metric", "window_days"))):
        def dimension(r,k):
            v=r.get(k)
            if k=="measurement_definition" and (v or "").startswith("Signed return reconciliation.") and "removed from the retained-order " in v and v.endswith(("count.","total.")):
                return None
            return v
        if len({tuple(dimension(r,k) for k in fields) for r in rows if r}) > 1:
            raise ValueError("Incompatible measurement definitions")
    def state(rows, key):
        states = {status(r, key, days) for r in rows}
        return next(s for s in ("unavailable", "pending", "partial_window", "confirmed") if s in states)
    primary, safety = state(outcomes, "count"), state(reviews, "numerator")
    count = sum(r["count"] for r in outcomes) if primary == "confirmed" else None
    n = d = None
    rate = passed = None
    req = ev.request
    if safety in ("confirmed", "partial_window"):
        n, d = (sum(r[k] for r in reviews) for k in ("numerator", "denominator"))
        check = secondary(dict(report_id="pool", numerator=n, denominator=d),
                          req["secondary_operator"], req["secondary_limit_pct"])
        rate = check["value"]
        if safety == "confirmed":
            passed = check["meets_limit"]
    value = req.get("outcome_value_usd") or None if value is None else value
    incentive = req.get("incentive_cost_usd") or 0 if incentive is None else incentive
    cpo = cost_per_outcome(spend, count)
    metric = {"cost_per_outcome": cpo, "max_confirmed_outcomes": count,
              "net_value": net(count, value, spend, incentive)}[req["objective"]]
    return dict(deliveries=ids, sources=ids+tuple(r["report_id"] for r in outcomes+reviews if r),
                spend=spend, outcomes=count, cpo=cpo, primary=metric,
                status="unavailable" if metric is None and primary == "confirmed" else primary,
                secondary=rate, safety=safety, numerator=n, denominator=d, passes=passed)


def comparisons(ev):
    groups = defaultdict(lambda: defaultdict(list))
    for row in ev.current["ab_tests"]:
        groups[row["comparison_id"]][row["arm_id"]].append(row)
    deliveries = {d["delivery_id"]: d for d in ev.current["delivery_report"]}
    scopes = {s["scope_id"]: s for s in ev.current["case_scopes"]}
    results = []
    for key, arms in groups.items():
        issues, stats, seen = set(), {}, set()
        dimensions = defaultdict(list)
        records = [r for rows in arms.values() for r in rows]
        methods = [r["assignment_method"] for r in records]
        randomized = all(any(p in m.lower() for p in ("drew its control group at random", "received a randomized share", "eligibility was established before randomization. subjects were assigned to mutually exclusive arms"))
                         for m in methods)
        if not randomized:
            issues.add("random assignment not established")
        if len(arms) < 2:
            issues.add("missing arm")
        for arm, rows in arms.items():
            ids = [r["delivery_id"] for r in rows]
            ds = [deliveries[i] for i in ids]
            for k in ("country", "region", "audience", "platform", "channel", "device", "os", "language", "age_band"):
                dimensions[k].append({scopes[d["scope_id"]].get(k) for d in ds})
            dimensions["date"].append({d["delivery_date"] for d in ds})
            overlap = any("overlap" in r["assignment_method"].lower() for r in rows)
            unsafe = overlap or seen.intersection(ids) or (len(ids)>1 and not all(
                "disjoint" in r["assignment_method"].lower() or
                "assignment roster passed deduplication and no replacements joined" in r["assignment_method"].lower() for r in rows))
            seen.update(ids)
            try:
                if unsafe:
                    raise ValueError("independence unresolved")
                stats[arm] = pool(ev, ids)
                if stats[arm]["status"] != "confirmed" or stats[arm]["safety"] != "confirmed":
                    issues.add("incomplete metrics")
            except ValueError as err:
                issues.add(str(err))
                stats[arm] = dict(deliveries=ids, separate=[pool(ev, [i]) for i in ids])
        issues.update(k for k, sets in dimensions.items() if any(x != sets[0] for x in sets))
        changes = [r["changed_element"] for r in records]
        if any("both " in x.lower() or (" and " in x.split(". ")[-1].lower() and "verify the treatment" not in x.lower()) for x in changes):
            issues.add("multiple elements possible")
        results.append(dict(status="analyzed", comparison_id=key, arms=list(arms), metrics=stats,
            assignment=methods, randomized=randomized, varied=changes, held_fixed=[r["held_fixed"] for r in records],
            confounds=sorted(issues), finding="Observed arm results only. " +
            ("Review " + ", ".join(sorted(issues)) if issues else "Randomized variant comparison. Verify isolation before element attribution.")
            + " " + " ".join(f"{arm} {m.get('outcomes')} outcomes on USD {m.get('spend')}, primary {m.get('primary')}, "
               f"secondary {m.get('secondary')}%, passes {m.get('passes')}." if "separate" not in m
               else f"{arm} cannot be pooled." for arm, m in stats.items())))
    return results


def propose(control, treatment, change, fixed, primary, guardrail, available, per_arm, fee=0,
            *, required=None, capacity=None, daily=None, start=None, delay=None, deadline=None):
    if not all((control, treatment, change, fixed, primary, guardrail)) or control == treatment or not isinstance(change, str):
        raise ValueError("Need distinct arms and one isolated change")
    if min(number(available), number(per_arm), number(fee)) < 0:
        raise ValueError("Negative experiment term")
    cost = 2*number(per_arm)+number(fee)
    result = dict(status="proposed", comparison_id=None, arms=[control, treatment], varied=[change],
        held_fixed=list(fixed), decision_rule=f"Switch after settlement if {primary} and {guardrail}.",
        estimated_cost_usd=float(cost), available_for_test_usd=float(available), fits_budget=cost<=number(available))
    if required is not None:
        if required <= 0 or capacity is None or not daily or daily < 0:
            raise ValueError("Unresolved enrollment")
        days = (required+daily-1)//daily
        result.update(required_per_arm=required, capacity_per_arm=capacity, delivery_days=days,
                      fits_capacity=required<=capacity)
        if start and delay is not None and delay >= 0:
            ready = start+timedelta(days=days+delay)
            result.update(result_date=ready.isoformat(), reporting_days=delay)
            if deadline:
                result.update(start_date=start.isoformat(),deadline=deadline.isoformat(),daily_per_arm=daily)
                result["fits_deadline"] = ready<=deadline and required<=capacity
    if deadline and "fits_deadline" not in result:
        raise ValueError("Unresolved timing")
    return result
