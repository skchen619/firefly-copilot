"""T11 · 采纳与回滚（AC7）

采纳要能撤销，且撤销后必须**逐字段等于**采纳前的状态——不是"看起来差不多"。
用快照摘要比对，任何一处残留（多一条规则、少一笔流水）都要报错，不能静默通过。
"""
import os
import shutil
import unittest
import uuid

from app.adopt import AdoptionLedger, RollbackMismatch, adopt, rollback
from app.corpus.schema import Tx
from app.firefly.fake import FakeFirefly
from app.rules.compile import rule_to_payload
from app.rules.engine import Action, Rule, Trigger


def tx(tx_id, description="REWE 1"):
    return Tx(id=tx_id, date="2026-01-01", description=description,
              amount="-10.00", account="assets:giro", kind="withdrawal")


DRAFT_RULE = Rule(
    id="cand-1",
    order=1000,
    strict=True,
    triggers=[Trigger(type="description", value="REWE")],
    actions=[Action(type="set_category", value="groceries")],
)


class _Tmp(unittest.TestCase):
    def setUp(self):
        base = os.path.join(os.path.dirname(__file__), "_tmp")
        self.td = os.path.join(base, "run-" + uuid.uuid4().hex)
        os.makedirs(self.td, exist_ok=True)
        self.client = FakeFirefly(os.path.join(self.td, "ff.json"))
        self.ledger = AdoptionLedger(os.path.join(self.td, "ledger.json"))
        self.client.add_transactions([tx("t1"), tx("t2", "ALDI 1")])

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)


class TestCompile(unittest.TestCase):
    def test_payload_matches_upstream_shape(self):
        # 真机 v6.7.12 验证：trigger 是触发时机枚举，conditions 在 triggers 里
        payload = rule_to_payload(DRAFT_RULE, title="REWE -> groceries")
        self.assertEqual(payload["title"], "REWE -> groceries")
        self.assertEqual(payload["trigger"], "store-journal")
        self.assertTrue(payload["strict"])
        self.assertEqual(payload["triggers"][0]["type"], "description_contains")
        self.assertEqual(payload["triggers"][0]["value"], "REWE")
        self.assertFalse(payload["triggers"][0]["prohibited"])
        self.assertEqual(payload["actions"][0]["type"], "set_category")
        self.assertEqual(payload["actions"][0]["value"], "groceries")
        self.assertEqual(payload["order"], 1000)

    def test_payload_roundtrips_reversible(self):
        from app.rules.compile import rule_from_payload

        payload = rule_to_payload(DRAFT_RULE, title="x")
        restored = rule_from_payload(payload, "cand-1")
        self.assertEqual(restored.triggers[0].type, "description")
        self.assertEqual(restored.actions[0].value, "groceries")

    def test_negated_trigger_maps_to_prohibited(self):
        negated = Rule(
            id="cand-2",
            order=1,
            triggers=[Trigger(type="description", value="REFUND", negate=True)],
            actions=[Action(type="set_category", value="other")],
        )
        payload = rule_to_payload(negated, title="x")
        self.assertTrue(payload["triggers"][0]["prohibited"])


class TestAdoptAndRollback(_Tmp):
    def setUp(self):
        super().setUp()
        # adopt 会解析/创建 rule group；先建好，让"采纳前"快照只反映规则本身的变化
        self.client.create_rule_group("AI 生成规则", "test")

    def test_adopt_creates_rule_and_records_before_snapshot(self):
        before = self.client.snapshot()
        adoption = adopt(self.client, self.ledger, DRAFT_RULE)

        self.assertEqual(len(self.client.list_rules()), 1)
        self.assertEqual(adoption.before_snapshot, before)
        self.assertNotEqual(adoption.after_snapshot, before)
        self.assertEqual(adoption.rule_id, self.client.list_rules()[0]["id"])
        self.assertEqual(self.ledger.load(adoption.adoption_id).rule_id, adoption.rule_id)

    def test_adopt_attaches_rule_group(self):
        """真机 v6.7.12 建规则必须挂 rule group，否则 422。"""
        seen = {}
        original = self.client.create_rule

        def spy(payload):
            seen.update(payload)
            return original(payload)

        self.client.create_rule = spy
        adopt(self.client, self.ledger, DRAFT_RULE)
        self.assertIn("rule_group_id", seen, "adopt 没有带上 rule_group_id，真机会 422")
        self.assertTrue(seen["rule_group_id"])

    def test_adopt_compensates_when_ledger_fails(self):
        """规则已建成但记账失败 → 必须把规则删掉，不能留孤儿。"""

        class BrokenLedger:
            def save(self, adoption):
                raise OSError("disk full")

            def load(self, adoption_id):
                raise KeyError(adoption_id)

        with self.assertRaises(OSError):
            adopt(self.client, BrokenLedger(), DRAFT_RULE)
        self.assertEqual(self.client.list_rules(), [], "留下了无法回滚的孤儿规则")

    def test_rollback_restores_exact_snapshot(self):
        before = self.client.snapshot()
        adoption = adopt(self.client, self.ledger, DRAFT_RULE)
        rollback(self.client, self.ledger, adoption.adoption_id)

        self.assertEqual(self.client.list_rules(), [])
        self.assertEqual(self.client.snapshot(), before)

    def test_rollback_detects_divergence(self):
        adoption = adopt(self.client, self.ledger, DRAFT_RULE)
        self.client.add_transactions([tx("t3", "LIDL 1")])  # 期间有别的写入

        with self.assertRaises(RollbackMismatch) as ctx:
            rollback(self.client, self.ledger, adoption.adoption_id)
        self.assertIn("不一致", str(ctx.exception))

    def test_rollback_twice_raises_keyerror(self):
        adoption = adopt(self.client, self.ledger, DRAFT_RULE)
        rollback(self.client, self.ledger, adoption.adoption_id)
        with self.assertRaises(KeyError):
            rollback(self.client, self.ledger, adoption.adoption_id)

    def test_unknown_adoption_raises(self):
        with self.assertRaises(KeyError):
            rollback(self.client, self.ledger, "no-such-adoption")


if __name__ == "__main__":
    unittest.main()
