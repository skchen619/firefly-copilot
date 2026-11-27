# 代码审查 · firefly-rule-copilot

审查者：独立 subagent（无实现上下文）｜复核：主 agent 逐条打开源码确认
日期：2026-11-27

## 结论

**通过（0 条 blocker 剩余）**。审查者报 1 条 blocker + 5 条 major + 6 条 minor，
复核后 **1 条不成立已排除**，其余全部修复；另有 2 条按"部分修复"处理并说明原因。

## 阻断项（已全部修复）

- [x] `app/draft/llm.py:89`、`app/eval/baselines.py:93` — 模型返回合法 JSON 但不是对象
      （数组 / 字符串 / null）时 `reply.get` 抛 AttributeError，打挂整条链路且不留拒绝记录。
      → `app/llm/client.py` 解析后强制 `isinstance(dict)`，否则转 `LLMError`；
      草稿层与基线层各加一层 `isinstance` 兜底。新增 4 个用例（`["shopping"]` / `"shopping"` / `null` / `3`）。

## 建议项（major，已修复）

- [x] `scripts/eval_run.py:131` — ② 行覆盖率恒 100%：分母从"成功预测反推"，失败会同时从分子分母消失。
      → `BaselineRun.attempted` 记录实际尝试的 id，分母改用尝试数；口径抽成 `metrics.row_metrics()`，
      CLI 与脚本共用一份实现（顺带消掉重复）。
- [x] `app/eval/metrics.py:13` — `bucket_accuracy` 用"桶内全部可判定"当分母，与报告口径
      "覆盖且可判定"不一致，真实数据下会系统性偏低。
      → 改为覆盖内分母，新增 `test_bucket_accuracy_uses_covered_denominator`。
- [x] `app/adopt.py:72` — `rule_to_payload` 不带 `rule_group_id`，真机必 422；且规则建成后
      任何一步失败都会留下无法回滚的孤儿规则。
      → 新增 `resolve_rule_group()`（协议补 `list_rule_groups` / `create_rule_group`，假实例同步实现），
      失败路径补偿 `delete_rule`，新增"记账失败必须删规则"用例。
- [x] `app/firefly/http_client.py:236` — 把所有 422 都当"重复"静默跳过，日期/账户非法会被吞。
      → 只认 duplicate / already exists / 已存在，其余重新抛出；422 两类分支各有用例。
- [x] `app/firefly/http_client.py:241` — 假实例快照含流水、HTTP 快照不含，且 smoke 在 before 快照之后才导入流水，
      "回滚后一致"掩盖了流水被改。
      → HTTP 快照纳入流水 id 摘要；smoke 把导入移到 before 之前，并断言两个快照相等。

## 建议项（minor，已修复）

- [x] `http_client.py:83` — 200 但响应非 JSON（代理回 HTML）时抛裸 JSONDecodeError → 收敛成 `FireflyError`，补用例。
- [x] 两个 HTTP 客户端都没有 `close()` → 加 `close()` 与上下文管理器，smoke 改用 `with`。
- [x] `scripts/smoke_real.py:110` — 对拍只打印不比较，导入失败被吞还退 0 → 导入失败直接非 0；
      上游命中数 ≠ 本地命中数时非 0。
- [x] `scripts/eval_run.py:146` — `next(...)` 线性扫表 O(n²) → 先建 `by_id` 字典。
- [x] `tests/test_http_client.py` — 补 add_transactions 两类 422、分页快照、200-非JSON 用例。

## 已排除

- `app/evaluate/dryrun.py:46`「候选永远按最后执行、与真实 order 不符」：**不成立**。
  `apply_rules` 在 dryrun 与 adopt 两条路径上都按 `(order, id)` 排序，
  候选的 order 与采纳后写入上游的 order 是同一个值，不存在"试运行一套、线上另一套"。
  唯一遗留是"AI 规则未必排在最后"这一设计意图未实现（草稿 order 从 1 开始，可能与既有规则并列），
  这会让候选被旧规则覆盖 → 试运行**偏保守**（少报命中），不会虚高。列为 backlog，不改口径。

## 部分修复（附原因）

- 「客户端无 close」：`HttpFirefly` 与 smoke 已改为上下文管理；`eval_run.py` / `llm_smoke.py`
  是一次性脚本，进程退出即释放，暂不加 `with`（低收益）。
- 「测试缺口」：补了 9 个用例，但 `adopt` 的"创建成功、快照失败"分支仍未直接测，
  目前由"记账失败"分支间接覆盖同一补偿路径。

## 口径变更（重要，已同步测试与文档）

审查引发了一次**统计口径修订**，不是为了让测试变绿：

- 旧：准确率分母 = 全部可判定样本，未覆盖按"错"算。
- 新：准确率分母 = **覆盖且可判定**样本。未覆盖进"覆盖率"，不进准确率。

理由：旧口径下"不敢出手"会被算成"分错"，与覆盖率指标互相干扰；新口径与报告里写的定义一致。
`tests/test_ambiguity.py` 里两条断言随之修订，修订原因写在用例注释里。

## 复跑

```
python -m unittest discover -s tests -t .
→ Ran 118 tests in 3.87s  OK

python scripts/smoke_real.py        # 真机 v6.7.12
→ [1/4] OK 6.7.12  [2/4] OK 导入  [3/4] 上游 10 笔 = 本地 10 笔  [4/4] 快照一致（含流水摘要）

python scripts/eval_run.py
→ ① 17.1%/100%  ② 100%/93.3%（尝试 30 笔，30 次调用）  ③ 80.8%/100%
```
