"""Offline submission checks. No model calls or automatic upload."""
import argparse
from collections import defaultdict
import csv
from decimal import Decimal
import json
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED

from campaignpilot.export import verify,ARRAYS,check,numeric
from campaignpilot.analysis import comparisons,pool
from campaignpilot.groq import ROOT
from campaignpilot.media import digest
from campaignpilot.store import Archive


def usage(events,n):
    groups=defaultdict(list)
    ledger=[e for e in events if e.get("event")=="attempt"]
    for e in ledger:
        if e.get("event")=="attempt" and e.get("run")=="full":
            groups[e["provider"],e["model"]].append(e)
    lines=["# Final execution usage","",
           "Includes full-mode attempts across resumes. Reused pilot checkpoints and earlier cache creation incurred no new calls on cache hits. Counts exclude prior pilot and smoke runs.",
           "Missing provider metering is unknown. Token figures below are reported subtotals.",
           "", "|Provider / model|Calls|Input|Output including thinking|Total|Unmetered|USD|",
           "|---|---:|---:|---:|---:|---:|---:|"]
    attempts=[e for group in groups.values() for e in group]
    def stats(name,events):
        known=[e for e in events if type(e.get("input")) is int and type(e.get("output")) is int]
        a=sum(e["input"] for e in known)
        b=sum(e["output"] for e in known)
        total=sum(e.get("total") or e["input"]+e["output"] for e in known)
        cost=sum((Decimal(e["cost_usd"]) for e in events),Decimal(0)) if all(e.get("cost_usd") is not None for e in events) else None
        lines.append(f"|{name}|{len(events)}|{a}|{b}|{total}|{len(events)-len(known)}|{cost if cost is not None else 'unknown'}|")
        return total,cost
    for (provider,model),group in groups.items():
        stats(provider+" / "+model,group)
    total,cost=stats("Overall",attempts)
    lines.extend(["",f"Reported tokens per scored request = {total/n:.2f} over {n} requests.",
                  f"Estimated USD per request = {cost/n if cost is not None else 'unknown (missing pricing or metering)'}."])
    lines.extend(["","## Cost basis and coverage","",
        "The participant describes a free-tier run. Assuming every request remained on the free tier, "
        "estimated API charges are USD 0.00 total and USD 0.00 per scored request. "
        "No billing export or invoice was available to verify actual charges. The offline correction pass made zero API calls.",
        "Paid-equivalent cost is unknown without verified rates. For each row below multiply metered millions "
        "by the applicable USD rate per million and sum across models. Divide by the scored count for unit cost. "
        "Unreported cache counts are treated as ordinary input for this estimate. Unmetered attempts and modalities "
        "with distinct rates may change the total. No price is assumed for missing metering.",""])
    for (provider,model),group in groups.items():
        cached=sum(e.get("cached_tokens") or 0 for e in group)
        regular=sum(e.get("input") or 0 for e in group)-cached
        output=sum(e.get("output") or 0 for e in group)
        lines.append(f"- {provider} / {model} USD equivalent = {regular/1e6:.6f} × input rate + {cached/1e6:.6f} × cache rate + {output/1e6:.6f} × output rate.")
    lines.extend(["","## Journal coverage including development","",
        "The following inclusive totals overlap full execution. Earlier pilot, development and cache-building costs cannot be uniquely apportioned to reused decisions. Incremental offline API cost was USD 0.00.",
        "", "|Provider / model|Calls|Input|Output including thinking|Total|Unmetered|USD|",
        "|---|---:|---:|---:|---:|---:|---:|"])
    for pair in sorted({(e["provider"],e["model"]) for e in ledger}):
        stats(" / ".join(pair),[e for e in ledger if (e["provider"],e["model"])==pair])
    stats("Journal",ledger)
    return "\n".join(lines)+"\n"


