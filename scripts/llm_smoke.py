"""真模型冒烟：确认 key 能用、延迟多少、返回是不是合法 JSON。

用法：
    python scripts/llm_smoke.py

会读项目根下的 .env（不存在就读系统环境变量）。没有 key 时直接退出，
不会发请求——所以它同时也是"无 key 就降级"这条路径的现场验证。
"""
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import load_settings  # noqa: E402
from app.llm.client import LLMError, OpenAICompatibleClient  # noqa: E402


def load_env_file(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    if not path.exists():
        return env
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        env[key.strip()] = value.strip().strip('"').strip("'")
    return env


def main() -> int:
    env = {**os.environ, **load_env_file(ROOT / ".env")}
    settings = load_settings(env)
    print(f"base_url = {settings.llm_base_url}")
    print(f"model    = {settings.llm_model}")
    if not settings.has_llm:
        print("没有 DEEPSEEK_API_KEY：跳过真实调用（链路会走 deterministic 兜底）")
        return 0

    client = OpenAICompatibleClient(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        model=settings.llm_model,
    )
    system = (
        "你是记账分类助手。只输出 JSON，格式 {\"category\": \"<类目>\", \"reason\": \"<20字内>\"}。"
        "类目只能从这些里选：dining, groceries, health, housing, other, shopping, "
        "subscription, transport, travel, utilities。"
    )
    user = "流水描述：REWE SAGT DANKE 2718，金额 -43.20。归到哪一类？"

    started = time.time()
    try:
        out = client.chat_json(system=system, user=user)
    except LLMError as exc:
        print(f"调用失败：{exc}")
        return 1
    elapsed = time.time() - started

    print(f"耗时     = {elapsed:.2f}s")
    print(f"返回     = {json.dumps(out, ensure_ascii=False)}")
    if out.get("category") not in {
        "dining", "groceries", "health", "housing", "other",
        "shopping", "subscription", "transport", "travel", "utilities",
    }:
        print("注意：category 不在闭集里，说明闭集约束得靠服务端校验兜住")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
