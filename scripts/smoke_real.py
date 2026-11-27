"""真机冒烟：证明规则 JSON 能被上游接受、上游语义与本地一致，且不污染账本。

安全约束（见 .devflow/reviews/2026-11-27-security.md）：
- 默认只允许连 loopback；要连远端实例必须显式 `--allow-remote`；
- 导入的流水会记录 id，退出时（含失败/中断）尝试删除；
- 最终快照与**导入前**比较，而不是与导入后比较。

四步：
1. 鉴权（GET /api/v1/about）
2. 记录导入前快照 → 导入几笔能命中候选规则的流水
3. 建规则 + 用上游 /rules/{id}/test 与本地引擎对拍命中数
4. 删规则、删导入的流水，快照必须回到导入前
"""
import json
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.corpus.annotator import annotate  # noqa: E402
from app.corpus.generator import CorpusConfig, generate_corpus  # noqa: E402
from app.corpus.split import split_by_date  # noqa: E402
from app.draft.deterministic import draft_rules  # noqa: E402
from app.firefly.http_client import FireflyError, HttpFirefly  # noqa: E402
from app.rules.compile import rule_to_payload  # noqa: E402
from app.rules.engine import apply_rules  # noqa: E402


def load_env(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    if not path.exists():
        return env
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            env[key.strip()] = value.strip().strip('"').strip("'")
    return env


def is_loopback(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host in ("localhost", "127.0.0.1", "::1", "[::1]")


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    allow_remote = "--allow-remote" in argv

    env = load_env(ROOT / ".env")
    base_url = env.get("FIREFLY_BASE_URL", "")
    token = env.get("FIREFLY_TOKEN", "")
    log: list[str] = []

    def say(message: str) -> None:
        print(message)
        log.append(message)

    if not base_url or not token:
        say("缺少 FIREFLY_BASE_URL / FIREFLY_TOKEN：先把 compose 起起来并建 token，写进 .env")
        return 2

    # 防呆最重要的一条：冒烟会写入流水，绝不默认打到远端真实账本
    if not is_loopback(base_url) and not allow_remote:
        say(f"拒绝执行：{base_url} 不是本机地址。冒烟会写入流水，远端实例请显式加 --allow-remote")
        return 2
    say(f"base_url = {base_url}")

    imported_ids: list[str] = []
    created_rule_id: str | None = None
    before_import: str | None = None

    with HttpFirefly(base_url=base_url, token=token) as client:
        try:
            # 1) 鉴权
            try:
                info = client.about()
            except FireflyError as exc:
                say(f"[1/4] 鉴权失败：{exc}")
                return 1
            say(f"[1/4] OK 版本 {info.get('version')} / API {info.get('api_version')}")

            # 2) 导入前快照 → 导入
            before_import = client.snapshot()
            txs = generate_corpus(CorpusConfig(seed=7, size=400))
            labels = {la.tx_id: la.category for la in annotate(txs)}
            train, _test = split_by_date(txs, ratio=0.7)
            train_labels = {t.id: labels[t.id] for t in train}
            drafts = draft_rules(train, train_labels, min_support=3)
            if not drafts:
                say("没有生成任何草稿，语料可能太小")
                return 1
            draft = drafts[0]

            sample = [t for t in txs if draft.merchant_keys[0] in t.description.lower()][:10]
            if not sample:
                sample = txs[:10]
            try:
                imported_ids = client.create_transactions(sample, dedupe=False)
                imported = len(imported_ids)
            except FireflyError as exc:
                say(f"[2/4] 导入流水失败：{exc}")
                return 1
            say(f"[2/4] OK 导入 {imported} 笔（退出时会删除）")

            # 3) 建规则 + 对拍
            payload = rule_to_payload(draft.rule, title=f"[smoke] {draft.merchant_keys[0]}")
            groups = client.list_rule_groups()
            payload["rule_group_id"] = (
                groups[0]["id"] if groups
                else client.create_rule_group("AI 生成规则", "firefly-copilot 自动创建")["id"]
            )
            try:
                created = client.create_rule(payload)
                created_rule_id = str(created["id"])
            except FireflyError as exc:
                say(f"[3/4] 创建规则失败：{exc}")
                say("字段名/枚举值和上游不一致时会出现这个错，对照 /api/v1/rules 的 schema 改 compile.py")
                return 1
            say(f"[3/4] OK 规则 id={created_rule_id} title={payload['title']}")

            try:
                upstream = client.test_rule(created_rule_id, [t.id for t in sample])
                local_hits = sum(
                    1 for state in apply_rules(sample, [draft.rule]).values() if state["category"]
                )
            except FireflyError as exc:
                say(f"[3/4] 上游试运行失败：{exc}")
                return 1

            say(f"[3/4] 上游试运行命中 {upstream['count']} 笔，本地引擎 {local_hits} 笔")
            if upstream["count"] != local_hits:
                say(f"[3/4] 语义不一致：上游 {upstream['count']} != 本地 {local_hits}")
                return 1

            # 4) 清理并校验回到导入前
            client.delete_rule(created_rule_id)
            created_rule_id = None
            removed = client.delete_transactions(imported_ids)
            imported_ids = []
            say(f"[4/4] 已删除规则与 {removed} 笔导入流水")

            restored = client.snapshot()
            if restored != before_import:
                say(f"[4/4] 快照不一致：{restored[:12]} != {before_import[:12]}")
                say("可能账本里原本就有同 id 的流水，或删除被拒绝；需人工核对")
                return 1
            say("[4/4] OK 快照回到导入前（含流水摘要）")
        finally:
            # 中断/异常时也要尽量不留残渣
            if created_rule_id:
                try:
                    client.delete_rule(created_rule_id)
                except FireflyError:
                    say(f"清理失败：规则 {created_rule_id} 仍在实例里，请手动删除")
            if imported_ids:
                try:
                    removed = client.delete_transactions(imported_ids)
                    if removed:
                        say(f"清理：已删除 {removed} 笔导入流水")
                except FireflyError:
                    say(f"清理失败：{len(imported_ids)} 笔流水仍在实例里")

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = ROOT / "docs" / f"smoke-{stamp}.log"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(log) + "\n", encoding="utf-8")
    say(f"日志已写入 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
