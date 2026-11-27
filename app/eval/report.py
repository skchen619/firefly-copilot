"""评测报告（Markdown）。

报告是给两类人看的：自己和面试官。所以它必须包含三样东西——
口径定义（否则数字没法复现）、三行对比（否则看不出增量）、
局限声明（否则就是在吹牛）。
"""
from datetime import datetime


def _pct(value) -> str:
    if value is None:
        return "—"
    return f"{value * 100:.1f}%"


def _num(value) -> str:
    return "—" if value is None else str(value)


def build_report(*, title, rows, buckets, caveats, meta) -> str:
    lines: list[str] = []
    lines.append(f"# {title}")
    lines.append("")
    lines.append(f"生成时间：{datetime.now().astimezone().isoformat(timespec='seconds')}")
    for key, value in (meta or {}).items():
        lines.append(f"- {key}：{value}")
    lines.append("")

    lines.append("## 口径定义")
    lines.append("")
    lines.append("| 指标 | 定义 |")
    lines.append("| --- | --- |")
    lines.append("| 覆盖率 | 被自动分类的笔数 ÷ **本次评测样本数**（含歧义样本） |")
    lines.append("| 覆盖内准确率 | 覆盖且分对的笔数 ÷ 覆盖且可判定的笔数（undecidable 不计） |")
    lines.append("| 模型调用 | 为完成该方案实际发起的模型请求数 |")
    lines.append("")

    lines.append("## 三行对比")
    lines.append("")
    lines.append("| 方案 | 覆盖率 | 覆盖内准确率 | 评测样本 | 模型调用 |")
    lines.append("| --- | --- | --- | --- | --- |")
    for row in rows:
        lines.append(
            f"| {row['name']} | {_pct(row['coverage'])} | {_pct(row['accuracy'])} "
            f"| {row.get('sample', row.get('n'))} | {row.get('calls', 0)} |"
        )
    lines.append("")

    lines.append("## 分桶")
    lines.append("")
    lines.append("| 分桶 | n | 正确 | 准确率 |")
    lines.append("| --- | --- | --- | --- |")
    for name, stats in (buckets or {}).items():
        lines.append(
            f"| {name} | {_num(stats.get('n'))} | {_num(stats.get('correct'))} "
            f"| {_pct(stats.get('accuracy'))} |"
        )
    lines.append("")

    lines.append("## 局限与诚实声明")
    lines.append("")
    for caveat in caveats or []:
        lines.append(f"- {caveat}")
    lines.append("")
    return "\n".join(lines)


def write_report(path: str, text: str) -> str:
    import os

    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return path
