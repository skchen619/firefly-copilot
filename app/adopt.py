"""采纳与回滚（AC7）。

采纳 = 解析（或创建）rule group + 建规则 + 记下"采纳前"的快照摘要；
回滚 = 删规则 + 重新取快照，必须与采纳前**逐字节一致**，否则报错。

为什么要这么严：回滚是唯一的退路。如果它"大概恢复"了，
用户就再也不敢让 AI 碰自己的账本，这个功能等于没有。

失败补偿：规则建成之后任何一步失败（快照取不到、记账写不进），
都要把刚建的规则删掉，否则会留下一条用户不知道、也无法回滚的孤儿规则。
"""
import json
import os
import uuid
from dataclasses import asdict, dataclass

from app.rules.compile import rule_to_payload

DEFAULT_GROUP_TITLE = "AI 生成规则"


class RollbackMismatch(RuntimeError):
    """回滚后状态与采纳前不一致。"""


@dataclass(frozen=True)
class Adoption:
    adoption_id: str
    rule_id: str
    before_snapshot: str
    after_snapshot: str
    title: str = ""


class AdoptionLedger:
    """记录每次采纳，落 JSON 文件。"""

    def __init__(self, path: str) -> None:
        self.path = path

    def _read(self) -> dict:
        if not os.path.exists(self.path):
            return {}
        with open(self.path, encoding="utf-8") as fh:
            return json.load(fh)

    def _write(self, data: dict) -> None:
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open(self.path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2, sort_keys=True)
            fh.write("\n")

    def save(self, adoption: Adoption) -> None:
        data = self._read()
        data[adoption.adoption_id] = asdict(adoption)
        self._write(data)

    def load(self, adoption_id: str) -> Adoption:
        data = self._read()
        if adoption_id not in data:
            raise KeyError(f"没有这条采纳记录：{adoption_id}")
        return Adoption(**data[adoption_id])

    def remove(self, adoption_id: str) -> None:
        data = self._read()
        if adoption_id not in data:
            raise KeyError(f"没有这条采纳记录：{adoption_id}")
        del data[adoption_id]
        self._write(data)

    def all(self) -> list[Adoption]:
        return [Adoption(**row) for row in self._read().values()]


def resolve_rule_group(client, title: str = DEFAULT_GROUP_TITLE) -> str:
    """上游 v6.7.12 建规则必须挂 rule group；没有就建一个。"""
    groups = client.list_rule_groups()
    for group in groups:
        if group.get("title") == title:
            return group["id"]
    if groups:
        return groups[0]["id"]
    return client.create_rule_group(title, "firefly-copilot 自动创建")["id"]


def adopt(client, ledger: AdoptionLedger, rule, title: str | None = None) -> Adoption:
    group_id = resolve_rule_group(client)
    before = client.snapshot()
    payload = rule_to_payload(rule, title or f"AI 生成：{rule.id}")
    payload["rule_group_id"] = group_id
    created = client.create_rule(payload)

    try:
        after = client.snapshot()
        if after == before:
            raise RuntimeError("采纳后实例状态没有变化，规则可能没写进去")

        adoption = Adoption(
            adoption_id=f"ad-{uuid.uuid4().hex[:10]}",
            rule_id=str(created["id"]),
            before_snapshot=before,
            after_snapshot=after,
            title=payload["title"],
        )
        ledger.save(adoption)
        return adoption
    except Exception:
        # 补偿：不能让用户凭空多出一条无法回滚的规则
        client.delete_rule(str(created["id"]))
        raise


def rollback(client, ledger: AdoptionLedger, adoption_id: str) -> None:
    adoption = ledger.load(adoption_id)  # 不存在直接 KeyError
    client.delete_rule(adoption.rule_id)
    restored = client.snapshot()
    if restored != adoption.before_snapshot:
        raise RollbackMismatch(
            f"回滚后状态与采纳前不一致：{restored[:12]} != {adoption.before_snapshot[:12]}"
            "（期间可能有其它写入，需人工核对）"
        )
    ledger.remove(adoption_id)
