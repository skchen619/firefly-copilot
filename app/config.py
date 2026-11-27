"""运行时配置。

默认走 DeepSeek：OpenAI 兼容协议、国内直连不需要代理、价格低，
对"个人主力模型是 DeepSeek"的场景是最短路径。换 vLLM / Ollama 只需改 base_url。
"""
import os
from dataclasses import dataclass

DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-chat"


@dataclass(frozen=True)
class Settings:
    llm_base_url: str = DEFAULT_BASE_URL
    llm_model: str = DEFAULT_MODEL
    llm_api_key: str = ""

    @property
    def has_llm(self) -> bool:
        return bool(self.llm_api_key)


def load_settings(env: dict[str, str] | None = None) -> Settings:
    env = os.environ if env is None else env
    return Settings(
        llm_base_url=(env.get("DEEPSEEK_BASE_URL") or DEFAULT_BASE_URL).rstrip("/"),
        llm_model=env.get("DEEPSEEK_MODEL") or DEFAULT_MODEL,
        llm_api_key=env.get("DEEPSEEK_API_KEY") or "",
    )
