"""语料的最小数据结构。

刻意只包含"银行流水里真实存在的东西"：没有分类、没有商户标准名。
标签由 app/corpus/annotator.py 独立产生，两者物理分离（见 AC2）。
"""
from dataclasses import dataclass, asdict


@dataclass(frozen=True)
class Tx:
    """一笔流水。amount 用十进制字符串，负数表示支出。"""

    id: str
    date: str          # YYYY-MM-DD
    description: str   # 银行原始描述，带噪声
    amount: str        # 例如 "-12.90"
    account: str
    kind: str          # withdrawal | deposit | transfer
    group_id: str | None = None  # 拆单组：同组多笔属于同一笔消费

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class Label:
    """人工口径的标注。只含 id 与类目，绝不含描述——否则等于把答案抄回去。"""

    tx_id: str
    category: str      # CATEGORIES 之一，或 "undecidable"
    source: str = "human"
