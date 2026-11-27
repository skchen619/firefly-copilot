# 连真机：Firefly III 本地实例

> 目的：证明我们生成的规则 JSON 能被上游接受，并验证**本地引擎语义 = 上游语义**。

## 1. 起实例

```powershell
cd "F:\DeepSeek Harness\workspace\firefly-copilot"
docker compose -f docker-compose.firefly.yml up -d
```

镜像用 `fireflyiii/core:latest`。**不要用 `:version` 或具体版本号**——
在镜像加速器上这些 tag 会返回 `error from registry: denied`（实测 2026-11-27），
看起来像「这个项目没有 Docker 镜像」，其实是加速器没同步该 tag。

等 20–40 秒跑完迁移，浏览器开 <http://localhost:8080> 建管理员账号。

## 2. 建 API token

右上角人形图标 → **远程访问与令牌** → 创建新令牌（名字随便，如 `smoke`）。
token 只显示一次。

## 3. 写进 .env

```
FIREFLY_BASE_URL=http://localhost:8080
FIREFLY_TOKEN=粘过来的token
```

## 4. 跑冒烟

```powershell
python scripts/smoke_real.py
```

预期四步全 OK：

```
[1/4] OK 版本 6.7.12 / API 6.7.12
[2/4] OK 规则 id=7 title=[smoke] 海底捞 group=1
[3/4] 上游试运行返回：{"count": 10, ...}
[3/4] 本地引擎同批样本命中：10 笔
[4/4] OK 删除后快照与创建前一致
```

日志落在 `docs/smoke-<时间戳>.log`。

## 真机踩出来的三个坑（都已修，写在这里防止重复踩）

1. **环境代理劫持 localhost**
   Windows 注册表里有系统代理（本项目是 `127.0.0.1:65532`），httpx 默认会读它，
   于是 `http://localhost:8080` 被转给代理，代理返回 **502 空响应**——
   症状像「容器没起来」，实际服务好好的。
   修法：客户端对 loopback 地址自动 `trust_env=False`（`app/firefly/http_client.py`）。

2. **规则必须挂在 rule group 下**
   新实例没有任何 rule group，直接建规则会 422。
   修法：没有就自动建「AI 生成规则」组。

3. **`trigger` 是触发时机枚举，不是条件数组**
   上游 `/api/v1/rules` 的 `trigger` 字段取值为 `store-journal` / `update-journal` /
   `manual-activation`；条件数组叫 `triggers`，动作数组叫 `actions`。
   按文档直觉把条件塞进 `trigger` 会连吃 422「所选的 trigger 无效」。
   另外触发器取反的字段是 `prohibited`，不是 `negate`。

4. **`/rules/{id}/test` 是 GET，返回命中流水列表**（不是 POST、不是计数）。

## 语义对拍结果

导入 10 笔含「海底捞」的流水后：

- 上游 `/rules/{id}/test` 返回命中 10 笔
- 本地引擎对同一批样本命中 10 笔

两者一致，说明本地引擎（有序、strict、`prohibited`）与上游语义在这一档上对得上。
未覆盖：触发器级 `stop_processing`、其余 26 种动作。
