"""合成语料生成器（AC1 / AC2）。

设计约束：
- 同一 seed 必须产出逐字节一致的结果；
- 生成器**只产生流水**，元素是银行流水里真实存在的东西（描述、金额、账户）；
- 生成器不产生分类标签，标签由 app/corpus/annotator.py 独立给出。

为了让"规则"这件事有东西可学，描述里必须带真实银行的噪声：大小写混排、
编号后缀、POS/DEBIT 前缀、多语言品牌名、无信息量的通用描述。
"""
import hashlib
import json
import os
import random
from dataclasses import dataclass
from datetime import date, timedelta

from app.corpus.schema import Tx

# (品牌名, 类目, 描述模板) —— 类目只给 annotator 参考，不写进 Tx
MERCHANTS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("REWE", "groceries", ("{b}", "POS {b}", "{b} SAGT DANKE", "{b} {city}")),
    ("EDEKA", "groceries", ("{b}", "POS {b}", "{b} {city}")),
    ("ALDI", "groceries", ("{b}", "POS {b}", "{b} SAGT DANKE")),
    ("LIDL", "groceries", ("{b}", "POS {b}", "{b} {city}")),
    ("美团买菜", "groceries", ("{b}", "支付宝-{b}", "{b} 消费")),
    ("盒马鲜生", "groceries", ("{b}", "支付宝-{b}")),
    ("星巴克", "dining", ("{b}", "POS {b}", "{b} {city}")),
    ("麦当劳", "dining", ("{b}", "POS {b}", "{b} 消费")),
    ("肯德基", "dining", ("{b}", "POS {b}")),
    ("海底捞", "dining", ("{b}", "支付宝-{b}", "{b} 消费")),
    ("美团外卖", "dining", ("{b}", "支付宝-{b}", "{b} 消费")),
    ("饿了么", "dining", ("{b}", "支付宝-{b}")),
    ("Blue Bottle", "dining", ("{b}", "POS {b}")),
    ("Shell", "transport", ("{b}", "POS {b} {city}", "{b} FUEL")),
    ("Aral", "transport", ("{b}", "POS {b}")),
    ("中国石化", "transport", ("{b}", "POS {b}", "{b} 加油")),
    ("滴滴出行", "transport", ("{b}", "支付宝-{b}", "{b} 消费")),
    ("Uber", "transport", ("{b}", "POS {b} {city}")),
    ("地铁通", "transport", ("{b}", "{b} 充值")),
    ("Netflix", "subscription", ("{b}", "{b} MONATLICH", "PAYPAL *{b}")),
    ("Spotify", "subscription", ("{b}", "{b} ABO")),
    ("iCloud", "subscription", ("{b}", "APPLE.COM/{b}")),
    ("爱奇艺", "subscription", ("{b}", "支付宝-{b}", "{b} 会员")),
    ("腾讯视频", "subscription", ("{b}", "微信-{b}")),
    ("Vonovia", "housing", ("{b}", "{b} MIETE", "SEPA {b}")),
    ("房东转账", "housing", ("{b}", "{b} 房租", "转账-{b}")),
    ("国家电网", "utilities", ("{b}", "{b} 电费")),
    ("水务公司", "utilities", ("{b}", "{b} 水费")),
    ("中国移动", "utilities", ("{b}", "支付宝-{b}", "{b} 话费")),
    ("Amazon", "shopping", ("{b}", "AMZN Mktp {city}", "{b} MARKETPLACE")),
    ("京东", "shopping", ("{b}", "支付宝-{b}", "{b} 商城")),
    ("淘宝", "shopping", ("{b}", "支付宝-{b}")),
    ("优衣库", "shopping", ("{b}", "POS {b}", "{b} {city}")),
    ("药店", "health", ("{b}", "POS {b}", "{b} 药品")),
    ("仁济医院", "health", ("{b}", "{b} 门诊")),
    ("携程", "travel", ("{b}", "支付宝-{b}", "{b} 机票")),
    ("Booking.com", "travel", ("{b}", "{b} HOTEL {city}")),
    ("Lufthansa", "travel", ("{b}", "{b} FLUG", "POS {b}")),
    ("健身房", "other", ("{b}", "{b} 月费")),
    ("电影院", "other", ("{b}", "POS {b}", "{b} 影票")),
    ("宠物医院", "other", ("{b}", "{b} 诊疗")),
    ("学而思", "other", ("{b}", "支付宝-{b}")),
)

