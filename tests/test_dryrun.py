"""T9 · 试运行三数（AC5）

"预计命中 X 笔"这句话必须能拆成三个数：新增了多少、抢了多少别人的、错了多少。
样本量小，断言用精确相等——差一笔都说明语义错了。
"""
import unittest

from app.corpus.schema import Tx
from app.evaluate.dryrun import dry_run
from app.rules.engine import Action, Rule, Trigger


def tx(tx_id, description):
    return Tx(id=tx_id, date="2026-01-01", description=description,
              amount="-10.00", account="assets:giro", kind="withdrawal")


EXISTING = [
    Rule(
        id="exist-aldi",
        order=1,
        strict=True,
        triggers=[Trigger(type="description", value="ALDI")],
        actions=[Action(type="set_category", value="groceries")],
    )
]

CANDIDATE = Rule(
    id="cand-1",
    order=1000,
    strict=False,
    triggers=[
        Trigger(type="description", value="REWE"),
        Trigger(type="description", value="ALDI"),
    ],
    actions=[Action(type="set_category", value="shopping")],
)

TXS = [tx("t1", "REWE 1"), tx("t2", "REWE 2"), tx("t3", "REWE 3"),
       tx("t4", "ALDI 1"), tx("t5", "LIDL 1")]
LABELS = {"t1": "groceries", "t2": "shopping", "t3": "undecidable",
          "t4": "groceries", "t5": "groceries"}


class TestCounts(unittest.TestCase):
    def test_counts_are_exact(self):
        result = dry_run(TXS, LABELS, EXISTING, CANDIDATE)
        # t1 原本没分类、现在分错 -> false
        # t2 原本没分类、现在分对 -> new
        # t3 标注不可判定 -> unverified（不计对错）
        # t4 原本 groceries，被覆盖成 shopping -> stolen + false
        # t5 不命中
        self.assertEqual(result.matched, 4)
        self.assertEqual(result.new_hits, 1)
        self.assertEqual(result.stolen_hits, 1)
        self.assertEqual(result.false_hits, 2)
        self.assertEqual(result.unverified, 1)

    def test_rule_hitting_nothing_is_all_zero(self):
        candidate = Rule(
            id="cand-none",
            order=1000,
            strict=True,
            triggers=[Trigger(type="description", value="不存在的商户")],
            actions=[Action(type="set_category", value="shopping")],
        )
        result = dry_run(TXS, LABELS, EXISTING, candidate)
        self.assertEqual((result.matched, result.new_hits, result.stolen_hits,
                          result.false_hits, result.unverified), (0, 0, 0, 0, 0))

    def test_same_outcome_is_not_stolen(self):
        """命中但结果不变（同样是 groceries），不算抢占。"""
        candidate = Rule(
            id="cand-same",
            order=1000,
            strict=True,
            triggers=[Trigger(type="description", value="ALDI")],
            actions=[Action(type="set_category", value="groceries")],
        )
        result = dry_run(TXS, LABELS, EXISTING, candidate)
        self.assertEqual(result.matched, 0)
        self.assertEqual(result.stolen_hits, 0)

    def test_stop_processing_shields_existing_rules(self):
        shielded = [
            Rule(
                id="exist-shield",
                order=1,
                strict=True,
                stop_processing=True,
                triggers=[Trigger(type="description", value="ALDI")],
                actions=[Action(type="set_category", value="groceries")],
            )
        ]
        result = dry_run(TXS, LABELS, shielded, CANDIDATE)
        self.assertEqual(result.stolen_hits, 0, "stop_processing 之后候选规则不该再覆盖")


class TestSamples(unittest.TestCase):
    def test_samples_are_capped_and_reviewable(self):
        many = [tx(f"r{i}", f"REWE {i}") for i in range(15)]
        labels = {t.id: "shopping" for t in many}
        result = dry_run(many, labels, [], CANDIDATE, sample_limit=10)
        self.assertEqual(result.matched, 15)
        self.assertEqual(len(result.samples), 10)
        self.assertTrue(all("tx_id" in s and "before" in s and "after" in s for s in result.samples))

    def test_as_dict_serialisable(self):
        result = dry_run(TXS, LABELS, EXISTING, CANDIDATE)
        payload = result.as_dict()
        self.assertEqual(payload["matched"], 4)
        self.assertIn("samples", payload)


if __name__ == "__main__":
    unittest.main()
