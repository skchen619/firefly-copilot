"""T8（第一部分）· LLM 客户端与配置

用假 transport 做单测：不发真请求也能证明"解析、报错、超时、无 key 降级"这些
工程行为是对的。真模型只在配置了 key 时才跑（对应 AC12 的"未测"标注）。
"""
import json
import unittest

import httpx

from app.config import load_settings
from app.llm.client import LLMError, OpenAICompatibleClient


def client_with(handler, **kwargs):
    return OpenAICompatibleClient(
        base_url="https://api.deepseek.com",
        api_key="test-key",
        model="deepseek-chat",
        transport=httpx.MockTransport(handler),
        **kwargs,
    )


class TestClientHappyPath(unittest.TestCase):
    def test_parses_json_content(self):
        def handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.url.path, "/chat/completions")
            payload = json.loads(request.content)
            self.assertEqual(payload["model"], "deepseek-chat")
            self.assertEqual(payload["response_format"], {"type": "json_object"})
            body = {"choices": [{"message": {"content": '{"category": "groceries"}'}}]}
            return httpx.Response(200, json=body)

        out = client_with(handler).chat_json(system="s", user="u")
        self.assertEqual(out, {"category": "groceries"})


class TestClientFailures(unittest.TestCase):
    def test_non_object_json_raises(self):
        """模型可能返回数组、字符串、null——下游全都按 dict 用，必须在这里挡住。"""
        for payload in ('["shopping"]', '"shopping"', "null", "3"):
            def handler(request, payload=payload):
                return httpx.Response(200, json={"choices": [{"message": {"content": payload}}]})

            with self.assertRaises(LLMError) as ctx:
                client_with(handler).chat_json(system="s", user="u")
            self.assertIn("不是对象", str(ctx.exception))

    def test_non_json_content_raises(self):
        def handler(request):
            return httpx.Response(200, json={"choices": [{"message": {"content": "好的，我猜是买菜"}}]})

        with self.assertRaises(LLMError) as ctx:
            client_with(handler).chat_json(system="s", user="u")
        self.assertIn("不是合法 JSON", str(ctx.exception))

    def test_http_error_raises_with_body_snippet(self):
        def handler(request):
            return httpx.Response(401, json={"error": {"message": "Authentication Fails"}})

        with self.assertRaises(LLMError) as ctx:
            client_with(handler).chat_json(system="s", user="u")
        self.assertIn("401", str(ctx.exception))
        self.assertIn("Authentication", str(ctx.exception))

    def test_timeout_raises(self):
        def handler(request):
            raise httpx.ReadTimeout("timed out", request=request)

        with self.assertRaises(LLMError):
            client_with(handler).chat_json(system="s", user="u")

    def test_missing_key_refuses_without_network(self):
        def handler(request):  # 不应该被调用
            raise AssertionError("没有 key 还发请求")

        client = OpenAICompatibleClient(
            base_url="https://api.deepseek.com",
            api_key="",
            model="deepseek-chat",
            transport=httpx.MockTransport(handler),
        )
        self.assertFalse(client.available)
        with self.assertRaises(LLMError) as ctx:
            client.chat_json(system="s", user="u")
        self.assertIn("未配置", str(ctx.exception))


class TestSettings(unittest.TestCase):
    def test_reads_env(self):
        env = {
            "DEEPSEEK_API_KEY": "sk-x",
            "DEEPSEEK_BASE_URL": "https://api.deepseek.com",
            "DEEPSEEK_MODEL": "deepseek-chat",
        }
        s = load_settings(env)
        self.assertTrue(s.has_llm)
        self.assertEqual(s.llm_model, "deepseek-chat")

    def test_defaults_without_key(self):
        s = load_settings({})
        self.assertFalse(s.has_llm)
        self.assertEqual(s.llm_base_url, "https://api.deepseek.com")
        self.assertEqual(s.llm_model, "deepseek-chat")


if __name__ == "__main__":
    unittest.main()
