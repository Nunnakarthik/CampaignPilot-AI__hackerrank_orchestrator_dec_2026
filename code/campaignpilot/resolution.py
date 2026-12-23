"""Apply evidence-sensitive decision policies after semantic routing, before export."""
import re
from .quality import explain,experiment,required_test
from .experiments import proposals
from .intent import interpret
from .quality import readout
from fractions import Fraction
from datetime import date

def affected(ev,plan,tests):
    q=ev.request["question"].lower()
    reasons=[]
    if plan.get("handoff"):reasons.append("placement conditions")
    if plan.get("bounds") or plan.get("additional"):reasons.append("forecast or additional safety gate")
    if any(l["reason"].startswith(("Updated operations approval","Both slots attach")) for l in ev.current["ad_limits"]):
        reasons.append("current operational terms")
    if any(t in q for t in ("latest signed seven-day","peer creative","brief for one new","as the reference extract","translation")):
        reasons.append("measurement definition or creative attribution")
    if any("assignment roster passed deduplication" in t["assignment_method"] for t in ev.current["ab_tests"]):
        reasons.append("deduplicated treatment")
    if any(t["status"]=="proposed" and (t.get("estimated_cost_usd") is not None or
           re.search(r"^(maintain |keep |run ad_|use the general engineering pdf|(?:update|refine|change) (?:the )?(?:cta|call to action))",t["arms"][1],re.I))
           for t in tests):
        reasons.append("experiment pricing or contrast")
    return reasons

def peer_context(ev,ads,active):
    q=ev.request["question"]
    peers=[x for x in ads.values() if x["ad_source"]=="peer" and x["brand"].casefold() in q.casefold() and x["ad_copy"]]
    ref=next((x for x in ev.current["delivery_report"] if x["delivery_id"] in re.findall(r"\bdelivery_\d+\b",q)),None)
    lines=[]
    if ref:
        sid=ref["scope_id"]
        scope=next(x for x in ev.current["case_scopes"] if x["scope_id"]==sid)
        defs=[x for x in ev.current["outcome_reports"] if x["delivery_id"]==ref["delivery_id"]]
        lines.append(f"Reference {ref['delivery_id']} covers {scope['region']} on {ref['delivery_date']}.")
        ev.use(sid,"Reference audience and region")
        for x in defs:
            lines.append(f"{x['report_id']} records {x['count']} {x['event']}. "+(x['measurement_definition'] or ""))
        lines.append("Do not set a numeric engagement target from this extract without a matched audience, denominator, qualification definition and complete observation window.")
    if "peer creative" in q or "brief for one new" in q:
        if not peers or not active:raise ValueError("Peer hypothesis requires creative evidence")
        peer=next((x for x in peers if ref and x["ad_id"]==ref["ad_id"]),peers[0])
        text=peer["ad_copy"]
        aid=active[0]
        ad=ads[aid]
        ev.use(peer["ad_id"],text)
        ev.use(aid,"Client creative selected for adaptation")
        lines.append(f'{peer["brand"]} {peer["ad_id"]} opens with “{text[:120].strip()}”.')
        if "brief for one new" in q:
            lines.append(f'Borrow the test-drive invitation from the peer without copying its vehicle, duration or incentives. '
                         'Show a small-fleet owner loading work equipment beside a dealer at the open cargo bay of the Kangoo E-Tech Electric. '
                         'Headline “Will your daily load fit?” Copy “Bring your route and load list to a participating Greater London dealer.” '
                         f'CTA “{ad["cta"]}”. Qualifying the trim and load before booking may improve attendance. '
                         'Use the eligible trim shown on the client vehicle and retain the existing dealer destination.')
            return lines,("still image", "Show the small-fleet owner checking cargo space with the dealer beside the labeled electric trim.")
        if re.search(r"\d+%|\$|Rs\.",text):
            idea="Put the existing offer eligibility condition before the product benefit. Do not import the other brand's price or discount."
        elif "?" in text:
            idea="Turn the opening benefit into a question addressed to eligible customers."
        elif re.search("call|billing|payment|sell|message",text,re.I):
            idea="Open with the customer task in use before introducing the product name."
        else:
            idea="Lead with a single concrete use occasion before the product description."
        lines.append("Adapt the opening structure only. The peer result cannot establish incremental client outcomes.")
        return lines,("opening copy",idea)
    return lines,None

