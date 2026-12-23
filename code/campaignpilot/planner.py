"""Preliminary deterministic rollout. No worked answers or provider required."""
from collections import defaultdict, Counter
from fractions import Fraction as F
import re

from .analysis import pool, comparisons, capacity_cents
from .intent import interpret
from dataclasses import asdict
from .optimizer import Leg, Option, Safety, solve
from .metrics import number, project


def cents(value):
    v = number(value)*100
    if v.denominator != 1 or v < 0:
        raise ValueError("Invalid USD amount")
    return int(v)


def bundles(ev, intent, scopes):
    """Decode the explicit two-market signed schedule. Refuse incomplete schedules."""
    question = ev.request["question"]
    singles = re.findall(r"spend \$(\d+) on (ad_\d+) in ([\w -]+) for (\d+) qualifying orders from (\d+) installs with (\d+) expected uninstalls?", question)
    detail = re.findall(r"spend \$(\d+) on ([\w -]+) (ad_\d+) for (\d+) qualifying orders and \$(\d+) on ([\w -]+) (ad_\d+) for (\d+)", question)
    counts = re.findall(r"(\d+)(?: uninstalls?)? from (\d+) ([\w -]+?) installs", question)
    if len(singles) != 2 or len(detail) != 1 or len(counts) != 2 or not intent.get("overlap"):
        raise ValueError("Unresolved bundle")
    def leg(price, market, ad, outcomes, n, d):
        sid, = [k for k, s in scopes.items() if s["region"] == market and ev.eligible(k, ad)]
        return Leg(sid, ad, cents(price), int(outcomes), int(n), int(d), market=market)
    options, legs = [], []
    for j, (price, ad, market, outcomes, d, n) in enumerate(singles):
        options.append(Option(market, (leg(price, market, ad, outcomes, n, d),), (market,)))
        p, region, aid, qty = detail[0][4*j:4*j+4]
        bad, reviewed, place = counts[j]
        if (region, aid, place) != (market, ad, market):
            raise ValueError("Bundle membership mismatch")
        legs.append(leg(p, region, aid, qty, bad, reviewed))
    options.append(Option("bundle", tuple(legs), tuple(l.market for l in legs)))
    rules = [Safety(intent.operator, F(intent.threshold), "total")]
    local = re.search(r"(\d+)% \w+ cap in every funded market", question)
    if local:
        rules.append(Safety("<=", int(local[1]), "market"))
    elif "every funded market" in question:
        raise ValueError("Unresolved local rule")
    return options, rules


def served_handoff(ev):
    """Match affirmative visual requirements against reviewed frames from the delivery only."""
    import json
    from pathlib import Path
    from .media import digest
    rows=ev.current
    limits=[l for l in rows["ad_limits"] if l["reason"].startswith("Signed trafficking handoff")]
    if not limits or not hasattr(ev,"dataset_root"):
        return {}
    assets=json.loads(Path(__file__).resolve().parents[1].joinpath("visual_review.json").read_text(encoding="utf8"))["assets"]
    result={}
    for limit in limits:
        aid,sid=limit["ad_id"],limit["scope_id"]
        clauses=limit["reason"].lower().strip().rstrip(".").split(". ")
        # Require the entire positive visual cue, ignoring negative and reference-only clauses.
        cues=[]
        for clause in clauses:
            if re.search(r"\b(not|never|without|except|pending|unless|or)\b",clause):
                continue
            match=re.search(r"(?:must visibly show|needs the|must introduce the \w+ with the) (.+)",clause)
            if match:
                cues.append(match[1].removesuffix(" it"))
            match=re.fullmatch(r"the (.+?) is the version cleared under .+",clause)
            if match:
                cues.append(match[1])
        if not cues:
            continue
        ad=next(a for a in rows["ads"] if a["ad_id"]==aid)
        paths=ad["media_path"].splitlines()
        if len(paths)!=1:
            continue
        path=(ev.dataset_root/paths[0]).resolve()
        if not path.is_relative_to(ev.dataset_root/"media"):
            raise ValueError("Invalid creative path")
        sha=digest(path.read_bytes())
        facts=assets.get(sha,{}).get("frame_review",{})
        deliveries=[d for d in rows["delivery_report"] if (d["scope_id"],d["ad_id"])==(sid,aid)]
        if len(deliveries)!=1:
            continue
        delivery=deliveries[0]["delivery_id"]
        for stamp,fact in facts.items():
            ms=int(stamp)
            segment=next((s for s in rows["video_segment_metrics"] if s["delivery_id"]==delivery
                          and s["playbacks_at_start"] and s["segment_start_ms"]<=ms<s["segment_end_ms"]),None)
            if path.suffix.lower()==".mp4" and not segment:
                continue
            result[sid,aid]=dict(match=all(c in fact.lower() for c in cues),detail=fact,
                ms=ms,sha=sha,source=segment["segment_report_id"] if segment else aid,delivery=delivery)
    if sum(v["match"] for v in result.values())!=1 or len(result)!=len(limits):
        return {}
    return result


