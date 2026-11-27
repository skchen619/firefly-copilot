"""Firefly 适配层契约。

业务代码只依赖这个协议；假实例（离线）与真机（HTTP）是它的两个实现。
"""
from typing import Protocol, Sequence

from app.corpus.schema import Tx


class FireflyClient(Protocol):
    """上游 firefly-iii /api/v1 的最小可用面。"""

    def add_transactions(self, txs: Sequence[Tx]) -> int:
        """导入流水，已存在的 id 不重复写；返回实际新增条数。"""

    def list_transactions(self) -> list[Tx]: ...

    def list_categories(self) -> list[str]: ...

    def list_rule_groups(self) -> list[dict]:
        """上游 v6.7.12 建规则必须挂在 rule group 下。"""

    def create_rule_group(self, title: str, description: str = "") -> dict: ...

    def list_rules(self) -> list[dict]:
        """上游规则 JSON 形状（RuleGroup 下的 rule 列表）。"""

    def create_rule(self, payload: dict) -> dict: ...

    def delete_rule(self, rule_id: str) -> None: ...

    def snapshot(self) -> str:
        """规范化状态摘要（sha256），用于采纳/回滚的前后比对。"""
