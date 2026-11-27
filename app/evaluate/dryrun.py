"""试运行：把"这条规则会做什么"拆成可核对的数字（AC5）。

四个数，口径写死：
- matched     ≤ 候选规则实际改变了最终分类的笔数（结果没变不算）
- new_hits    原本没有分类 → 现在分对了
- stolen_hits 原本已有分类 → 被候选覆盖（对错都算"抢"，因为会打破别人维护的规则）
- false_hits  命中且最终分类与标注不符（标注不可判定的不计对错，进 unverified）
- unverified  命中但标注不可用（undecidable / 缺标注），无法判断对错

口径写死的意义：面试被问"你这 87 笔命中怎么来的"，可以直接报这四个数。
"""
from dataclasses import dataclass, field

from app.corpus.schema import Tx
from app.rules.engine import Rule, apply_rules


@dataclass
class DryRunResult:
    matched: int = 0
    new_hits: int = 0
    stolen_hits: int = 0
    false_hits: int = 0
    unverified: int = 0
    samples: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "matched": self.matched,
            "new_hits": self.new_hits,
            "stolen_hits": self.stolen_hits,
            "false_hits": self.false_hits,
            "unverified": self.unverified,
            "samples": list(self.samples),
        }


def dry_run(
    txs: list[Tx],
    labels: dict[str, str],
    existing_rules: list[Rule],
    candidate_rule: Rule,
    sample_limit: int = 10,
) -> DryRunResult:
    before = apply_rules(txs, existing_rules)
    after = apply_rules(txs, [*existing_rules, candidate_rule])

    result = DryRunResult()
    for tx in txs:
        previous = before[tx.id]["category"]
        current = after[tx.id]["category"]
        if current == previous:
            continue

        result.matched += 1
        label = labels.get(tx.id)
        verifiable = label not in (None, "undecidable")

        if previous is None:
            if not verifiable:
                result.unverified += 1
            elif current == label:
                result.new_hits += 1
            else:
                result.false_hits += 1
        else:
            result.stolen_hits += 1
            if not verifiable:
                result.unverified += 1
            elif current != label:
                result.false_hits += 1

        if len(result.samples) < sample_limit:
            result.samples.append(
                {"tx_id": tx.id, "before": previous, "after": current, "label": label}
            )

    return result
