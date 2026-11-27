"""跑一次完整评测，产出 data/reports/eval-<ts>.md。

三个对比：
① 既有规则引擎（模拟"用户已经维护了 8 条高频商户规则"）
② 纯逐笔 LLM（同一模型，一笔一问，抽样 30 笔以控成本）
③ 本方案（既有规则 + AI 草稿）

分桶：高频商户 / 长尾商户 / 歧义样本。
"""
import collections
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import load_settings  # noqa: E402
from app.corpus.annotator import CATEGORIES, annotate  # noqa: E402
from app.corpus.generator import CorpusConfig, generate_corpus  # noqa: E402
from app.corpus.split import split_by_date  # noqa: E402
from app.draft.deterministic import draft_rules  # noqa: E402
from app.eval.baselines import per_tx_llm_predictions, rules_only_predictions  # noqa: E402
from app.eval.metrics import accuracy, bucket_accuracy, coverage  # noqa: E402
from app.eval.report import build_report, write_report  # noqa: E402
from app.llm.client import OpenAICompatibleClient  # noqa: E402
from app.normalize import group_by_merchant  # noqa: E402
from app.rules.engine import Action, Rule, Trigger, apply_rules  # noqa: E402

LLM_SAMPLE = 30
FREQ_SUPPORT = 8


def load_env(path: Path) -> dict[str, str]:
    env = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                key, value = line.split("=", 1)
                env[key.strip()] = value.strip()
    return env


def build_legacy_rules(train, train_labels):
    """模拟用户已经手工维护的规则：取训练集里最高频的 8 个商户。"""
    groups = group_by_merchant(train)
    ordered = sorted(groups.items(), key=lambda kv: -len(kv[1]))
    rules = []
    for index, (key, items) in enumerate(ordered[:8], start=1):
        votes = collections.Counter(
            train_labels[t.id] for t in items if train_labels[t.id] != "undecidable"
        )
        if not votes:
            continue
        rules.append(
            Rule(
                id=f"legacy-{index}",
                order=index,
                strict=True,
                triggers=[Trigger(type="description", value=key)],
                actions=[Action(type="set_category", value=votes.most_common(1)[0][0])],
            )
        )
    return rules


def predictions(txs, rules) -> dict[str, str]:
    applied = apply_rules(txs, rules)
    return {tid: st["category"] for tid, st in applied.items() if st["category"]}