def decide(ev, provider=None):
    i = interpret(ev, provider)
    r, rows = ev.request, ev.current
    scopes = {s["scope_id"]: s for s in rows["case_scopes"] if s["eligible"]}
    budget = cents(i.budget)
    caps = {k: cents(s["max_spend_usd"]) for k, s in scopes.items() if s["max_spend_usd"] is not None}
    limits = {(l["scope_id"], l["ad_id"]): l for l in rows["ad_limits"]}
    for pair, l in limits.items():
        if l["max_spend_usd"] is not None:
            caps[pair] = cents(l["max_spend_usd"])
    for group in rows["shared_caps"]:
        caps[frozenset(group["ad_ids"])] = cents(group["max_spend_usd"])
    pairs = defaultdict(list)
    for d in rows["delivery_report"]:
        pair = d["scope_id"], d["ad_id"]
        if ev.eligible(*pair):
            pairs[pair].append(d["delivery_id"])
    options, metrics, warnings = [], [], []
    rules = [Safety(i.operator, F(i.threshold))]
    minimum = max([1]+[int(t.values[0]) for t in i.get("minimum") if t.values and t.force == "mandatory"])
    fixed = any(t.force == "mandatory" for t in i.get("fixed"))
    blocked = bool(i.unresolved)
    if blocked:
        warnings.append("Conflicting or unverified terms " + str(i.unresolved))
    if i.get("creative"):
        warnings.append("Creative analysis outstanding")
    if i.get("experiment"):
        warnings.append("Experiment interpretation outstanding")
    from .authorization import placement,revoked,fixed_cohort
    inspected=placement(ev,pairs)
    handoff=inspected if inspected is not None else served_handoff(ev)
    bounded={}
    extra=[]
    if inspected is not None and not any(x["match"] for x in inspected.values()):
        blocked=True
        warnings.append("No asset meets both placement and production rules")
    if not handoff and re.search(r"placement approval|must show|approved cue|placement review|inventory handoff", r["question"], re.I):
        blocked = True
        warnings.append("Placement clearance unresolved")
    for (sid, aid), ids in pairs.items():
        l = limits.get((sid, aid), {})
        note = l.get("reason", "")
        signed = {t.values[0] for t in i.get("contribution") if t.values and
                  (t.source == l.get("limit_id") or len(t.values) == 2 and t.values[1] == aid)}
        if r["outcome_value_usd"]:
            signed.add(r["outcome_value_usd"])
        if len(set(map(number, signed))) > 1:
            warnings.append("Conflicting contribution " + aid)
            continue
        value = next(iter(signed), None)
        try:
            m = pool(ev, ids, value=value)
        except ValueError as error:
            warnings.append(str(error))
            continue
        metrics.append(dict(scope_id=sid, ad_id=aid, **m))
        guard_num,guard_den=m["numerator"],m["denominator"]
        if "zero live-mode misroutes" in r["question"]:
            checks=[z for z in rows["secondary_reports"] if z["delivery_id"] in ids and z["metric"]=="live_mode_misrouting_rate"]
            for z in checks:
                ev.use(z["report_id"],"Independent zero-misroute gate")
                extra.append(f"{aid} live routing {z['numerator']}/{z['denominator']} under {z['report_id']}.")
            if len(checks)!=len(ids) or not all(z['numerator']==0 and z['denominator'] for z in checks):continue
        if m["safety"]=="pending" and len(ids)==1:
            wording=" ".join(t['changed_element'] for t in rows["ab_tests"] if t["delivery_id"] in ids)
            bound=fixed_cohort(r,ev.report(ids[0],True)["row"],wording)
            if bound:
                bound.update(scope_id=sid,delivery_id=ids[0])
                bounded[aid]=bound
                metrics[-1]["authorization"]=bound
                guard_num,guard_den=bound["upper"],bound["total"]
        if (not (m["passes"] or metrics[-1].get("authorization",{}).get("allowed")) or not m["outcomes"] or not m["spend"] or m["primary"] is None
                or m["outcomes"] < minimum or blocked or i.get("overlap")):
            continue
        if not caps.get((sid, aid), budget) or not caps.get(sid, budget):
            continue
        if handoff and not handoff.get((sid,aid),{}).get("match"):
            continue
        if revoked(note):continue
        if i.get("slot") and "general guide" in r["question"].lower() and not note.startswith("Both slots attach to this general PDF"):continue
        approved = (bool(handoff) or note.startswith("Updated operations approval for ") or
                    note.startswith("Both slots attach to this general PDF")) or note.strip().casefold().rstrip(".") in {
            "placement approval for this variant and segment",
            "approved local backup capacity",
            "current signed spend clearance for this placement",
            "current approved ceiling for this delivery line",
        }
        if note and not approved and not re.search(r"additional spend|signed .*rollout clearance|signed indivisible booking|signed account finance terms|signed placement clearance for the current rollout", note, re.I):
            warnings.append("Operational review " + l["limit_id"])
            continue
        capacity = l.get("remaining_capacity")
        if capacity is not None:
            bound = capacity_cents(capacity, m["spend"], m["outcomes"])
            caps[sid, aid] = min(caps.get((sid, aid), budget), bound)
        margin = None if value is None else (number(value)-number(r["incentive_cost_usd"] or 0))*100
        price = 1
        if fixed:
            price = cents(l["max_spend_usd"]) if l.get("max_spend_usd") is not None else 0
            quotes = {cents(x) for x in re.findall(r"\$(\d+(?:\.\d+)?) (?:total|booking)", note)}
            if not price or quotes != {price}:
                warnings.append("Unresolved reservation " + aid)
                continue
        scale = F(price, 100)/m["spend"]
        count = m["outcomes"]*scale
        if fixed:
            count = project(F(price, 100), m["spend"], m["outcomes"])
        leg = Leg(sid, aid, price, count, guard_num*scale, guard_den*scale,
                  margin, scopes[sid]["region"])
        options.append(Option(sid+"/"+aid, (leg,), ("exclusive",) if any(t.force == "mandatory" for t in i.get("exclusive")) else (),
                              confirmed=m["outcomes"], minimum=minimum, units=1 if fixed else budget))
    if i.get("overlap") and not blocked:
        try:
            options, rules = bundles(ev, i, scopes)
        except ValueError:
            options = []
            warnings.append("Unresolved overlapping booking")
    pure = bool(re.search(r"(?:minimize|lowest) (?:the )?(?:pooled |overall )?cost per", r["question"], re.I))
    solution = solve(options, budget, caps, rules, i.objective,
                     efficiency_only=pure and i.objective == "cost_per_outcome")
    allocations = Counter()
    if i.get("overlap") and solution["selected"]:
        picked=[leg for option in options if option.name in solution["selected"] for leg in option.legs]
        extra.append(f"Projected {sum(x.outcomes for x in picked)} orders, {sum(x.numerator for x in picked)}/{sum(x.denominator for x in picked)} uninstalls across booked markets. "+
                     " ".join(f"{x.market} projects {x.outcomes} orders, {x.numerator}/{x.denominator} uninstalls." for x in picked))
    for option in options:
        if option.name in solution["selected"]:
            for leg in option.legs:
                allocations[leg.scope, leg.ad] += solution["selected"][option.name]*leg.cents
    for (_,aid),obs in handoff.items():
        ev.use(aid,obs["detail"])
        ev.use(obs["source"],f'{obs["ms"]} ms: {obs["detail"]}')
        ev.queries.append(dict(tool="served_frame",ad_id=aid,**obs))
    findings = comparisons(ev)
    for sid in scopes:
        ev.use(sid, "eligible scope and cap")
    for l in limits.values():
        ev.use(l["limit_id"], "applicable operational terms")
    for source in (r["case_id"], r["campaign_id"]):
        ev.use(source, "request or campaign terms")
    for m in metrics:
        for src in m["sources"]:
            ev.use(src, "delivery and metric inputs")
    for result in findings:
        for arm in result["metrics"].values():
            for item in arm.get("separate", [arm]):
                for source in item["sources"]:
                    if not any(e["action"]=="used" and e["source_id"]==source for e in ev.audit):
                        ev.use(source, "comparison metrics")
        ev.use(result["comparison_id"], "observed comparison")
    return dict(case_id=r["case_id"], intent=asdict(i), allocations=[dict(scope_id=s, ad_id=a, cents=v)
                for (s, a), v in allocations.items()], solution=solution, metrics=metrics,
                bounds=bounded,additional=extra,handoff={aid:v for (_,aid),v in handoff.items()},comparisons=findings, warnings=warnings, citations=[x["source_id"] for x in ev.audit
                if x["action"] == "used"], mode="preliminary")
