"""OpenAI 兼容的 JSON 客户端（DeepSeek / vLLM / Ollama 都走它）。

只做三件事：发请求、拿 content、解析 JSON。任何失败都收敛成 LLMError，
调用方据此决定"弃权"还是"降级到 deterministic"，不需要 try 一堆底层异常。
"""
import json

import httpx


class LLMError(RuntimeError):
    """模型调用失败：网络、鉴权、返回不是合法 JSON，统一成这一个异常。"""


class OpenAICompatibleClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = httpx.Client(
            base_url=self.base_url,
            timeout=timeout,
            transport=transport,
            headers=headers,
        )

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    def chat_json(self, system: str, user: str) -> dict:
        if not self.available:
            raise LLMError("未配置 API key，跳过模型调用")
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0,
            "response_format": {"type": "json_object"},
        }
        try:
            resp = self._client.post("/chat/completions", json=payload)
        except httpx.HTTPError as exc:
            raise LLMError(f"请求失败: {type(exc).__name__}: {exc}") from exc

        if resp.status_code != 200:
            raise LLMError(f"HTTP {resp.status_code}: {resp.text[:200]}")

        try:
            content = resp.json()["choices"][0]["message"]["content"]
        except (KeyError, IndexError, ValueError) as exc:
            raise LLMError(f"响应结构异常: {resp.text[:200]}") from exc

        try:
            parsed = json.loads(content)
        except json.JSONDecodeError as exc:
            raise LLMError(f"模型返回不是合法 JSON: {content[:120]}") from exc

        # 合法 JSON 也可能是数组/字符串/null：调用方都按 dict 用，必须在这里挡住
        if not isinstance(parsed, dict):
            raise LLMError(
                f"模型返回的 JSON 不是对象（{type(parsed).__name__}），无法当结构化结果用: "
                f"{str(parsed)[:120]}"
            )
        return parsed
