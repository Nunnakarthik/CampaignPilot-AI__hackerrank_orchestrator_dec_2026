"""Build proposals from reviewed facts. Never change a rollout."""
from fractions import Fraction
from pathlib import Path
import json
import re

from .intent import interpret
from .experiments import proposals
from .metrics import number
from .media import digest

REVIEW = Path(__file__).resolve().parents[1]/"visual_review.json"


def cards(ad):
    return ad["media_path"].splitlines()


def catalog(manifest):
    review = json.loads(REVIEW.read_text(encoding="utf8"))
    records = {}
    for path,row in manifest.items():
        if row.get("sha") not in review["assets"]:
            records[path] = dict(status="unreviewed",error=row.get("error","unknown content"))
            continue
        obs = review["assets"][row["sha"]]
        records[path] = dict(status="session visual review", sha=row["sha"], duration_ms=row["duration_ms"],
                             audio_track=row["audio_track"],audio_reviewed=False, candidate_cuts_ms=row["changes"],
                             **obs)
    return records


def served(ev, metric, ad, media):
    for ref in cards(ad):
        for s in ev.current["video_segment_metrics"]:
            if s["delivery_id"] not in metric["deliveries"] or not s["playbacks_at_start"] or s["cta_clicks"] is None:
                continue
            a,b = s["segment_start_ms"],s["segment_end_ms"]
            facts = [(int(t),text) for t,text in media[ref].get("facts",{}).items() if a<=int(t)<b]
            if facts:
                yield dict(path=ref,start=a,end=b,facts=facts,source=s["segment_report_id"],
                           clicks=s["cta_clicks"],plays=s["playbacks_at_start"],
                           rate=Fraction(100*s["cta_clicks"],s["playbacks_at_start"]))


def recommendation(ad, action, element, observation, proposal, reason):
    if action not in ("keep","edit","new") or not observation or not reason or not proposal:
        raise ValueError("Missing creative support")
    return dict(ad_variant_id=None if action=="new" else ad["ad_id"],element=element,
                proposed_change=proposal,reference=observation,reason=reason,source_id=ad["ad_id"])


def opening(ev, m, ad, media, query):
    segments = list(served(ev,m,ad,media))
    first = min(segments,key=lambda x:x["start"])
    candidates = [s for s in segments if s["start"]>=first["end"]]
    if "selector" in query:
        candidates = [s for s in candidates if any("selector" in fact.lower() for _,fact in s["facts"])]
    target = max(candidates,key=lambda x:x["rate"])
    t,detail = target["facts"][0]
    evidence = dict(path=target["path"],ms=t,detail=detail,segments=[first["source"],target["source"]])
    def describe(s):
        return (f'{s["start"]/1000:g}-{s["end"]/1000:g}s recorded {s["clicks"]}/{s["plays"]} '
                f'({float(s["rate"]):.2f} CTA clicks per 100 starting playbacks)')
    return ("opening shot", f"{t/1000:.3f}s {detail}", f"Open with the existing shot at {t/1000:.3f}s.",
            describe(first)+". "+describe(target)+". Viewer selection limits interpretation.", evidence)


def framing(ev, m, ad, media, query):
    path, = cards(ad)
    detail = media[path]["facts"]["0"]
    other = next(x for x in ev.current["ads"] if x["ad_id"]!=ad["ad_id"] and x["ad_source"]=="campaign")
    ref, = cards(other)
    contrasting = media[ref]["facts"]["0"]
    alt = next(x for x in comparisons_for(ev,m) if x["spend"]==m["spend"])
    if "one " not in detail.lower() or "two " not in contrasting.lower():
        raise ValueError("No supported single versus pair contrast")
    change = "Keep the current still for rollout. Test two identical servings of the same variant instead of one."
    reason = (f'At equal spend the difference was {m["outcomes"]-alt["outcomes"]:+} fulfilled pickups. '
              f'The alternative shows {contrasting} Variant and framing both changed. Neither effect is isolated.')
    return ("number of servings",detail,change,reason,
            dict(path=path,ms=0,detail=detail,contrast=ref,other=other["ad_id"],other_detail=contrasting))


def comparisons_for(ev,m):
    from .analysis import pool
    for row in ev.current["ab_tests"]:
        if row["delivery_id"] not in m["deliveries"]:
            yield pool(ev,[row["delivery_id"]])


def copy_edit(ev, m, ad, media, query):
    copy = ad["ad_copy"]
    proof = dict(detail=copy)
    element = "one copy sentence"
    if "peer" in query:
        peer = next(a for a in ev.current["ads"] if a["ad_source"]=="peer" and
                    "free delivery" in a["ad_copy"].lower() and "%" in a["ad_copy"])
        proof.update(other=peer["ad_id"],other_detail=peer["ad_copy"])
        if "PIN code" not in copy:
            raise ValueError("Delivery conditions unclear")
        destination = copy.split("delivered to ")[-1].strip(". ")
        change = f"Replace the opening question with: Is delivery available to {destination}?"
        reason = (f'Peer copy says "{peer["ad_copy"]}". The discount and free delivery are bundled. '
                  'There is no matched peer cohort with the same offer and reporting window. '
                  'Test serviceability wording without promising free shipping.')
    elif "verification" in query and "workflow" in copy.lower():
        instruction = next(line.strip() for line in copy.split(".") if "check the result" in line)
        change = "Replace only the verification sentence with: " + instruction.replace(
            "check the result", "verify the output") + " before finishing."
        reason = "Make the existing check explicit while preserving the practice environment."
    elif "starter tests" in query:
        example = next(a for a in ev.current["ads"] if "before submitting" in (a["ad_copy"] or ""))
        condition = example["ad_copy"].split("before submitting")[-1].strip(". ")
        task = query.split("when to ")[-1].split(" and ")[0]
        if not task.startswith("run ") or len(task)>60 or len(condition)>60:
            raise ValueError("Unverified action")
        change = f"Append one sentence: {task.capitalize()} after the assigned change and submit {condition} only once they pass."
        proof.update(other=example["ad_id"],other_detail=example["ad_copy"])
        reason = "State the required order of testing and submission."
    else:
        raise ValueError("No reviewed copy hypothesis")
    return element,copy,change,reason,proof