def verify_decision(row,ev,item):
    check(row,ev)
    if item["row"]!=row or item["trace"]["as_of"]!=ev.request["as_of"] or item["trace"]["case_id"]!=row["case_id"]:
        raise ValueError("Trace mismatch")
    issues=list(item["review"]["issues"])
    from campaignpilot.quality import defects,decide
    issues.extend(defects(ev,item,decide(ev)))
    metrics={(m["scope"]["scope_id"],m["ad_variant_id"]):m for m in row["decision_metrics_json"]}
    # Rebuild delivery cohorts from fresh, cutoff-filtered evidence, not from the plan.
    cohorts=defaultdict(list)
    for delivery in ev.current["delivery_report"]:
        cohorts[delivery["scope_id"],delivery["ad_id"]].append(delivery["delivery_id"])
    for pair,m in metrics.items():
        try:
            actual=pool(ev,cohorts[pair])
        except ValueError:
            issues.append("Incompatible or missing delivery cohort for "+str(pair))
            continue
        if (numeric(actual["spend"])!=m["spend_usd"] or actual["outcomes"]!=m["qualifying_outcomes"]
                or numeric(actual["secondary"])!=m["secondary"]["value"]
                or actual["passes"]!=m["secondary"]["meets_limit"]):
            issues.append("Metric mismatch against delivery records for "+str(pair))
        if actual["primary"] is not None and numeric(actual["primary"])!=m["primary"]["value"]:
            issues.append("Reconcile primary metric and signed value for "+str(pair))
    observed={t["comparison_id"]:t for t in comparisons(ev)}
    analyzed={t["comparison_id"]:t for t in row["comparisons_json"] if t["status"]=="analyzed"}
    if set(observed)!=set(analyzed):
        issues.append("Check coverage of eligible comparisons")
    for k,t in observed.items():
        if k in analyzed and (t["arms"]!=analyzed[k]["arms"] or t["finding"] not in analyzed[k]["finding"]):
            issues.append("Comparison finding not reproducible for "+k)
    for a in row["allocations_json"]:
        m=metrics.get((a["scope"]["scope_id"],a["ad_variant_id"]))
        if not m or m["primary"]["status"]!="confirmed" or m["secondary"]["meets_limit"] is not True:
            issues.append("Verify funded cohort and pooled safety against terms")
    for test in row["comparisons_json"]:
        if test.get("fits_budget") is False or test.get("fits_deadline") is False:
            issues.append("Proposed experiment cannot proceed within stated constraints")
    for c in row["creative_recommendations_json"]:
        aid=c["ad_variant_id"]
        copies=[a["ad_copy"] or "" for a in ev.current["ads"] if a["ad_id"]==aid]
        for v in item["review"]["visuals"].get(aid,[]):
            if v["review"]["verdict"]=="supported":
                copies.extend(v["ledger"].values())
        if not any(t and (c["reference"] in t or c["reference"].endswith("s "+t)) for t in copies):
            issues.append("Creative reference needs independent verification")
    return list(dict.fromkeys(issues))


def evaluate(folder,archive,ids):
    csv_path=folder/"output.csv"
    verify(csv_path,archive,ids)
    report=["# Scored decision evaluation","","Structural checks cover cutoff identity, evidence references, scope, budget, caps, reported safety and proposed tests. REVIEW preserves unresolved semantic findings. Revised decisions include historical warnings from superseded recommendations. VALIDATED denotes the listed checks only.",""]
    with csv_path.open(encoding="utf8",newline="") as f:
        for row in csv.DictReader(f):
            key=row["case_id"]
            for name in ARRAYS:
                row[name]=json.loads(row[name])
            row["unallocated_budget_usd"]=float(row["unallocated_budget_usd"])
            item=json.loads((folder/"traces"/(digest(key.encode())+".json")).read_text(encoding="utf8"))
            issues=verify_decision(row,archive.retrieve(key),item)
            detail=" | ".join(" ".join(x.split()) for x in issues) or "Scope, budget and cited evidence checks passed"
            if item["review"].get("answer_origin"):
                detail="Offline evidence revision. Prior concerns and current checks follow. "+detail
            report.append(f"- {key} — {'REVIEW' if issues else 'VALIDATED'} — {detail}")
    reports=folder/"evaluation"
    reports.mkdir(exist_ok=True)
    events=map(json.loads,(ROOT/"usage.jsonl").read_text(encoding="utf8").splitlines())
    for name,content in [("evaluation","\n".join(report)+"\n"),("usage_report",usage(events,len(ids)))]:
        (reports/(name+".md")).write_text(content,encoding="utf8",newline="\n")


def main(argv=None):
    parser=argparse.ArgumentParser()
    parser.add_argument("--package",action="store_true")
    parser.add_argument("--transcript",action="store_true")
    args=parser.parse_args(argv)
    if args.transcript:
        with ZipFile("agent-trace.zip") as trace:
            if not trace.namelist() or trace.testzip():
                raise ValueError("Invalid coding trace")
        with ZipFile("chat_transcript.zip","x",ZIP_DEFLATED) as z:
            for name in ("log.txt","agent-trace.zip"):
                z.write(name)
        return
    folder=Path("phase5/full")
    with Archive(scored_only=True) as archive:
        ids=[k for k,(name,_) in archive.requests.items() if name=="marketing_requests.csv"]
        if len(ids)!=500:
            raise ValueError("Scored input incomplete")
        evaluate(folder,archive,ids)
    if args.package:
        if Path("output.csv").exists():
            raise FileExistsError("Archive existing output.csv first")
        code=Path("code")
        with ZipFile("code.zip","x",ZIP_DEFLATED) as z:
            for path in [*code.glob("*.py"),*(code/"campaignpilot").glob("*.py"),code/"requirements.txt",Path("README.md"),code/"visual_review.json",code/"placement_observations.json"]:
                z.write(path,path.as_posix())
            for name in ("evaluation.md","usage_report.md"):
                z.write(folder/"evaluation"/name,"evaluation/"+name)
            for key in ids:
                name=digest(key.encode())+".json"
                z.write(folder/"traces"/name,"evaluation/traces/"+name)
        with ZipFile("code.zip") as z:
            if z.testzip():
                raise ValueError("Archive verification failed")
        with Path("output.csv").open("xb") as output:
            output.write((folder/"output.csv").read_bytes())


if __name__=="__main__":
    main()
