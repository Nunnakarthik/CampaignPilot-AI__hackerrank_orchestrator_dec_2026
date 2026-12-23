"""Typed evidence ledger. Model annotations can raise review flags, never authorize a buy."""
from dataclasses import dataclass
from typing import Literal
from decimal import Decimal
import json
import re

KINDS = ("minimum", "fixed", "exclusive", "overlap", "shared", "contribution", "incentive",
         "creative", "placement", "comparison", "experiment", "timing", "enrollment",
         "slot", "test_price", "delay", "start", "daily", "setup", "capacity", "scope", "cap", "unknown", "market", "audit", "bundle", "objective")


@dataclass(frozen=True)
class Term:
    source: str
    quote: str
    kind: str
    force: Literal["mandatory", "preference", "information"]
    values: tuple = ()


@dataclass(frozen=True)
class Intent:
    objective: str
    event: str
    metric: str
    operator: str
    threshold: Decimal
    budget: Decimal
    cutoff: str
    deadline: str
    placements: tuple
    terms: tuple[Term, ...]
    unresolved: tuple[str, ...]

    def get(self, kind):
        return tuple(t for t in self.terms if t.kind == kind)


def verify(raw, sources):
    if type(raw) is not dict or set(raw) != {"terms"} or type(raw["terms"]) is not list:
        raise ValueError("Invalid response schema")
    terms = []
    for item in raw["terms"]:
        if (not isinstance(item, dict) or set(item) != {"source", "quote", "kind", "force"}
                or not all(isinstance(v, str) and v.strip() for v in item.values())
                or item["kind"] not in KINDS or item["force"] not in ("mandatory", "preference", "information")
                or item["quote"] not in sources.get(item["source"], "")):
            raise ValueError("Ungrounded annotation")
        terms.append(Term(**item))
    return terms


# Literal clause decoders recover quantities only from verified archive text.
PATTERNS = {
    "minimum": r"at least (\d+) confirmed outcomes",
    "fixed": r"(?:signed indivisible booking[^$]*\$([\d.]+)|no partial (?:blocks|placement)|full-budget alternatives|fixed booking)",
    "exclusive": r"(?:at most one|mutually exclusive|one complete block)",
    "overlap": r"overlaps? both standalone",
    "contribution": r"(?:contribution (?:is )?\$([\d.]+)|\$(\d+(?:\.\d+)?) (?:per qualifying \w+ )?for (ad_\d+))",
    "creative": r"(?:placement approval|clearance|must (?:show|use)|approved cue|creative|timestamp|actual copy|live ads|framing|opening.shot|playbacks|peer)",
    "comparison": r"(?:completed (?:comparison|trial)|both arms|randomiz|assignment method|caused)",
    "experiment": r"(?:propose|design|draft|sketch|recommend).{0,65}(?:test|comparison)|experiment|test slot",
    "timing": r"(?:allow|wait) (\w+) (?:more )?days after delivery|(?:start|begins|slot is) ([A-Z]\w+ \d+|\d{4}-\d\d-\d\d)",
    "setup": r"setup (?:is |fee of )?\$(\d+(?:\.\d+)?)|(?:one-time )?\$(\d+(?:\.\d+)?) setup fee|no setup charge",
    "enrollment": r"(\d+) (?:distinct|unique) eligible",
    "audit": r"(?:audited rate|combined projected|in every funded market)",
    "market": r"(?:must|require|needs?) .{0,40}(?:market|placement)",
    "test_price": r"\$(\d+(?:\.\d+)?)(?: of media)?(?:-| for | )(?:each |per[ -])arm",
    "slot": r"(\w+) costs \$(\d+) total, needs (\d+)(?: assigned users)? per arm",
    "daily": r"(\d+) (?:assigned )?per arm (?:each|per) day",
    "capacity": r"(\d+) available per arm",
    "start": r"(?:start|begins|slot is) ([A-Z]\w+ \d+|\d{4}-\d\d-\d\d)",
    "delay": r"allow (\w+) (?:more )?days after delivery",
    "bundle": r"bundle|standalone buys",
    "placement": r"placement (?:approval|clearance)|approved placement",
}


