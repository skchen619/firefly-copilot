"""T5 · Firefly 适配层契约（假实例）

这一层是"无网也能跑通"的地基：业务代码只认 FireflyClient 协议，
假实例与真机是同一份契约的两个实现。所以先用假实例把契约钉死。
"""
import os
import shutil
import unittest
import uuid

from app.corpus.generator import CorpusConfig, generate_corpus
from app.firefly.fake import FakeFirefly


class _TmpDir(unittest.TestCase):
    def setUp(self):
        base = os.path.join(os.path.dirname(__file__), "_tmp")
        self.td = os.path.join(base, "run-" + uuid.uuid4().hex)
        os.makedirs(self.td, exist_ok=True)
        self.path = os.path.join(self.td, "fake-firefly.json")

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)


class FireflyContract:
    """任何 FireflyClient 实现都应该满足的行为。

    刻意不继承 TestCase：否则 unittest 会把这份契约本身当成一个测试类，
    make_client 抛 NotImplementedError 就变成 7 个假错误。
    """

    def make_client(self):
        raise NotImplementedError

    def test_transactions_roundtrip(self):
        client = self.make_client()
        txs = generate_corpus(CorpusConfig(seed=7, size=20))
        self.assertEqual(client.add_transactions(txs), len(txs))
        got = client.list_transactions()
        self.assertEqual([t.id for t in got], [t.id for t in txs])
        self.assertEqual(got[0].description, txs[0].description)
        self.assertEqual(got[0].kind, txs[0].kind)

    def test_rule_create_list_delete(self):
        client = self.make_client()
        payload = {
            "title": "REWE -> groceries",
            "rule_group_id": "1",
            "order": 1,
            "active": True,
            "strict": True,
            "stop_processing": False,
            "triggers": [{"type": "description", "value": "rewe", "stop_processing": False}],
            "actions": [{"type": "set_category", "value": "groceries", "stop_processing": False}],
        }
        created = client.create_rule(payload)
        self.assertTrue(created["id"])
        rules = client.list_rules()
        self.assertEqual(len(rules), 1)
        self.assertEqual(rules[0]["triggers"], payload["triggers"])

        client.delete_rule(created["id"])
        self.assertEqual(client.list_rules(), [])

    def test_delete_missing_rule_raises(self):
        client = self.make_client()
        with self.assertRaises(KeyError):
            client.delete_rule("does-not-exist")

    def test_rule_ids_are_unique_and_stable(self):
        client = self.make_client()
        first = client.create_rule({"title": "a", "triggers": [], "actions": []})
        second = client.create_rule({"title": "b", "triggers": [], "actions": []})
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(first["title"], "a")

    def test_rule_groups_roundtrip(self):
        client = self.make_client()
        self.assertEqual(client.list_rule_groups(), [])
        created = client.create_rule_group("AI 生成规则", "test")
        self.assertTrue(created["id"])
        groups = client.list_rule_groups()
        self.assertEqual([g["title"] for g in groups], ["AI 生成规则"])

    def test_categories_exist(self):
        client = self.make_client()
        cats = client.list_categories()
        self.assertGreaterEqual(len(cats), 8)
        self.assertIn("groceries", cats)


class TestFakeFirefly(FireflyContract, _TmpDir):
    def make_client(self):
        return FakeFirefly(self.path)


class TestSnapshot(_TmpDir):
    def test_snapshot_changes_on_mutation_and_returns_after_undo(self):
        client = FakeFirefly(self.path)
        before = client.snapshot()

        client.add_transactions(generate_corpus(CorpusConfig(seed=7, size=5)))
        rule = client.create_rule({"title": "x", "triggers": [], "actions": []})
        changed = client.snapshot()
        self.assertNotEqual(before, changed)

        client.delete_rule(rule["id"])
        self.assertNotEqual(before, client.snapshot(), "删了规则但流水还在，快照不该回到原样")

    def test_snapshot_is_canonical(self):
        a = FakeFirefly(os.path.join(self.td, "a.json"))
        b = FakeFirefly(os.path.join(self.td, "b.json"))
        txs = generate_corpus(CorpusConfig(seed=7, size=5))
        for client in (a, b):
            client.add_transactions(txs)
            client.create_rule({"title": "x", "triggers": [], "actions": []})
        self.assertEqual(a.snapshot(), b.snapshot())

    def test_snapshot_stable_across_restart(self):
        client = FakeFirefly(self.path)
        client.add_transactions(generate_corpus(CorpusConfig(seed=7, size=5)))
        digest = client.snapshot()
        reopened = FakeFirefly(self.path)
        self.assertEqual(reopened.snapshot(), digest)


class TestPersistence(_TmpDir):
    def test_data_survives_new_instance(self):
        first = FakeFirefly(self.path)
        txs = generate_corpus(CorpusConfig(seed=7, size=10))
        first.add_transactions(txs)
        first.create_rule({"title": "keep me", "triggers": [], "actions": []})

        second = FakeFirefly(self.path)
        self.assertEqual(len(second.list_transactions()), len(txs))
        self.assertEqual([r["title"] for r in second.list_rules()], ["keep me"])

    def test_no_duplicate_on_reimport(self):
        client = FakeFirefly(self.path)
        txs = generate_corpus(CorpusConfig(seed=7, size=10))
        client.add_transactions(txs)
        client.add_transactions(txs)
        self.assertEqual(len(client.list_transactions()), len(txs), "重复导入产生了重复流水")


if __name__ == "__main__":
    unittest.main()
