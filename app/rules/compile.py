"""本地规则 → 上游 firefly-iii 规则 JSON。

**真机验证过的形状（2026-11-27, v6.7.12）**：
- `trigger` 是**触发时机枚举**（store-journal / update-journal / manual-activation），
  不是条件数组——这一点按文档猜会连吃 422；
- 条件数组叫 `triggers`，动作数组叫 `actions`；
- 每个条件还可带 `prohibited`（取反）、`order`、`active`、`stop_processing`。

本地触发器 `description`（子串包含）对应上游 `description_contains`，
显式映射，别把本地语义直接当上游语义用。
"""

TRIGGER_TYPE_MAP = {
    "description": "description_contains",
    "amount_less": "amount_less",
    "amount_more": "amount_more",
    "account_is": "account_is",
}

RULE_TRIGGER_MOMENT = "store-journal"


def rule_to_payload(rule, title: str) -> dict:
    triggers = []
    for index, trigger in enumerate(rule.triggers, start=1):
        item = {
            "type": TRIGGER_TYPE_MAP.get(trigger.type, trigger.type),
            "value": trigger.value,
            "prohibited": bool(trigger.negate),
            "order": index,
            "active": True,
            "stop_processing": bool(trigger.stop_processing),
        }
        triggers.append(item)

    actions = [
        {
            "type": action.type,
            "value": action.value,
            "active": True,
            "stop_processing": bool(action.stop_processing),
        }
        for action in rule.actions
    ]

    return {
        "title": title,
        "order": rule.order,
        "strict": rule.strict,
        "stop_processing": rule.stop_processing,
        "active": rule.enabled,
        "trigger": RULE_TRIGGER_MOMENT,
        "triggers": triggers,
        "actions": actions,
    }


def rule_from_payload(payload: dict, rule_id: str) -> "Rule":
    """从落盘的 JSON 还原成本地 Rule。

    兼容两种键名：草稿文件里 `triggers`/`actions`，上游响应也是这两个；
    早期版本可能写成单数。
    """
    from app.rules.engine import Action, Rule, Trigger

    reverse_map = {v: k for k, v in TRIGGER_TYPE_MAP.items()}
    triggers = payload.get("triggers", payload.get("trigger", []))
    if isinstance(triggers, str):  # 上游 trigger 是枚举字符串，不是数组
        triggers = []
    actions = payload.get("actions", payload.get("action", []))

    return Rule(
        id=rule_id,
        order=int(payload.get("order", 0)),
        strict=bool(payload.get("strict", True)),
        enabled=bool(payload.get("active", True)),
        stop_processing=bool(payload.get("stop_processing", False)),
        triggers=[
            Trigger(
                type=reverse_map.get(t["type"], t["type"]),
                value=t["value"],
                negate=bool(t.get("prohibited", False)),
            )
            for t in triggers
        ],
        actions=[Action(type=a["type"], value=a["value"]) for a in actions],
    )
