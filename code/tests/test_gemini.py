import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

import httpx
from campaignpilot.config import Settings
from campaignpilot.groq import clients,probe
from campaignpilot.provider import Provider
from campaignpilot.reasoning import triage
from campaignpilot.structured import EvidenceError


def success(content="{}",finish="STOP"):
    return httpx.Response(200,json=dict(candidates=[dict(finishReason=finish,content=dict(
        parts=[dict(thought=True,text="ignored"),dict(text=content)]))],
        usageMetadata=dict(promptTokenCount=21,candidatesTokenCount=8,thoughtsTokenCount=4,
                           cachedContentTokenCount=3,totalTokenCount=33)))


@patch.dict(os.environ,{"CP_PROVIDER":"gemini","GEMINI_API_KEY":"fixture"},clear=True)
class Gemini(unittest.TestCase):
    def test_settings(self):
        c=Settings.from_env()
        self.assertEqual(c.model,c.vision_model)
        self.assertEqual(c.light_model,"gemini-3.5-flash-lite")
        self.assertEqual(c.api_key,"fixture")
        with patch.dict(os.environ,CP_API_KEY="override"):
            self.assertEqual(Settings.from_env().api_key,"override")

    @patch("campaignpilot.gemini.httpx.post")
    def test_native(self,post):
        post.return_value=success()
        p=Provider()
        p.extract(dict(fields=["color"],timestamps=[20]),dict,task="vision",images=[b"frame"])
        url=post.call_args.args[0]
        args=post.call_args.kwargs
        self.assertTrue(url.endswith("/gemini-3.8-flash:generateContent"))
        self.assertNotIn("fixture",url)
        self.assertEqual(args["headers"]["x-goog-api-key"],"fixture")
        data=json.loads(args["content"])
        self.assertEqual(set(data),{"systemInstruction","contents","generationConfig"})
        self.assertIn("inlineData",data["contents"][0]["parts"][1])
        self.assertIn("responseJsonSchema",data["generationConfig"])
        self.assertEqual(p.accounting()["known_output"],12)
        self.assertEqual(p.events[0]["cached_tokens"],3)
        self.assertEqual(p.events[0]["total"],33)
        self.assertNotIn("fixture",json.dumps(p.events))

    @patch("campaignpilot.gemini.httpx.post")
    def test_daily(self,post):
        post.return_value=httpx.Response(429,json={"error":{"status":"RESOURCE_EXHAUSTED",
            "details":[{"violations":[{"quotaId":"GenerateRequestsPerDayPerProjectPerModel"}]}]}})
        with self.assertRaisesRegex(RuntimeError,"daily"):
            Provider().extract({},dict)
        post.assert_called_once()

    @patch("campaignpilot.provider.time.sleep")
    @patch("campaignpilot.gemini.httpx.post")
    def test_retry(self,post,sleep):
        post.side_effect=[httpx.Response(429,json={"error":{"details":[{"retryDelay":"4s"}]}}),success()]
        Provider().extract({},dict)
        sleep.assert_called_once_with(4)

    @patch("campaignpilot.provider.time.sleep")
    @patch("campaignpilot.gemini.httpx.post")
    def test_regeneration(self,post,sleep):
        post.side_effect=[success("{}","MAX_TOKENS"),success()]
        p=Provider()
        p.extract({},dict)
        self.assertEqual(p.events[0]["status"],"truncated")
        self.assertIn("Regenerate",json.loads(post.call_args.kwargs["content"])["systemInstruction"]["parts"][0]["text"])

    @patch("campaignpilot.gemini.httpx.post")
    def test_probe_once_per_model(self,post):
        post.return_value=success('{"minimum":7,"decision":"defer"}')
        with tempfile.TemporaryDirectory() as d:
            models=clients(Settings.from_env(),Path(d))
            probe(models)
            probe(models,fresh=False)
            self.assertEqual(post.call_count,2)

    def test_requirement_ids(self):
        ev=SimpleNamespace(request=dict(case_id="request",campaign_id="campaign",question="Use exact wording."),
                           current=dict(brief=[dict(text="Terms")],ad_limits=[],ads=[]))
        result=dict(requirements=["request"],inspect=[],needs_test=False,needs_creative=False,deadline=None)
        with tempfile.TemporaryDirectory() as d,patch("campaignpilot.groq.ROOT",Path(d)):
            model=Provider(mock=lambda _:result)
            route=triage(ev,{"light":model})
            self.assertEqual(route["requirements"],[dict(source="request",quote=ev.request["question"])])
        with tempfile.TemporaryDirectory() as d,patch("campaignpilot.groq.ROOT",Path(d)):
            result["requirements"]=["unknown"]
            with self.assertRaises(EvidenceError):
                triage(ev,{"light":Provider(mock=lambda _:result)})
