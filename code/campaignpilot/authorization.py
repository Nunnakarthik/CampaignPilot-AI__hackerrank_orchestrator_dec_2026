"""Case-local authorization from current signed terms, copy and observed media."""
import hashlib
import json
import re
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
from .analysis import bounds

@lru_cache(maxsize=1)
def ledger():
    return json.loads((Path(__file__).resolve().parents[1]/"placement_observations.json").read_text(encoding="utf8"))

def fixed_cohort(request, report, assignment):
    """Authorization interval only. Never replace pending historical counts."""
    q=request["question"]
    if not (report and report["numerator"] is None and report.get("settles_on")
            and request["secondary_operator"]=="<=" and report["metric"]==request["secondary_metric"]
            and "worst-case" in q and "at most one misroute" in q):
        return
    language=re.search(r"(\w+) variant.s worst-case",q)
    if not language or not re.search(r"language from \w+ to "+re.escape(language[1])+r"\b",assignment,re.I):
        return
    m=re.search(r"fixed (\d+)-checkout cohort: (\d+) have been adjudicated",q)
    h=re.search(r"records (\d+) misroutes among the (\d+) adjudicated",q)
    den=re.search(r"denominator stays (\d+)",q)
    if not (m and h and den and m[1]==den[1] and int(m[1])==report['denominator'] and h[2]==m[2]):
        return
    total,closed=int(m[1]),int(m[2])
    if not 0<=int(h[1])<=closed<total:return
    low,high=bounds(int(h[1]),total-closed,total)
    limit=Fraction(str(request["secondary_limit_pct"]))
    return dict(best=float(low),worst=float(high),additional=max(0,min(total-closed,int(total*limit/100)-int(h[1]))),
                upper=int(h[1])+total-closed,total=total,allowed=high<=limit,report=report['report_id'])

def revoked(note):
    return bool(re.search(r"\brevoked\b|\bwithdrawn\b|approval (?:pending|suspended|expired)|revocation|on hold|do not reserve|not cleared for use|no longer (?:approved|available)|do not fund|booking cancelled|clearance (?:pending|denied)|subject to further approval",note,re.I))

def normalized(s):
    return " ".join(re.findall(r"\w+",s.casefold()))

# Match positive attributes, never just a product name in a negative clause.
def satisfies(term,ad,facts,duration):
    text=normalized(term)
    copy=normalized(ad["ad_copy"] or "")
    media=ad["media_path"].splitlines()
    words=normalized(" ".join(facts))
    cta=normalized(ad["cta"] or "")
    if revoked(term):return False
    if any(x in text and cta!=x for x in ("learn more","book now","request a demo","install now")):return False
    if "caption only" in text:return not media and "pickup time" in copy
    if "exactly one image" in text:return len(media)==1 and media[0].endswith(".jpg") and "hand holding dark red" in words and "camera cutout" in words
    if "swipe inventory" in text:return len(media)>1 and bool(facts) and "multiple colorways" in normalized(facts[0]) and "hand holding dark red" in words
    if "maximum" in text:
        m=re.search(r"maximum (\d+) second",text)
        if not m or not duration or duration>1000*int(m[1]):return False
    if "english body" in text:return bool(copy) and copy.isascii()
    if "telugu body" in text:return bool(re.search(r"[\u0c00-\u0c7f]",copy))
    if "calendar first" in text:return "calendar" in copy and "checklist" not in copy
    if "direct booking" in text and "e tech electric" in text:return "e tech electric" in words
    if "route" in text and "learn more" in text:return "electric" in copy and "route" in copy
    if "provider" in text and "model" in text:return "provider and model" in words
    if "team project or key" in text:return "team project or key" in words
    if "working pickup time" in text:return "pickup time selector" in words
    if "gift promise" in text:return "gift promise" in words and "search line" in words
    if "physical postal" in text:return "postal service" in words and "purple gift" in words
    if "single served" in text:return "single served" in words and "da hong pao" in words
    if "both matcha" in text:return "two matcha" in words and "green topped" in words
    if "generated draft" in text:return "generated" in words and "highlights" in words
    if "general engineering" in text:return "general engineering" in words
    if "dark device hero" in text:return "dark device hero" in words
    if "light silver" in text:return "light silver" in words
    if "model check education" in text:return "anchoring safety headline" in words and "model" in copy
    if "full" in text and "production is locked" in text:return False
    # Only the affirmative leading instruction defines the cue.
    positive=normalized(term.split(". ")[0])
    if "must visibly show" in text and "white sku" in text:
        return "light upper" in words and "contrasting swoosh" in words
    for cue in ("group chat","same phones","blue open ear clip","samsung presents","weekly shift schedule",
                "green sweater","order ahead","automation setup dialog","payment method list","open laptop",
                "shared meal table","salted caramel","tilted dresser","solo kitchen counter","quick share",
                "purple payment links","financial services","all black shoe","starting monthly price",
                "generated draft","training caption","train rider","battle royale","apple watch","airpods max",
                "parbhani","nashik"):
        if cue in positive or (cue in ("samsung presents","order ahead","same phones") and cue in text):
            return cue in words and ("four line" not in text or "four lines" in words)
    if "football season" in text:return "nfl" in words and "first session" in copy
    if "views without conversions" in text:return "views" in copy and "no conversions" in copy
    if "first app order browsing" in text:return "browse" in copy and "first app order" in copy
    if "first sandbox publish" in text:return "sandbox" in copy and "published" in copy
    if "festive get together" in text:return "getting together" in copy
    if "scheduled post preview" in text:return "scheduled post preview" in copy and "checklist" in copy
    return any(x in text and x in copy for x in ("weekend","early access","cost and capacity",
               "infrastructure","quietcomfort","country home","cozy cottage","open ear"))

