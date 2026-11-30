import unittest
from review_engine.editor_ai import validate_titles


class TitleGroundingTest(unittest.TestCase):
    def test_rejects_profit_invention_ability_change_and_unheard_terms(self):
        source='我不会算仓位，我不会设止损，我不会设止营，要把想法变成订单'
        for title in ('想法即刻变现','不设止损也能一键下单','止盈一键搞定','3秒完成订单'):
            with self.assertRaises(ValueError):validate_titles([title,'从想法到订单','下单前的准备'],source)
        valid=['不会算仓位，如何落地下单想法？','从想法到订单，中间卡在哪里？','下单操作怎样变简单？']
        self.assertEqual(validate_titles(valid,source),valid)

    def test_avoids_unheard_terms_and_preserves_alternative_conditions(self):
        source='磁舱里要么下方空单割掉行情往上，要么上方多单割掉行情往下'
        safe=['下方空单与上方多单被套','谁先割肉，方向为何不同？','多空离场怎样影响方向？']
        self.assertEqual(validate_titles(safe,source,['磁舱']),safe)
        for title in ['磁舱里的多空','多空双方割肉前行情难动','两边都割掉才能走出震荡']:
            with self.assertRaises(ValueError):validate_titles([title,*safe[1:]],source,['磁舱'])
