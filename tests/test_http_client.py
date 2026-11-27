"""T14（第一部分）· 真机客户端

用 MockTransport 把"上游 API 的形状"钉成测试：路径、鉴权头、分页、
错误映射。真机跑起来如果对不上，改的是这里和实现，而不是靠肉眼 debug。
"""
import json
import unittest

import httpx

from app.corpus.schema import Tx
from app.firefly.http_client import FireflyError, HttpFirefly


def client(handler):
    return HttpFirefly(
        base_url="http://localhost:8080",
        token="tk-test",
        transport=httpx.MockTransport(handler),
    )


class TestAuthAndAbout(unittest.TestCase):
    def test_about_sends_bearer_token(self):
        seen = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["path"] = request.url.path
            seen["auth"] = request.headers.get("Authorization")
            return httpx.Response(200, json={"data": {"version": "6.7.12", "api_version": "1.0.0"}})

        out = client(handler).about()
        self.assertEqual(seen["path"], "/api/v1/about")
        self.assertEqual(seen["auth"], "Bearer tk-test")
        self.assertEqual(out["version"], "6.7.12")

    def test_401_maps_to_helpful_error(self):
        def handler(request):
            return httpx.Response(401, json={"message": "Unauthenticated."})

        with self.assertRaises(FireflyError) as ctx:
            client(handler).about()
        message = str(ctx.exception)
        self.assertIn("401", message)
        self.assertIn("token", message.lower())


class TestRules(unittest.TestCase):
    PAYLOAD = {
        "title": "AI 生成：rewe",
        "rule_group_id": "1",
        "order": 1,
        "strict": True,
        "stop_processing": False,
        "active": True,
        "trigger": "store-journal",
        "triggers": [{"type": "description_contains", "value": "rewe", "order": 1, "active": True}],
        "actions": [{"type": "set_category", "value": "groceries", "active": True}],
    }

    def test_create_rule_posts_firefly_shape(self):
        seen = {}

        def handler(request):
            seen["method"] = request.method
            seen["body"] = json.loads(request.content)
            return httpx.Response(200, json={"data": {"id": "42", "attributes": seen["body"]}})

        created = client(handler).create_rule(self.PAYLOAD)
        self.assertEqual(seen["method"], "POST")
        self.assertEqual(seen["body"]["trigger"], "store-journal")
        self.assertEqual(seen["body"]["triggers"][0]["type"], "description_contains")
        self.assertEqual(created["id"], "42")

    def test_list_rules_unwraps_data(self):
        def handler(request):
            return httpx.Response(200, json={"data": [{"id": "1", "attributes": {"title": "a"}}]})

        rules = client(handler).list_rules()
        self.assertEqual(rules[0]["id"], "1")
        self.assertEqual(rules[0]["title"], "a")

    def test_delete_rule_hits_path(self):
        seen = {}

        def handler(request):
            seen["method"] = request.method
            seen["path"] = request.url.path
            return httpx.Response(204)

        client(handler).delete_rule("42")
        self.assertEqual(seen["method"], "DELETE")
        self.assertEqual(seen["path"], "/api/v1/rules/42")

    def test_test_rule_is_get_and_counts_matches(self):
        seen = {}

        def handler(request):
            seen["method"] = request.method
            seen["path"] = request.url.path
            return httpx.Response(
                200,
                json={"data": [{"id": "3"}, {"id": "10"}], "meta": {"pagination": {"total": 2}}},
            )

        out = client(handler).test_rule("42", ["3", "10"])
        self.assertEqual(seen["method"], "GET")
        self.assertEqual(seen["path"], "/api/v1/rules/42/test")
        self.assertEqual(out["count"], 2)
        self.assertEqual(out["ids"], ["3", "10"])


class TestProxyBypass(unittest.TestCase):
    """本机实例必须绕开环境代理：Windows 上 httpx 会从注册表读系统代理，
    把 http://localhost:8080 转给代理后返回 502，看起来像"服务没起"。"""

    def test_loopback_disables_env_proxy(self):
        self.assertFalse(HttpFirefly("http://localhost:8080", "tk").trust_env)
        self.assertFalse(HttpFirefly("http://127.0.0.1:8080", "tk").trust_env)
        self.assertFalse(HttpFirefly("http://[::1]:8080", "tk").trust_env)

    def test_remote_host_keeps_env_proxy(self):
        self.assertTrue(HttpFirefly("https://firefly.example.com", "tk").trust_env)

    def test_explicit_override_wins(self):
        self.assertTrue(HttpFirefly("http://localhost:8080", "tk", trust_env=True).trust_env)


