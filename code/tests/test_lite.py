import io
import json
import tempfile
import unittest
from unittest.mock import patch, Mock
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
import httpx

from campaignpilot.config import Settings
from campaignpilot.gemini import request
from campaignpilot.groq import clients
from campaignpilot.reasoning import choose_plan
from campaignpilot.recovery import execute
from campaignpilot.vision import reuse_frames
from campaignpilot.media import digest, save
from finalize import usage


class Lite(unittest.TestCase):
    def setUp(self):
        self.light=SimpleNamespace(lite_first=True)
        self.strong=Mock()
        self.strong.unavailable={}
        self.models=dict(light=self.light,reasoning=self.strong)

    @patch("campaignpilot.reasoning.cached")
    def test_material_issues_are_not_escalation(self,cached):
        cached.return_value={"issues":["unresolved clearance"]}
        result=choose_plan(self.models,{},dict,True)
        self.assertTrue(result["issues"])
        self.assertEqual(cached.call_count,1)
        self.assertIs(cached.call_args.args[0],self.light)

    @patch("campaignpilot.reasoning.cached")
    def test_failed_validation_only(self,cached):
        cached.side_effect=[RuntimeError("Provider failure=business"),{"issues":[]}]
        choose_plan(self.models,{},dict,False)
        self.assertIs(cached.call_args.args[0],self.strong)
        cached.reset_mock()
        cached.side_effect=RuntimeError("Gemini daily quota exhausted")
        with self.assertRaises(RuntimeError):
            choose_plan(self.models,{},dict,True)
        cached.assert_called_once()

    def test_minimal_lite_only(self):
        for model in ["gemini-3.5-flash-lite","gemini-3.8-flash"]:
            body,_=request(model,"plan",{},"rules","{}",[])
            config=json.loads(body)["generationConfig"]
            self.assertEqual(config.get("thinkingConfig"),{"thinkingLevel":"MINIMAL"} if model.endswith("lite") else None)

    @patch("campaignpilot.gemini.httpx.post")
    def test_provider_quota_isolation(self,post):
        post.side_effect=[httpx.Response(429,json={"error":{"status":"RESOURCE_EXHAUSTED",
            "details":[{"violations":[{"quotaId":"RequestsPerDayPerProject"}]}]}}),
            httpx.Response(200,json={"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":"{}"}]}}]})]
        with tempfile.TemporaryDirectory() as tmp,redirect_stdout(io.StringIO()):
            models=clients(Settings(provider="gemini",model="gemini-3.8-flash",light_model="gemini-3.5-flash-lite",
                                     vision_model="gemini-3.8-flash",api_key="fixture"),Path(tmp))
            for role in ("reasoning","vision"):
                with self.assertRaises(RuntimeError):
                    models[role].extract({},dict)
            self.assertEqual(models["light"].extract({},dict),{})
            self.assertEqual(post.call_count,2)
            self.assertEqual(models["reasoning"].quota["quota_ids"],["RequestsPerDayPerProject"])

    def test_queue_continues(self):
        work=Mock(side_effect=[RuntimeError("Gemini daily quota exhausted"),dict(row="b",review=dict(issues=[])),dict(row="a",review=dict(issues=[]))])
        with tempfile.TemporaryDirectory() as tmp,redirect_stdout(io.StringIO()):
            self.assertEqual(execute(["a","b"],work,Path(tmp)/"run.json",isolate_models=True),["a","b"])

    @patch("campaignpilot.vision.frame",return_value=b"jpg")
    def test_partial_frame_hit(self,frame):
        with tempfile.TemporaryDirectory() as tmp:
            identity=dict(hash="hash",timestamps=[0])
            key=digest(json.dumps(identity,sort_keys=True).encode())
            def facts(t):
                return dict(observations=[dict(ms=t,field="product",detail="cup")],uncertainty=[],hypotheses=[])
            save(Path(tmp)/"observations"/(key+".json"),dict(identity=identity,candidate=facts(0)))
            p=Mock()
            p.extract.return_value=facts(5)
            merged=reuse_frames({},p,Path(tmp),[dict(identity,timestamps=[0,5])],[0,5])
            self.assertEqual(p.extract.call_args.args[0]["timestamps"],[5])
            self.assertEqual(len(merged["observations"]),2)

    def test_report_excludes_smoke_and_preserves_unknown(self):
        event=dict(event="attempt",provider="gemini",model="light",input=12,output=3,run="full")
        report=usage([event,dict(event,run="smoke"),dict(event,input=None)],2)
        self.assertIn("|Overall|2|12|3|15|1|unknown|",report)
