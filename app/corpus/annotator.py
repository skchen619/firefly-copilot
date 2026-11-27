"""标注器（AC2）。

它是"防循环论证"的第二道墙：这里有一套**独立于生成器**的品牌对照表，
按"人看到这条描述会归到哪一类"来判定，而不是去读生成器内部的类目字段。
即使生成器改版、增删商户，这里的判定也不跟着变——这才是可比的标注口径。

口径说明（和人事先约定好的三条一致性原则）：
1. 只看描述里的品牌词，不看金额、日期、账户；
2. 一条描述里出现多个品牌时，取最长的那个（"美团买菜"不能被"美团外卖"吞掉）；
3. 一个品牌词都没有的描述（"POS 消费"、"CARD PAYMENT"）一律标 undecidable，
   而不是硬猜——这类样本在评测里单列，不计入主指标。
"""
import json
import os

from app.corpus.schema import Label, Tx

CATEGORIES: tuple[str, ...] = (
    "dining",
    "groceries",
    "health",
    "housing",
    "other",
    "shopping",
    "subscription",
    "transport",
    "travel",
    "utilities",
)

# 独立维护：键是描述里可能出现的品牌词（大小写不敏感），值是类目
BRAND_CATEGORIES: dict[str, str] = {
    # groceries
    "REWE": "groceries",
    "EDEKA": "groceries",
    "ALDI": "groceries",
    "LIDL": "groceries",
    "美团买菜": "groceries",
    "盒马鲜生": "groceries",
    # dining
    "星巴克": "dining",
    "麦当劳": "dining",
    "肯德基": "dining",
    "海底捞": "dining",
    "美团外卖": "dining",
    "饿了么": "dining",
    "BLUE BOTTLE": "dining",
    # transport
    "SHELL": "transport",
    "ARAL": "transport",
    "中国石化": "transport",
    "滴滴出行": "transport",
    "UBER": "transport",
    "地铁通": "transport",
    # subscription
    "NETFLIX": "subscription",
    "SPOTIFY": "subscription",
    "ICLOUD": "subscription",
    "爱奇艺": "subscription",
    "腾讯视频": "subscription",
    # housing
    "VONOVIA": "housing",
    "房东转账": "housing",
    # utilities
    "国家电网": "utilities",
    "水务公司": "utilities",
    "中国移动": "utilities",
    # shopping
    "AMAZON": "shopping",
    "AMZN": "shopping",  # 银行把 Amazon 缩写成 AMZN
    "京东": "shopping",
    "淘宝": "shopping",
    "优衣库": "shopping",
    # health
    "药店": "health",
    "仁济医院": "health",
    # travel
    "携程": "travel",
    "BOOKING.COM": "travel",
    "LUFTHANSA": "travel",
    # other
    "健身房": "other",
    "电影院": "other",
    "宠物医院": "other",
    "学而思": "other",
}

_ORDERED_BRANDS = tuple(
    (brand.upper(), category)
    for brand, category in sorted(BRAND_CATEGORIES.items(), key=lambda kv: len(kv[0]), reverse=True)
)


def classify_description(description: str) -> str:
    """按品牌词判定类目；没有品牌词则 undecidable。"""
    folded = description.upper()
    for brand, category in _ORDERED_BRANDS:
        if brand in folded:
            return category
    return "undecidable"


def annotate(txs: list[Tx]) -> list[Label]:
    return [Label(tx_id=tx.id, category=classify_description(tx.description)) for tx in txs]


def write_labels(txs: list[Tx], out_dir: str) -> int:
    """标签单独落文件，字段里只有 id 与类目——不给评测留"偷看语料"的口子。"""
    labels = annotate(txs)
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "labels.jsonl"), "w", encoding="utf-8", newline="\n") as fh:
        for label in labels:
            fh.write(json.dumps(
                {"tx_id": label.tx_id, "category": label.category, "source": label.source},
                ensure_ascii=False,
                sort_keys=True,
            ) + "\n")
    return len(labels)


def load_labels(path: str) -> list[Label]:
    with open(path, encoding="utf-8") as fh:
        return [Label(**json.loads(line)) for line in fh if line.strip()]