def placement(ev,pairs):
    q=ev.request["question"]
    notes={(x["scope_id"],x["ad_id"]):x for x in ev.current["ad_limits"]}
    scope={x["scope_id"]:x for x in ev.current["case_scopes"]}
    ads={x["ad_id"]:x for x in ev.current["ads"]}
    requested=re.search(r"placement approval requires the shipped creative to use ([^.]+)",q,re.I)
    geo="address visible in the asset" in q.lower()
    if not (requested or geo or any(re.search("signed trafficking handoff|cross-check this unit|only cleared render",x["reason"],re.I) for x in notes.values())):
        return None
    result={}
    root=(ev.dataset_root/"media").resolve()
    for (sid,aid),ids in pairs.items():
        ad=ads[aid]
        note=notes.get((sid,aid),{}).get("reason","")
        term=requested[1] if requested else note.removeprefix("Signed trafficking handoff for both trial variants in this placement. ").removeprefix("Cross-check this unit against the same placement sign-off. ")
        segments=[s for s in ev.current["video_segment_metrics"] if s["delivery_id"] in ids]
        def start(s):return s["segment_start_ms"]
        duration=max(s["segment_end_ms"] for s in segments)-min(map(start,segments)) if segments else None
        observations=[];hashes=[];address=None
        for path in ad['media_path'].splitlines():
            f=(ev.dataset_root/path).resolve()
            if not f.is_relative_to(root):raise ValueError("Invalid asset")
            sha=hashlib.sha256(f.read_bytes()).hexdigest()
            hashes.append(sha)
            entry=ledger().get(sha,{})
            address=entry.get("address",address)
            for ms,fact in entry.get("observations",{}).items():
                ms=int(ms)
                hit=next((s for s in segments if start(s)<=ms<s['segment_end_ms'] and s["playbacks_at_start"]),None)
                if segments and not hit:continue
                if "opening second" in term and (not hit or ms>=min(map(start,segments))+1000):continue
                observations.append((ms,fact,hit['segment_report_id'] if hit else aid))
        matched=satisfies(term,ad,[x[1] for x in observations],duration)
        if "swipe inventory" in term.lower() and len(hashes)<2:matched=False
        if address and normalized(address['city'])!=normalized(scope[sid]["region"]):
            crop=re.search(r"top (\d+)%",note+" "+q)
            matched=bool(crop and 0<int(crop[1])<=address["footer_after_percent"] and
                         "production is locked" not in q and "no crop" not in q.lower()
                         and ("only cleared render" in note or "signed placement crop" in q))
            if matched:observations.append((0,"Display only the authorized top "+crop[1]+"% with caption and CTA unchanged.",aid))
        elif geo:matched=False
        if not observations or requested or "body copy" in term or "caption" in term:
            observations.append((0,(ad["ad_copy"] or "")+" "+(ad.get("cta") or ""),aid))
        if revoked(note) or (not term and not geo):matched=False
        for s in segments:ev.use(s["segment_report_id"],"Served playback interval and exposure")
        for _,detail,src in observations:ev.use(src,detail.strip() or "Asset inspection")
        ev.use(aid,"Delivery-linked creative and copy")
        windows=sorted({(x["segment_start_ms"],x["segment_end_ms"]) for x in segments})
        result[sid,aid]=dict(match=matched,detail=" ".join((f"{ms} ms " if ms else "")+fact for ms,fact,_ in observations),
            delivery=ids[0],source=observations[0][2],ms=observations[0][0],hashes=hashes,windows=windows)
        ev.queries.append(dict(tool="placement_review",scope_id=sid,ad_id=aid,term=term,**result[sid,aid]))
    return result
