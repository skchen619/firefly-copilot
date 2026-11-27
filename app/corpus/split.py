"""按日期切分 train/test（D8）。

规则只能从 train 学，指标只在 test 报。不允许随机切：
时间序列打乱会让"未来"漏进训练集，指标就虚了。
"""

from app.corpus.schema import Tx


def split_by_date(txs: list[Tx], ratio: float = 0.7) -> tuple[list[Tx], list[Tx]]:
    if not 0 < ratio < 1:
        raise ValueError(f"ratio 必须在 (0,1) 之间: {ratio}")
    ordered = sorted(txs, key=lambda t: (t.date, t.id))
    cut = int(round(len(ordered) * ratio))
    return ordered[:cut], ordered[cut:]
