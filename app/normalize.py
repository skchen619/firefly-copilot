"""商户归一化（AC4 的前置）。

刻意**不使用品牌字典**：只剥离银行加在描述上的噪声（前缀、流水号、城市、
无信息后缀）。这样它的能力来自"懂银行格式"，而不是"背过这份语料"，
换成真实流水也站得住。

判据：同一商户的不同写法 → 同一 key；不同商户 → 绝不合并；
没有商户信息的描述 → 空 key（交给歧义样本，不硬凑簇）。
"""
import re

from app.corpus.schema import Tx

# 支付通道 / 卡组织 / 记账软件加的前缀（长的排前面）
_PREFIXES: tuple[str, ...] = (
    "PAYPAL *",
    "APPLE.COM/",
    "支付宝-",
    "微信-",
    "转账-",
    "POS ",
    "CARD ",
    "DEBIT ",
    "SEPA ",
)

# 银行和商户塞进描述的无信息后缀
_NOISE_WORDS: tuple[str, ...] = (
    "SAGT DANKE",
    "MARKETPLACE",
    "LASTSCHRIFT",
    "MONATLICH",
    "PAYMENT",
    "MKTP",
    "HOTEL",
    "MIETE",
    "FLUG",
    "FUEL",
    "ABO",
    "消费",
    "支付",
    "加油",
    "电费",
    "水费",
    "话费",
    "月费",
    "会员",
    "房租",
    "门诊",
    "诊疗",
    "机票",
    "影票",
    "充值",
    "商城",
    "药品",
)

_CITIES: tuple[str, ...] = ("BERLIN", "MUNICH", "HAMBURG", "上海", "北京")

_DIGITS = re.compile(r"\d+")
_SPACES = re.compile(r"\s+")
_EDGES = re.compile(r"^[\s\-_/.,;:*]+|[\s\-_/.,;:*]+$")


def normalize(description: str) -> str:
    """把一条银行描述压成商户 key；压不出商户信息时返回空串。"""
    text = description.strip().upper()

    # 1) 去掉流水号、门店号
    text = _DIGITS.sub(" ", text)

    # 2) 去掉通道前缀（可能叠加，例如 POS PAYPAL *X）
    changed = True
    while changed:
        changed = False
        for prefix in _PREFIXES:
            if text.startswith(prefix.upper()):
                text = text[len(prefix):]
                changed = True
                break

    # 3) 去掉无信息后缀与城市名
    for word in _NOISE_WORDS + _CITIES:
        text = re.sub(re.escape(word.upper()), " ", text)

    # 4) 收尾：压空格、去边缘标点、小写
    text = _SPACES.sub(" ", text)
    text = _EDGES.sub("", text)
    return text.lower()


def group_by_merchant(txs: list[Tx]) -> dict[str, list[Tx]]:
    """按归一化 key 分簇；空 key（无信息描述）不进任何簇。"""
    groups: dict[str, list[Tx]] = {}
    for tx in txs:
        key = normalize(tx.description)
        if not key:
            continue
        groups.setdefault(key, []).append(tx)
    return groups
