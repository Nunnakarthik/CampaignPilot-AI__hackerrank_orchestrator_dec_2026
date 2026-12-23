import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import redirect_stdout
import io

import httpx
from campaignpilot.config import Settings
from campaignpilot.groq import clients
from gemini_smoke import run
from tests.test_gemini import success


class Smoke(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)
        self.cfg=Settings(provider="gemini",model="gemini-3.8-flash",light_model="gemini-3.5-flash-lite",
                          vision_model="gemini-3.8-flash",api_key="fixture")

    def execute(self,refresh=False):
        with redirect_stdout(io.StringIO()):
            run(clients(self.cfg,folder=self.folder),self.folder,refresh=refresh)

    @patch("campaignpilot.gemini.httpx.post")
    def test_bound_and_resume(self,post):
        post.side_effect=[success(json.dumps({"answer":v})) for v in (17,5,"blue")]
        self.execute()
        self.execute()
        self.assertEqual(post.call_count,3)
        bodies=[json.loads(c.kwargs["content"]) for c in post.call_args_list]
        self.assertEqual([len(b["contents"][0]["parts"]) for b in bodies],[1,1,2])
        self.assertEqual([b["generationConfig"]["maxOutputTokens"] for b in bodies],[128,384,256])
        self.assertNotIn("blue",str(bodies[-1]["systemInstruction"]))

    @patch("campaignpilot.gemini.httpx.post")
    def test_no_retries_resume_after_error(self,post):
        post.side_effect=[success('{"answer":17}'),httpx.Response(429,json={}),
                          success('{"answer":5}'),success('{"answer":"blue"}')]
        with self.assertRaises(RuntimeError):
            self.execute()
        self.assertEqual(post.call_count,2)
        self.execute()
        self.assertEqual(post.call_count,4)

    @patch("campaignpilot.gemini.httpx.post")
    def test_invalid_vision_never_verified(self,post):
        post.side_effect=[success(json.dumps({"answer":v})) for v in (17,5,"red")]
        with self.assertRaises(RuntimeError):
            self.execute()
        self.assertEqual(len(list(self.folder.glob("*.json"))),2)
