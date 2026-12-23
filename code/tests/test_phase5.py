import json
import httpx
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from campaignpilot.config import Settings
from campaignpilot.provider import Provider
from campaignpilot.groq import clients, require_quota
from campaignpilot.store import Archive
from campaignpilot.export import wire,verify,publish,check
from campaignpilot.planner import decide
from campaignpilot.reasoning import reason
from campaignpilot.vision import analyze
from main import selected


class PhaseFive(unittest.TestCase):
    def test_env(self):
        with patch.dict(os.environ,dict(GROQ_API_KEY="fixture"),clear=True):
            cfg = Settings.from_env()
            self.assertEqual(cfg.provider,"groq")
            self.assertNotIn("fixture",repr(cfg))
            self.assertEqual(len({cfg.model,cfg.vision_model,cfg.light_model}),3)

    def test_headers_and_transport(self):
        cfg = Settings(provider="groq",model="openai/gpt-oss-120b",api_key="fixture")
        with patch("campaignpilot.provider.httpx.post") as post:
            post.return_value=httpx.Response(200,
                headers={"X-RateLimit-Remaining-Requests":"400","X-RateLimit-Remaining-Tokens":"500"},
                json=dict(choices=[dict(message=dict(content="{}"))],
                          usage=dict(prompt_tokens=10,completion_tokens=2,total_tokens=12)))
            p=Provider(cfg)
            p.prices=["1","2"]
            p.extract({},lambda x:x)
            self.assertEqual(post.call_args.args[0],"https://api.groq.com/openai/v1/chat/completions")
            request = post.call_args.kwargs
            self.assertEqual(request["headers"]["Authorization"],"Bearer fixture")
            self.assertEqual(request["headers"]["Content-Type"],"application/json")
            self.assertEqual(request["headers"]["User-Agent"],"CampaignPilot/1.0")
            self.assertFalse(request["follow_redirects"])
            self.assertFalse(json.loads(request["content"])["include_reasoning"])
            self.assertEqual(p.accounting()["estimated_usd"],"0.000014")
            self.assertNotIn("fixture",json.dumps(p.events))
            require_quota(p,30)
            with self.assertRaises(RuntimeError):
                require_quota(p,401)

    def test_no_header(self):
        with self.assertRaises(RuntimeError):
            require_quota(Provider())
        with self.assertRaises(RuntimeError):
            clients(Settings(provider="groq"))

    @patch("campaignpilot.vision.frame",return_value=b"frame")
    def test_qwen_bound(self,frame):
        p=Provider(Settings(provider="groq"),mock=lambda data:dict(observations=[
            dict(field="cta",ms=data["timestamps"][0],detail="fixture")],hypotheses=[],uncertainty=[]))
        with tempfile.TemporaryDirectory() as folder:
            result=analyze(dict(sha="synthetic",frames=list(range(10))),p,1,8,Path(folder))
            self.assertEqual(frame.call_count,3)
            self.assertEqual(result["identity"]["timestamps"],[1,4,7])

    @unittest.skipUnless((Settings.from_env().dataset / 'marketing_requests.csv').is_file(), 'Requires private challenge inputs')
    def test_scored_isolation(self):
        with Archive(scored_only=True) as a:
            self.assertEqual(len(selected(a,True)),30)
            self.assertFalse(selected(a,False))

    @unittest.skipUnless((Settings.from_env().dataset / 'marketing_requests.csv').is_file(), 'Requires private challenge inputs')
    def test_csv(self):
        with Archive() as a,tempfile.TemporaryDirectory() as tmp:
            key=selected(a,False)[0]
            ev=a.retrieve(key)
            row=wire(ev,decide(ev))
            path=Path(tmp)/"test.csv"
            publish(path,a,[key],[row])
            with self.assertRaises(ValueError):
                verify(path,a,[key,"missing"])
            path.write_bytes(path.read_bytes().replace(b"\n",b"\r\n"))
            with self.assertRaises(ValueError):
                verify(path,a,[key])
            row["evidence_refs_json"].append(dict(source_id="invented",detail="unsafe"))
            with self.assertRaises(ValueError):
                check(row,ev)

    @unittest.skipUnless((Settings.from_env().dataset / 'marketing_requests.csv').is_file(), 'Requires private challenge inputs')
    def test_grounded_route(self):
        with Archive() as a,tempfile.TemporaryDirectory() as tmp,patch("campaignpilot.groq.ROOT",Path(tmp)):
            key=selected(a,False)[0]
            ev=a.retrieve(key)
            p=decide(ev)
            selected_before=list(p["allocations"])
            models={"light":Provider(mock=lambda _:dict(requirements=[
                    dict(source=key,quote=ev.request["question"])],inspect=[],needs_creative=True,
                    needs_test=True,deadline=None)),
                    "reasoning":Provider(mock=lambda _:dict(sources=[key],rationale="Fixture review",
                                                           issues=[],recommendation=None))}
            result=reason(ev,p,{},{},models)
            self.assertEqual(result["allocations"],selected_before)
            self.assertIn("No grounded creative proposal",result["semantic_review"]["issues"])
            check(wire(ev,result),ev)

    def test_journal_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg=Settings(provider="groq",api_key="fixture",retries=0)
            p=clients(cfg,Path(tmp))["vision"]
            def fail(body):
                raise HTTPError("",429,"",{},None)
            p.send=fail
            with self.assertRaises(RuntimeError):
                p.extract({},lambda x:x)
            entry=json.loads((Path(tmp)/"usage.jsonl").read_text())
            self.assertEqual(entry["status"],429)
            self.assertNotIn("fixture",str(entry))
            self.assertIsNone(p.accounting()["input"])