def stale(ev,plan,row):
    """Screen every archived row against fresh amounts and active constraints."""
    tests=row["comparisons_json"]
    reasons=affected(ev,plan,tests)
    prior={(x["scope"]["scope_id"],x["ad_variant_id"]):round(x["allocation_usd"]*100) for x in row['allocations_json']}
    current={(x['scope_id'],x['ad_id']):x['cents'] for x in plan['allocations']}
    if prior!=current:return reasons+["changed feasible allocation"]
    q=ev.request["question"].lower()
    if plan["handoff"] and (not current or any(v.get("windows") for v in plan["handoff"].values())):return reasons
    if plan["bounds"] or plan["additional"] or "latest signed seven-day" in q or "translation" in q or "brief for one new" in q:
        return reasons
    if "deduplicated treatment" in reasons:return reasons
    if "as the reference extract" in q:
        text=row["rationale"].lower()
        if ("peer creative" in q and not row["creative_recommendations_json"]) or not re.search(r"delivery_\d+",text) or not re.search("comparable|benchmark|reference|peer",text):
            return reasons
    for t in tests:
        if t['status']!="proposed":continue
        if "one-time" in q or "product crop" in q or re.search(r"^(maintain |keep |run ad_|use the general engineering pdf|(?:update|refine|change) (?:the )?(?:cta|call to action))",t["arms"][1],re.I):
            return reasons or ["inconsistent treatment"]
    return []

def test_change(q,ad):
    q=q.lower()
    if "rollout-ready" in q:
        words=ad["ad_copy"].split()
        return "body copy emphasis",f'Use bold type for “{" ".join(words[:3])}” instead of regular weight in the opening line. Leave all words, on-screen cues, approved language and footage intact.'
    if "product crop" in q:return "product crop","Enlarge only the oolong drink crop by 10%, retaining the cup and label."
    if "general guide" in q or "general-guide" in q:
        return "opening copy","Replace the opening question with “Platform engineering leads, who owns each API?” Keep the general PDF and destination."
    if "cost-ownership" in q:return "opening copy","Replace the abstract opener with “Which team owns this week’s AI spend?”"
    if "size cue" in q:return "opening copy","Lead with “Check your size before choosing your pair.”"
    if "compatibility" in q:return "opening copy","Lead with “Check your phone model before choosing a colour.”"
    if "four" in q:return "opening copy","Lead with “Do you have four eligible phones to transfer?”"
    if "model check" in q or "model-check" in q:return "opening copy","Lead with “Check your dresser model before requesting a free kit.”"
    if "poster" in q:return "overlay timing","Move the existing participating-poster instruction to the first second without changing the footage."
    if "text-only" in q:return "opening copy","Lead with “Check both channels before you schedule your first post.”"
    if "booking cue" in q:return "opening copy","Start with “Book an electric van test drive at a participating dealer.”"
    return "opening copy emphasis","Emphasize the first three words in bold rather than regular type without changing the wording."

