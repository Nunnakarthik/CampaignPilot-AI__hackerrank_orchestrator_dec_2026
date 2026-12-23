"""Independent raw-source checks. Deterministic checks cannot certify natural language."""
from pathlib import Path
from fractions import Fraction
import hashlib
import json
import re
import av

from campaignpilot.contract import Creative, Proposed
from campaignpilot.validation import matches


def visual(root, ref, ms, detail):
    path = (root/ref).resolve()
    if not path.is_relative_to((root/"media").resolve()) or not path.is_file():
        return False
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    review = json.loads(Path(__file__).with_name("visual_review.json").read_text(encoding="utf8"))
    if review["assets"].get(sha,{}).get("facts",{}).get(str(ms)) != detail:
        return False
    # Decode the original, without using the planner's frame cache.
    with av.open(str(path)) as stream:
        for f in stream.decode(video=0):
            t = 0 if path.suffix==".jpg" else round(f.pts*f.time_base*1000)
            if t==ms:
                return f.width>0 and f.height>0
            if t>ms:
                break
    return False


def evaluate(p,r,root,ads,segments,scopes,limits):
    c, = p["creative_recommendations_json"]
    t, = [x for x in p["comparisons_json"] if x["status"]=="proposed"]
    proof = p["creative_evidence"]
    ad = ads[proof["ad"]]
    sid, aid = proof["scope"],ad["ad_id"]
    records = {x["source_id"]:x["detail"] for x in p["evidence_refs_json"]}
    cited = set(records)
    approved = (sid in scopes and ad["campaign_id"]==r["campaign_id"] and ad["ad_source"]=="campaign"
                and (not Fraction(r["budget_usd"]) or any(
                    x["scope_id"]==sid and x["ad_id"]==aid for x in p["allocations"])))
    approved &= not any(l["max_spend_usd"]==0 for k,l in limits.items() if k==(sid,aid))
    support = (matches(c,Creative) and c["ad_variant_id"]==aid and c["source_id"]==aid
               and proof["detail"] in c["reference"] and records.get(aid)==c["reference"]
               and r["success_event"] in c["reason"] and {aid,sid,*proof["delivery_ids"]}<=cited)
    allowed = set(p["citations"])|{aid,sid,r["case_id"],r["campaign_id"]}
    m, = [x for x in p["metrics"] if x["ad_id"]==aid and x["scope_id"]==sid]
    support &= set(proof["delivery_ids"])==set(m["deliveries"]) and m["passes"] is True
    support &= f'{m["outcomes"]} {r["success_event"]}' in c["reason"]
    media_ok = True
    if "path" in proof:
        path = proof["path"]
        ms = proof["ms"]
        media_ok = path in ad["media_path"].splitlines() and visual(root,path,ms,proof["detail"])
        if path.endswith(".mp4"):
            windows = [segments[k] for k in proof["segments"]]
            media_ok &= bool(windows) and windows[-1]["segment_start_ms"]<=ms<windows[-1]["segment_end_ms"]
            media_ok &= c["reference"].startswith(f"{ms/1000:.3f}s ") and f"{ms/1000:.3f}s" in c["proposed_change"]
            for s in windows:
                key = s["segment_report_id"]
                allowed.add(key)
                media_ok &= s["delivery_id"] in m["deliveries"] and s["reported_on"]<=r["as_of"] and key in cited
                rate = 100*s["cta_clicks"]/s["playbacks_at_start"]
                support &= f'{s["cta_clicks"]}/{s["playbacks_at_start"]} ({rate:.2f}' in c["reason"]
    else:
        support &= proof["detail"]==ad["ad_copy"]
    if "other" in proof:
        peer = ads[proof["other"]]
        allowed.add(peer["ad_id"])
        support &= peer["campaign_id"]==r["campaign_id"] and records[peer["ad_id"]]==proof["other_detail"]
        if "contrast" in proof:
            media_ok &= proof["contrast"] in peer["media_path"].splitlines() and visual(root,proof["contrast"],0,proof["other_detail"])
        else:
            support &= peer["ad_copy"]==proof["other_detail"]
    support &= cited <= allowed
    unsupported = re.search(r"\b(caused|guarantees|proved|statistically significant|will increase|will reduce)\b",
                            (c["reason"]+" "+c["proposed_change"]).lower())
    isolated = (matches(t,Proposed) and t["comparison_id"] is None and len(set(t["arms"]))==2
                and aid in t["arms"][0] and t["arms"][1]==c["proposed_change"]
                and t["varied"]==[c["element"]] and
                {"audience","placement","offer","destination","CTA","equal spend","approval conditions",
                 scopes[sid]["channel"],scopes[sid]["region"]}<=set(t["held_fixed"]))
    if "contrast" in proof:
        isolated &= "product variant" in t["held_fixed"]
    rule = t["decision_rule"]
    valid = all(x in rule for x in ("settle",r["success_event"],r["secondary_metric"],
                r["secondary_operator"]+" "+r["secondary_limit_pct"]+"%",
                {"cost_per_outcome":"lower cost","net_value":"higher net","max_confirmed_outcomes":"more confirmed"}[r["objective"]]))
    prices = re.findall(r"\$(\d+(?:\.\d+)?)(?: of media for each arm|-per-arm| per arm)",r["question"])
    balance = Fraction(r["budget_usd"])-Fraction(sum(x["cents"] for x in p["allocations"]),100)
    feasible = True
    if prices:
        total = 2*Fraction(prices[0])
        feasible = (Fraction(str(t["estimated_cost_usd"]))==total and
                    Fraction(str(t["available_for_test_usd"]))==balance and t["fits_budget"]==(total<=balance))
    else:
        feasible = "estimated_cost_usd" not in t
    if "fits_deadline" in t:
        from datetime import date,timedelta
        ready = date.fromisoformat(t["start_date"])+timedelta(days=t["delivery_days"]+t["reporting_days"])
        feasible &= ready.isoformat()==t["result_date"] and t["fits_deadline"]==(
            ready<=date.fromisoformat(t["deadline"]) and t["required_per_arm"]<=t["capacity_per_arm"])
    return dict(creative_grounding=bool(support and media_ok and not unsupported), placement=bool(approved),
                isolation=bool(isolated),switching_rule=bool(valid),feasibility=bool(feasible))
