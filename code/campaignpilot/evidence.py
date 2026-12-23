"""Resolve versioned reports before presenting any rows to the agent."""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
import re

from .metrics import secondary, status


def snapshots(rows, keys, cutoff, record):
    groups = defaultdict(list)
    for row in rows:
        if any(date.fromisoformat(row[k]) > cutoff for k in ("reported_on", "effective_on") if k in row):
            record(row, "excluded", "not published or effective by cutoff")
            continue
        groups[tuple(row[k] for k in keys)].append(row)
    for group in groups.values():
        def version(row):
            return row.get("effective_on", row["reported_on"]), row["reported_on"]

        latest = max(map(version, group))
        conflict = sum(version(r) == latest for r in group) > 1
        for row in group:
            if version(row) != latest:
                record(row, "historical", "superseded")
            elif conflict:
                record(row, "excluded", "ambiguous latest revision, review required")
            else:
                yield row


def shared_terms(question, case_id):
    """Parse the archive's explicit dated shared-cap clauses only."""
    group = re.search(r"shared cap covers (ad_\d+) and (ad_\d+) together", question, re.I)
    clauses = re.findall(r"shared cap published and effective on (\d{4}-\d\d-\d\d) "
                         r"(?:was|is) \$([\d]+(?:\.\d+)?)", question, re.I)
    if "shared cap" in question.lower() and (not group or not clauses):
        raise ValueError("Unresolved shared cap")
    return [dict(case_id=case_id, ad_ids=group.groups(), reported_on=day,
                 effective_on=day, max_spend_usd=price) for day, price in clauses]


@dataclass
class Evidence:
    request: dict
    current: dict = field(default_factory=lambda: defaultdict(list))
    history: dict = field(default_factory=lambda: defaultdict(list))
    audit: list = field(default_factory=list)
    queries: list = field(default_factory=list)

    def record(self, tool, row, action, reason):
        key = {"ads": "ad_id", "case_scopes": "scope_id", "delivery_report": "delivery_id",
               "ad_limits": "limit_id", "video_segment_metrics": "segment_report_id",
               "ab_tests": "comparison_id", "brief": "campaign_id", "assets": "path",
               "shared_caps": "case_id", "request": "case_id"}.get(tool, "report_id")
        event = dict(tool=tool, source_id=row[key], action=action, reason=reason)
        for k in ("arm_id", "delivery_id", "ad_id", "scope_id", "reported_on", "effective_on"):
            if k in row and action != "excluded":
                event[k] = row[k]
        self.audit.append(event)
        if action == "historical":
            self.history[tool].append(row)
        elif action == "selected":
            self.current[tool].append(row)

    def use(self, source_id, claim):
        if not claim.strip() or not any(e["action"] == "selected" and e["source_id"] == source_id
                                        for e in self.audit):
            raise ValueError("Claim requires selected evidence")
        self.audit.append(dict(tool="citation", source_id=source_id, action="used", reason=claim))

    def trace(self):
        return dict(case_id=self.request["case_id"], as_of=self.request["as_of"],
                    deadline=self.request["decision_deadline"], queries=self.queries, events=self.audit)

    def report(self, delivery_id, secondary=False):
        table, key, target = (("secondary_reports", "metric", "secondary_metric") if secondary
                              else ("outcome_reports", "event", "success_event"))
        row = next((r for r in self.current[table] if r["delivery_id"] == delivery_id
                    and r[key] == self.request[target] and r.get("stage", "outcome") == "outcome"), None)
        state = status(row, "numerator" if secondary else "count")
        settles = row and row.get("settles_on")
        return dict(row=row, status=state, expected_by_deadline=(
            settles <= self.request["decision_deadline"] if settles else None))

    def secondary_check(self, delivery_id, *, required_days=None, claimed_denominator=None):
        row = self.report(delivery_id, secondary=True)["row"]
        result = secondary(row, self.request["secondary_operator"], self.request["secondary_limit_pct"],
                           required_days, claimed_denominator)
        if row:
            self.use(row["report_id"], "secondary rate and threshold assessment")
            if result["conflict"]:
                self.audit.append(dict(tool="reconciliation", action="conflict",
                                       source_id=row["report_id"], reason="denominator mismatch",
                                       **result["conflict"]))
        else:
            self.audit.append(dict(tool="secondary_reports", action="missing", delivery_id=delivery_id,
                                   reason="no matching published secondary report"))
        return result

    def eligible(self, scope_id, ad_id):
        """Base campaign eligibility only. Signed operational terms need separate review."""
        return (any(s["scope_id"] == scope_id and s["eligible"] == 1 for s in self.current["case_scopes"])
                and any(a["ad_id"] == ad_id and a["ad_source"] == "campaign"
                        for a in self.current["ads"])
                and any(d["ad_id"] == ad_id and d["scope_id"] == scope_id
                        for d in self.current["delivery_report"]))
