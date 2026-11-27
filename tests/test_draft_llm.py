"""T8（第二部分）· LLM 草稿路径

模型只负责"确定不了的那部分"：纯簇由 deterministic 直接出，不花 token。
模型返回的一切都当不可信输入：闭集校验、置信度门槛、异常转成拒绝记录。
"""
import unittest

from app.corpus.annotator import CATEGORIES
from app.corpus.schema import Tx
from app.draft.llm import draft_rules_with_fallback
from app.llm.client import LLMError


def tx(tx_id, description, amount="-10.00"):
    return Tx(id=tx_id, date="2026-01-01", description=description,
              amount=amount, account="assets:giro", kind="withdrawal")


class FakeClient:
    available = True

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def chat_json(self, system, user):
        self.calls.append(user)
        reply = self.replies.pop(0) if self.replies else {"category": "other", "confidence": 0.1}
        if isinstance(reply, Exception):
            raise reply
        return reply


def corpus():
    """3 个纯 REWE 簇 + 4 笔混合的 AMAZON 簇（deterministic 会跳过它）。"""
    txs = [tx(f"r{i}", f"REWE {i}") for i in range(3)]
    txs += [tx(f"a{i}", f"AMAZON Mktp {i}") for i in range(4)]
    labels = {f"r{i}": "groceries" for i in range(3)}
    labels.update({"a0": "shopping", "a1": "shopping", "a2": "subscription", "a3": "subscription"})
    return txs, labels


class TestFallback(unittest.TestCase):
    def test_without_client_uses_deterministic_only(self):
        txs, labels = corpus()
        batch = draft_rules_with_fallback(txs, labels, CATEGORIES, client=None)
        self.assertEqual(batch.mode, "deterministic")
        self.assertTrue(any(d.merchant_keys == ("rewe",) for d in batch.drafts))
        self.assertFalse(any(d.merchant_keys == ("amazon",) for d in batch.drafts))

    def test_unavailable_client_also_falls_back(self):
        txs, labels = corpus()

        class Dead:
            available = False

            def chat_json(self, system, user):
                raise AssertionError("不可用的客户端不该被调用")

        batch = draft_rules_with_fallback(txs, labels, CATEGORIES, client=Dead())
        self.assertEqual(batch.mode, "deterministic")


class TestLLMDrafts(unittest.TestCase):
    def test_llm_fills_cluster_deterministic_skipped(self):
        txs, labels = corpus()
        client = FakeClient([{"category": "shopping", "confidence": 0.92, "reason": "电商为主"}])
        batch = draft_rules_with_fallback(txs, labels, CATEGORIES, client=client)
        self.assertEqual(batch.mode, "hybrid")
        self.assertEqual(len(batch.drafts), 2)
        amazon = [d for d in batch.drafts if d.merchant_keys == ("amazon",)][0]
        self.assertEqual(amazon.category, "shopping")
        self.assertEqual(amazon.expected_hits, 4)
        self.assertEqual(amazon.support, 4)

    def test_llm_only_called_for_uncovered_clusters(self):
        txs, labels = corpus()
        client = FakeClient([{"category": "shopping", "confidence": 0.9}])
        draft_rules_with_fallback(txs, labels, CATEGORIES, client=client)
        self.assertEqual(len(client.calls), 1, "纯簇不该花 token")

    def test_rejects_category_outside_closed_set(self):
        txs, labels = corpus()
        client = FakeClient([{"category": "买菜", "confidence": 0.99}])
        batch = draft_rules_with_fallback(txs, labels, CATEGORIES, client=client)
        self.assertFalse(any(d.merchant_keys == ("amazon",) for d in batch.drafts))
        self.assertTrue(any(r.merchant_key == "amazon" and "闭集" in r.reason for r in batch.rejections))

    def test_rejects_low_confidence(self):
        txs, labels = corpus()
        client = FakeClient([{"category": "shopping", "confidence": 0.31}])
        batch = draft_rules_with_fallback(txs, labels, CATEGORIES, client=client)
        self.assertFalse(any(d.merchant_keys == ("amazon",) for d in batch.drafts))
        self.assertTrue(any("置信度" in r.reason for r in batch.rejections))

    def test_non_dict_reply_becomes_rejection(self):
        """模型返回数组/字符串时，草稿层也不能崩——它是最外层防线。"""
        txs, labels = corpus()
        client = FakeClient([["shopping"], "shopping", None])
        batch = draft_rules_with_fallback(txs, labels, CATEGORIES, client=client)
        self.assertEqual(batch.mode, "hybrid")
        self.assertTrue(all("不是对象" in r.reason or "闭集" in r.reason for r in batch.rejections))
        self.assertTrue(any(d.merchant_keys == ("rewe",) for d in batch.drafts), "纯簇仍要保住")

    def test_llm_error_becomes_rejection_not_crash(self):
        txs, labels = corpus()
        client = FakeClient([LLMError("HTTP 500: boom")])
        batch = draft_rules_with_fallback(txs, labels, CATEGORIES, client=client)
        self.assertEqual(batch.mode, "hybrid")
        self.assertTrue(any("HTTP 500" in r.reason for r in batch.rejections))
        self.assertTrue(any(d.merchant_keys == ("rewe",) for d in batch.drafts), "纯簇仍要保住")


if __name__ == "__main__":
    unittest.main()
