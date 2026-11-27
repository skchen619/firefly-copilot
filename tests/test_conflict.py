"""T10 · 冲突阈值（AC6）

规则互相抢命中是这类系统最容易慢性死亡的地方：AI 每天很勤快地生成规则，
旧规则被悄悄覆盖，用户某天发现分类全乱了。所以要有一个明确的拒绝线。
"""
import unittest

from app.corpus.schema import Tx
from app.evaluate.conflict import decide
from app.evaluate.dryrun import DryRunResult, dry_run
from app.rules.engine import Action, Rule, Trigger


def result(matched, stolen, false_hits=0):
    return DryRunResult(matched=matched, stolen_hits=stolen, false_hits=false_hits)


class TestThresholdBoundaries(unittest.TestCase):
    def test_accepts_below_threshold(self):
        decision = decide(result(1000, 49))
        self.assertTrue(decision.accepted)
        self.assertAlmostEqual(decision.stolen_ratio, 0.049, places=6)

    def test_accepts_exactly_at_threshold(self):
        decision = decide(result(1000, 50))
        self.assertTrue(decision.accepted, "恰好等于阈值不该拒绝——线上量级误差会立刻误杀")
        self.assertAlmostEqual(decision.stolen_ratio, 0.05, places=6)

    def test_rejects_above_threshold(self):
        decision = decide(result(1000, 51))
        self.assertFalse(decision.accepted)
        self.assertAlmostEqual(decision.stolen_ratio, 0.051, places=6)
        self.assertIn("5.1", decision.reason)
        self.assertIn("51", decision.reason)

    def test_threshold_is_configurable(self):
        self.assertFalse(decide(result(1000, 51), threshold=0.05).accepted)
        self.assertTrue(decide(result(1000, 51), threshold=0.06).accepted)

    def test_no_match_is_accepted_with_reason(self):
        decision = decide(result(0, 0))
        self.assertTrue(decision.accepted)
        self.assertIn("无命中", decision.reason)


class TestIntegration(unittest.TestCase):
    def build(self, n_rewe, n_aldi):
        txs = [Tx(id=f"r{i}", date="2026-01-01", description=f"REWE {i}", amount="-10.00",
                  account="assets:giro", kind="withdrawal") for i in range(n_rewe)]
        txs += [Tx(id=f"a{i}", date="2026-01-01", description=f"ALDI {i}", amount="-10.00",
                   account="assets:giro", kind="withdrawal") for i in range(n_aldi)]
        labels = {t.id: ("groceries" if t.description.startswith("ALDI") else "groceries")
                  for t in txs}
        existing = [Rule(id="e1", order=1, strict=True,
                         triggers=[Trigger(type="description", value="ALDI")],
                         actions=[Action(type="set_category", value="groceries")])]
        candidate = Rule(id="c1", order=1000, strict=False,
                         triggers=[Trigger(type="description", value="REWE"),
                                   Trigger(type="description", value="ALDI")],
                         actions=[Action(type="set_category", value="shopping")])
        return txs, labels, existing, candidate

    def test_at_threshold_accepts(self):
        txs, labels, existing, candidate = self.build(19, 1)
        decision = decide(dry_run(txs, labels, existing, candidate))
        self.assertEqual(decision.checked, 20)
        self.assertEqual(decision.stolen, 1)
        self.assertTrue(decision.accepted)

    def test_above_threshold_rejects(self):
        txs, labels, existing, candidate = self.build(18, 1)
        decision = decide(dry_run(txs, labels, existing, candidate))
        self.assertEqual(decision.checked, 19)
        self.assertFalse(decision.accepted)


if __name__ == "__main__":
    unittest.main()