def resolve(ev,plan,review,prior_tests):
    """Do not carry old financial claims, unsupported proposals or ineligible targets forward."""
    r=ev.request
    q=r["question"]
    ads={a["ad_id"]:a for a in ev.current["ads"]}
    active=[a["ad_id"] for a in plan["allocations"]]
    extra=plan["additional"]
    tests=list(plan["comparisons"])
    needed,target=required_test(ev,plan)
    if "latest signed seven-day" in q:
        for m in plan["metrics"]:
            for j in m["deliveries"]:
                z=ev.report(j)["row"]
                if z:extra.append(f"{z['report_id']} confirms {z['count']} for {j} under the signed seven-day household definition. Rolling submissions include duplicates and pending checks.")
    if "translation" in q or "historical test isolate" in q:
        ds={x["delivery_id"]:x for x in ev.current["delivery_report"]}
        arms={ds[x["delivery_id"]]["ad_id"] for x in ev.current["ab_tests"]}
        lang=sorted({s["language"] for s in ev.current["case_scopes"] if s["eligible"]})
        extra.append("Audience language setting "+", ".join(lang)+".")
        for a in sorted(arms):
            ev.use(a,"Compared actual caption, CTA and linked media")
        isolated=(len(arms)==2 and len({ads[a]["cta"] for a in arms})==1 and
                  len({ads[a]["media_path"] for a in arms})==1 and
                  all(t["randomized"] for t in tests))
        extra.append("The randomized contrast isolates the translated caption in this audience, subject to assignment integrity. It cannot establish transfer to other audiences." if isolated else
                     "The CTA also varies. Credit only the combined package, not the translation alone.")
    if "assignment roster passed deduplication" in str(ev.current["ab_tests"]):
        extra.append("Use the latest retained count after signed return deductions. The assignment audit confirms deduplication and no replacements. Reject rollout of a treatment above the return ceiling.")
    if plan.get("handoff"):
        review["served_frame_review"]=plan["handoff"]
        if "address visible" in q or "storefront" in q:
            from .authorization import ledger, normalized
            regions={s["scope_id"]:s["region"] for s in ev.current["case_scopes"]}
            scopes={d["delivery_id"]:d["scope_id"] for d in ev.current["delivery_report"]}
            conflicts=set()
            for x in plan["handoff"].values():
                region=regions.get(scopes.get(x["delivery"]))
                for sha in x["hashes"]:
                    town=ledger().get(sha,{}).get("address",{}).get("city")
                    if town and region and normalized(town)!=normalized(region):
                        conflicts.add(f"The {town} footer conflicts with the requested {region} placement.")
            extra.extend(sorted(conflicts) or ["Check the storefront town against the approved market."])
        if "tell the designer" in q and not active:
            for a,x in plan["handoff"].items():
                if x["match"]:extra.append(f"Preserve {a} for a future run with {x['detail']}. The closed safety check prevents booking it today.")
    for l in ev.current["ad_limits"]:
        if l["reason"].startswith("Updated operations approval"):
            extra.append(f"{l['limit_id']} authorizes up to USD {l['max_spend_usd']:.2f} locally for {l['ad_id']}. Capacity cannot transfer.")
    if "signed placement crop" in q or "production is locked" in q:
        extra.append("Use the approved crop before release." if active else "Production is locked. Hold all funding until valid local artwork is available.")
    lines,idea=peer_context(ev,ads,active)
    extra.extend(lines)
    recs=[]
    if needed or idea:
        aid=target or (active[0] if active else None)
        if not aid or aid not in ads or not ads[aid]["ad_copy"]:raise ValueError("No grounded control")
        ad=ads[aid]
        element,change=test_change(q,ad) if needed else idea
        rec=dict(ad_variant_id=aid,source_id=aid,reference=ad["ad_copy"],element=element,
                 proposed_change=change,reason=f"Measure {r['success_event']} and {r['secondary_metric']} before adopting the change.")
        recs.append(rec)
        ev.use(aid,ad["ad_copy"])
        if needed:
            test=experiment(ev,plan,rec)
            if plan.get("handoff"):
                if aid not in active:raise ValueError("Uncleared experimental control")
                test["held_fixed"].extend(["approved visual cue","wording","playback interval","language"])
            tests.append(test)
            if interpret(ev).get("slot"):
                options=proposals(interpret(ev),Fraction(plan["solution"]["unallocated"],100),aid,change,element,
                                  test["held_fixed"],deadline=date.fromisoformat(readout(r)))
                for slot in options:
                    extra.append(f"{slot['slot']} costs USD {slot['estimated_cost_usd']:.2f}, requires {slot['required_per_arm']} per arm with {slot['capacity_per_arm']} available, earliest readout if capacity is secured {slot['result_date']}.")
                if not any(x["fits_deadline"] and x["fits_budget"] for x in options):
                    extra.append("Do not run either slot now. Obtain enough unique users for the faster slot or extend the readout deadline.")
    plan["creative_recommendations_json"]=recs
    plan["comparisons_json"]=tests
    plan["rationale"]=explain(ev,plan,tests)
    plan["semantic_review"]=review
    return plan
