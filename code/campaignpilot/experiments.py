"""Build proposals from signed slot terms plus a reviewed creative hypothesis."""
from datetime import date, datetime
from fractions import Fraction
import re
from .analysis import propose


def proposals(intent, available, control, treatment, change, fixed, *, deadline=None):
    if intent.unresolved:
        raise ValueError("Unresolved signed terms")
    def one(kind):
        values = {t.values[0] for t in intent.get(kind) if t.values and isinstance(t.values[0], str)}
        if len(values)>1:
            raise ValueError("Conflicting " + kind)
        return next(iter(values), None)
    start = one("start")
    if start:
        start = (date.fromisoformat(start) if start[0].isdigit() else
                 datetime.strptime(start+" "+intent.cutoff[:4], "%B %d %Y").date())
    delay = one("delay")
    if delay:
        delay = int(delay) if delay.isdigit() else ("zero","one","two","three","four","five","six","seven").index(delay.lower())
    slots = []
    for term in intent.get("slot"):
        if not term.values:
            continue
        label, cost, count = term.values
        day = re.search(r"(\d+) per arm per day",term.quote)
        capacity = re.search(r"(\d+) (?:available|approved unique users) per arm in total",term.quote)
        if not day or not capacity:
            raise ValueError("Incomplete roster")
        slots.append((label,Fraction(cost)/2,0,int(count),int(capacity[1]),int(day[1])))
    if not slots:
        price = one("test_price")
        if not price:
            raise ValueError("Missing arm price")
        if intent.get("setup") and not one("setup") and not any("no setup charge" in t.quote.lower() for t in intent.get("setup")):
            raise ValueError("Unknown fee")
        slots.append(("standard",price,one("setup") or 0,
                      *(int(one(k)) if one(k) else None for k in ("enrollment","capacity","daily"))))
    primary = {"net_value":"net contribution increases", "cost_per_outcome":"cost per qualifying outcome decreases",
               "max_confirmed_outcomes":"confirmed outcomes increase"}[intent.objective]
    guardrail = f"{intent.metric} {intent.operator} {intent.threshold}%"
    results = []
    for name, price, fee, count, cap, daily in slots:
        result = propose(control,treatment,change,fixed,primary,guardrail,available,price,fee,
                         required=count,capacity=cap,daily=daily,start=start,delay=delay,deadline=deadline)
        result["slot"] = name
        result["source_ids"] = sorted({t.source for t in intent.terms if t.kind in
                                      ("slot","test_price","setup","capacity","daily","start","delay","enrollment")})
        results.append(result)
    return sorted(results,key=lambda t:(t["fits_budget"] and t.get("fits_deadline",True) and
                  t.get("fits_capacity",True), t.get("required_per_arm",0)),reverse=True)
