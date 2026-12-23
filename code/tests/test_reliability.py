import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from campaignpilot.config import Settings
from campaignpilot.provider import Provider
from campaignpilot.runtime import limits,progress
from campaignpilot.recovery import execute
from campaignpilot.structured import EvidenceError,response_format


def reply(text,finish="stop"):
    return dict(choices=[dict(message=dict(content=text),finish_reason=finish)],
                usage=dict(prompt_tokens=20,completion_tokens=10))


def client(*responses):
    return Provider(Settings(provider="groq",model="openai/gpt-oss-120b",retries=len(responses)-1),
                    transport=Mock(side_effect=responses))


class Responses(unittest.TestCase):
    @patch("campaignpilot.provider.time.sleep")
    def test_invalid_json_regeneration(self,sleep):
        p=client(reply('{"a":'),reply('{"a":2}'))
        self.assertEqual(p.extract({},dict),{"a":2})
        self.assertEqual(p.events[0]["status"],"invalid_json")
        self.assertEqual(p.accounting()["known_output"],20)
        self.assertNotEqual(*[call.args[0] for call in p.send.call_args_list])

    def test_truncation_reject_even_parseable(self):
        p=client(reply("{}","length"))
        with self.assertRaisesRegex(RuntimeError,"truncated"):
            p.extract({},dict)
        self.assertFalse(p.cache)

    def test_fenced_json_only(self):
        p=client(reply('```json\n{}\n```'))
        self.assertEqual(p.extract({},dict),{})
        self.assertEqual(p.events[0]["repair"],"removed_fence")

    def test_schema_and_business(self):
        for err,kind in [(ValueError("private content"),"schema"),(EvidenceError("wrong_source"),"business")]:
            p=client(reply("{}"))
            with self.assertRaisesRegex(RuntimeError,kind):
                p.extract({},Mock(side_effect=err),task="plan")
            self.assertNotIn("private content",json.dumps(p.events))
            self.assertFalse(p.cache)

    def test_strict_ids(self):
        fmt=response_format("openai/gpt-oss-120b","plan",dict(allowed_sources=["record"],targets=["ad"]))
        self.assertTrue(fmt["json_schema"]["strict"])
        schema=fmt["json_schema"]["schema"]
        self.assertEqual(schema["properties"]["sources"]["items"]["enum"],["record"])
        self.assertFalse(schema["additionalProperties"])

    @patch("campaignpilot.provider.time.sleep")
    def test_rate_limit(self,sleep):
        err=HTTPError("https://example.invalid",429,"slow",{"Retry-After":"3"},io.BytesIO(b'{"error":{"code":"rate_limit_exceeded"}}'))
        p=client(err,reply("{}"))
        p.extract({},dict)
        sleep.assert_called_once_with(3)
        self.assertEqual(p.events[0]["provider_code"],"rate_limit_exceeded")

    @patch("campaignpilot.provider.time.sleep")
    def test_daily_exhaustion(self,sleep):
        p=client(HTTPError("https://example.invalid",429,"slow",{"x-ratelimit-remaining-requests":"0"},io.BytesIO()),reply("{}"))
        with self.assertRaisesRegex(RuntimeError,"daily"):
            p.extract({},dict)
        sleep.assert_not_called()

    @patch.dict("os.environ",CP_LIGHT_MAX_OUTPUT="500",CP_REASONING_MAX_OUTPUT="1500")
    def test_model_caps_and_exhaustion(self):
        for size,cap in [("120b",1500),("20b",500)]:
            self.assertEqual(limits("openai/gpt-oss-"+size,"plan","x","x",0)[1],cap)
        p=client(reply("{}"))
        with self.assertRaisesRegex(RuntimeError,"budget"):
            p.extract({"text":"a"*30000},dict)
        p.send.assert_not_called()


class Queue(unittest.TestCase):
    def test_isolate_and_retry_in_order(self):
        with tempfile.TemporaryDirectory() as tmp,redirect_stdout(io.StringIO()):
            progress.reset(2)
            path=Path(tmp)/"status.json"
            def done(k):
                return dict(row=k,review=dict(issues=["pending"]))
            work=Mock(side_effect=[ValueError(),done("b"),done("a")])
            self.assertEqual(execute(["a","b"],work,path),["a","b"])
            self.assertEqual([c.args[0] for c in work.call_args_list],["a","b","a"])
            state=json.loads(path.read_text())
            self.assertFalse(state["unresolved"])
            self.assertEqual(len(state["history"]),1)

    def test_permanent_failure_no_publication(self):
        with tempfile.TemporaryDirectory() as tmp,redirect_stdout(io.StringIO()):
            progress.reset(2)
            path=Path(tmp)/"status.json"
            work=Mock(side_effect=[ValueError(),dict(row="b",review=dict(issues=[])),ValueError()])
            with self.assertRaisesRegex(RuntimeError,"incomplete"):
                execute(["a","b"],work,path)
            state=json.loads(path.read_text())
            self.assertEqual(state["pending"],["a"])
            self.assertEqual(state["completed"],["b"])
            self.assertEqual(state["unresolved"]["a"]["attempt"],2)


    def test_pilot_restart_after_interrupt(self):
        import main
        from types import SimpleNamespace
        ids=[str(n) for n in range(30)]
        archive=Mock()
        archive.retrieve.side_effect=lambda key: SimpleNamespace(
            request={"case_id":key},current={"assets":[]},trace=lambda: [])
        plan=dict(semantic_review=dict(issues=["pending verification"]))
        with (tempfile.TemporaryDirectory() as tmp,redirect_stdout(io.StringIO()),
            patch.object(main,"decision_version",return_value="synthetic-version"),
            patch.object(main,"ROOT",Path(tmp)/"cache"),
            patch.object(main,"OUT",Path(tmp)/"output"),
            patch.object(main,"selected",return_value=ids),
            patch.object(main,"probe") as probe,
            patch.object(main,"decide"),
            patch.object(main,"check"),
            patch.object(main,"wire",side_effect=lambda ev,p:ev.request),
            patch.object(main,"publish") as publish,
            patch.object(main,"reason",side_effect=[plan,KeyboardInterrupt()]) as reason
        ):
            with self.assertRaises(KeyboardInterrupt):
                main.pilot(archive,{}, {},{})
            publish.assert_not_called()
            reason.reset_mock()
            reason.side_effect=None
            reason.return_value=plan
            main.pilot(archive,{}, {},{})
            self.assertEqual(reason.call_count,len(ids)-1)
            self.assertEqual([r["case_id"] for r in publish.call_args.args[-1]],ids)
            reason.reset_mock()
            probe.reset_mock()
            main.pilot(archive,{}, {},{})
            reason.assert_not_called()
            probe.assert_not_called()

