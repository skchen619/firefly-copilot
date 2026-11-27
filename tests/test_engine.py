"""T6 · 本地规则引擎（对齐上游 firefly-iii 语义）

这 6 个用例是照着上游规则文档的语义抄的：strict=AND / 非 strict=OR /
触发器可 NOT / 规则按序执行 / stop_processing 分规则级与动作级。
本地引擎一旦和上游不一致，"试运行命中数"就是假的，所以这里必须一条条钉。

注：上游的触发器级 stop_processing 在无副作用求值下与短路等价，
本引擎不单独建模，报告里作为"已知未覆盖语义"列出（T14 真机对拍时复核）。
"""
import unittest

from app.corpus.schema import Tx
from app.rules.engine import Action, Rule, Trigger, apply_rules


def tx(tx_id, description="REWE", amount="-25.00", account="assets:giro"):
    return Tx(
        id=tx_id,
        date="2026-01-01",
        description=description,
        amount=amount,
        account=account,
        kind="withdrawal",
    )


def desc_rule(rule_id, order, category, *, strict=True, stop=False, triggers=None):
    return Rule(
        id=rule_id,
        order=order,
        strict=strict,
        stop_processing=stop,
        triggers=triggers or [Trigger(type="description", value="REWE")],
        actions=[Action(type="set_category", value=category)],
    )


class TestStrictAndOr(unittest.TestCase):
    def setUp(self):
        self.triggers = [
            Trigger(type="description", value="REWE"),
            Trigger(type="amount_less", value="-20"),
        ]

    def test_strict_requires_all_triggers(self):
        rule = desc_rule("r1", 1, "groceries", strict=True, triggers=self.triggers)
        # 描述对、金额不满足 → strict 下不命中
        out = apply_rules([tx("t1", amount="-5.00")], [rule])
        self.assertIsNone(out.get("t1", {}).get("category"))

        # 两条都满足 → 命中
        out = apply_rules([tx("t2", amount="-50.00")], [rule])
        self.assertEqual(out.get("t2", {}).get("category"), "groceries")

    def test_non_strict_matches_any_trigger(self):
        rule = desc_rule("r1", 1, "groceries", strict=False, triggers=self.triggers)
        out = apply_rules([tx("t1", amount="-5.00")], [rule])
        self.assertEqual(out.get("t1", {}).get("category"), "groceries")

    def test_negated_trigger(self):
        rule = desc_rule(
            "r1",
            1,
            "other",
            strict=True,
            triggers=[Trigger(type="description", value="REWE", negate=True)],
        )
        out = apply_rules([tx("t1", description="REWE"), tx("t2", description="ALDI")], [rule])
        self.assertIsNone(out.get("t1", {}).get("category"), "REWE 被 NOT 触发器放过了")
        self.assertEqual(out.get("t2", {}).get("category"), "other")


class TestOrdering(unittest.TestCase):
    def test_later_rule_overrides_without_stop_processing(self):
        rules = [desc_rule("r1", 1, "groceries"), desc_rule("r2", 2, "shopping")]
        out = apply_rules([tx("t1")], rules)
        self.assertEqual(out.get("t1", {}).get("category"), "shopping")
        self.assertEqual(out.get("t1", {}).get("rules"), ["r1", "r2"])

    def test_rule_level_stop_processing_blocks_later_rules(self):
        rules = [desc_rule("r1", 1, "groceries", stop=True), desc_rule("r2", 2, "shopping")]
        out = apply_rules([tx("t1")], rules)
        self.assertEqual(out.get("t1", {}).get("category"), "groceries")
        self.assertEqual(out.get("t1", {}).get("rules"), ["r1"])


class TestActionLevel(unittest.TestCase):
    def test_action_stop_processing_keeps_first_action(self):
        rule = Rule(
            id="r1",
            order=1,
            strict=True,
            stop_processing=False,
            triggers=[Trigger(type="description", value="REWE")],
            actions=[
                Action(type="set_category", value="groceries", stop_processing=True),
                Action(type="set_category", value="shopping"),
            ],
        )
        out = apply_rules([tx("t1")], rules=[rule])
        self.assertEqual(out.get("t1", {}).get("category"), "groceries")

    def test_actions_accumulate_tags(self):
        rule = Rule(
            id="r1",
            order=1,
            strict=False,
            stop_processing=False,
            triggers=[Trigger(type="description", value="REWE")],
            actions=[
                Action(type="add_tag", value="weekly"),
                Action(type="set_description", value="REWE groceries"),
            ],
        )
        out = apply_rules([tx("t1")], rules=[rule])
        self.assertEqual(out["t1"]["tags"], ["weekly"])
        self.assertEqual(out["t1"]["description"], "REWE groceries")


class TestNonMatching(unittest.TestCase):
    def test_unrelated_transaction_untouched(self):
        rules = [desc_rule("r1", 1, "groceries")]
        out = apply_rules([tx("t1", description="ALDI")], rules)
        self.assertEqual(out["t1"]["category"], None)
        self.assertEqual(out["t1"]["rules"], [])


if __name__ == "__main__":
    unittest.main()
