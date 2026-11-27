"""T12 · 评测与基线报告（AC8 / AC9）

三行对比是这份报告的核心：①只用既有规则引擎 ②纯逐笔 LLM ③本方案。
分桶是为了不让平均数掩盖长尾塌方；局限声明写在报告里，不写在口头。
"""
import os
import shutil
import unittest
import uuid

from app.corpus.schema import Tx
from app.eval.baselines import BaselineRun, per_tx_llm_predictions, rules_only_predictions
from app.eval.metrics import bucket_accuracy, coverage
from app.eval.report import build_report


def tx(tx_id, description):
    return Tx(id=tx_id, date="2026-01-01", description=description,
              amount="-10.00", account="assets:giro", kind="withdrawal")


class TestMetrics(unittest.TestCase):
    def test_coverage_math(self):
        out = coverage({"a": "x", "b": "y"}, total=10)
        self.assertEqual(out["covered"], 2)
        self.assertEqual(out["coverage"], 0.2)

    def test_bucket_accuracy_ignores_undecidable(self):
        labels = {"a": "dining", "b": "dining", "c": "undecidable"}
        preds = {"a": "dining", "b": "shopping", "c": "dining"}
        out = bucket_accuracy(labels, preds)
        self.assertEqual(out["n"], 2)
        self.assertEqual(out["correct"], 1)
        self.assertEqual(out["accuracy"], 0.5)

    def test_bucket_accuracy_uses_covered_denominator(self):
        """未被覆盖的样本不该算作分错——否则分桶表与主表口径不一致。"""
        labels = {"a": "dining", "b": "dining", "c": "dining"}
        preds = {"a": "dining"}
        out = bucket_accuracy(labels, preds)
        self.assertEqual(out["n"], 1, "分母里混进了未覆盖样本")
        self.assertEqual(out["accuracy"], 1.0)

    def test_row_metrics_matches_written_definition(self):
        from app.eval.metrics import row_metrics

        labels = {"a": "dining", "b": "dining", "c": "undecidable", "d": "dining"}
        preds = {"a": "dining", "b": "shopping", "c": "dining"}
        row = row_metrics(preds, labels, total=4)
        self.assertEqual(row["coverage"], 0.75)   # 3/4
        self.assertEqual(row["n"], 2)             # 覆盖且可判定
        self.assertEqual(row["accuracy"], 0.5)    # 1/2
        self.assertEqual(row["sample"], 4)


class FakeLLM:
    available = True
    model = "fake-model"

    def __init__(self):
        self.calls = 0

    def chat_json(self, system, user):
        self.calls += 1
        return {"category": "dining", "confidence": 0.9}


class TestBaselines(unittest.TestCase):
    def setUp(self):
        self.txs = [tx("t1", "REWE 1"), tx("t2", "ALDI 1"), tx("t3", "LIDL 1")]

    def test_rules_only_uses_existing_rules(self):
        from app.rules.engine import Action, Rule, Trigger

        rules = [Rule(id="r1", order=1, triggers=[Trigger(type="description", value="REWE")],
                      actions=[Action(type="set_category", value="groceries")])]
        preds = rules_only_predictions(self.txs, rules)
        self.assertEqual(preds, {"t1": "groceries"})

    def test_per_tx_llm_counts_calls_and_respects_limit(self):
        client = FakeLLM()
        run = per_tx_llm_predictions(self.txs, client, ["dining"], limit=2)
        self.assertIsInstance(run, BaselineRun)
        self.assertEqual(run.calls, 2)
        self.assertEqual(len(run.predictions), 2)
        self.assertEqual(client.calls, 2)

    def test_per_tx_llm_skips_undecidable_labels(self):
        client = FakeLLM()
        run = per_tx_llm_predictions(
            self.txs, client, ["dining"], labels={"t1": "dining", "t2": "undecidable"}, limit=10
        )
        self.assertEqual(len(run.predictions), 1)


class _Tmp(unittest.TestCase):
    def setUp(self):
        base = os.path.join(os.path.dirname(__file__), "_tmp")
        self.td = os.path.join(base, "run-" + uuid.uuid4().hex)
        os.makedirs(self.td, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)


class TestReport(_Tmp):
    def test_report_contains_three_rows_buckets_and_caveats(self):
        rows = [
            {"name": "既有规则引擎", "coverage": 0.61, "accuracy": 0.58, "n": 100, "calls": 0},
            {"name": "纯逐笔 LLM", "coverage": 0.80, "accuracy": 0.71, "n": 100, "calls": 30},
            {"name": "本方案", "coverage": 0.81, "accuracy": 1.00, "n": 100, "calls": 43},
        ]
        buckets = {
            "高频商户": {"n": 60, "accuracy": 1.0, "correct": 60},
            "长尾商户": {"n": 30, "accuracy": 0.97, "correct": 29},
            "歧义样本": {"n": 10, "accuracy": 0.0, "correct": 0},
        }
        text = build_report(
            title="firefly-rule-copilot 评测",
            rows=rows,
            buckets=buckets,
            caveats=["合成语料，非真实流水", "accuracy 在该语料上无区分度"],
            meta={"seed": 7, "train": 899, "test": 385},
        )
        for name in ("既有规则引擎", "纯逐笔 LLM", "本方案"):
            self.assertIn(name, text)
        self.assertIn("高频商户", text)
        self.assertIn("长尾商户", text)
        self.assertIn("歧义样本", text)
        self.assertIn("合成语料，非真实流水", text)
        self.assertIn("无区分度", text)
        self.assertIn("| 指标 |", text)


if __name__ == "__main__":
    unittest.main()
