"""Independent checks and deterministic rendering of decision-critical facts."""
from datetime import date, datetime
from fractions import Fraction as F
import re

from .intent import interpret
from .experiments import proposals
from .planner import decide
from .export import wire,check
from .metrics import number


def readout(req):
    """Only an explicit test reporting date, never the campaign booking date."""
    q=req["question"]
    if not re.search(r"\b(test|experiment|arms?|comparison|readout|A/B|result by)\b",q,re.I):
        return None
    token=r"(\d{4}-\d\d-\d\d|[A-Z][a-z]+ \d{1,2}(?:,? \d{4})?)"
    hit=re.search(r"(?:report|settle|read out|result|review is|results? (?:available|ready|due)) (?:by|on) "+token,q,re.I)
    hit=hit or re.search(token+r" (?:result deadline|readout(?: deadline)?|reporting deadline)",q,re.I)
    if not hit:
        return None
    value=hit[1].replace(",","")
    if value[0].isdigit():
        return date.fromisoformat(value).isoformat()
    if len(value.split())==2:
        value+=" "+req["as_of"][:4]
    return datetime.strptime(value,"%B %d %Y").date().isoformat()


def required_test(ev,plan):
    q=ev.request["question"]
    conditional=re.search(r"test for (ad_\d+) only if .*?settled count of zero",q,re.I)
    if conditional:
        aid=conditional[1]
        group=[m for m in plan["metrics"] if m["ad_id"]==aid]
        return bool(group) and all(m["outcomes"]==0 for m in group),aid
    intent=interpret(ev)
    if intent.get("test_price") or intent.get("slot"):
        targets={l["ad_id"] for l in ev.current["ad_limits"] if "test slot" in l["reason"].lower()}
        if not targets:
            targets={l["ad_id"] for l in ev.current["ad_limits"] if "both slots attach" in l["reason"].lower()}
        if not targets:
            targets={l["ad_id"] for l in ev.current["ad_limits"] if "signed placement clearance" in l["reason"].lower()}
        return True,next(iter(targets)) if len(targets)==1 else None
    if re.search(r"recommend a comparison if it addresses|how would you test|propose one follow-up A/B test",q,re.I):
        return True,None
    return None,None


def experiment(ev,plan,rec):
    i=interpret(ev)
    fixed=["audience","placement","offer","destination","CTA","equal spend","all other elements"]
    deadline=readout(ev.request)
    args=(rec["ad_variant_id"],rec["proposed_change"],rec["element"],fixed)
    if i.get("test_price") or i.get("slot"):
        return proposals(i,F(plan["solution"]["unallocated"],100),*args,
                         deadline=date.fromisoformat(deadline) if deadline else None)[0]
    goal={"net_value":"net contribution increases","cost_per_outcome":"cost per qualifying outcome decreases",
          "max_confirmed_outcomes":"confirmed volume increases"}[i.objective]
    return dict(status="proposed",comparison_id=None,arms=list(args[:2]),varied=[args[2]],held_fixed=fixed,
                decision_rule=f"Randomize equally after approval. Switch only after settlement if {goal} for "
                              f"{i.event} and {i.metric} {i.operator} {i.threshold}%.")


def projections(ev,plan):
    """Round projected units down before applying signed per-order economics."""
    out=[]
    for l in ev.current["ad_limits"]:
        if not re.search(r"signed (?:indivisible booking|account finance terms for this full)",l["reason"],re.I):
            continue
        for m in plan["metrics"]:
            if (m["scope_id"],m["ad_id"])!=(l["scope_id"],l["ad_id"]) or not m["spend"] or m["outcomes"] is None:
                continue
            price=number(l["max_spend_usd"])
            units=price*m["outcomes"]//m["spend"]
            text=f'{m["ad_id"]} at USD {float(price):.2f} projects {units} whole qualifying outcomes'
            if ev.request["objective"]=="net_value" and m["outcomes"] and m["primary"] is not None:
                margin=(m["primary"]+m["spend"])/m["outcomes"]
                text+=f' and USD {float(units*margin-price):.2f} net after incentives and booking cost'
            out.append(text+".")
    return out