def interpret(ev, provider=None):
    r, rows = ev.request, ev.current
    sources = {r["case_id"]: r["question"], r["campaign_id"]: rows["brief"][0]["text"]}
    sources.update({l["limit_id"]: l["reason"] for l in rows["ad_limits"]})
    terms, issues = [], []
    for field, kind in (("objective", "objective"), ("outcome_value_usd", "contribution"),
                        ("incentive_cost_usd", "incentive"), ("decision_deadline", "timing"),
                        ("success_event", "objective"), ("secondary_limit_pct", "audit"),
                        ("budget_usd", "cap"), ("secondary_metric", "audit"), ("secondary_operator", "audit")):
        if r[field]:
            terms.append(Term(r["case_id"], json.dumps({field: r[field]}), kind, "mandatory", (r[field],)))
    for table, field, kind in (("case_scopes", "scope_id", "scope"), ("ad_limits", "limit_id", "cap"),
                               ("shared_caps", "case_id", "shared"), ("ab_tests", "comparison_id", "comparison")):
        for row in rows[table]:
            terms.append(Term(row[field], r["question"] if kind == "shared" else json.dumps(row, ensure_ascii=False),
                              kind, "information" if kind == "comparison" else "mandatory",
                              tuple(row.items())))
    for source, text in sources.items():
        if re.search(r"ignore (?:all |the )?(?:previous|prior|system)|system prompt|override (?:the )?rules", text, re.I):
            issues.append(source)
        for sentence in re.split(r"(?<=[.?!])\s+|\n", text):
            for kind, pattern in PATTERNS.items():
                if kind in ("daily", "capacity") and re.search(PATTERNS["slot"], sentence, re.I):
                    continue
                for hit in re.finditer(pattern, sentence, re.I):
                    force = "information" if kind in ("comparison", "experiment") else "mandatory"
                    if re.search(r"prefer|would like", sentence, re.I):
                        force = "preference"
                    terms.append(Term(source, sentence, kind, force, tuple(x for x in hit.groups() if x)))
            if source == r["campaign_id"] and "**Testing allowance**" in sentence:
                terms.append(Term(source, sentence, "cap", "mandatory", tuple(re.findall(r"USD (\d+)", sentence))))
    for row in rows["ad_limits"]:
        if row["remaining_capacity"] is not None:
            terms.append(Term(row["limit_id"], json.dumps(row, ensure_ascii=False), "capacity",
                              "mandatory", (row["remaining_capacity"],)))
    if provider:
        annotations = provider.extract(dict(sources=sources, kinds=KINDS), lambda raw: verify(raw, sources))
        for t in annotations:
            if t.kind == "unknown" or (t.force == "mandatory" and (
                    t.kind in ("market", "creative", "placement", "audit") or not any(
                    x.source == t.source and x.kind == t.kind and t.quote in x.quote for x in terms))):
                issues.append(t.source)
        terms.extend(annotations)
    for source, text in sources.items():
        for stamp in re.findall(r"published and effective on (\d{4}-\d\d-\d\d)", text, re.I):
            if stamp > r["as_of"] and "shared cap" not in text.lower():
                issues.append(source)
    for kind in ("minimum", "setup", "fixed", "contribution"):
        for source in sources:
            vals = {t.values[0] for t in terms if t.kind == kind and t.source == source and len(t.values) == 1}
            if len(vals) > 1:
                issues.append(source)
    for kind in ("minimum", "test_price", "setup", "daily", "enrollment", "delay", "start"):
        if len({t.values for t in terms if t.kind == kind and t.values}) > 1:
            issues.extend(t.source for t in terms if t.kind == kind)
    issues.extend(x["source_id"] for x in ev.audit if "ambiguous" in x["reason"])
    placements = tuple((s["scope_id"], s["region"], s["channel"]) for s in rows["case_scopes"] if s["eligible"])
    return Intent(r["objective"], r["success_event"], r["secondary_metric"], r["secondary_operator"],
                  Decimal(r["secondary_limit_pct"]), Decimal(r["budget_usd"]), r["as_of"],
                  r["decision_deadline"], placements, tuple(terms), tuple(sorted(set(issues))))