class TestErrorMapping(unittest.TestCase):
    def test_401_does_not_echo_response_body(self):
        """鉴权失败的响应体可能带凭据回显，不能原样进异常/日志。"""

        def handler(request):
            return httpx.Response(401, json={"message": "leaked-secret-marker"})

        with self.assertRaises(FireflyError) as ctx:
            client(handler).about()
        self.assertIn("401", str(ctx.exception))
        self.assertNotIn("leaked-secret-marker", str(ctx.exception))

    def test_delete_transactions_skips_failures(self):
        def handler(request):
            if request.url.path.endswith("/1"):
                return httpx.Response(204)
            return httpx.Response(404, json={"message": "not found"})

        removed = client(handler).delete_transactions(["1", "2"])
        self.assertEqual(removed, 1)

    def test_200_with_html_body_raises_firefly_error(self):
        def handler(request):
            return httpx.Response(200, text="<html>proxy</html>", headers={"content-type": "text/html"})

        with self.assertRaises(FireflyError) as ctx:
            client(handler).about()
        self.assertIn("不是 JSON", str(ctx.exception))


class TestAddTransactions(unittest.TestCase):
    def test_create_transactions_returns_group_ids_without_dedupe(self):
        """冒烟要用强制导入：Firefly 的重复检测会记住被删过的内容。"""
        seen = []

        def handler(request):
            if request.url.path == "/api/v1/accounts":
                return httpx.Response(200, json={"data": [
                    {"id": "1", "attributes": {"account_type": "asset"}},
                    {"id": "2", "attributes": {"account_type": "expense"}},
                ]})
            body = json.loads(request.content)
            seen.append(body)
            return httpx.Response(200, json={"data": {"id": str(70 + len(seen))}})

        ids = client(handler).create_transactions([
            Tx(id="t1", date="2026-01-01", description="a", amount="-1.00", account="x",
               kind="withdrawal"),
            Tx(id="t2", date="2026-01-02", description="b", amount="-2.00", account="x",
               kind="withdrawal"),
        ])
        self.assertEqual(ids, ["71", "72"])
        self.assertFalse(seen[0]["error_if_duplicate_hash"])

    def test_other_422_is_not_silently_swallowed(self):
        """只有「重复」才跳过；日期/账户非法必须抛出来。"""
        def handler(request):
            if request.url.path == "/api/v1/accounts":
                return httpx.Response(200, json={"data": [
                    {"id": "1", "attributes": {"account_type": "asset"}},
                    {"id": "2", "attributes": {"account_type": "expense"}},
                ]})
            return httpx.Response(422, json={"message": "date 字段非法", "errors": {"date": ["invalid"]}})

        with self.assertRaises(FireflyError) as ctx:
            client(handler).add_transactions([
                Tx(id="t1", date="bad", description="x", amount="-1.00",
                   account="a", kind="withdrawal")
            ])
        self.assertIn("422", str(ctx.exception))

    def test_duplicate_422_is_skipped(self):
        def handler(request):
            if request.url.path == "/api/v1/accounts":
                return httpx.Response(200, json={"data": [
                    {"id": "1", "attributes": {"account_type": "asset"}},
                    {"id": "2", "attributes": {"account_type": "expense"}},
                ]})
            return httpx.Response(422, json={"message": "Transaction already exists (duplicate)"})

        added = client(handler).add_transactions([
            Tx(id="t1", date="2026-01-01", description="x", amount="-1.00",
               account="a", kind="withdrawal")
        ])
        self.assertEqual(added, 0)


class TestSnapshotScope(unittest.TestCase):
    def test_snapshot_includes_transactions(self):
        """快照必须覆盖流水：否则「回滚后与采纳前一致」会掩盖流水被改动。"""
        state = {"transactions": [], "rules": [], "categories": ["groceries"]}

        def handler(request):
            path = request.url.path
            if path == "/api/v1/rules":
                return httpx.Response(200, json={"data": state["rules"]})
            if path == "/api/v1/categories":
                return httpx.Response(200, json={"data": [
                    {"id": str(i), "attributes": {"name": n}} for i, n in enumerate(state["categories"])
                ]})
            if path == "/api/v1/transactions":
                return httpx.Response(200, json={"data": state["transactions"],
                                                 "meta": {"pagination": {"total_pages": 1}}})
            return httpx.Response(404)

        c = client(handler)
        before = c.snapshot()
        state["transactions"] = [{"id": "9", "attributes": {
            "transactions": [{"transaction_journal_id": "9", "description": "x",
                              "amount": "-1.00", "date": "2026-01-01", "type": "withdrawal",
                              "source_name": "a"}]
        }}]
        self.assertNotEqual(c.snapshot(), before, "流水变了但快照没变")


class TestCategories(unittest.TestCase):
    def test_categories_are_names(self):
        def handler(request):
            return httpx.Response(
                200,
                json={"data": [
                    {"id": "1", "attributes": {"name": "groceries"}},
                    {"id": "2", "attributes": {"name": "dining"}},
                ]},
            )

        self.assertEqual(client(handler).list_categories(), ["groceries", "dining"])


if __name__ == "__main__":
    unittest.main()
