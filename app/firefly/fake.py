"""本地假实例：FireflyClient 的离线实现。

用 JSON 文件持久化，语义上只做"存与取"，不做规则匹配（匹配是 T6 引擎的事）。
有了它，整条链路可以在没有网络、没有 Docker 的机器上跑通（AC10）。
"""
import copy
import hashlib
import json
import os
from typing import Sequence

from app.corpus.annotator import CATEGORIES
from app.corpus.schema import Tx

_DEFAULT_STATE = {
    "transactions": [],
    "rules": [],
    "rule_groups": [],
    "categories": list(CATEGORIES),
}


class FakeFirefly:
    def __init__(self, path: str) -> None:
        self.path = path
        self._state = copy.deepcopy(_DEFAULT_STATE)
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                self._state = json.load(fh)

    # ---- 内部 ----

    def _save(self) -> None:
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open(self.path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(self._state, fh, ensure_ascii=False, indent=2, sort_keys=True)
            fh.write("\n")

    def _next_rule_id(self) -> str:
        used = [int(r["id"]) for r in self._state["rules"] if str(r.get("id", "")).isdigit()]
        return str(max(used, default=0) + 1)

    # ---- FireflyClient ----

    def add_transactions(self, txs: Sequence[Tx]) -> int:
        known = {row["id"] for row in self._state["transactions"]}
        added = 0
        for tx in txs:
            if tx.id in known:
                continue
            self._state["transactions"].append(tx.as_dict())
            known.add(tx.id)
            added += 1
        if added:
            self._save()
        return added

    def list_transactions(self) -> list[Tx]:
        return [Tx(**row) for row in self._state["transactions"]]

    def list_categories(self) -> list[str]:
        return list(self._state["categories"])

    def list_rule_groups(self) -> list[dict]:
        return copy.deepcopy(self._state.get("rule_groups", []))

    def create_rule_group(self, title: str, description: str = "") -> dict:
        groups = self._state.setdefault("rule_groups", [])
        used = [int(g["id"]) for g in groups if str(g.get("id", "")).isdigit()]
        group = {
            "id": str(max(used, default=0) + 1),
            "title": title,
            "description": description,
            "active": True,
        }
        groups.append(group)
        self._save()
        return copy.deepcopy(group)

    def list_rules(self) -> list[dict]:
        return copy.deepcopy(self._state["rules"])

    def create_rule(self, payload: dict) -> dict:
        rule = copy.deepcopy(payload)
        rule["id"] = self._next_rule_id()
        rule.setdefault("order", len(self._state["rules"]) + 1)
        self._state["rules"].append(rule)
        self._save()
        return copy.deepcopy(rule)

    def delete_rule(self, rule_id: str) -> None:
        for idx, rule in enumerate(self._state["rules"]):
            if str(rule.get("id")) == str(rule_id):
                del self._state["rules"][idx]
                self._save()
                return
        raise KeyError(f"rule {rule_id} 不存在")

    def snapshot(self) -> str:
        payload = json.dumps(
            self._state, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()
