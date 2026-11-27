"""真机客户端：firefly-iii /api/v1。

只实现冒烟与规则链路真正用到的端点，字段名照上游文档。
任何失败都收敛成 FireflyError 并带上诊断信息（哪个方法、哪个路径、返回片段），
因为真机调试时最有价值的不是堆栈，而是"哪个端点、什么状态码、响应说了什么"。
"""
import hashlib
import ipaddress
import json
from typing import Sequence
from urllib.parse import urlparse

import httpx

from app.corpus.schema import Tx


def _is_loopback(host: str) -> bool:
    if not host:
        return False
    if host in ("localhost", "localhost.localdomain"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class FireflyError(RuntimeError):
    """上游调用失败。"""


class HttpFirefly:
    def __init__(
        self,
        base_url: str,
        token: str,
        transport=None,
        timeout: float = 20.0,
        trust_env: bool | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        host = urlparse(self.base_url).hostname or ""

        # 关键：本地实例必须绕开环境代理。
        # Windows 上 httpx 会从注册表读到系统代理（本项目实测 127.0.0.1:65532），
        # 于是 http://localhost:8080 被转发给代理，代理回 502——看起来像"服务没起"。
        if trust_env is None:
            trust_env = not _is_loopback(host)
        self.trust_env = trust_env

        self._account_cache: dict[str, str] = {}
        self._client = httpx.Client(
            base_url=self.base_url,
            timeout=timeout,
            transport=transport,
            trust_env=trust_env,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
        )

    # ---------------- 基础请求 ----------------

    def _request(self, method: str, path: str, **kwargs):
        try:
            resp = self._client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise FireflyError(f"请求失败 {method} {path}: {type(exc).__name__}: {exc}") from exc

        if resp.status_code == 401:
            # 不打响应体：鉴权失败的响应里常带凭据相关回显，日志会外泄
            raise FireflyError(
                f"401 未授权 {method} {path}：检查 .env 里的 FIREFLY_TOKEN 是否有效、是否过期"
            )
        if resp.status_code >= 400:
            raise FireflyError(f"HTTP {resp.status_code} {method} {path}: {resp.text[:300]}")
        if resp.status_code == 204 or not resp.content:
            return {}
        try:
            return resp.json()
        except ValueError as exc:  # 代理/网关可能回 HTML，也可能回空壳
            raise FireflyError(
                f"HTTP {resp.status_code} {method} {path}: 响应不是 JSON: {resp.text[:200]}"
            ) from exc

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "HttpFirefly":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    # ---------------- FireflyClient ----------------

    def about(self) -> dict:
        return self._request("GET", "/api/v1/about")["data"]

    def list_rule_groups(self) -> list[dict]:
        payload = self._request("GET", "/api/v1/rule-groups", params={"limit": 50})
        return [
            {"id": str(item["id"]), **item.get("attributes", {})}
            for item in payload.get("data", [])
        ]

    def create_rule_group(self, title: str, description: str = "") -> dict:
        body = self._request(
            "POST",
            "/api/v1/rule-groups",
            json={"title": title, "description": description, "active": True},
        )
        item = body["data"]
        return {"id": str(item["id"]), **item.get("attributes", {})}

    def delete_rule_group(self, group_id: str) -> None:
        self._request("DELETE", f"/api/v1/rule-groups/{group_id}")

    def list_categories(self) -> list[str]:
        payload = self._request("GET", "/api/v1/categories", params={"limit": 100})
        return [item["attributes"]["name"] for item in payload["data"]]

    def list_rules(self) -> list[dict]:
        payload = self._request("GET", "/api/v1/rules", params={"limit": 100})
        return [
            {"id": str(item["id"]), **item.get("attributes", {})}
            for item in payload["data"]
        ]

    def create_rule(self, payload: dict) -> dict:
        body = self._request("POST", "/api/v1/rules", json=payload)
        item = body["data"]
        return {"id": str(item["id"]), **item.get("attributes", {})}

    def delete_rule(self, rule_id: str) -> None:
        self._request("DELETE", f"/api/v1/rules/{rule_id}")

    def delete_transactions(self, tx_ids: Sequence[str]) -> int:
        """删掉冒烟导入的流水，尽量让账本回到原样（按 journal id 删）。"""
        removed = 0
        for tx_id in tx_ids:
            try:
                self._request("DELETE", f"/api/v1/transactions/{tx_id}")
                removed += 1
            except FireflyError:
                continue
        return removed

    def test_rule(self, rule_id: str, tx_ids: Sequence[str] | None = None) -> dict:
        """上游这个端点是 GET，返回的是**命中的流水列表**（不是计数）。"""
        params: list[tuple[str, str]] = [("limit", "1000")]
        if tx_ids:
            params += [("transactions[]", str(t)) for t in tx_ids]
        payload = self._request("GET", f"/api/v1/rules/{rule_id}/test", params=params)
        items = payload.get("data", [])
        return {"count": len(items), "ids": [str(item.get("id")) for item in items]}

    def list_transactions(self) -> list[Tx]:
        txs: list[Tx] = []
        page = 1
        while True:
            payload = self._request(
                "GET", "/api/v1/transactions", params={"limit": 100, "page": page}
            )
            rows = payload.get("data", [])
            if not rows:
                break
            for row in rows:
                attrs = row.get("attributes", {})
                for split in attrs.get("transactions", []):
                    txs.append(
                        Tx(
                            id=str(split.get("transaction_journal_id") or split.get("id")),
                            date=str(split.get("date", ""))[:10],
                            description=split.get("description", ""),
                            amount=str(split.get("amount", "0")),
                            account=str(
                                (split.get("source_name") or split.get("destination_name") or "")
                            ),
                            kind=split.get("type", "withdrawal"),
                            group_id=str(attrs.get("group_title") or "") or None,
                        )
                    )
            meta = payload.get("meta", {}).get("pagination", {})
            if page >= int(meta.get("total_pages", page)):
                break
            page += 1
        return txs

    def _account_id(self, kind: str, auto_create: bool = True) -> str:
        if kind in self._account_cache:
            return self._account_cache[kind]

        def find() -> str | None:
            payload = self._request(
                "GET", "/api/v1/accounts", params={"limit": 100, "type": kind}
            )
            for item in payload.get("data", []):
                attrs = item.get("attributes", {})
                if attrs.get("account_type") == kind:
                    return str(item["id"])
            return None

        found = find()
        if found:
            self._account_cache[kind] = found
            return found
        if not auto_create:
            raise FireflyError(f"实例里没有 {kind} 类型账户")

        name = f"自动{kind}"
        body = {"name": name, "type": kind}
        if kind == "asset":
            body["account_role"] = "defaultAsset"
        try:
            created = self._request("POST", "/api/v1/accounts", json=body)
            new_id = str(created["data"]["id"])
        except FireflyError:
            # 名字已被占用但列表没查到时，按名字再找一次
            payload = self._request(
                "GET", "/api/v1/accounts", params={"limit": 100, "type": kind}
            )
            for item in payload.get("data", []):
                if item.get("attributes", {}).get("name") == name:
                    new_id = str(item["id"])
                    break
            else:
                raise
        self._account_cache[kind] = new_id
        return new_id

    def create_transactions(self, txs: Sequence[Tx], *, dedupe: bool = False) -> list[str]:
        """强制导入（默认不做重复校验），返回**新建的 group id** 便于精确清理。

        冒烟必须用这个：Firefly 的重复检测会记住被删过的内容，
        用 add_transactions 重跑会一直判 "Duplicate of transaction #N"，永远导不进去。
        """
        source = self._account_id("asset")
        destination = self._account_id("expense")
        created: list[str] = []
        for tx in txs:
            payload = {
                "error_if_duplicate_hash": dedupe,
                "apply_rules": False,
                "transactions": [
                    {
                        "type": "withdrawal",
                        "date": tx.date,
                        "amount": tx.amount.lstrip("-"),
                        "description": tx.description,
                        "source_id": source,
                        "destination_id": destination,
                    }
                ],
            }
            body = self._request("POST", "/api/v1/transactions", json=payload)
            created.append(str(body["data"]["id"]))
        return created

    def add_transactions(self, txs: Sequence[Tx]) -> int:
        """把流水写成 withdrawal（source=资产账户, destination=支出账户）。"""
        source = self._account_id("asset")
        destination = self._account_id("expense")
        added = 0
        for tx in txs:
            amount = tx.amount.lstrip("-")
            payload = {
                "error_if_duplicate_hash": True,
                "apply_rules": False,
                "transactions": [
                    {
                        "type": "withdrawal",
                        "date": tx.date,
                        "amount": amount,
                        "description": tx.description,
                        "source_id": source,
                        "destination_id": destination,
                    }
                ],
            }
            try:
                self._request("POST", "/api/v1/transactions", json=payload)
                added += 1
            except FireflyError as exc:
                text = str(exc).lower()
                # 只有"重复"才跳过；日期非法、账户失效等 422 必须抛出来，
                # 否则导入会静默丢单，日志还显示得一切正常。
                if "duplicate" in text or "already exists" in text or "已存在" in text:
                    continue
                raise
        return added

    def snapshot(self) -> str:
        """规则 + 分类 + 流水摘要（口径必须与假实例一致）。

        流水也要进来：否则"回滚后与采纳前一致"会掩盖期间流水被改动的事实。
        """
        transactions = sorted(tx.id for tx in self.list_transactions())
        state = {
            "rules": self.list_rules(),
            "categories": self.list_categories(),
            "transactions": transactions,
        }
        payload = json.dumps(
            state, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()
