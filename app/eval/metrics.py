"""评测指标。

口径写死在这里，报告里照抄——"覆盖率"与"准确率"的分母不同，
不写清楚就等着被追问。

- coverage：分母是**全部**样本（含歧义），回答"有多少笔被自动处理了"。
- accuracy / bucket_accuracy / row_metrics：分母是**覆盖且可判定**的样本，
  回答"它出手的时候有多准"。未覆盖不计入分母，也不计为错误——
  否则方案会因为"不敢出手"而被倒扣分，两个口径就混了。
"""


def accuracy(labels: dict[str, str], predictions: dict[str, str]) -> dict:
    """覆盖内的准确率：只统计既被预测、标签又可判定的样本。"""
    covered = {
        tx_id: cat
        for tx_id, cat in labels.items()
        if cat != "undecidable" and tx_id in predictions
    }
    correct = sum(1 for tx_id, cat in covered.items() if predictions[tx_id] == cat)
    n = len(covered)
    return {
        "accuracy": (correct / n) if n else 0.0,
        "n": n,
        "correct": correct,
        "excluded": len(labels) - len(covered),
    }


def coverage(predictions: dict[str, str], total: int) -> dict:
    covered = len(predictions)
    return {
        "covered": covered,
        "total": total,
        "coverage": (covered / total) if total else 0.0,
    }


def bucket_accuracy(labels: dict[str, str], predictions: dict[str, str]) -> dict:
    return accuracy(labels, predictions)


def row_metrics(predictions: dict[str, str], labels: dict[str, str], total: int) -> dict:
    """报告表格一行所需的全部数字，口径与报告里的定义一一对应。

    total 是该方案**本次评测的样本数**（不是预测数）：
    覆盖率 = 覆盖笔数 / total；准确率 = 覆盖且分对 / 覆盖且可判定。
    """
    covered_ids = [tx_id for tx_id in predictions if tx_id in labels]
    covered_decidable = {
        tx_id: labels[tx_id]
        for tx_id in covered_ids
        if labels.get(tx_id) not in (None, "undecidable")
    }
    correct = sum(1 for tx_id, cat in covered_decidable.items() if predictions[tx_id] == cat)
    return {
        "coverage": (len(covered_ids) / total) if total else 0.0,
        "accuracy": (correct / len(covered_decidable)) if covered_decidable else None,
        "covered": len(covered_ids),
        "n": len(covered_decidable),
        "correct": correct,
        "sample": len(labels),
    }