def explain(ev,plan,tests,semantic=""):
    q=ev.request
    spend=", ".join(f'USD {a["cents"]/100:.2f} on {a["ad_id"]} in {a["scope_id"]}' for a in plan["allocations"])
    parts=[("Allocate "+spend if spend else "Hold rollout spend pending eligibility and clearance")+
           f'. USD {plan["solution"]["unallocated"]/100:.2f} remains after rollout.']
    labels={"cost_per_outcome":"cost per qualifying outcome","net_value":"historical net contribution",
            "max_confirmed_outcomes":"confirmed volume"}
    for m in plan["metrics"]:
        val=m["primary"]
        metric=(m["status"] if val is None else f'{float(val):.2f}')
        if val is None and m["outcomes"]==0:
            metric="undefined (zero outcomes)"
        rate="unavailable" if m["secondary"] is None else f'{float(m["secondary"]):.3f}%'
        passed={True:"passes",False:"fails",None:"unresolved"}[m["passes"]]
        parts.append(f'{m["ad_id"]} in {m["scope_id"]}: {labels[q["objective"]]} {metric}, '
                     f'{q["secondary_metric"]} {rate} ({passed} against {q["secondary_operator"]} {q["secondary_limit_pct"]}%).')
        if re.search("disagree|discrepancy|funnel",q["question"],re.I):
            for r in ev.current["outcome_reports"]:
                if r["delivery_id"] in m["deliveries"] and r["stage"]=="funnel":
                    ev.use(r["report_id"],"Earlier funnel event, not a qualifying outcome")
                    parts.append(f'{r["delivery_id"]} recorded {r["count"]} {r["event"]}, distinct from {q["success_event"]}.')
    parts.extend(plan.get("additional",[]))
    for aid,b in plan.get("bounds",{}).items():
        parts.append(f"{aid} remains pending in {b['report']}. Best case {b['best']:g}%, worst case {b['worst']:g}%. "
                     f"At most {b['additional']} further misroutes fit the limit. "
                     +("Even the upper bound passes. Recheck if the fixed denominator or exposure bound changes." if b["allowed"]
                       else "Defer until adjudication rules out excess misroutes."))
    for aid,observation in plan.get("handoff",{}).items():
        windows=observation.get("windows")
        if windows:
            parts.append(f"{aid} served on {observation['delivery']} in "+", ".join(f"[{lo},{hi}) ms" for lo,hi in windows)+".")
        disposition="meets the placement cue" if observation["match"] else "does not meet the placement cue"
        parts.append(f'{aid} at {observation["ms"]/1000:.3f}s {disposition}. {observation["detail"]}')
    parts.extend(projections(ev,plan))
    for t in tests:
        if t["status"]=="analyzed":
            parts.append("Observed comparison only. "+t["finding"]+" Do not attribute lift to a single edit without verified isolation.")
        elif "fits_budget" in t:
            parts.append(f'The proposed test costs USD {t["estimated_cost_usd"]:.2f} and '
                         +("fits" if t["fits_budget"] else "exceeds")+" the remaining budget.")
            if "fits_deadline" in t:
                parts.append(f'Readout {t["result_date"]} '+("meets" if t["fits_deadline"] else "misses")+
                             f' the test deadline {t["deadline"]}.')
        else:
            parts.append("The proposed comparison requires separate approval before spending.")
    for cap in ev.current["shared_caps"]:
        parts.append(f'The shared cap across {", ".join(cap["ad_ids"])} is USD {cap["max_spend_usd"]}.')
    for d in ev.current["delivery_report"]:
        if d["delivery_id"] not in re.findall(r"\bdelivery_\d+\b",q["question"]):
            continue
        ev.use(d["delivery_id"],"Historical benchmark only")
        events=[]
        for r in ev.current["outcome_reports"]:
            if r["delivery_id"]==d["delivery_id"]:
                ev.use(r["report_id"],"Benchmark event definition")
                events.append(r["event"])
        parts.append(f'{d["delivery_id"]} spent USD {d["spend_usd"]} on reported events {", ".join(events)}. '
                     "Engagement alone does not establish comparable qualified performance or eligibility.")
    # Keep qualitative model observations, never delegate monetary or comparative claims to prose.
    for sentence in re.split(r"(?<=[.!?])\s+",semantic):
        if sentence and re.search("visible|copy|image|frame|caption|artwork",sentence,re.I) and not re.search(r"[\d$%]|\b(?:higher|lower|more|less|cheaper|cost|spend|budget|fund|"
                                      r"allocation|passes|fails|outcomes|rate|deadline|price|profit|orders|"
                                      r"revenue|threshold|contribution|caused|attributed|approval|test)\b",sentence,re.I):
            parts.append(sentence)
    return " ".join(parts)


