"""CLI 入口：把整条链路串成几条命令，便于复现与演示。

设计原则：每一步都落文件、都打印产物路径、失败用非 0 退出码。
这样"能否复现"不取决于我记不记得，而取决于脚本跑不跑得通。
"""
import argparse
import json
import os
import sys
from pathlib import Path

from app.corpus.annotator import CATEGORIES, annotate, load_labels, write_labels
from app.corpus.generator import CorpusConfig, generate_corpus, write_corpus
from app.corpus.split import split_by_date
from app.draft.deterministic import draft_rules
from app.eval.baselines import legacy_rules, rules_only_predictions
from app.eval.metrics import bucket_accuracy, coverage
from app.eval.report import build_report, write_report
from app.evaluate.conflict import decide
from app.evaluate.dryrun import dry_run
from app.normalize import group_by_merchant
from app.rules.compile import rule_from_payload, rule_to_payload
from app.rules.engine import apply_rules


def _dump(path, payload) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2, sort_keys=True)
        fh.write("\n")


def _load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _read_corpus(directory: str):
    with open(os.path.join(directory, "corpus.jsonl"), encoding="utf-8") as fh:
        from app.corpus.schema import Tx

        txs = [Tx(**json.loads(line)) for line in fh if line.strip()]
    labels = {la.tx_id: la.category for la in load_labels(os.path.join(directory, "labels.jsonl"))}
    return txs, labels


# ---------------------------------------------------------------- commands


def cmd_gen_corpus(args) -> int:
    cfg = CorpusConfig(seed=args.seed, size=args.size)
    manifest = write_corpus(cfg, args.out)
    txs = generate_corpus(cfg)
    labeled = write_labels(txs, args.out)
    print(json.dumps({"manifest": manifest, "labels": labeled}, ensure_ascii=False))
    return 0


def cmd_draft(args) -> int:
    txs, labels = _read_corpus(args.corpus)
    train, test = split_by_date(txs, ratio=args.train_ratio)
    train_labels = {t.id: labels[t.id] for t in train}

    drafts = draft_rules(train, train_labels, min_support=args.min_support)
    payload = {
        "train": len(train),
        "test": len(test),
        "drafts": [
            {
                "draft_id": d.draft_id,
                "merchant_keys": list(d.merchant_keys),
                "category": d.category,
                "support": d.support,
                "expected_hits": d.expected_hits,
                "reason": d.reason,
                "rule": rule_to_payload(d.rule, f"AI 生成：{d.merchant_keys[0]}"),
                "rule_id": d.rule.id,
            }
            for d in drafts
        ],
    }
    out = os.path.join(args.out, "drafts.json")
    _dump(out, payload)
    print(json.dumps({"drafts": len(drafts), "path": out}, ensure_ascii=False))
    return 0


def cmd_dryrun(args) -> int:
    txs, labels = _read_corpus(args.corpus)
    train, _test = split_by_date(txs, ratio=args.train_ratio)
    train_labels = {t.id: labels[t.id] for t in train}
    existing = legacy_rules(train, train_labels, top_n=args.legacy_rules)

    payload = _load(os.path.join(args.run, "drafts.json"))
    rows = []
    for item in payload["drafts"]:
        rule = rule_from_payload(item["rule"], item["rule_id"])
        result = dry_run(train, train_labels, existing, rule)
        decision = decide(result, threshold=args.threshold)
        rows.append(
            {
                "draft_id": item["draft_id"],
                "merchant": item["merchant_keys"][0],
                "category": item["category"],
                **result.as_dict(),
                "accepted": decision.accepted,
                "conflict_reason": decision.reason,
            }
        )
    _dump(os.path.join(args.run, "dryrun.json"), {"existing_rules": len(existing), "rows": rows})

    rejected = sum(1 for r in rows if not r["accepted"])
    print(json.dumps({"drafts": len(rows), "rejected": rejected,
                      "path": os.path.join(args.run, "dryrun.json")}, ensure_ascii=False))
    return 0


