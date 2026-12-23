import io
import os
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch,Mock
from types import SimpleNamespace
import httpx

from campaignpilot.config import Settings
from campaignpilot.groq import clients
from campaignpilot.media import save
from campaignpilot.pacing import Pause,Schedule
from campaignpilot.quality import readout,required_test,projections
from campaignpilot.recovery import execute
from campaignpilot.reasoning import triage
from campaignpilot.runtime import progress
from tests.test_gemini import success
from fractions import Fraction as F


class Persistence(unittest.TestCase):
    def test_transient_lock(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"case.json"
            save(path,{"v":1})
            old=Path.replace
            attempts=[]
            def replace(tmp,dest):
                attempts.append(tmp)
                self.assertEqual(dest.parent,tmp.parent)
                self.assertEqual(json.loads(dest.read_text()),{"v":1})
                if len(attempts)<3:
                    raise PermissionError("locked")
                return old(tmp,dest)
            with patch.object(Path,"replace",replace),patch("campaignpilot.media.time.sleep") as sleep:
                save(path,{"v":2})
            self.assertEqual(sleep.call_count,2)
            self.assertEqual(json.loads(path.read_text()),{"v":2})
            self.assertFalse(attempts[0].exists())

    def test_permanent_lock_and_atomicity(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"case.json"
            save(path,{"original":True})
            stale=path.with_suffix(".tmp")
            stale.write_text("untouched")
            with patch.object(Path,"replace",side_effect=PermissionError()),patch("campaignpilot.media.time.sleep"):
                with self.assertRaises(PermissionError):
                    save(path,{"new":True})
            self.assertEqual(stale.read_text(),"untouched")
            self.assertEqual(json.loads(path.read_text()),{"original":True})

    def test_status_failure_nonfatal(self):
        progress.reset(1)
        with patch("campaignpilot.recovery.save",side_effect=PermissionError()),redirect_stdout(io.StringIO()):
            self.assertEqual(execute(["a"],lambda k:dict(row=k,review=dict(issues=[])),Path("unused")),["a"])

    def test_pause_never_sweeps_queue(self):
        with tempfile.TemporaryDirectory() as folder,redirect_stdout(io.StringIO()):
            path=Path(folder)/"state.json"
            work=Mock(side_effect=[dict(row="a",review=dict(issues=[])),Pause("Gemini daily quota")])
            progress.reset(4)
            with self.assertRaises(Pause):
                execute(["a","b","c","d"],work,path,isolate_models=True,recovered=["d"])
            state=json.loads(path.read_text())
            self.assertEqual(work.call_count,2)
            self.assertEqual(state["completed"],["a","d"])
            self.assertEqual(state["pending"],["b","c"])
            self.assertFalse(state["unresolved"])


@patch.dict(os.environ,{"CP_PROVIDER":"gemini","GEMINI_API_KEY":"fixture"},clear=True)
class Scheduling(unittest.TestCase):
    @patch("campaignpilot.gemini.httpx.post")
    def test_three_temporaries_and_recovery(self,post):
        clock=[1000.]
        def advance(seconds):
            clock[0]+=seconds
        post.side_effect=[httpx.Response(429,json={"error":{"status":"RESOURCE_EXHAUSTED",
            "details":[{"retryDelay":str(d)+"s","violations":[{"quotaId":"RequestsPerMinute"}]}]}}) for d in (13,0,57)]+[success()]
        with tempfile.TemporaryDirectory() as folder,redirect_stdout(io.StringIO()),patch("time.time",side_effect=lambda:clock[0]),patch("time.sleep",side_effect=advance):
            models=clients(Settings.from_env(),Path(folder))
            p=models["light"]
            p.extract({},dict)
            self.assertGreaterEqual(clock[0],1070)
            self.assertEqual(post.call_count,4)
            self.assertNotIn(p.settings.model,p.unavailable)
            log=[json.loads(l) for l in (Path(folder)/"usage.jsonl").read_text().splitlines()]
            self.assertEqual(log[2]["quota"]["quota_ids"],["RequestsPerMinute"])
            self.assertEqual(log[2]["quota"]["retry_seconds"],57)
            self.assertEqual(log[3]["status"],"validated")

    def test_restore_cooldown(self):
        with tempfile.TemporaryDirectory() as folder,patch("time.time",return_value=100):
            cfg=Settings.from_env()
            event=dict(model=cfg.light_model,event="attempt",time=95,cooldown_until=140)
            (Path(folder)/"usage.jsonl").write_text(json.dumps(event))
            self.assertEqual(clients(cfg,Path(folder))["light"].schedule.until,140)

    def test_rpm_and_tpm(self):
        with patch.dict(os.environ,CP_LIGHT_RPM="12",CP_LIGHT_TPM="1000"),patch("time.time",return_value=100),patch("time.sleep"):
            s=Schedule("LIGHT")
            self.assertEqual(s.reserve(500,Mock()),0)
            self.assertEqual(s.reserve(400,Mock()),5)
            self.assertEqual(s.reserve(200,Mock()),60)

    def test_no_inferred_campaign_deadline(self):
        ev=SimpleNamespace(request=dict(case_id="request",campaign_id="campaign",question="Check the audit before spending."),
                           current={"brief":[{"text":"Promotion closes March 1."}],"ad_limits":[],"ads":[]})
        answer=dict(requirements=["request"],inspect=[],needs_test=False,needs_creative=False,deadline="none")
        with tempfile.TemporaryDirectory() as tmp,patch("campaignpilot.groq.ROOT",Path(tmp)):
            from campaignpilot.provider import Provider
            p=Provider(mock=lambda data:answer)
            self.assertIsNone(triage(ev,{"light":p})["deadline"])

    def test_deadline_and_settled_zero(self):
        req=dict(question="Can both arms report by March 12?",as_of="2026-03-04")
        self.assertEqual(readout(req),"2026-03-12")
        ev=SimpleNamespace(request=dict(question="Recommend a test for ad_9 only if a settled count of zero."))
        for count,expected in [(None,False),(0,True),(3,False)]:
            plan=dict(metrics=[dict(ad_id="ad_9",outcomes=count)])
            self.assertEqual(required_test(ev,plan)[0],expected)

    def test_whole_outcomes_before_net(self):
        ev=SimpleNamespace(request={"objective":"net_value"},current={"ad_limits":[dict(ad_id="x",scope_id="s",max_spend_usd=50,reason="Signed account finance terms for this full booking")]})
        plan=dict(metrics=[dict(ad_id="x",scope_id="s",spend=F(100),outcomes=11,primary=F(32))])
        self.assertIn("5 whole qualifying outcomes and USD 10.00",projections(ev,plan)[0])


    def test_restart_respects_recent_burst(self):
        with patch.dict(os.environ,CP_LIGHT_RPM="3"),patch("time.time",return_value=100),patch("time.sleep"):
            s=Schedule("LIGHT")
            s.calls.extend([(89,10),(90,20),(91,30)])
            self.assertEqual(s.reserve(10,Mock()),49)

    def test_delivery_window_excludes_other_cut(self):
        from campaignpilot.planner import served_handoff
        from campaignpilot.media import digest
        with tempfile.TemporaryDirectory() as folder:
            # Match Archive's canonical root even when Windows supplies an 8.3 temp path.
            root=Path(folder).resolve(strict=True)
            (root/"media").mkdir()
            (root/"media"/"clip.mp4").write_bytes(b"fixture")
            ev=SimpleNamespace(dataset_root=root,current=dict(
                ads=[dict(ad_id="control",media_path="media/clip.mp4")],
                ad_limits=[dict(scope_id="market",ad_id="control",reason="Signed trafficking handoff. The slot needs the outdoor sequence.")],
                delivery_report=[dict(delivery_id="delivery",scope_id="market",ad_id="control")],
                video_segment_metrics=[dict(segment_report_id="segment",delivery_id="delivery",playbacks_at_start=2,segment_start_ms=0,segment_end_ms=50)]))
            ledger={"assets":{digest(b"fixture"):{"frame_review":{"50":"Outdoor sequence"}}}}
            with patch.object(Path,"read_text",return_value=json.dumps(ledger)):
                self.assertFalse(served_handoff(ev))
                ev.current["video_segment_metrics"][0]["segment_end_ms"]=51
                self.assertTrue(served_handoff(ev)["market","control"]["match"])
                (root/"media"/"clip.mp4").write_bytes(b"changed")
                self.assertFalse(served_handoff(ev))

                (root/"outside.mp4").write_bytes(b"fixture")
                ev.current["ads"][0]["media_path"]="media/../outside.mp4"
                with self.assertRaisesRegex(ValueError, "Invalid creative path"):
                    served_handoff(ev)
