import json
import os
import unittest
from unittest.mock import patch

import httpx

from campaignpilot.config import Settings
from campaignpilot.provider import Provider, GROQ_ENDPOINT


class GroqErrors(unittest.TestCase):
    @patch.dict(os.environ, {"CP_API_KEY":" first ", "GROQ_API_KEY":"alternate"},clear=True)
    def test_permission_body_redaction_and_no_retry(self):
        cfg = Settings.from_env()
        self.assertEqual(cfg.api_key,"first")
        provider = Provider(cfg)
        response = httpx.Response(403,json={"error":{"code":"model_permission_blocked",
            "type":"permissions_error","message":"Denied first alternate Bearer hidden-token",
            "request":"private prompt"}})
        with patch("httpx.post",return_value=response) as post, patch("time.sleep") as sleep:
            with self.assertRaises(RuntimeError) as caught:
                provider.extract({},dict)
            sleep.assert_not_called()
            post.assert_called_once()
        msg = str(caught.exception)
        for fragment in ("Provider HTTP 403",GROQ_ENDPOINT,cfg.model,"model_permission_blocked","Denied"):
            self.assertIn(fragment,msg)
        for secret in ("first","alternate","hidden-token","private prompt"):
            self.assertNotIn(secret,msg+json.dumps(provider.events))
        self.assertNotIn("Denied",json.dumps(provider.events))

    @patch.dict(os.environ, {"CP_API_KEY":"  ", "GROQ_API_KEY":"backup"},clear=True)
    def test_cloudflare_and_fallback(self):
        cfg = Settings.from_env()
        self.assertEqual(cfg.api_key,"backup")
        html = "<h1>Error 1010</h1><script>hidden()</script>Access denied: backup"
        with patch("httpx.post",return_value=httpx.Response(403,text=html)) as post:
            with self.assertRaises(RuntimeError) as caught:
                Provider(cfg).extract({},dict)
            self.assertEqual(post.call_count,1)
        self.assertIn("code=1010",str(caught.exception))
        self.assertNotIn("backup",str(caught.exception))
        self.assertNotIn("hidden()",str(caught.exception))

    def test_vision_parameters_and_empty_response(self):
        cfg=Settings(provider="groq",model=Settings.vision_model,api_key="placeholder")
        with patch("httpx.post",return_value=httpx.Response(403)) as post:
            with self.assertRaisesRegex(RuntimeError,"body=.+empty"):
                Provider(cfg).extract({},dict,images=[b"test"])
            body=json.loads(post.call_args.kwargs["content"])
            self.assertEqual(body["model"],"qwen/qwen3.8-27b")
            self.assertNotIn("reasoning_effort",body)
            self.assertNotIn("include_reasoning",body)

    def test_transient_retry(self):
        cfg=Settings(provider="groq",model=Settings.light_model,api_key="placeholder",retries=1)
        with patch("httpx.post",side_effect=[
                httpx.Response(429,headers={"retry-after":"0.2"}),
                httpx.Response(200,json={"choices":[{"message":{"content":"{}"}}]})]) as post, patch("time.sleep") as sleep:
            self.assertEqual(Provider(cfg).extract({},dict),{})
            self.assertEqual(post.call_count,2)
            sleep.assert_called_once_with(0.2)
