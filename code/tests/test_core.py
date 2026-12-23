import csv
import json
import sqlite3
import unittest
from datetime import date
from fractions import Fraction
from unittest.mock import patch

from campaignpilot.config import Settings
from campaignpilot.contract import HEADER
from campaignpilot.evidence import Evidence, snapshots
from campaignpilot.metrics import cost_per_outcome, net, outcomes_per_dollar, project, secondary, status
from campaignpilot.store import Archive
from campaignpilot.validation import validate


class Calculations(unittest.TestCase):
    def test_ratios(self):
        self.assertEqual(cost_per_outcome(10, 3), Fraction(10, 3))
        self.assertEqual(outcomes_per_dollar(3, 10), Fraction(3, 10))
        self.assertEqual(outcomes_per_dollar(0, 10), 0)

    def test_missing_and_zero(self):
        self.assertIsNone(cost_per_outcome(5, 0))
        self.assertIsNone(cost_per_outcome(5, None))
        self.assertIsNone(outcomes_per_dollar(3, 0))
        self.assertIsNone(project(100, 0, 3))
        self.assertIsNone(net(None, 3, 4))
        self.assertIsNone(secondary(dict(report_id="r", numerator=0, denominator=0), "<=", 10)["meets_limit"])

    def test_finance(self):
        self.assertEqual(net(10, 9.2, 50, 0.55), Fraction(73, 2))
        self.assertEqual(project(0.3, 0.1, 1), 3)
        self.assertEqual(project(9, 4, 3), 6)

    def test_boundaries(self):
        row = dict(report_id="r", numerator=1, denominator=10, window_days=2)
        for op in ("<=", ">="):
            self.assertTrue(secondary(row, op, 10)["meets_limit"])
        self.assertFalse(secondary(row, "<=", 9.9999)["meets_limit"])
        self.assertFalse(secondary(row, ">=", 10.0001)["meets_limit"])
        partial = secondary(row, "<=", 10, required_days=7)
        self.assertEqual(partial["status"], "partial_window")
        self.assertIsNone(partial["meets_limit"])

    def test_denominator_conflict(self):
        row = dict(report_id="r", numerator=2, denominator=11)
        decision = secondary(row, "<=", 17, claimed_denominator=12)
        self.assertEqual(decision["conflict"]["claimed"], 12)
        self.assertEqual(decision["value"], Fraction(200, 11))
        self.assertFalse(decision["meets_limit"])
        self.assertEqual(row["denominator"], 11)

    def test_pending_missing_zero(self):
        e = Evidence(dict(success_event="event", decision_deadline="2026-01-04"))
        self.assertEqual(e.report("d")["status"], "unavailable")
        r = dict(delivery_id="d", event="event", count=None, settles_on="2026-01-05")
        e.current["outcome_reports"].append(r)
        self.assertEqual(e.report("d")["status"], "pending")
        self.assertFalse(e.report("d")["expected_by_deadline"])
        self.assertEqual(status(dict(count=0), "count"), "confirmed")
        self.assertIsNone(secondary(dict(report_id="r", numerator=None, denominator=10,
                                         settles_on="2026-01-06"), "<=", 5)["meets_limit"])

    def test_revision_order(self):
        old, now, later = "2026-01-01", "2026-01-02", "2026-01-03"
        rows = [dict(reported_on=d, effective_on=f) for d, f in
                [(later, old), (old, later), (now, now), (old, old)]]
        events = []
        result = list(snapshots(rows, (), date.fromisoformat(now), lambda *args: events.append(args)))
        self.assertEqual(result, [rows[2]])
        self.assertEqual([x[1] for x in events], ["excluded", "excluded", "historical"])

    def test_new_pending_supersedes_settled(self):
        rows = [dict(reported_on="2026-01-01", count=9),
                dict(reported_on="2026-01-02", count=None, settles_on="2026-01-05")]
        self.assertEqual(list(snapshots(rows, (), date(2026, 1, 3), lambda *a: None)), rows[1:])

    def test_ambiguous(self):
        row = dict(reported_on="2026-01-02")
        self.assertFalse(list(snapshots([row, row], (), date(2026, 1, 2), lambda *a: None)))

    def test_settings(self):
        with patch.dict("os.environ", {"CP_API_KEY": "dummy", "CP_TIMEOUT": "2", "CP_MODEL": "m"}, clear=True):
            settings = Settings.from_env()
            self.assertNotIn("dummy", repr(settings))
            self.assertEqual((settings.timeout, settings.model), (2, "m"))
        with self.assertRaises(ValueError):
            Settings(timeout=0)