def main() -> int:
    env = load_env(ROOT / ".env")
    settings = load_settings(env)

    txs = generate_corpus(CorpusConfig(seed=7, size=1200))
    labels = {la.tx_id: la.category for la in annotate(txs)}
    train, test = split_by_date(txs, ratio=0.7)
    train_labels = {t.id: labels[t.id] for t in train}
    test_labels = {t.id: labels[t.id] for t in test}

    legacy = build_legacy_rules(train, train_labels)
    legacy_keys = {r.triggers[0].value for r in legacy}

    drafts = draft_rules(train, train_labels)
    adopted = [d.rule for d in drafts if d.merchant_keys[0] not in legacy_keys]

    # ① 既有规则
    p_legacy = predictions(test, legacy)
    # ③ 既有 + 草稿
    p_ours = predictions(test, legacy + adopted)
    # ② 逐笔 LLM（抽样，控成本）
    client = OpenAICompatibleClient(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        model=settings.llm_model,
    )
    if settings.has_llm:
        run = per_tx_llm_predictions(
            test, client, CATEGORIES, labels=test_labels, limit=LLM_SAMPLE
        )
        p_llm, llm_calls, llm_model = run.predictions, run.calls, run.model
        attempted = run.attempted
    else:
        p_llm, llm_calls, llm_model, attempted = {}, 0, None, []

    from app.eval.metrics import row_metrics

    # ② 的分母是"实际尝试的样本数"（含调用失败），不是成功数——
    # 否则失败会同时从分子分母消失，覆盖率恒为 100%。
    llm_labels = {tid: test_labels[tid] for tid in attempted}
    rows = [
        {"name": "① 既有规则引擎",
         **row_metrics(p_legacy, test_labels, len(test)), "calls": 0},
        {"name": f"② 纯逐笔 LLM（尝试 {len(attempted)} 笔）",
         **row_metrics(p_llm, llm_labels, max(len(attempted), 1)), "calls": llm_calls},
        {"name": "③ 本方案（既有 + AI 草稿）",
         **row_metrics(p_ours, test_labels, len(test)), "calls": 0},
    ]

    # 分桶
    from app.normalize import normalize

    freq_keys = {k for k, v in group_by_merchant(train).items() if len(v) >= FREQ_SUPPORT}
    by_id = {t.id: t for t in test}
    buckets: dict[str, set[str]] = {"高频商户": set(), "长尾商户": set(), "歧义样本": set()}
    for tid, label in test_labels.items():
        if label == "undecidable":
            buckets["歧义样本"].add(tid)
            continue
        key = normalize(by_id[tid].description)
        (buckets["高频商户"] if key in freq_keys else buckets["长尾商户"]).add(tid)

    bucket_stats = {}
    for name, ids in buckets.items():
        if name == "歧义样本":
            # 歧义样本没有正确答案，只能报数量——硬算准确率就是自欺欺人
            bucket_stats[name] = {"n": len(ids), "correct": None, "accuracy": None}
            continue
        sub_labels = {tid: test_labels[tid] for tid in ids}
        sub_preds = {tid: p_ours[tid] for tid in ids if tid in p_ours}
        bucket_stats[name] = bucket_accuracy(sub_labels, sub_preds)

    caveats = [
        "语料是合成的（1,200 笔、42 商户），不是真实银行流水；指标只代表该语料上的表现。",
        "该语料里'商户词 → 类目'是 1:1 确定的，因此规则类方案的覆盖内准确率天花板天然是 100%，"
        "本表的意义在覆盖率与模型调用次数，不在准确率高低。",
        "覆盖率 = 被自动分类笔数 ÷ 本次评测样本数；覆盖内准确率 = 覆盖且分对 ÷ 覆盖且可判定。"
        "两个分母不同，别混着读。",
        "歧义样本（undecidable，约 19%）没有正确答案，只报数量、不算准确率——任何方案对它们都是猜。",
        f"② 为控制成本只抽样 {LLM_SAMPLE} 笔，覆盖率与准确率都在该抽样内计算，"
        "不能与①③的全量分母直接相减。",
        "① 的'既有规则'是按训练集最高频 8 个商户模拟出来的，不代表真实用户的规则库。",
        "规则只从训练集生成，测试集从未参与任何规则编写或调参。",
        "③ 本次全部由确定性路径产出（同商户同分类的纯簇），**模型调用为 0 次**；"
        "只有在混合簇上才会触发模型，届时调用次数约等于混合簇数量。",
    ]
    if not settings.has_llm:
        caveats.append("本次未配置模型 key，② 行是空跑，不代表模型能力。")

    meta = {
        "随机种子": "7",
        "训练集 / 测试集": f"{len(train)} / {len(test)}",
        "既有规则条数": len(legacy),
        "AI 草稿条数（去重后采纳）": len(adopted),
        "模型": llm_model or "未配置",
        "阈值": "抢占率 > 5% 拒绝",
    }

    text = build_report(
        title="firefly-rule-copilot 评测报告",
        rows=rows,
        buckets=bucket_stats,
        caveats=caveats,
        meta=meta,
    )
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = ROOT / "data" / "reports" / f"eval-{stamp}.md"
    write_report(str(out), text)
    print(text)
    print(f"\n报告已写入：{out}")

    summary = ROOT / "data" / "reports" / f"eval-{stamp}.json"
    summary.write_text(
        json.dumps({"rows": rows, "buckets": bucket_stats, "meta": meta},
                   ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
