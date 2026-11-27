"""冲突判定（AC6）。

判据只有一个，但必须写死：抢占率 = 被候选覆盖的旧规则命中笔数 / 候选实际改变的笔数。
超过阈值（默认 5%）就拒绝——因为这说明它在撕别人已经维护好的规则，
按上游 stop_processing 的执行顺序，这类覆盖往往还查不出来源。

恰好等于阈值时放行：线上样本量有抖动，卡死在边界会频繁误杀。
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class ConflictDecision:
    accepted: bool
    stolen_ratio: float
    stolen: int
    checked: int
    reason: str


def decide(result, threshold: float = 0.05) -> ConflictDecision:
    if result.matched == 0:
        return ConflictDecision(
            accepted=True,
            stolen_ratio=0.0,
            stolen=0,
            checked=0,
            reason="该规则在历史样本上无命中，无冲突风险",
        )

    ratio = result.stolen_hits / result.matched
    accepted = ratio <= threshold
    verdict = "通过" if accepted else "拒绝"
    reason = (
        f"抢占 {result.stolen_hits}/{result.matched} = {ratio:.1%}，"
        f"阈值 {threshold:.0%}，{verdict}"
    )
    if not accepted:
        reason += "：会盖掉用户已维护的分类"
    return ConflictDecision(
        accepted=accepted,
        stolen_ratio=ratio,
        stolen=result.stolen_hits,
        checked=result.matched,
        reason=reason,
    )
