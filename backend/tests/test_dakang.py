from unittest import TestCase
from unittest.mock import patch
from app.services import dakang as dk


class EditionTests(TestCase):
    def setUp(self):
        db={}
        for name,fn in [('get_setting',db.get),('set_setting',db.__setitem__)]:
            mock=patch.object(dk,name,fn)
            mock.start()
            self.addCleanup(mock.stop)
        self.p=dict(day='2026-12-15',phase='intraday',at='11:30',versions=0,
                    metrics=['涨停40家'],draft=dict(title='盘中回落，观察企稳',view='昨日收复失地，今天回踩。',
                    reason='承接有限',watch='成交额超过1.5万亿'),original=dict(view='原判断'))

    def test_asof(self):
        dk.confirm(self.p)
        self.assertFalse(dk.approved(self.p['day'],'morning'))
        self.assertFalse(dk.approved(self.p['day'],'intraday','11:30'))
        self.assertTrue(dk.approved(self.p['day'],'intraday','13:00'))
        self.assertTrue(dk.approved('2026-12-16','morning'))
        self.assertNotIn('原判断',dk.style_examples(self.p['day'],'morning'))
        self.assertIn('原判断',dk.style_examples(self.p['day'],'review'))

    def test_conflict(self):
        dk.confirm(self.p)
        with self.assertRaises(ValueError):
            dk.confirm(self.p)
        row=dk.edition(self.p['day'],'intraday','11:30')
        self.assertEqual(row['versions'],1)
        self.assertEqual(row['latest']['metrics'],self.p['metrics'])

    def test_edit(self):
        with patch('app.services.llm.chat_json',return_value=({'title':'缩量，等承接','view':'覆盖'},'')):
            self.assertEqual(dk.edit(dict(self.p,action='换标题'))['view'],self.p['draft']['view'])
        with patch('app.services.llm.chat_json',return_value=({'title':'涨停300家','view':'覆盖'},'')):
            with self.assertRaises(ValueError):
                dk.edit(dict(self.p,action='再精简'))
        self.assertFalse(dk.approved(self.p['day'],'review'))

    def test_snapshot(self):
        with self.assertRaises(ValueError):
            dk.confirm(dict(self.p,at=''))

    def test_unit_conversion_and_compliance_guard(self):
        # 亿 <-> 万亿等价换算 + 无害结构数字不应误杀
        p_unit = dict(self.p, facts='前日成交15234.5亿 纳指-0.50%')
        with patch(
            'app.services.llm.chat_json',
            return_value=(
                {
                    'title': '缩量至1.52万亿，先守节奏',
                    'view': '纳指回落0.5%，前日成交1.52万亿，重点盯紧1~2个关键变量和5日线承接。',
                    'reason': '量能尚未出清。',
                    'watch': '看1.52万亿量能斜率',
                },
                '',
            ),
        ):
            out = dk.edit(dict(p_unit, action='AI 重新生成'))
            self.assertIn('1.52万亿', out['title'])

        # 否定式风控提醒与客观资金流统计不应被误杀
        with patch(
            'app.services.llm.chat_json',
            return_value=(
                {
                    'title': '缩量至1.52万亿，不追涨别急着抄底',
                    'view': '外资净买入回暖，但切忌盲目加仓、避免追涨杀跌。',
                    'reason': '北向净卖出压力缓解。',
                    'watch': '看1.52万亿承接',
                },
                '',
            ),
        ):
            ok_out = dk.edit(dict(p_unit, action='AI 重新生成'))
            self.assertIn('不追涨', ok_out['title'])

        # 命中真正违规词时先静默自动合规改写一次；改写通过则直接成功
        with patch(
            'app.services.llm.chat_json',
            side_effect=[
                ({'title': '缩量见底，建议抄底', 'view': '今天满仓买入稳赚'}, ''),
                ({'title': '缩量震荡，耐心守节奏', 'view': '当下仍处弱平衡，保持纪律观望。'}, ''),
            ],
        ):
            fixed = dk.edit(dict(p_unit, action='AI 重新生成'))
            self.assertEqual(fixed['title'], '缩量震荡，耐心守节奏')

        # 连续两次仍违规必须强拦截（edit 与 confirm 均生效）
        with patch(
            'app.services.llm.chat_json',
            return_value=({'title': '缩量见底，建议抄底', 'view': '今天满仓买入稳赚'}, ''),
        ):
            with self.assertRaises(ValueError):
                dk.edit(dict(p_unit, action='AI 重新生成'))

        bad_confirm = dict(self.p, draft=dict(self.p['draft'], title='机会来了，建议抄底'))
        with self.assertRaises(ValueError):
            dk.confirm(bad_confirm)