def cmd_eval(args) -> int:
    txs, labels = _read_corpus(args.corpus)
    train, test = split_by_date(txs, ratio=args.train_ratio)
    train_labels = {t.id: labels[t.id] for t in train}
    test_labels = {t.id: labels[t.id] for t in test}

    existing = legacy_rules(train, train_labels, top_n=args.legacy_rules)
    existing_keys = {r.triggers[0].value for r in existing}
    drafts = draft_rules(train, train_labels, min_support=args.min_support)
    adopted = [d.rule for d in drafts if d.merchant_keys[0] not in existing_keys]

    def predictions(rules):
        applied = apply_rules(test, rules)
        return {tid: st["category"] for tid, st in applied.items() if st["category"]}

    from app.eval.metrics import row_metrics

    rows = [
        {"name": "① 既有规则引擎", **row_metrics(predictions(existing), test_labels, len(test))},
        {"name": "③ 本方案（既有 + AI 草稿）",
         **row_metrics(predictions(existing + adopted), test_labels, len(test))},
    ]

    freq_keys = {k for k, v in group_by_merchant(train).items() if len(v) >= args.freq_support}
    from app.normalize import normalize

    buckets = {"高频商户": set(), "长尾商户": set(), "歧义样本": set()}
    by_id = {t.id: t for t in test}
    for tid, label in test_labels.items():
        if label == "undecidable":
            buckets["歧义样本"].add(tid)
        elif normalize(by_id[tid].description) in freq_keys:
            buckets["高频商户"].add(tid)
        else:
            buckets["长尾商户"].add(tid)

    p_ours = predictions(existing + adopted)
    bucket_stats = {}
    for name, ids in buckets.items():
        if name == "歧义样本":
            bucket_stats[name] = {"n": len(ids), "correct": None, "accuracy": None}
            continue
        bucket_stats[name] = bucket_accuracy(
            {tid: test_labels[tid] for tid in ids},
            {tid: p_ours[tid] for tid in ids if tid in p_ours},
        )

    caveats = [
        "合成语料，不是真实流水；指标只代表该语料。",
        "该语料'商户词→类目'1:1 确定，规则法准确率天花板天然 100%，本表看覆盖率而非准确率。",
        "覆盖率 = 覆盖 ÷ 本次评测样本；覆盖内准确率 = 覆盖且对 ÷ 覆盖且可判定。",
        "歧义样本无正确答案，只报数量。",
        "③ 由确定性路径产出，模型调用 0 次。",
    ]
    text = build_report(
        title="firefly-rule-copilot 评测报告（CLI）",
        rows=rows,
        buckets=bucket_stats,
        caveats=caveats,
        meta={"种子": args.seed, "训练/测试": f"{len(train)}/{len(test)}",
              "既有规则": len(existing), "采纳草稿": len(adopted)},
    )
    out = args.report or os.path.join("data", "reports", "eval-cli.md")
    write_report(out, text)
    print(json.dumps({"rows": rows, "report": out}, ensure_ascii=False))
    return 0


def cmd_smoke(args) -> int:
    """无网、无 Docker、无模型 key 的一条龙自检（AC10）。"""
    work = args.workdir
    corpus_dir = os.path.join(work, "corpus")
    run_dir = os.path.join(work, "run")
    os.makedirs(run_dir, exist_ok=True)

    steps = []
    steps.append(("gen-corpus", cmd_gen_corpus(argparse.Namespace(
        seed=args.seed, size=args.size, out=corpus_dir))))
    steps.append(("draft", cmd_draft(argparse.Namespace(
        corpus=corpus_dir, out=run_dir, train_ratio=0.7, min_support=3))))
    steps.append(("dryrun", cmd_dryrun(argparse.Namespace(
        corpus=corpus_dir, run=run_dir, train_ratio=0.7, legacy_rules=8, threshold=0.05))))
    steps.append(("eval", cmd_eval(argparse.Namespace(
        corpus=corpus_dir, train_ratio=0.7, legacy_rules=8, min_support=3,
        freq_support=8, seed=args.seed,
        report=os.path.join(work, "report.md")))))

    failed = [name for name, code in steps if code != 0]
    if failed:
        print(f"失败步骤：{failed}", file=sys.stderr)
        return 1
    for name in ("drafts.json", "dryrun.json"):
        path = os.path.join(run_dir, name)
        if not os.path.exists(path):
            print(f"缺少产物：{path}", file=sys.stderr)
            return 1
    if not os.path.exists(os.path.join(work, "report.md")):
        print("缺少报告", file=sys.stderr)
        return 1
    print(json.dumps({"ok": True, "workdir": work, "steps": [n for n, _ in steps]}, ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="firefly-copilot", description="规则合著 CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("gen-corpus", help="生成合成语料与标注")
    p.add_argument("--out", default="data/corpus")
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--size", type=int, default=1200)
    p.set_defaults(func=cmd_gen_corpus)

    p = sub.add_parser("draft", help="从训练集生成规则草稿")
    p.add_argument("--corpus", default="data/corpus")
    p.add_argument("--out", default="data/run")
    p.add_argument("--train-ratio", type=float, default=0.7)
    p.add_argument("--min-support", type=int, default=3)
    p.set_defaults(func=cmd_draft)

    p = sub.add_parser("dryrun", help="对草稿做试运行与冲突判定")
    p.add_argument("--corpus", default="data/corpus")
    p.add_argument("--run", default="data/run")
    p.add_argument("--train-ratio", type=float, default=0.7)
    p.add_argument("--legacy-rules", type=int, default=8)
    p.add_argument("--threshold", type=float, default=0.05)
    p.set_defaults(func=cmd_dryrun)

    p = sub.add_parser("eval", help="在测试集上出对比报告")
    p.add_argument("--corpus", default="data/corpus")
    p.add_argument("--train-ratio", type=float, default=0.7)
    p.add_argument("--legacy-rules", type=int, default=8)
    p.add_argument("--min-support", type=int, default=3)
    p.add_argument("--freq-support", type=int, default=8)
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--report", default="")
    p.set_defaults(func=cmd_eval)

    p = sub.add_parser("smoke", help="无网一条龙自检")
    p.add_argument("--workdir", default="data/smoke")
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--size", type=int, default=1200)
    p.set_defaults(func=cmd_smoke)

    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
