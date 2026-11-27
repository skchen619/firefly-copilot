"""deterministic 草稿生成：不依赖任何模型也能出规则（AC4 / AC12）。

做法很朴素，但每个数字都能解释清楚：
1. 按归一化商户簇分组（只看 train）；
2. 簇里已标注（且可判定）的样本 ≥ min_support，且多数类目纯度 ≥ min_purity，才出草稿；
3. 草稿就是"描述含该商户 key → 设该分类"；
4. 预计命中数用本地引擎实跑簇内样本得出，不是拍脑袋。

这层同时是"模型不可用"的兜底路径：没有 LLM、没有网，链路照样跑得动。
"""
import collections
from dataclasses import dataclass

from app.corpus.schema import Tx
from app.normalize import group_by_merchant
from app.rules.engine import Action, Rule, Trigger, apply_rules


@dataclass(frozen=True)
class Draft:
    draft_id: str
    merchant_keys: tuple[str, ...]
    category: str
    rule: Rule
    support: int          # 被验证过的笔数（已标注且可判定）
    expected_hits: int    # 规则实际会动的笔数（含未标注/不可判定）
    reason: str


def draft_rules(
    txs: list[Tx], labels: dict[str, str], min_support: int = 3, min_purity: float = 0.8
) -> list[Draft]:
    groups = group_by_merchant(txs)
    drafts: list[Draft] = []
    ordered = sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    for index, (key, items) in enumerate(ordered, start=1):
        decidable = [t for t in items if labels.get(t.id) not in (None, "undecidable")]
        if len(decidable) < min_support:
            continue

        votes = collections.Counter(labels[t.id] for t in decidable)
        category, agree = votes.most_common(1)[0]
        purity = agree / len(decidable)
        if purity < min_purity:
            continue

        rule = Rule(
            id=f"cand-{index}",
            order=index,
            strict=True,
            triggers=[Trigger(type="description", value=key)],
            actions=[Action(type="set_category", value=category)],
        )
        applied = apply_rules(items, [rule])
        expected_hits = sum(1 for state in applied.values() if state["category"])

        drafts.append(
            Draft(
                draft_id=f"d-{index}",
                merchant_keys=(key,),
                category=category,
                rule=rule,
                support=len(decidable),
                expected_hits=expected_hits,
                reason=(
                    f"商户簇 {key}：训练集 {len(decidable)} 笔已标注中有 {agree} 笔是 "
                    f"{category}（{purity:.0%}），预计命中 {expected_hits} 笔"
                ),
            )
        )
    return drafts
