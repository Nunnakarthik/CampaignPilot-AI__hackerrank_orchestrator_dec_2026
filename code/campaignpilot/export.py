"""Validate both decoded decisions and the exact round-tripped CSV."""
import csv
from fractions import Fraction
import json

from .contract import HEADER
from .validation import validate

ARRAYS = tuple(k for k in HEADER if k.endswith("_json"))


def numeric(x):
    return None if x is None else round(float(Fraction(str(x))), 6)


def wire(ev, plan):
    r = ev.request
    refs = {e["source_id"]:e["reason"] for e in ev.audit if e["action"]=="used"}
    refs.update({x["source_id"]:x["detail"] for x in plan.get("evidence_refs_json",[])})
    allocations = [dict(ad_variant_id=a["ad_id"],scope=dict(scope_id=a["scope_id"]),
                        allocation_usd=a["cents"]/100) for a in plan["allocations"]]
    metrics = []
    for m in plan["metrics"]:
        metrics.append(dict(ad_variant_id=m["ad_id"],scope=dict(scope_id=m["scope_id"]),
            spend_usd=numeric(m["spend"]),qualifying_outcomes=m["outcomes"],
            primary=dict(name=r["objective"],value=numeric(m["primary"]),
                         unit="count" if r["objective"]=="max_confirmed_outcomes" else "USD",status=m["status"]),
            secondary=dict(name=r["secondary_metric"],value=numeric(m["secondary"]),unit="percent",
                           status=m["safety"],operator=r["secondary_operator"],
                           limit=float(r["secondary_limit_pct"]),meets_limit=m["passes"])))
        if m.get("authorization"):
            metrics[-1]["authorization_bounds"]=m["authorization"]
    comparisons = []
    for x in plan.get("comparisons_json",plan["comparisons"]):
        if x["status"]=="proposed":
            comparisons.append(x)
            continue
        test = {k:x[k] for k in ("status","comparison_id","arms","varied","held_fixed","finding")}
        for arm, group in x["metrics"].items():
            for m in group.get("separate",[group]):
                test["finding"] += (f' {arm} {", ".join(m["deliveries"])}: {m["status"]}, '
                    f'{m["outcomes"]} outcomes on USD {numeric(m["spend"])}, '
                    f'{m["safety"]} secondary {m["numerator"]}/{m["denominator"]}, passes {m["passes"]}.')
        for aid,obs in plan.get("handoff",{}).items():
            if any(obs["delivery"] in group["deliveries"] for group in x["metrics"].values()):
                test["finding"]+=f' {aid} at {obs["ms"]/1000:.3f}s: {obs["detail"]}'
        comparisons.append(test)
    explanation = plan.get("rationale") or plan["solution"]["reason"]+"."
    for a in allocations:
        m = next(x for x in metrics if x["scope"]==a["scope"] and x["ad_variant_id"]==a["ad_variant_id"])
        if m["secondary"]["value"] is None:
            explanation+=f' {a["ad_variant_id"]} has {m["qualifying_outcomes"]} qualifying outcomes. Historical safety remains {m["secondary"]["status"]}.'
            continue
        explanation += (f' {a["ad_variant_id"]} in {a["scope"]["scope_id"]} recorded '
                        f'{m["qualifying_outcomes"]} qualifying outcomes and {m["secondary"]["value"]}% {r["secondary_metric"]}.')
    for c in plan.get("creative_recommendations_json",[]):
        explanation += " "+c.get("reason","")
    return dict(case_id=r["case_id"],allocations_json=allocations,
        unallocated_budget_usd=plan["solution"]["unallocated"]/100,decision_metrics_json=metrics,
        creative_recommendations_json=plan.get("creative_recommendations_json",[]),
        comparisons_json=comparisons,evidence_refs_json=[dict(source_id=k,detail=v) for k,v in sorted(refs.items())],
        rationale=" ".join(explanation.split()))


def check(row, ev):
    validate(row,ev)
    selected = {e["source_id"] for e in ev.audit if e["action"]=="selected"}
    refs = {x["source_id"] for x in row["evidence_refs_json"]}
    if not row["rationale"].strip() or not refs or refs-selected:
        raise ValueError("Missing rationale or unsupported source")
    for m in row["decision_metrics_json"]:
        r = ev.request
        s = m["secondary"]
        if (m["primary"]["name"],s["name"],s["operator"],s["limit"]) != (
                r["objective"],r["secondary_metric"],r["secondary_operator"],float(r["secondary_limit_pct"])):
            raise ValueError("Wrong request metric")
    for c in row["creative_recommendations_json"]:
        if c.get("source_id") not in refs or not c.get("reference"):
            raise ValueError("Unsupported creative")
    for t in row["comparisons_json"]:
        if (len(set(t["arms"]))<2 or not t["held_fixed"] or not t["varied"] or
                (t["status"]=="analyzed" and t["comparison_id"] not in refs)):
            raise ValueError("Incomplete comparison")
    json.dumps(row,allow_nan=False)


def compact(x):
    return json.dumps(x,ensure_ascii=False,separators=(",",":"),allow_nan=False)


def verify(path, archive, ids):
    if b"\r" in path.read_bytes():
        raise ValueError("Expected LF")
    with path.open(encoding="utf8",newline="") as f:
        reader = csv.DictReader(f)
        if tuple(reader.fieldnames or ())!=HEADER:
            raise ValueError("Wrong header")
        seen = set()
        for row in reader:
            k = row["case_id"]
            if k in seen or k not in ids or None in row or None in row.values():
                raise ValueError("Invalid case coverage or row width")
            seen.add(k)
            for key in ARRAYS:
                value = json.loads(row[key])
                if compact(value)!=row[key]:
                    raise ValueError("Noncompact JSON")
                row[key] = value
            row["unallocated_budget_usd"] = float(row["unallocated_budget_usd"])
            check(row, archive.retrieve(k))
        if seen!=set(ids):
            raise ValueError("Missing case")


def publish(path, archive, ids, rows):
    if tuple((archive.root/"output.csv").read_text(encoding="utf-8-sig").strip().split(","))!=HEADER:
        raise ValueError("Template mismatch")
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w",encoding="utf8",newline="") as f:
        writer = csv.DictWriter(f,fieldnames=HEADER,lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({k:compact(v) if k in ARRAYS else v for k,v in row.items()})
    verify(tmp,archive,ids)
    tmp.replace(path)
