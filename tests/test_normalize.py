"""T4 · 商户归一化

把银行描述里的噪声剥掉，得到"同一个商户"的稳定 key。
判据只有两条：同一商户的不同写法必须同簇；不同商户绝不能被合成一簇。
"""
import unittest

from app.normalize import group_by_merchant, normalize
from app.corpus.generator import CorpusConfig, generate_corpus


class TestAliasClustering(unittest.TestCase):
    def test_rewe_variants_share_one_key(self):
        variants = [
            "REWE",
            "POS REWE",
            "REWE SAGT DANKE",
            "REWE SAGT DANKE 2718",
            "REWE BERLIN 3831",
            "rewe 上海",
        ]
        keys = {normalize(v) for v in variants}
        self.assertEqual(len(keys), 1, f"同一商户被拆成了多簇：{keys}")
        self.assertEqual(keys.pop(), "rewe")

    def test_prefixed_and_prepaid_variants_share_key(self):
        variants = ["支付宝-美团外卖", "美团外卖", "美团外卖 消费", "微信-美团外卖"]
        self.assertEqual(len({normalize(v) for v in variants}), 1)

    def test_bank_transfer_prefix_is_stripped(self):
        """转账- 是银行自己加的转账标记；不剥会把同一商户劈成两簇，
        进而让规则跨簇多命中（dryrun 里抓到的真实 bug）。"""
        variants = ["房东转账", "转账-房东转账 房租", "房东转账 房租"]
        self.assertEqual(len({normalize(v) for v in variants}), 1, 
                         [normalize(v) for v in variants])

    def test_english_bank_forms(self):
        self.assertEqual(normalize("AMZN Mktp BERLIN"), "amzn")
        self.assertEqual(normalize("BOOKING.COM HOTEL BERLIN"), "booking.com")
        self.assertEqual(normalize("PAYPAL *NETFLIX"), "netflix")
        self.assertEqual(normalize("APPLE.COM/ICLOUD"), "icloud")


class TestNoFalseMerge(unittest.TestCase):
    def test_similar_brands_stay_separate(self):
        self.assertNotEqual(normalize("美团买菜"), normalize("美团外卖"))
        self.assertNotEqual(normalize("ALDI"), normalize("LIDL"))
        self.assertNotEqual(normalize("中国石化"), normalize("中国移动"))

    def test_generic_description_yields_empty_key(self):
        for text in ("POS 消费", "CARD PAYMENT", "支付宝-消费", "SEPA LASTSCHRIFT"):
            self.assertEqual(normalize(text), "", f"{text} 不该被归一化成商户")


class TestNormalizerProperties(unittest.TestCase):
    def test_idempotent(self):
        for text in ("POS REWE SAGT DANKE 2718", "AMZN Mktp 上海", "星巴克 3821"):
            once = normalize(text)
            self.assertEqual(once, normalize(once))

    def test_group_by_merchant_excludes_empty_key(self):
        txs = generate_corpus(CorpusConfig(seed=7, size=1200))
        groups = group_by_merchant(txs)
        self.assertNotIn("", groups, "空 key 不该成为一个商户簇")
        self.assertGreaterEqual(len(groups), 30, f"只归一化出 {len(groups)} 个商户")
        self.assertTrue(all(len(v) >= 1 for v in groups.values()))
        # 最大的一簇应该明显多于最小的一簇（长尾存在）
        sizes = sorted((len(v) for v in groups.values()), reverse=True)
        self.assertGreater(sizes[0], sizes[-1] * 3)


if __name__ == "__main__":
    unittest.main()
