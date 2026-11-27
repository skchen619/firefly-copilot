"""T1 · 合成语料生成器（AC1）

这些测试在实现之前就写好了，用于把「可复现的合成语料」这个验收标准钉死。
"""
import hashlib
import json
import os
import shutil
import unittest
import uuid

from app.corpus.generator import CorpusConfig, generate_corpus, merchant_catalog, write_corpus


def _payload(cfg):
    """把一次生成结果序列化成稳定字符串（不依赖 dict 顺序）。"""
    return json.dumps(
        [tx.as_dict() for tx in generate_corpus(cfg)],
        ensure_ascii=False,
        sort_keys=True,
    )


class TestDeterminism(unittest.TestCase):
    def test_same_seed_produces_identical_payload(self):
        a = _payload(CorpusConfig(seed=7, size=1200))
        b = _payload(CorpusConfig(seed=7, size=1200))
        self.assertGreater(len(json.loads(a)), 0, "生成器返回空语料，无法判断可复现性")
        self.assertEqual(a, b)

    def test_different_seed_produces_different_payload(self):
        a = _payload(CorpusConfig(seed=7, size=1200))
        b = _payload(CorpusConfig(seed=8, size=1200))
        self.assertNotEqual(a, b)


class TestProfile(unittest.TestCase):
    def setUp(self):
        self.cfg = CorpusConfig(seed=7, size=1200)
        self.txs = generate_corpus(self.cfg)

    def test_size_and_merchant_breadth(self):
        self.assertGreaterEqual(len(self.txs), 1200, "语料条数不足 1200")
        merchants = merchant_catalog(self.cfg)
        self.assertGreaterEqual(len(merchants), 40, f"商户数只有 {len(merchants)}")

    def test_has_refund_transfer_and_split(self):
        kinds = {tx.kind for tx in self.txs}
        self.assertEqual(kinds, {"withdrawal", "deposit", "transfer"})
        groups = {}
        for tx in self.txs:
            if tx.group_id:
                groups.setdefault(tx.group_id, []).append(tx)
        self.assertTrue(
            any(len(v) >= 2 for v in groups.values()),
            "没有拆单组（同一 group_id 的多笔）",
        )

    def test_descriptions_carry_bank_noise(self):
        with_digits = [tx for tx in self.txs if any(ch.isdigit() for ch in tx.description)]
        self.assertGreaterEqual(
            len(with_digits) / len(self.txs), 0.3, "带编号后缀的描述不足 30%"
        )
        upper = {tx.description for tx in self.txs if tx.description.isupper()}
        mixed = {tx.description for tx in self.txs if not tx.description.isupper()}
        self.assertTrue(upper and mixed, "描述缺少大小写混排噪声")


class TestWriteCorpus(unittest.TestCase):
    def setUp(self):
        # 不用系统 temp、也不用 mkdtemp：沙箱只允许写工作区，且 mkdtemp 建的目录
        # 在本机沙箱下会拿到不可写的 ACL。自己建一个普通目录最稳。
        base = os.path.join(os.path.dirname(__file__), "_tmp")
        self.td = os.path.join(base, "run-" + uuid.uuid4().hex)
        os.makedirs(self.td, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)

    def test_writes_jsonl_and_manifest_with_hash(self):
        cfg = CorpusConfig(seed=7, size=1200)
        td = self.td
        manifest = write_corpus(cfg, out_dir=td)
        corpus_path = os.path.join(td, "corpus.jsonl")
        self.assertTrue(os.path.exists(corpus_path))
        with open(corpus_path, "rb") as fh:
            digest = hashlib.sha256(fh.read()).hexdigest()
        self.assertEqual(manifest["sha256"], digest)
        self.assertEqual(manifest["seed"], 7)
        self.assertGreaterEqual(manifest["merchant_count"], 40)
        self.assertGreaterEqual(manifest["size"], 1200)
        with open(os.path.join(td, "manifest.json"), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["sha256"], digest)


if __name__ == "__main__":
    unittest.main()
