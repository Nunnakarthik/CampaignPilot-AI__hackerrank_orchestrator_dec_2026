"""Offline integration regressions against the original evidence, never the submission."""
import unittest
from campaignpilot.authorization import fixed_cohort, revoked
from campaignpilot.export import check,wire
from campaignpilot.planner import decide
from campaignpilot.resolution import resolve
from campaignpilot.store import Archive

import json
from pathlib import Path
fixture=Path(__file__).with_name("private_cases.json")
# The private test matrix is loaded only by the evidence integration suite.
@unittest.skipUnless(fixture.is_file(), "Requires the private regression matrix and evidence")
class Remediation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data=json.loads(fixture.read_text(encoding="utf8"))
        cls.db=Archive(scored_only=True).__enter__()
        cls.addClassCleanup(cls.db.__exit__,None,None,None)

    def row(self,i):
        ev=self.db.retrieve(f"case_{i}")
        row=wire(ev,resolve(ev,decide(ev),{},[]))
        check(row,ev)
        return row

    def funding(self,i):
        return {x["ad_variant_id"]:x["allocation_usd"] for x in self.row(i)["allocations_json"]}

    def proposed(self,i):
        return next(x for x in self.row(i)["comparisons_json"] if x["status"]=="proposed")

    def test_signed_history(self):
        ad=self.data["signed_ad"]
        first,second=self.data["signed"]
        for i,n,report in (first,second):
            row=self.row(i)
            self.assertEqual(next(x["qualifying_outcomes"] for x in row["decision_metrics_json"] if x["ad_variant_id"]==ad),n)
            self.assertIn(report,{x["source_id"] for x in row["evidence_refs_json"]})
        self.assertEqual(self.funding(first[0]),self.data["signed_funding"])
        self.assertIn(ad,self.funding(second[0]))

    def test_geographic_lock_and_authorized_crops(self):
        for i in self.data["locked"]:self.assertFalse(self.funding(i))
        self.assertIn(self.data["town"],self.row(self.data["locked"][1])["rationale"])
        i,expected=self.data["crop"]
        self.assertEqual(self.funding(i),expected)
        i,ad=self.data["alternate"]
        self.assertIn(ad,self.funding(i))

    def test_pending_interval(self):
        for i,n,winner,additional,amount in self.data["pending"]:
            row=self.row(i)
            m=next(m for m in row["decision_metrics_json"] if m["secondary"]["status"]=="pending")
            self.assertIsNone(m["secondary"]["value"])
            self.assertIsNone(m["secondary"]["meets_limit"])
            self.assertEqual(m["authorization_bounds"]["worst"],n)
            self.assertEqual(m["authorization_bounds"]["additional"],additional)
            self.assertEqual(self.funding(i),{winner:amount})

    def test_no_inferred_authority(self):
        i=self.data["pending"][0][0]
        e=self.db.retrieve(f"case_{i}")
        report=next(x for x in e.current["secondary_reports"] if x["numerator"] is None)
        assignment=" ".join(x["changed_element"] for x in e.current["ab_tests"])
        self.assertTrue(fixed_cohort(e.request,report,assignment)["allowed"])
        self.assertIsNone(fixed_cohort(e.request,dict(report,denominator=report["denominator"]-1),assignment))
        self.assertIsNone(fixed_cohort(e.request,report,""))
        self.assertIsNone(fixed_cohort(dict(e.request,question="use pending results"),report,assignment))

    def test_playback_intervals(self):
        for i,a in self.data["windows"]:
            self.assertIn(a,self.funding(i))
            self.assertIn(") ms",self.row(i)["rationale"])

    def test_operations_and_revocations(self):
        for i,expected in self.data["operations"]:
            self.assertEqual(self.funding(i),expected)
        for x in ["approval withdrawn","approval pending","revoked","on hold"]:
            self.assertTrue(revoked("Updated operations approval, "+x))

    def test_safety_over_asset_match(self):
        i,detail=self.data["safety"]
        self.assertFalse(self.funding(i))
        self.assertIn(detail,self.row(i)["rationale"])

    def test_peer_and_creative_brief(self):
        for i in self.data["creative"]:self.assertTrue(self.row(i)["creative_recommendations_json"])
        self.assertIn(self.data["peer"],self.row(self.data["creative"][1])["rationale"])
        for i in self.data["reference"]:self.assertIn("Reference delivery_",self.row(i)["rationale"])

    def test_distinct_authorized_control(self):
        for i,a in self.data["controls"]:
            test=self.proposed(i)
            self.assertEqual(test["arms"][0],f"ad_{a}")
            self.assertIn(test["arms"][0],self.funding(i))
            self.assertIn("bold",test["arms"][1])
            self.assertEqual(test["varied"],["body copy emphasis"])

    def test_fixed_cta_and_variable(self):
        for i in self.data["fixed"]:
            t=self.proposed(i)
            self.assertIn("CTA",t["held_fixed"])
            self.assertNotIn("cta",t["arms"][1].lower())
        for i in self.data["crop_tests"]+self.data["emphasis"]:
            self.assertEqual(self.proposed(i)["varied"],["product crop" if i in self.data["crop_tests"] else "body copy emphasis"])

    def test_setup_fee_once(self):
        for i,price in self.data["fees"]:
            t=self.proposed(i)
            self.assertEqual(t["estimated_cost_usd"],price)
            self.assertEqual(t["fits_budget"],t["estimated_cost_usd"]<=t["available_for_test_usd"])

    def test_slots(self):
        for i,cost,ok in self.data["slots"]:
            t=self.proposed(i)
            self.assertEqual(t["arms"][0],self.data["control"])
            self.assertEqual(t["estimated_cost_usd"],cost)
            self.assertEqual(t["fits_deadline"],ok)
        self.assertIn(self.data["available"],self.row(self.data["slots"][0][0])["rationale"])

    def test_signed_deduplication(self):
        i,ad,n,returns,total=self.data["pooled"]
        m=next(m for m in self.row(i)["decision_metrics_json"] if m["ad_variant_id"]==ad)
        self.assertEqual(m["qualifying_outcomes"],n)
        self.assertAlmostEqual(m["secondary"]["value"],100*returns/total,places=5)
        self.assertNotIn(ad,self.funding(i))

    def test_projected_bookings(self):
        for i,text in self.data["bookings"]:
            self.assertIn(text,self.row(i)["rationale"])

    def test_independent_safety_gate(self):
        funded,expected,held=self.data["gate"]
        self.assertEqual(self.funding(funded),expected)
        self.assertFalse(self.funding(held))
        self.assertIn("live routing",self.row(held)["rationale"])

    def test_attribution(self):
        isolated,confounded=self.data["attribution"]
        self.assertIn("isolates",self.row(isolated)["rationale"])
        self.assertIn("CTA also varies",self.row(confounded)["rationale"])
