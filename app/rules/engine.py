"""本地规则引擎（对齐上游 firefly-iii 语义）。

为什么要有它：草稿的"命中预估"必须在离线可算、可单测，否则试运行这一步
就只能靠真机，开发与评测都跑不动。

对齐的上游语义：
1. 规则按 order 顺序执行；
2. strict=True → 所有触发器都要满足（AND）；strict=False → 任一满足（OR）；
3. 触发器可取反（NOT），取反只翻转该触发器的真假；
4. 规则级 stop_processing=True → 命中后不再评估后续规则；
5. 动作级 stop_processing=True → 执行完该动作后不再执行本规则剩余动作；
6. 动作按序应用，后执行的覆盖先执行的（set_category / set_description）；
   标签是累加的。

未覆盖：触发器级 stop_processing（无副作用求值下与短路等价，不单独建模）、
上游 30+ 动作里只实现 4 个。两者都在报告里列为"已知差异"。
"""
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Sequence

from app.corpus.schema import Tx


@dataclass(frozen=True)
class Trigger:
    type: str          # description | amount_less | amount_more | account_is
    value: str
    negate: bool = False
    stop_processing: bool = False


@dataclass(frozen=True)
class Action:
    type: str          # set_category | add_tag | set_description | set_budget
    value: str
    stop_processing: bool = False


@dataclass
class Rule:
    id: str
    order: int
    strict: bool = True
    enabled: bool = True
    stop_processing: bool = False
    triggers: list[Trigger] = field(default_factory=list)
    actions: list[Action] = field(default_factory=list)


def _amount(raw: str) -> Decimal:
    try:
        return Decimal(str(raw))
    except InvalidOperation as exc:  # 脏数据不静默吞掉
        raise ValueError(f"金额无法解析: {raw!r}") from exc


def trigger_matches(trigger: Trigger, tx: Tx) -> tuple[bool, bool]:
    """返回 (是否命中, 是否短路后续触发器)。"""
    if trigger.type == "description":
        hit = trigger.value.upper() in tx.description.upper()
    elif trigger.type == "amount_less":
        hit = _amount(tx.amount) < _amount(trigger.value)
    elif trigger.type == "amount_more":
        hit = _amount(tx.amount) > _amount(trigger.value)
    elif trigger.type == "account_is":
        hit = tx.account == trigger.value
    else:
        raise ValueError(f"不支持的触发器类型: {trigger.type}")

    if trigger.negate:
        hit = not hit
    return hit, trigger.stop_processing


def rule_matches(rule: Rule, tx: Tx) -> bool:
    if not rule.triggers:
        return False
    hits = []
    for trigger in rule.triggers:
        hit, short_circuit = trigger_matches(trigger, tx)
        hits.append(hit)
        if short_circuit:
            break
    return all(hits) if rule.strict else any(hits)


def _apply_action(action: Action, state: dict) -> None:
    if action.type == "set_category":
        state["category"] = action.value
    elif action.type == "add_tag":
        if action.value not in state["tags"]:
            state["tags"].append(action.value)
    elif action.type == "set_description":
        state["description"] = action.value
    elif action.type == "set_budget":
        state["budget"] = action.value
    else:
        raise ValueError(f"不支持的动作类型: {action.type}")


def apply_rules(txs: Sequence[Tx], rules: Sequence[Rule]) -> dict[str, dict]:
    """逐笔交易套规则，返回每笔的最终状态与命中的规则链。"""
    ordered = sorted((r for r in rules if r.enabled), key=lambda r: (r.order, r.id))
    out: dict[str, dict] = {}
    for tx in txs:
        state = {
            "category": None,
            "tags": [],
            "description": tx.description,
            "budget": None,
            "rules": [],
        }
        for rule in ordered:
            if not rule_matches(rule, tx):
                continue
            state["rules"].append(rule.id)
            for action in rule.actions:
                _apply_action(action, state)
                if action.stop_processing:
                    break
            if rule.stop_processing:
                break
        out[tx.id] = state
    return out
