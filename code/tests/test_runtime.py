import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from campaignpilot.config import Settings
from campaignpilot.provider import Provider
from campaignpilot.groq import require_quota,probe
from campaignpilot.review import resume_review
from campaignpilot.runtime import wait_seconds,limits,seconds,Progress


class Scheduling(unittest.TestCase):
    def test_deficit_not_daily_reset(self):
        headers={"x-ratelimit-remaining-requests":"12","x-ratelimit-reset-requests":"23h",
                 "x-ratelimit-remaining-tokens":"2000","x-ratelimit-reset-tokens":"45s"}
        self.assertEqual(wait_seconds(headers,2000),0)
        self.assertAlmostEqual(wait_seconds(headers,4000,5),10)
        self.assertEqual(wait_seconds(headers,4000,16),0)
        self.assertAlmostEqual(seconds("1m2.5s"),62.5)
        self.assertAlmostEqual(seconds("12ms"),.012)

    def test_exhausted_daily_no_wait(self):
        with self.assertRaises(RuntimeError):
            wait_seconds({"x-ratelimit-remaining-requests":"0"},10)
        with self.assertRaises(RuntimeError):
            wait_seconds({},8001)

    def test_zero_tpm_wait_not_daily(self):
        provider=Provider()
        provider.quota={"x-ratelimit-remaining-requests":"400","x-ratelimit-remaining-tokens":"0"}
        require_quota(provider,30)
        self.assertAlmostEqual(wait_seconds(provider.quota,800),6)

    def test_budget(self):
        estimate,cap,tpm=limits("qwen","vision","short","prompt",3)
        self.assertLessEqual(estimate+cap,tpm)
        with self.assertRaises(RuntimeError):
            limits("qwen","vision","too big","prompt",4)

    @patch("campaignpilot.groq.time.monotonic",return_value=104)
    def test_reuse_quota(self,clock):
        p=Provider(Settings(provider="groq"),transport=lambda _:self.fail("probe repeated"))
        p.quota_at=100
        p.quota={"x-ratelimit-remaining-requests":"400","x-ratelimit-remaining-tokens":"300"}
        probe({"light":p},fresh=False)
        self.assertIsNotNone(p.guard)

    def test_telemetry(self):
        sent=[]
        def send(body):
            sent.append(json.loads(body))
            return {"choices":[{"message":{"content":"{}"}}],"usage":{"prompt_tokens":3,"completion_tokens":7}}
        p=Provider(Settings(provider="groq",model="openai/gpt-oss-20b"),transport=send)
        p.extract({},dict,task="route")
        self.assertIn("response_s",p.events[-1])
        self.assertEqual(sent[0]["reasoning_effort"],"low")
        self.assertLessEqual(sent[0]["max_completion_tokens"],900)
        self.assertEqual(p.events[0]["output"],7)

    def test_eta(self):
        out=io.StringIO()
        with redirect_stdout(out),patch("campaignpilot.runtime.time.monotonic",side_effect=[0,0,4]):
            p=Progress()
            p.reset(3)
            p.case="fixture"
            p.finish("review",cache="hit")
        self.assertIn("ETA=8.0s",out.getvalue())


class Recovery(unittest.TestCase):
    def test_interrupt_resume_and_invalidation(self):
        models={"light":Provider()}
        def run(key,question="original"):
            ev=SimpleNamespace(request={"case_id":key,"question":question},current={"assets":[],"id":key})
            return resume_review(ev,{"case_id":key},{},{},models,folder)
        result=dict(case_id="first",verdict="REVIEW",judgment=dict(verdict="uncertain",reason="review"))
        with tempfile.TemporaryDirectory() as name,redirect_stdout(io.StringIO()):
            folder=Path(name)
            with patch("campaignpilot.review.recheck",side_effect=[result,KeyboardInterrupt()]):
                run("first")
                with self.assertRaises(KeyboardInterrupt):
                    run("second")
            with patch("campaignpilot.review.recheck",return_value=result) as check:
                self.assertEqual(run("first"),result)
                check.assert_not_called()
                next(folder.glob("*.json")).write_text("{")
                run("first")
                self.assertEqual(check.call_count,1)
                models["light"]=Provider(Settings(model="changed"))
                run("first")
                self.assertEqual(check.call_count,2)
                run("first","changed")
                self.assertEqual(check.call_count,3)

    def test_cache_only_never_calls_api(self):
        p=Provider(transport=lambda _:self.fail("network attempted"))
        p.cache_only=True
        with self.assertRaisesRegex(RuntimeError,"cache miss"):
            p.extract({},dict)
