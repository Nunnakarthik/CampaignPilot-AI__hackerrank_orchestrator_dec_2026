"""Independent offline audit of frozen sample decisions. No imports from the agent."""
from collections import Counter
import csv
from fractions import Fraction as F
import json
import os
from pathlib import Path
import sqlite3

root = Path(os.getenv("CP_DATASET", "dataset"))
import sys
phase4 = "--phase4" in sys.argv
prefix = "phase4" if phase4 else "phase3"
plans = json.loads(Path(prefix+"-decisions.json").read_text(encoding="utf8"))


def records(name):
    with (root / name).open(encoding="utf-8-sig", newline="") as f:
        return {r["case_id"]: r for r in csv.DictReader(f)}


def read(table):
    db = sqlite3.connect((root / (table+".sqlite")).resolve().as_uri()+"?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in db.execute(f"SELECT * FROM {table}")]
    finally:
        db.close()


def num(x):
    return None if x is None else F(str(x))


def audit(p):
    k = p["case_id"]
    r, gold = requests[k], answers[k]
    cut = r["as_of"]
    scopes = {s["scope_id"]: s for s in scope_rows if s["case_id"] == k and s["eligible"]}
    ds = {d["delivery_id"]: d for d in delivery_rows if d["scope_id"] in scopes and d["delivery_date"] <= cut}
    limits = {}
    for l in sorted(limit_rows, key=lambda l: (l["effective_on"], l["reported_on"])):
        if l["scope_id"] in scopes and max(l["effective_on"], l["reported_on"]) <= cut:
            limits[l["scope_id"], l["ad_id"]] = l
    actual, targets, spent = Counter(), Counter(), Counter()
    for x in p["allocations"]:
        actual[x["scope_id"], x["ad_id"]] += x["cents"]
        spent[x["scope_id"]] += x["cents"]
    for x in json.loads(gold["allocations_json"]):
        targets[x["scope"]["scope_id"], x["ad_variant_id"]] += num(x["allocation_usd"])*100
    valid = {(d["scope_id"], d["ad_id"]) for d in ds.values() if d["ad_id"] in client[r["campaign_id"]]}
    checks = dict(allocation=actual == targets, budget=p["solution"]["unallocated"] >= 0 and
                  sum(actual.values())+p["solution"]["unallocated"] == num(r["budget_usd"])*100,
                  eligibility=set(actual)<=valid, primary=True, secondary=True, grounding=True)
    for pair, amount in actual.items():
        for row, total in ((limits.get(pair, {}), amount), (scopes.get(pair[0], {}), spent[pair[0]])):
            if amount <= 0 or row.get("remaining_capacity") == 0 or (row.get("max_spend_usd") is not None
                    and total > num(row["max_spend_usd"])*100):
                checks["eligibility"] = False
    expected = {k, r["campaign_id"], *scopes, *(l["limit_id"] for l in limits.values())}
    cited = set(p["citations"])
    seen = set()
    for m in p["metrics"]:
        pair = m["scope_id"], m["ad_id"]
        ids = {i for i, d in ds.items() if (d["scope_id"], d["ad_id"]) == pair}
        seen.update(ids)
        expected.update(ids)
        checks["grounding"] &= set(m["deliveries"]) == ids
        def latest(rows, key, value):
            selected = {}
            for row in rows:
                if (row["delivery_id"] in ids and row[key] == value and row["reported_on"] <= cut
                        and row.get("stage","outcome") == "outcome"):
                    selected[row["delivery_id"]] = row
            return list(selected.values())
        os_ = latest(outcomes,"event",r["success_event"])
        ss = latest(reviews,"metric",r["secondary_metric"])
        refs = ids | {x["report_id"] for x in os_+ss}
        expected.update(refs)
        checks["grounding"] &= set(m["sources"]) == refs
        cost = sum(num(ds[d]["spend_usd"]) for d in ids)
        n = sum(x["count"] for x in os_) if len(os_) == len(ids) and all(x["count"] is not None for x in os_) else None
        value = n
        if r["objective"] == "cost_per_outcome":
            value = cost/n if n else None
        if r["objective"] == "net_value" and n is not None:
            value = n*(num(r["outcome_value_usd"])-num(r["incentive_cost_usd"] or 0))-cost
        checks["primary"] &= m["status"] == ("confirmed" if value is not None else
            "pending" if any(x["settles_on"] for x in os_) else "unavailable")
        checks["primary"] &= (num(m["primary"]), m["outcomes"], num(m["spend"])) == (value,n,cost)
        rate = passed = None
        if len(ss)==len(ids) and all(x["numerator"] is not None and x["denominator"] for x in ss):
            rate = F(100*sum(x["numerator"] for x in ss),sum(x["denominator"] for x in ss))
            limit = num(r["secondary_limit_pct"])
            passed = rate <= limit if r["secondary_operator"] == "<=" else rate >= limit
        checks["secondary"] &= m["safety"] == ("confirmed" if rate is not None else
            "pending" if any(x["settles_on"] for x in ss) else "unavailable")
        checks["secondary"] &= (num(m["secondary"]),m["passes"]) == (rate,passed) and (pair not in actual or passed is True)
    tests = [t for t in experiments if t["delivery_id"] in ds and t["reported_on"]<=cut]
    if tests or p["comparisons"]:
        ids = {t["comparison_id"] for t in tests}
        expected.update(ids)
        checks["comparison"] = ids == {c["comparison_id"] for c in p["comparisons"]}
        for c in p["comparisons"]:
            rows = [t for t in tests if t["comparison_id"]==c["comparison_id"]]
            checks["comparison"] &= set(c["arms"]) == {t["arm_id"] for t in rows}
            checks["comparison"] &= c["randomized"] == all("at random" in t["assignment_method"].lower()
                    or "randomized share" in t["assignment_method"].lower() for t in rows)
            if len({ds[t["delivery_id"]]["delivery_date"] for t in rows})>1:
                checks["comparison"] &= "date" in c["confounds"]
            for t in rows:
                arm = c["metrics"][t["arm_id"]]
                checks["comparison"] &= (t["delivery_id"] in arm["deliveries"] and t["changed_element"] in c["varied"]
                                         and t["held_fixed"] in c["held_fixed"] and t["assignment_method"] in c["assignment"])
                checks["comparison"] &= arm in [{k:v for k,v in m.items() if k not in ("scope_id","ad_id")} for m in p["metrics"]]
                if "both " in t["changed_element"].lower():
                    checks["comparison"] &= bool(c["confounds"])
    checks["grounding"] &= expected == cited and seen == set(ds)
    sources = {k:r["question"], **{l["limit_id"]:l["reason"] for l in limits.values()}}
    structured = {s["scope_id"]:s for s in scope_rows if s["case_id"]==k}
    structured.update({l["limit_id"]:l for l in limits.values()})
    for term in p["intent"]["terms"]:
        src, quote = term["source"], term["quote"]
        if src == r["campaign_id"]:
            checks["grounding"] &= any(quote in brief for brief in briefs if r["campaign_id"] in brief)
        elif src in sources and quote in sources[src]:
            continue
        elif src==k:
            checks["grounding"] &= json.loads(quote).items() <= r.items()
        elif src in structured:
            checks["grounding"] &= json.loads(quote)==structured[src]
        else:
            checks["grounding"] &= any(t["comparison_id"]==src and json.loads(quote)==t for t in tests)
    if phase4:
        from semantic import evaluate
        extra = {}
        review = k in outstanding or bool(p["creative_recommendations_json"])
        if review:
            try:
                extra = evaluate(p,r,root,ad_catalog,segments,scopes,limits)
            except (ValueError,KeyError,TypeError,IndexError,ZeroDivisionError):
                extra = dict(creative_grounding=False,isolation=False,feasibility=False)
        checks.update(extra)
        if json.loads(gold["creative_recommendations_json"]):
            checks["creative_coverage"] = bool(p["creative_recommendations_json"])
        if any(x["status"]=="proposed" for x in json.loads(gold["comparisons_json"])):
            checks["proposal_coverage"] = all(extra.get(key,False) for key in ("isolation","switching_rule","feasibility"))
        checks["allocation_regression_free"] = p["allocations"]==baseline[k]
        verdict = "FAIL" if not all(checks.values()) else "REVIEW" if review else "PASS_LIMITED"
        return dict(case_id=k,checks=checks,verdict=verdict,previously_incomplete=k in outstanding,
                    judgment="Independent semantic review pending" if review else "Numerical and provenance checks only",
                    limitations=["No live model inference","No audio review"])
    limitations = list(p["warnings"])
    if json.loads(gold["creative_recommendations_json"]):
        checks["creative_coverage"] = bool(p.get("creative_recommendations"))
        limitations.append("Creative recommendation missing. No visual or live model review.")
    if any(x["status"] == "proposed" for x in json.loads(gold["comparisons_json"])):
        checks["proposal_coverage"] = any(x["status"] == "proposed" for x in p["comparisons"])
        limitations.append("No reviewed creative hypothesis supplied to proposal engine.")
    return dict(case_id=k, checks=checks, limitations=limitations)


requests, answers = records("sample_marketing_requests.csv"), records("sample_output.csv")
assert len(plans)==len(requests) and {p["case_id"] for p in plans}==requests.keys()
scope_rows, delivery_rows, limit_rows, experiments = map(read, ("case_scopes","delivery_report","ad_limits","ab_tests"))
client = {r["campaign_id"]:set() for r in requests.values()}
for ad in read("ads"):
    if ad["ad_source"]=="campaign":
        client[ad["campaign_id"]].add(ad["ad_id"])
outcomes, reviews = [sorted(read(t), key=lambda x:x["reported_on"]) for t in ("outcome_reports","secondary_reports")]
briefs = [p.read_text(encoding="utf8") for p in (root/"campaign_briefs").glob("*.md")]
if phase4:
    old = json.loads(Path("phase3-evaluation.json").read_text(encoding="utf8"))
    outstanding = {c["case_id"] for c in old["cases"] if not all(c["checks"].values())}
    baseline = {p["case_id"]:p["allocations"] for p in json.loads(Path("phase3-decisions.json").read_text(encoding="utf8"))}
    ad_catalog = {a["ad_id"]:a for a in read("ads")}
    segments = {s["segment_report_id"]:s for s in read("video_segment_metrics")}
cases = [audit(p) for p in plans]
summary = {key:dict(passed=sum(c["checks"].get(key,False) for c in cases),
                    applicable=sum(key in c["checks"] for c in cases)) for key in sorted(set().union(*(c["checks"] for c in cases)))}
if phase4:
    from report import render
    render(cases,plans,summary)
print(summary)
print([(c["case_id"], k) for c in cases for k,v in c["checks"].items() if not v])
Path(prefix+"-evaluation.json").write_text(json.dumps(dict(summary=summary, cases=cases),indent=2), encoding="utf8", newline="\n")