CITIES = ("BERLIN", "MUNICH", "HAMBURG", "上海", "北京")
PREFIXES = ("", "", "POS ", "DEBIT ", "CARD ", "支付宝-", "微信-")
ACCOUNTS = ("assets:giro", "assets:creditcard", "assets:alipay")
BASE_DATE = "2025-06-01"
SPAN_DAYS = 540

# 这些是"银行给的无信息量描述"，歧义注入阶段（T3）会大量使用
GENERIC_DESCRIPTIONS = (
    "POS 消费",
    "CARD PAYMENT",
    "支付宝-消费",
    "SEPA LASTSCHRIFT",
)


@dataclass(frozen=True)
class CorpusConfig:
    seed: int = 7
    size: int = 1200
    # 歧义样本占比：银行流水里"POS 消费"这类无信息描述很常见（AC3）
    generic_ratio: float = 0.18


def merchant_catalog(cfg: CorpusConfig) -> list[str]:
    """生成器词汇表里的商户品牌名。只用于语料统计，不参与规则与评测。"""
    return sorted({brand for brand, _, _ in MERCHANTS})


def _noisy_description(rng: random.Random, template: str, brand: str) -> str:
    text = template.format(b=brand, city=rng.choice(CITIES))
    if rng.random() < 0.65:
        text = f"{text} {rng.randrange(1000, 9999)}"
    if rng.random() < 0.12:
        text = rng.choice(PREFIXES) + text
    style = rng.random()
    if style < 0.45:
        return text.upper()
    if style < 0.55:
        return text.lower()
    return text


def _amount(rng: random.Random, kind: str) -> str:
    if kind == "deposit":
        value = rng.choice((rng.uniform(5, 400), rng.uniform(800, 3500)))
        return f"{value:.2f}"
    if kind == "transfer":
        return f"-{rng.uniform(50, 2000):.2f}"
    return f"-{rng.uniform(2, 600):.2f}"


def _date(rng: random.Random) -> str:
    base = date.fromisoformat(BASE_DATE) + timedelta(days=rng.randrange(SPAN_DAYS))
    return base.isoformat()


def generate_corpus(cfg: CorpusConfig) -> list[Tx]:
    rng = random.Random(cfg.seed)
    txs: list[Tx] = []
    for i in range(cfg.size):
        if rng.random() < cfg.generic_ratio:
            description = rng.choice(GENERIC_DESCRIPTIONS)
            merchant = None
        else:
            merchant = rng.choice(MERCHANTS)
            brand, _category, templates = merchant
            description = _noisy_description(rng, rng.choice(templates), brand)

        roll = rng.random()
        if roll < 0.05:
            kind = "transfer"
        elif roll < 0.12:
            kind = "deposit"
        else:
            kind = "withdrawal"

        date = _date(rng)
        account = rng.choice(ACCOUNTS)

        if kind == "withdrawal" and rng.random() < 0.06:
            # 拆单：同一笔消费被拆成 2–3 条流水
            group_id = f"g-{i:05d}"
            for part in range(rng.choice((2, 3))):
                txs.append(
                    Tx(
                        id=f"tx-{i:05d}-{part}",
                        date=date,
                        description=description,
                        amount=_amount(rng, kind),
                        account=account,
                        kind=kind,
                        group_id=group_id,
                    )
                )
            continue

        txs.append(
            Tx(
                id=f"tx-{i:05d}",
                date=date,
                description=description,
                amount=_amount(rng, kind),
                account=account,
                kind=kind,
            )
        )
    return txs


def write_corpus(cfg: CorpusConfig, out_dir: str) -> dict:
    os.makedirs(out_dir, exist_ok=True)
    txs = generate_corpus(cfg)
    corpus_path = os.path.join(out_dir, "corpus.jsonl")
    with open(corpus_path, "w", encoding="utf-8", newline="\n") as fh:
        for tx in txs:
            fh.write(json.dumps(tx.as_dict(), ensure_ascii=False, sort_keys=True) + "\n")
    with open(corpus_path, "rb") as fh:
        digest = hashlib.sha256(fh.read()).hexdigest()
    kind_counts: dict[str, int] = {}
    for tx in txs:
        kind_counts[tx.kind] = kind_counts.get(tx.kind, 0) + 1
    manifest = {
        "seed": cfg.seed,
        "size": len(txs),
        "merchant_count": len(merchant_catalog(cfg)),
        "kind_counts": kind_counts,
        "generic_ratio": cfg.generic_ratio,
        "sha256": digest,
    }
    with open(os.path.join(out_dir, "manifest.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2, sort_keys=True)
        fh.write("\n")
    return manifest
