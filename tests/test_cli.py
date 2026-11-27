"""T13 · CLI 端到端（AC10）

子进程跑真命令行：只有这样才能证明"没网、没模型、没 Docker 也能跑通"，
而不是"我调函数的时候能跑通"。
"""
import json
import os
import shutil
import subprocess
import sys
import unittest
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _Tmp(unittest.TestCase):
    def setUp(self):
        base = os.path.join(os.path.dirname(__file__), "_tmp")
        self.work = os.path.join(base, "run-" + uuid.uuid4().hex)
        os.makedirs(self.work, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.work, ignore_errors=True)


class TestSmokeChain(_Tmp):
    def test_smoke_runs_offline_and_produces_artifacts(self):
        proc = subprocess.run(
            [sys.executable, "-m", "app.cli", "smoke", "--workdir", self.work, "--size", "300"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            timeout=180,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["steps"], ["gen-corpus", "draft", "dryrun", "eval"])

        for relative in ("corpus/corpus.jsonl", "corpus/labels.jsonl", "run/drafts.json",
                         "run/dryrun.json", "report.md"):
            self.assertTrue(os.path.exists(os.path.join(self.work, relative)), relative)

    def test_dryrun_rows_carry_verdicts(self):
        subprocess.run(
            [sys.executable, "-m", "app.cli", "smoke", "--workdir", self.work, "--size", "300"],
            cwd=ROOT, capture_output=True, check=True,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        with open(os.path.join(self.work, "run", "dryrun.json"), encoding="utf-8") as fh:
            payload = json.load(fh)
        self.assertGreater(payload["existing_rules"], 0)
        self.assertTrue(payload["rows"])
        row = payload["rows"][0]
        for key in ("matched", "new_hits", "stolen_hits", "false_hits", "unverified",
                    "accepted", "conflict_reason"):
            self.assertIn(key, row)


class TestExitCodes(_Tmp):
    def test_missing_corpus_exits_nonzero(self):
        proc = subprocess.run(
            [sys.executable, "-m", "app.cli", "draft", "--corpus",
             os.path.join(self.work, "nope"), "--out", self.work],
            cwd=ROOT, capture_output=True, text=True, timeout=120,
        )
        self.assertNotEqual(proc.returncode, 0)


if __name__ == "__main__":
    unittest.main()
