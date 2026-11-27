"""两个基线：①只用既有规则引擎 ②纯逐笔 LLM（不看历史、一笔一问）。

②的意义不是"更准"，而是给③一个成本与效果的参照：
逐笔问模型覆盖率能上去，但调用次数就是样本量本身，延迟与费用线性增长。
"""
from dataclasses import dataclass, field

from app.eval.metrics import coverage


@dataclass
class BaselineRun:
    predictions: dict[str, str] = field(default_factory=dict)
    calls: int = 0
    model: str | None = None
    attempted: list[str] = field(default_factory=list)


def rules_only_predictions(txs, rules) -> dict[str, str]:
    from app.rules.engine import apply_rules

    applied = apply_rules(txs, rules)
    return {
        tx_id: state["category"]
        for tx_id, state in applied.items()
        if state["category"]
    }


def legacy_rules(train, train_labels, top_n: int = 8) -> list:
    """模拟"用户已经手工维护过的规则库"：取训练集最高频的 top_n 个商户。

    只为让基线①不是 0 覆盖——真实用户多少都会手写几条规则。
    """
    import collections

    from app.normalize import group_by_merchant
    from app.rules.engine import Action, Rule, Trigger

    groups = group_by_merchant(train)
    ordered = sorted(groups.items(), key=lambda kv: -len(kv[1]))
    rules = []
    for index, (key, items) in enumerate(ordered[:top_n], start=1):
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


def _system_prompt(categories) -> str:
    return (
        "你是记账分类助手。只输出 JSON：{\"category\": \"<类目>\"}。"
        f"类目只能从这些里选：{', '.join(categories)}。"
    )


def per_tx_llm_predictions(
    txs, client, categories, *, labels: dict[str, str] | None = None, limit: int | None = None
) -> BaselineRun:
    from app.llm.client import LLMError

    system = _system_prompt(categories)
    predictions: dict[str, str] = {}
    attempted: list[str] = []
    calls = 0

    candidates = list(txs)
    if labels is not None:
        # 只跑"有可判定标注"的样本：否则基线会被无标注样本稀释，
        # 跟本方案（只评可判定样本）不可比。
        candidates = [t for t in candidates if labels.get(t.id) in categories]
    if limit is not None:
        candidates = candidates[:limit]

    for tx in candidates:
        calls += 1
        attempted.append(tx.id)
        try:
            reply = client.chat_json(
                system=system,
                user=f"流水描述：{tx.description}，金额 {tx.amount}",
            )
        except LLMError:
            continue
        if not isinstance(reply, dict):
            continue
        category = reply.get("category")
        if category in categories:
            predictions[tx.id] = category

    return BaselineRun(
        predictions=predictions,
        calls=calls,
        model=getattr(client, "model", None),
        attempted=attempted,
    )


def with_coverage(predictions: dict[str, str], total: int) -> dict:
    return coverage(predictions, total)
