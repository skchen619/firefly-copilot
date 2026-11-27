# firefly-copilot

![check](https://github.com/skchen619/firefly-copilot/actions/workflows/check.yml/badge.svg)
![MIT](https://img.shields.io/badge/license-MIT-blue)

给开源记账系统 [Firefly III](https://github.com/firefly-iii/firefly-iii)（25.3k★, AGPL-3.0）做的**规则合著**工具：
从历史流水里学出可复用的分类规则，先在账本上试运行给出「新增命中 / 抢占旧规则 / 误伤」三个数，
人审核后写入实例，并且可以一键撤销。**不改上游一行代码**，只走 `/api/v1`。

## 为什么做这个

Firefly III 的自动分类只有规则引擎：想省事就得自己写规则。而规则的门槛并不低——
描述怎么匹配、`stop_processing` 什么顺序生效、30 多个动作选哪个；更麻烦的是规则之间存在隐式覆盖关系，
写多了会互相抢命中，越维护越乱。上游 README 明确写着 "No AI, no cloud"。

已有的第三方方案几乎都是**逐笔打标签**（社区最大的那个 220★ 且已 archived），
标签是一次性的，下次同类交易还得再问一遍。本工具把 AI 用在"写规则"这一步，让一次审核覆盖一整类交易。

## 它能做什么

- **规则草稿**：按商户聚类历史已标注交易，产出"描述含 X → 设为分类 Y"的规则，附覆盖商户、预计命中数、理由
- **试运行**：在历史样本上实跑，给出 `new_hits`（新增命中）、`stolen_hits`（抢占旧规则）、`false_hits`（误伤）、`unverified`（标注不可判定）
- **冲突判定**：抢占率超过 5% 直接拒绝，避免 AI 悄悄覆盖人工维护的规则
- **采纳与回滚**：写入实例前后各取一次快照，回滚必须与采纳前**逐字节一致**
- **可评测**：内置三行基线对比（既有规则 / 纯逐笔 LLM / 本方案）与分桶报告

## 快速开始

离线跑通全链路（不需要网络、不需要模型、不需要 Docker）：

```bash
python -m app.cli smoke --workdir data/smoke_demo --size 400
```

依次完成：生成合成语料与独立标注 → 从训练集出草稿 → 试运行 + 冲突判定 → 出评测报告。
产物在 `workdir` 下的 `corpus/`、`run/`、`report.md`。

单步执行：

```bash
python -m app.cli gen-corpus --out data/corpus --seed 7 --size 1200
python -m app.cli draft      --corpus data/corpus --out data/run
python -m app.cli dryrun     --corpus data/corpus --run data/run
python -m app.cli eval       --corpus data/corpus --report data/reports/eval-cli.md
```

带真实模型（DeepSeek，OpenAI 兼容）出对比报告：

```bash
# .env 中配置 DEEPSEEK_API_KEY
python scripts/eval_run.py
```

连真实 Firefly 实例：见 [`docs/real-instance.md`](docs/real-instance.md)。

## 架构

```
              ┌──────────── 语料层（离线） ────────────┐
银行流水 ──► 生成器 ──► corpus.jsonl        ┌─ draft ─► 规则草稿
              └─ 独立标注器 ─► labels.jsonl ─┘            │
                                                        ▼
既有规则 ─────────────────────────────► 本地引擎 ──► dryrun 三数 ──► 冲突判定
                                                        │              │
                                                        ▼              ▼
                                                  快照比对 ◄──── 采纳 / 回滚
                                                        │
                                             FireflyClient（同一契约两个实现）
                                                   ├── 假实例（JSON 文件，离线）
                                                   └── 真机（/api/v1，Bearer）
```

## 设计取舍

| 决策 | 理由 |
|---|---|
| AI 输出"规则"而不是"标签" | 一次审核覆盖一类交易，标签只救当笔 |
| 模型只处理**混合簇** | 同商户同分类的纯簇由确定性路径产出，零调用；干净语料上模型调用次数为 0 |
| 试运行先行，数字可复核 | 规则的真实效果不靠猜；每条草稿附采样明细 |
| 回滚逐字节比对 | 回滚是唯一退路，"大概恢复"等于没有 |
| 模型输出按不可信输入处理 | 类目越界、非 JSON、非对象、低置信度一律拒绝并记因 |
| 按日期切 train/test | 规则只从训练集学；否则就是背答案（这一点在开发中被实测打脸过一次） |
| 不引入向量库 | 商户归一化 + 聚类已够；少一个服务、少一处可被追问的复杂度 |

## 评测

基线 = 既有规则引擎；语料 1,200 笔、42 个商户，按日期切 899/385。

| 方案 | 覆盖率 | 覆盖内准确率 | 评测样本 | 模型调用 |
|---|---|---|---|---|
| ① 既有规则引擎 | 17.1% | 100.0% | 385 | 0 |
| ② 纯逐笔 LLM（抽样 30 笔） | 100.0% | 93.3% | 30 | 30 |
| ③ 本方案（既有 + AI 草稿） | 80.8% | 100.0% | 385 | 0 |

口径：覆盖率 = 被自动分类笔数 ÷ 本次评测样本数；覆盖内准确率 = 覆盖且分对 ÷ 覆盖且可判定
（`undecidable` 不计入）。歧义样本（约 19%）只报数量，不算准确率。

**读这组数字前必须知道**：语料是合成的，且其中"商户词 → 类目"是 1:1 确定的，
所以规则类方案的准确率天花板天然是 100%，该指标在这份语料上**没有区分度**；
真正有信息量的是覆盖率、误伤与模型调用次数。完整口径与局限见 `data/reports/` 下的报告。

## 已知局限

1. **合成语料**：不是真实流水，所有指标只代表该语料上的表现。
2. **归一化会裂簇**：`AMZN` 与 `AMAZON` 会被算成两个商户（44 簇 vs 42 商户），
   真实场景要靠用户反馈的别名表来修，而不是继续堆正则。
3. **只实现 4 种触发器 / 4 种动作**（description / amount_less / amount_more / account_is；
   set_category / add_tag / set_description / set_budget），上游其余 26 种动作未支持。
4. **触发器级 `stop_processing` 未单独建模**：无副作用求值下与短路等价。
5. **真机冒烟只覆盖规则链路**，不覆盖流水导入的完整语义（只写 withdrawal）。

## 安全

- `.env` 存放真实凭据，已被 `.gitignore` 排除；分享或打包目录前请先删除或轮换。
- 冒烟脚本默认**只连本机**（loopback），连远端实例需要显式 `--allow-remote`——它会往账本写流水。
  脚本退出时删除自己导入的流水，并把最终快照与**导入前**比对。
- compose 只把 8080 绑到 `127.0.0.1`；无反向代理时不设 `TRUSTED_PROXIES`。
- `docs/smoke-*.log` 可能包含上游错误响应片段，不要外传。

## 目录

```
app/
├── corpus/      合成语料、独立标注器、按日期切分
├── normalize.py 商户归一化（剥银行噪声，不背品牌字典）
├── rules/       本地规则引擎 + 上游 JSON 编译
├── draft/       确定性草稿 + LLM 草稿（混合簇才调模型）
├── evaluate/    试运行三数、冲突阈值
├── adopt.py     采纳 / 回滚与失败补偿
├── eval/        指标口径、基线、报告
├── firefly/     上游契约：假实例 + 真机客户端
└── cli.py       命令行入口
scripts/         eval_run.py（真模型评测）、smoke_real.py（真机冒烟）
tests/           121 个用例（标准库 unittest）
docs/            真机接入记录
```

## 开发

```powershell
# 一条命令：单元测试 + 覆盖率 + 真机冒烟
check.cmd
# 离线模式
check.cmd -SkipSmoke
```

覆盖率用标准库 `trace` 统计（不依赖第三方包），当前 app/ 为 100%。

## 上游与许可

上游 Firefly III 使用 AGPL-3.0，且作者明确不做 AI。本项目**旁挂**运行、只通过 REST 交互，
不修改上游代码、不向上游提交 PR。若要修改上游代码，需要先确认分发方式是否符合 AGPL。