def enrich(ev,plan,media):
    q = ev.request["question"].lower()
    plan.update(creative_recommendations_json=[],comparisons_json=list(plan["comparisons"]),
                evidence_refs_json=[],creative_status="no reviewed design")
    handler = (opening if "opening" in q and ("shot" in q or "selector" in q) else
               framing if "framing" in q and ev.current["ab_tests"] else
               copy_edit if any(x in q for x in ("testable sentence","delivery-message test","copy experiment","controlled test")) else None)
    if not handler:
        return plan
    intent = interpret(ev)
    if intent.unresolved:
        raise ValueError("Unresolved terms")
    funded = {(x["scope_id"],x["ad_id"]) for x in plan["allocations"]}
    ads = {a["ad_id"]:a for a in ev.current["ads"]}
    choices = [m for m in plan["metrics"] if m["passes"] and m["outcomes"] and
               ((m["scope_id"],m["ad_id"]) in funded or not intent.budget)]
    if handler is opening:
        choices = [m for m in choices if list(served(ev,m,ads[m["ad_id"]],media))]
    m = choices[0]
    ad = ads[m["ad_id"]]
    scope = next(s for s in ev.current["case_scopes"] if s["scope_id"]==m["scope_id"])
    element,ref,change,why,proof = handler(ev,m,ad,media,q)
    proof.update(scope=m["scope_id"],ad=ad["ad_id"],delivery_ids=m["deliveries"])
    reason = (f'{scope["region"]} {ad["ad_id"]} recorded {m["outcomes"]} {intent.event} '
              f'on USD {float(m["spend"]):.2f} with {float(m["secondary"]):.2f}% {intent.metric}. '+why)
    for x in plan["metrics"]:
        if x==m:
            continue
        if (x["scope_id"],x["ad_id"]) in funded or x["scope_id"]==m["scope_id"]:
            review = ev.report(x["deliveries"][0],True)
            detail = (f'{float(x["secondary"]):.2f}% {intent.metric}' if x["secondary"] is not None else
                      "pending until "+str((review["row"] or {}).get("settles_on")))
            reason += f' {x["ad_id"]} in {x["scope_id"]} had {x["outcomes"]} on USD {float(x["spend"]):.2f}, {detail}.'
            if review["expected_by_deadline"] is False:
                reason += f' That misses the {intent.deadline} booking deadline.'
    fixed = ["audience","placement","offer","destination","CTA","equal spend","delivery dates",
             "approval conditions","all other creative elements",scope["region"],scope["channel"]]
    if handler is framing:
        fixed += ["product variant","background","headline","lighting"]
    if handler is copy_edit:
        fixed += ["media"]
    control = f'Current {ad["ad_id"]} in {scope["region"]}'
    balance = Fraction(plan["solution"]["unallocated"],100)
    if intent.get("test_price"):
        test = proposals(intent,balance,control,change,element,fixed)[0]
        gap = balance-number(test["estimated_cost_usd"])
        reason += (f" Equal split allows USD {float(balance/2):.2f} per arm. "
                   f"{'Surplus' if gap>=0 else 'Shortfall'} USD {float(abs(gap)):.2f}.")
    else:
        test = dict(status="proposed",comparison_id=None,arms=[control,change],varied=[element],held_fixed=fixed)
    goal = {"net_value":"higher net contribution","cost_per_outcome":"lower cost per outcome",
            "max_confirmed_outcomes":"more confirmed outcomes"}[intent.objective]
    test["decision_rule"] = (f"Randomize eligible subjects equally after approval. Switch only after both arms settle "
        f"if treatment delivers {goal} for {intent.event} and {intent.metric} {intent.operator} {intent.threshold}%.")
    rec = recommendation(ad,"edit",element,ref,change,reason)
    refs = {ad["ad_id"]:ref,scope["scope_id"]:"Eligible audience and placement",ev.request["case_id"]:"Outcome and safety terms"}
    for key in proof.get("segments",[]):
        refs[key] = "Observed CTA engagement in served window"
    if "other" in proof:
        refs[proof["other"]] = proof["other_detail"]
    for item in plan["metrics"]:
        if item==m or (item["scope_id"],item["ad_id"]) in funded or item["scope_id"]==m["scope_id"]:
            for key in item["sources"]:
                refs[key] = f'Historical outcome and safety review for {item["ad_id"]} in {item["scope_id"]}'
    for result in plan["comparisons"]:
        refs[result["comparison_id"]] = result["finding"]
    for key in m["sources"]:
        refs[key] = f'{m["outcomes"]} qualifying results, secondary {m["numerator"]}/{m["denominator"]} across this cohort'
    for key in test.get("source_ids",[]):
        refs[key] = "Experiment price and terms"
    plan["warnings"] = [w for w in plan["warnings"] if w not in
                        ("Creative analysis outstanding","Experiment interpretation outstanding")]
    plan["warnings"].append("Offline hypothesis. Independent semantic review and approval required.")
    plan.update(creative_recommendations_json=[rec],creative_evidence=proof,creative_status="proposal pending review",
                comparisons_json=plan["comparisons"]+[test],evidence_refs_json=[dict(source_id=k,detail=v) for k,v in refs.items()])
    return plan