def defects(ev,item,plan):
    row=item["row"]
    expected={(a["scope_id"],a["ad_id"]):a["cents"] for a in plan["allocations"]}
    actual={(a["scope"]["scope_id"],a["ad_variant_id"]):number(a["allocation_usd"])*100 for a in row["allocations_json"]}
    errors=[]
    if actual!=expected:
        errors.append("rollout allocation differs from verified terms")
    needed,target=required_test(ev,plan)
    proposed=[t for t in row["comparisons_json"] if t["status"]=="proposed"]
    if needed and proposed:
        recs=row["creative_recommendations_json"]
        if not recs or (target and recs[0]["ad_variant_id"]!=target):
            errors.append("experiment target unsupported")
        elif any(proposed[0].get(k)!=v for k,v in experiment(ev,plan,recs[0]).items()
                 if k in ("estimated_cost_usd","fits_deadline","fits_budget","available_for_test_usd","result_date")):
            errors.append("test cost or timing differs from signed terms")
    if needed and not proposed:
        errors.append("missing required experiment")
    if needed is False and (proposed or row["creative_recommendations_json"]):
        errors.append("settled-zero prerequisite not met")
    text=row["rationale"]
    if ev.request["objective"]=="net_value" and re.search(r"\$[\d,]+ contribution|yielding \$[\d,]+",text,re.I) and "historical net contribution" not in text:
        errors.append("gross contribution used in place of net")
    if re.search(r"\d+/\d+ cents",text,re.I) and any(
            m["cpo"] is not None and str(m["cpo"])+" cents" in text for m in plan["metrics"]):
        errors.append("dollar unit mislabeled as cents")
    if "attributed to that edit" in text.lower() and any(v["review"]["verdict"]!="supported"
            for group in item["review"]["visuals"].values() for v in group):
        errors.append("creative attribution conflicts with visual evidence")
    if expected and re.search(r"cannot be allocated|no remaining budget is available|no funds available|cannot justify reallocating",text,re.I):
        errors.append("allocation contradicted by narrative")
    if ev.request["objective"]=="net_value" and projections(ev,plan) and not all(s in text for s in projections(ev,plan)):
        errors.append("check signed whole-order projections")
    if re.search(r"(?:higher|lower) (?:primary )?cost per outcome|cost per outcome is (?:higher|lower)",text,re.I):
        for comparison in plan["comparisons"]:
            arms=[(m.get("separate") or [m])[0].get("cpo") if len(m.get("separate",[]))<=1 else None for m in (comparison["metrics"][k] for k in comparison["arms"])]
            if None in arms and any("separate" in m for m in comparison["metrics"].values()):
                errors.append("unequal cohorts cannot support a pooled direction")
            if len(arms)==2 and None not in arms and (("higher" in text.lower() and arms[1]<=arms[0]) or
                                                       ("lower" in text.lower() and arms[1]>=arms[0])):
                errors.append("reversed treatment cost comparison")
    for m in plan["metrics"]:
        if m["passes"] and re.search(r'\b'+re.escape(m["ad_id"]).replace("_","[ _]")+r' fails the secondary',text,re.I):
            errors.append("incorrect safety verdict")
    delivered={d for m in plan["metrics"] for d in m["deliveries"]}
    if re.search(r"disagree|discrepancy",ev.request["question"],re.I) and any(
            r["delivery_id"] in delivered and r["stage"]=="funnel" and r["event"] not in text for r in ev.current["outcome_reports"]):
        errors.append("funnel and qualified event reconciliation missing")
    if re.search(r"delivery_\d+",ev.request["question"]) and re.search(
            r"not present|not provided|lacks valid metrics and spend|not supplied|without the referenced delivery|directive not to change",text,re.I):
        errors.append("retrieved benchmark incorrectly described as absent")
    return errors


