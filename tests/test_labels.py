"""T2 · 标注隔离（AC2）

这套测试守的是"防循环论证"的第二道墙：标签必须由独立口径产生，
不能来自生成器的内部结构；评测只能读标签文件，不能回头读语料。
"""
import ast
import inspect
import json
import os
import shutil
import unittest
import uuid

from app.corpus import annotator
from app.corpus.annotator import CATEGORIES, annotate, write_labels
from app.corpus.generator import CorpusConfig, generate_corpus, write_corpus
from app.corpus.schema import Label


class _TmpDir(unittest.TestCase):
    def setUp(self):
        base = os.path.join(os.path.dirname(__file__), "_tmp")
        self.td = os.path.join(base, "run-" + uuid.uuid4().hex)
        os.makedirs(self.td, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)


class TestAnnotatorIndependence(unittest.TestCase):
    def test_annotator_does_not_import_generator(self):
        tree = ast.parse(inspect.getsource(annotator))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported |= {a.name for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module or "")
        offenders = [m for m in imported if "generator" in m]
        self.assertEqual(offenders, [], f"标注器引用了生成器：{offenders}")

    def test_annotator_has_own_category_table(self):
        self.assertGreaterEqual(len(CATEGORIES), 8)
        self.assertEqual(len(set(CATEGORIES)), len(CATEGORIES), "类目有重复")


class TestAnnotation(_TmpDir):
    def setUp(self):
        super().setUp()
        self.cfg = CorpusConfig(seed=7, size=1200)
        self.txs = generate_corpus(self.cfg)
        self.labels = annotate(self.txs)

    def test_covers_at_least_200_transactions(self):
        self.assertGreaterEqual(len(self.labels), 200)

    def test_labels_reference_existing_tx_only(self):
        ids = {tx.id for tx in self.txs}
        for label in self.labels:
            self.assertIn(label.tx_id, ids)

    def test_categories_are_closed_set(self):
        allowed = set(CATEGORIES) | {"undecidable"}
        for label in self.labels:
            self.assertIn(label.category, allowed, f"{label.tx_id} 的类目越界")

    def test_longest_brand_wins(self):
        """美团买菜 与 美团外卖 共享前缀，不能被短词吞掉。"""
        brands = {tx.description: None for tx in self.txs}
        probe = [
            tx for tx in self.txs if "美团买菜" in tx.description and "美团外卖" not in tx.description
        ]
        self.assertTrue(probe, "语料里没有美团买菜的样本，无法验证前缀冲突")
        labels = {la.tx_id: la for la in annotate(probe)}
        self.assertTrue(all(la.category == "groceries" for la in labels.values()),
                        [la.category for la in labels.values()])
        self.assertIsNotNone(brands)


class TestLabelsFile(_TmpDir):
    def test_labels_written_separately_and_without_description(self):
        cfg = CorpusConfig(seed=7, size=1200)
        txs = generate_corpus(cfg)
        write_corpus(cfg, out_dir=self.td)
        count = write_labels(txs, out_dir=self.td)

        corpus_path = os.path.join(self.td, "corpus.jsonl")
        labels_path = os.path.join(self.td, "labels.jsonl")
        self.assertNotEqual(corpus_path, labels_path)
        self.assertTrue(os.path.exists(labels_path))
        self.assertGreaterEqual(count, 200)

        with open(labels_path, encoding="utf-8") as fh:
            rows = [json.loads(line) for line in fh if line.strip()]
        self.assertEqual(len(rows), count)
        self.assertEqual(set(rows[0]), {"tx_id", "category", "source"},
                         "标签文件混入了描述等语料字段，等于把答案又抄了一遍")
        self.assertTrue(all(isinstance(Label(**row), Label) for row in rows))


if __name__ == "__main__":
    unittest.main()
