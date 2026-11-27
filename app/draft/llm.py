"""LLM 草稿路径（AC4 / AC12）。

分工很明确：
- deterministic 负责"干净的簇"（同商户同分类、样本足够），零成本、可解释；
- 模型只接手 deterministic 跳过的那部分（纯度不够、边界模糊），
  一次只问一个商户簇，返回必须过三关：闭集、置信度、可执行。

模型返回的一切按不可信输入处理：类目越界 → 拒绝；置信度不够 → 拒绝；
调用失败 → 记拒绝而不是抛异常，链路继续跑。
"""
import collections
from dataclasses import dataclass, field

from app.corpus.schema import Tx
from app.draft.deterministic import Draft, draft_rules
from app.llm.client import LLMError
from app.normalize import group_by_merchant
from app.rules.engine import Action, Rule, Trigger, apply_rules

MAX_SAMPLES = 8


@dataclass(frozen=True)
class Rejection:
    merchant_key: str
    reason: str


@dataclass
class DraftBatch:
    drafts: list[Draft] = field(default_factory=list)
    rejections: list[Rejection] = field(default_factory=list)
    mode: str = "deterministic"
    model: str | None = None


def _system_prompt(categories) -> str:
    options = ", ".join(categories)
    return (
        "你是记账分类助手。用户会给你同一个商户的一组历史流水描述，"
        "你要判断这个商户应归入哪个类目。\n"
        f"类目只能从这些里选：{options}。\n"
        "只输出 JSON：{\"category\": \"<类目>\", \"confidence\": <0到1的数>, \"reason\": \"<20字内>\"}。\n"
        "拿不准就把 confidence 调低，不要为了给答案而猜。"
    )


def _user_prompt(key: str, items: list[Tx]) -> str:
    samples = "\n".join(f"- {t.description}（{t.amount}）" for t in items[:MAX_SAMPLES])
    return f"商户簇：{key}\n训练集样本（{len(items)} 笔，最多展示 {MAX_SAMPLES} 条）：\n{samples}"


def _decidable(items: list[Tx], labels: dict[str, str]) -> list[Tx]:
    return [t for t in items if labels.get(t.id) not in (None, "undecidable")]


def draft_rules_with_fallback(
    txs: list[Tx],
    labels: dict[str, str],
    categories,
    *,
    client=None,
    min_support: int = 3,
    min_purity: float = 0.8,
    min_confidence: float = 0.6,
) -> DraftBatch:
    deterministic = draft_rules(txs, labels, min_support=min_support, min_purity=min_purity)
    covered = {d.merchant_keys[0] for d in deterministic}

    if client is None or not getattr(client, "available", False):
        return DraftBatch(drafts=deterministic, mode="deterministic")

    groups = group_by_merchant(txs)
    pending = [
        (key, items)
        for key, items in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        if key not in covered and len(_decidable(items, labels)) >= min_support
    ]

    rejections: list[Rejection] = []
    drafts: list[Draft] = list(deterministic)
    for index, (key, items) in enumerate(pending, start=1):
        try:
            reply = client.chat_json(system=_system_prompt(categories), user=_user_prompt(key, items))
        except LLMError as exc:
            rejections.append(Rejection(key, f"模型调用失败：{exc}"))
            continue

        # 最外层防线：客户端已校验过一次，但任何自定义 client 都可能返回非 dict
        if not isinstance(reply, dict):
            rejections.append(
                Rejection(key, f"模型返回不是对象（{type(reply).__name__}），拒绝")
            )
            continue

        category = reply.get("category")
        if category not in categories:
            rejections.append(Rejection(key, f"类目 {category!r} 不在闭集内，拒绝"))
            continue

        try:
            confidence = float(reply.get("confidence", 0.0))
        except (TypeError, ValueError):
            confidence = 0.0
        if confidence < min_confidence:
            rejections.append(Rejection(key, f"置信度 {confidence:.2f} 低于门槛 {min_confidence:.2f}"))
            continue

        rule = Rule(
            id=f"llm-{index}",
            order=1000 + index,
            strict=True,
            triggers=[Trigger(type="description", value=key)],
            actions=[Action(type="set_category", value=category)],
        )
        applied = apply_rules(items, [rule])
        hits = sum(1 for state in applied.values() if state["category"])
        reason = reply.get("reason") or ""
        drafts.append(
            Draft(
                draft_id=f"d-llm-{index}",
                merchant_keys=(key,),
                category=category,
                rule=rule,
                support=len(_decidable(items, labels)),
                expected_hits=hits,
                reason=f"模型判断（置信度 {confidence:.0%}）：{reason}",
            )
        )

    return DraftBatch(
        drafts=drafts,
        rejections=rejections,
        mode="hybrid",
        model=getattr(client, "model", None),
    )
