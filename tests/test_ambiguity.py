"""T3 · 歧义样本注入与主指标排除（AC3）

"单看描述判不了"的样本必须存在，而且必须被排除在主指标之外——
否则模型对它们的猜测会被当成能力，指标就虚高了。
"""
import unittest

from app.corpus.annotator import annotate
from app.corpus.generator import CorpusConfig, generate_corpus
from app.eval.metrics import accuracy


class TestAmbiguityRatio(unittest.TestCase):
    def test_default_corpus_has_at_least_15pct_undecidable(self):
        cfg = CorpusConfig(seed=7, size=1200)
        self.assertGreaterEqual(cfg.generic_ratio, 0.15, "默认语料没有注入歧义样本")
        labels = annotate(generate_corpus(cfg))
        undecidable = [la for la in labels if la.category == "undecidable"]
        ratio = len(undecidable) / len(labels)
        self.assertGreaterEqual(ratio, 0.15, f"undecidable 占比只有 {ratio:.1%}")

    def test_generic_descriptions_carry_no_brand(self):
        cfg = CorpusConfig(seed=7, size=1200, generic_ratio=0.5)
        labels = {la.tx_id: la for la in annotate(generate_corpus(cfg))}
        self.assertGreaterEqual(
            sum(1 for la in labels.values() if la.category == "undecidable") / len(labels), 0.45
        )


class TestMetricExcludesUndecidable(unittest.TestCase):
    def setUp(self):
        # 3 条可判定（2 对 1 错）+ 2 条不可判定
        self.labels = {
            "a": "dining",
            "b": "groceries",
            "c": "transport",
            "u1": "undecidable",
            "u2": "undecidable",
        }

    def test_accuracy_denominator_excludes_undecidable(self):
        predictions = {"a": "dining", "b": "groceries", "c": "dining", "u1": "dining", "u2": "dining"}
        out = accuracy(self.labels, predictions)
        # 口径（review 后修订）：准确率只统计「覆盖且可判定」，
        # 未覆盖不再算错——否则"不敢出手"会被当成"分错"，与覆盖面指标打架。
        self.assertEqual(out["n"], 3, "分母把 undecidable 也算进去了")
        self.assertAlmostEqual(out["accuracy"], 2 / 3, places=6)

    def test_guessing_undecidable_does_not_raise_accuracy(self):
        base = accuracy(self.labels, {"a": "dining", "b": "groceries", "c": "transport"})
        cheat = accuracy(
            self.labels,
            {"a": "dining", "b": "groceries", "c": "transport", "u1": "undecidable", "u2": "undecidable"},
        )
        self.assertAlmostEqual(base["accuracy"], 1.0)
        self.assertAlmostEqual(cheat["accuracy"], 1.0)
        self.assertEqual(cheat["excluded"], 2)

    def test_missing_prediction_is_not_counted_as_wrong(self):
        """口径修订：未覆盖的样本不进准确率分母（它属于"覆盖率"的问题）。"""
        out = accuracy(self.labels, {"a": "dining"})
        self.assertEqual(out["n"], 1)
        self.assertEqual(out["correct"], 1)
        self.assertAlmostEqual(out["accuracy"], 1.0)


if __name__ == "__main__":
    unittest.main()
