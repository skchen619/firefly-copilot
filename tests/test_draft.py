"""T7 · train/test 切分 + deterministic 草稿生成

两件事一起做，因为它们是一体的：草稿只能从 train 里学，
test 只用来出指标。否则就是上一轮抓到的"背答案"。
"""
import unittest

from app.corpus.generator import CorpusConfig, generate_corpus
from app.corpus.schema import Tx
from app.corpus.split import split_by_date
from app.draft.deterministic import draft_rules
from app.rules.engine import apply_rules


def tx(tx_id, description, amount="-10.00", day="2026-01-01"):
    return Tx(
        id=tx_id,
        date=day,
        description=description,
        amount=amount,
        account="assets:giro",
        kind="withdrawal",
    )


def labels_of(pairs):
    return {tx_id: cat for tx_id, cat in pairs}


class TestSplit(unittest.TestCase):
    def setUp(self):
        self.txs = generate_corpus(CorpusConfig(seed=7, size=1200))

    def test_split_is_disjoint_and_complete(self):
        train, test = split_by_date(self.txs, ratio=0.7)
        self.assertTrue(train and test)
        self.assertEqual(len(train) + len(test), len(self.txs))
        self.assertEqual({t.id for t in train} & {t.id for t in test}, set())

    def test_split_respects_chronology(self):
        train, test = split_by_date(self.txs, ratio=0.7)
        self.assertLessEqual(max(t.date for t in train), min(t.date for t in test))

    def test_split_ratio_is_close(self):
        train, test = split_by_date(self.txs, ratio=0.7)
        share = len(train) / len(self.txs)
        self.assertGreater(share, 0.6)
        self.assertLess(share, 0.8)

    def test_split_is_stable(self):
        a = split_by_date(self.txs, ratio=0.7)
        b = split_by_date(self.txs, ratio=0.7)
        self.assertEqual([t.id for t in a[0]], [t.id for t in b[0]])


class TestDraftRules(unittest.TestCase):
    def test_drafts_pure_cluster(self):
        txs = [tx(f"r{i}", f"REWE SAGT DANKE {1000 + i}") for i in range(6)]
        labels = labels_of((t.id, "groceries") for t in txs)
        drafts = draft_rules(txs, labels, min_support=3)
        self.assertEqual(len(drafts), 1)
        draft = drafts[0]
        self.assertEqual(draft.merchant_keys, ("rewe",))
        self.assertEqual(draft.category, "groceries")
        self.assertEqual(draft.support, 6)
        self.assertEqual(draft.expected_hits, 6)
        self.assertIn("6", draft.reason)
        self.assertIn("100%", draft.reason)

    def test_skips_low_support_cluster(self):
        txs = [tx(f"r{i}", f"REWE {i}") for i in range(2)]
        labels = labels_of((t.id, "groceries") for t in txs)
        self.assertEqual(draft_rules(txs, labels, min_support=3), [])

    def test_skips_mixed_cluster(self):
        txs = [tx(f"r{i}", f"REWE {i}") for i in range(4)]
        labels = labels_of([("r0", "groceries"), ("r1", "groceries"),
                            ("r2", "shopping"), ("r3", "shopping")])
        self.assertEqual(draft_rules(txs, labels, min_support=3), [],
                         "纯度只有 50% 的簇不该出草稿")

    def test_draft_rule_reproduces_expected_hits(self):
        txs = [tx(f"r{i}", f"REWE {i}") for i in range(5)]
        txs += [tx(f"a{i}", f"ALDI {i}") for i in range(4)]
        labels = labels_of(
            [(t.id, "groceries") for t in txs]
        )
        drafts = draft_rules(txs, labels, min_support=3)
        self.assertEqual(len(drafts), 2)
        out = apply_rules(txs, [d.rule for d in drafts])
        covered = sum(1 for st in out.values() if st["category"])
        self.assertEqual(covered, sum(d.expected_hits for d in drafts))
        self.assertEqual(covered, len(txs))

    def test_unlabeled_and_undecidable_are_ignored(self):
        txs = [tx(f"r{i}", f"REWE {i}") for i in range(4)]
        labels = labels_of([("r0", "groceries"), ("r1", "groceries"),
                            ("r2", "groceries"), ("r3", "undecidable")])
        drafts = draft_rules(txs, labels, min_support=3)
        self.assertEqual(len(drafts), 1)
        self.assertEqual(drafts[0].support, 3, "undecidable 不该计入支持度")
        # 规则仍然会命中那笔 undecidable（描述里确实有 REWE），所以"预计命中"是 4：
        # 支持度说明"有多少笔被验证过"，预计命中说明"会动多少笔"，两者不能混。
        self.assertEqual(drafts[0].expected_hits, 4)


if __name__ == "__main__":
    unittest.main()