@unittest.skipUnless((Settings.from_env().dataset / 'marketing_requests.csv').is_file(), 'Requires private challenge data')
class ArchiveChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store = Archive()
        cls.addClassCleanup(cls.store.db.close)

    def test_read_only(self):
        self.assertEqual(self.store.db.execute("pragma query_only").fetchone()[0], 1)
        with self.assertRaises(sqlite3.OperationalError):
            self.store.db.execute("CREATE TABLE ads.probe(x)")
        with self.assertRaises(KeyError):
            self.store.retrieve("' OR 1=1 --")
        with self.assertRaises(ValueError):
            self.store.asset("output_json.md")

    def test_all_requests(self):
        self.assertEqual(len(self.store.requests), 537)
        for key in self.store.requests:
            ev = self.store.retrieve(key)
            scopes = {s["scope_id"]: s for s in ev.current["case_scopes"]}
            self.assertTrue(scopes)
            self.assertTrue(all(s["case_id"] in (key, None) for s in scopes.values()))
            for d in ev.current["delivery_report"]:
                self.assertIn(d["scope_id"], scopes)
                if not scopes[d["scope_id"]]["eligible"]:
                    self.assertFalse(ev.eligible(d["scope_id"], d["ad_id"]))
            for data in (ev.current, ev.history):
                for rows in data.values():
                    for row in rows:
                        for field in ("reported_on", "effective_on", "delivery_date"):
                            if field in row:
                                self.assertLessEqual(row[field], ev.request["as_of"])
            if "shared cap" in ev.request["question"].lower():
                self.assertEqual(len(ev.current["shared_caps"]), 1)
                self.assertTrue(ev.history["shared_caps"])

    def test_provenance(self):
        ev = next(e for e in map(self.store.retrieve, self.store.requests)
                  if any(x["action"] == "excluded" for x in e.audit))
        self.assertEqual(json.dumps(ev.trace()), json.dumps(self.store.retrieve(ev.request["case_id"]).trace()))
        self.assertTrue(any(q.get("params") == [ev.request["case_id"]] for q in ev.queries))
        ev.use(ev.request["case_id"], "request budget")
        self.assertEqual(ev.audit[-1]["action"], "used")
        excluded = next(x for x in ev.audit if x["action"] == "excluded")
        with self.assertRaises(ValueError):
            ev.use(excluded["source_id"], "unsupported")

    def test_conflict_trace(self):
        ev = next(e for e in map(self.store.retrieve, self.store.requests)
                  if any(r["metric"] == e.request["secondary_metric"] and r["denominator"]
                         for r in e.current["secondary_reports"]))
        row = next(r for r in ev.current["secondary_reports"]
                   if r["metric"] == ev.request["secondary_metric"] and r["denominator"])
        result = ev.secondary_check(row["delivery_id"], claimed_denominator=row["denominator"] + 1)
        self.assertEqual(ev.audit[-1]["action"], "conflict")
        self.assertEqual(ev.audit[-1]["reported"], row["denominator"])
        self.assertEqual(result["source_id"], row["report_id"])

    def test_contract(self):
        with (self.store.root / "output.csv").open(encoding="utf8") as f:
            self.assertEqual(tuple(next(csv.reader(f))), HEADER)
        ev = self.store.retrieve(next(iter(self.store.requests)))
        plan = {k: [] for k in HEADER}
        plan.update(case_id=ev.request["case_id"], rationale="fixture",
                    unallocated_budget_usd=float(ev.request["budget_usd"]))
        validate(plan, ev)
        plan["unallocated_budget_usd"] += 1
        with self.assertRaises(ValueError):
            validate(plan, ev)
        plan["unallocated_budget_usd"] -= 1
        plan["comparisons_json"] = [{}]
        with self.assertRaises(ValueError):
            validate(plan, ev)

    def test_group_cap(self):
        ev = Evidence(dict(case_id="x", budget_usd="20"))
        ev.current["case_scopes"] = [dict(scope_id="s", eligible=1, max_spend_usd=20)]
        ev.current["shared_caps"] = [dict(ad_ids=["a", "b"], max_spend_usd=15)]
        plan = {k: [] for k in HEADER}
        plan.update(case_id="x", rationale="fixture", unallocated_budget_usd=0)
        for ad in ("a", "b"):
            ev.current["ads"].append(dict(ad_id=ad, ad_source="campaign"))
            ev.current["delivery_report"].append(dict(ad_id=ad, scope_id="s"))
            plan["allocations_json"].append(dict(ad_variant_id=ad, scope=dict(scope_id="s"), allocation_usd=10))
        with self.assertRaisesRegex(ValueError, "spending"):
            validate(plan, ev)
        plan["allocations_json"][0]["allocation_usd"] = 5
        plan["unallocated_budget_usd"] = 5
        validate(plan, ev)