def design(ev,plan,previous,target):
    """Use supplied creative material only. Unresolved visual handoffs need fresh assessment."""
    q=ev.request["question"]
    if "rollout-ready" in q.lower() and not plan["allocations"]:
        return None
    active=[a["ad_id"] for a in plan["allocations"]]
    if not target and "second variant" in q.lower() and len(active)==2:
        target=sorted(active)[1]
    if not target and active:
        target=active[0]
    if not target:
        return None
    ad=next((a for a in ev.current["ads"] if a["ad_id"]==target),None)
    if not ad or not ad["ad_copy"]:
        return None
    for rec in previous:
        if rec["ad_variant_id"]==target and rec["reference"] in ad["ad_copy"]:
            return dict(rec,reason="Test this one change after approval. Historical delivery cannot establish its effect.")
    draft=re.search(r"draft creative question is [‘\x22']([^’\x22]+)",q,re.I)
    if plan.get("handoff",{}).get(target,{}).get("match"):
        element="opening copy"
        change="Change only the introductory ad copy to a question about the same product benefit. Preserve the approved visual, on-screen caption, offer and CTA."
    elif draft:
        element="opening shot"
        change="Change only the opening shot to test this hypothesis: "+draft[1]
    elif re.search("model.check|check.*model",q,re.I) and "model" in ad["ad_copy"].lower():
        element="opening copy"
        change="Move the existing model eligibility check to the first line before the request prompt."
    elif "text-only" in q.lower():
        element="opening copy"
        change="Lead with the verified success action: "+ev.request["success_event"].replace("_"," ")+"."
    else:
        return None
    return dict(ad_variant_id=target,source_id=target,element=element,reference=ad["ad_copy"],
                proposed_change=change,reason="Isolate the requested change and measure confirmed outcomes after settlement.")


def revalidate(ev,item):
    """Return the original object if compatible, a new revision, or None for missing evidence."""
    import copy
    plan=decide(ev)
    errors=defects(ev,item,plan)
    if not errors:
        return item,[]
    review=copy.deepcopy(item["review"])
    row=item["row"]
    needed,target=required_test(ev,plan)
    recs=row["creative_recommendations_json"] if needed is not False else []
    tests=[t for t in row["comparisons_json"] if t["status"]=="proposed"]
    if needed:
        rec=design(ev,plan,recs,target)
        if not rec:
            return None,errors
        recs=[rec]
        tests=[experiment(ev,plan,rec)]
    elif needed is False:
        tests=[]
    for rec in recs:
        ev.use(rec["source_id"],rec["reference"])
    for src in review["answer"]["sources"]:
        ev.use(src,"Historical decision evidence")
    if plan.get("handoff"):
        review["served_frame_review"]=plan["handoff"]
        for test in tests:
            test["held_fixed"].extend(["approved visual cue","caption","delivery window"])
    plan["creative_recommendations_json"]=recs
    plan["comparisons_json"]=plan["comparisons"]+tests
    plan["rationale"]=explain(ev,plan,plan["comparisons_json"])
    updated=wire(ev,plan)
    check(updated,ev)
    review["issues"]=list(dict.fromkeys(review["issues"]+plan["warnings"]+["Revised decision requires independent review"]))
    result=dict(row=updated,trace=ev.trace(),review=review,corrections=errors)
    if defects(ev,result,plan):
        raise ValueError("Unresolved decision discrepancy")
    return result,errors

