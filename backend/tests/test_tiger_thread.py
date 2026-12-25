from unittest import TestCase
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
import sqlite3
import pandas as pd
from app.services import tiger_card as c, tiger_memory as m, tiger_research as r
from app.services.tiger_checks import checks
from app.services import advisor_playbook_service as play


class ThreadTests(TestCase):
    def test_time_fence(self):
        day='2026-12-15'
        past={'2026-12-14':{'review':{'stage_verdict':'昨日判断'}},
              day:{'morning':{'stage_verdict':'早间判断'},'review':{'stage_verdict':'当天收盘'}},
              '2026-12-16':{'review':{'stage_verdict':'未来数据'}}}
        with patch.object(m,'_load_archive',return_value=past), patch.object(m,'get_setting',return_value={}):
            for scene,expected in [('morning',['收盘']),('intraday',['盘前','收盘']),('review',['盘前','收盘'])]:
                self.assertEqual([x['label'] for x in m.previous(day,scene)],expected)
                prompt=m.context(day,{},scene)
                self.assertNotIn('未来数据',prompt)
                self.assertNotIn('当天收盘',prompt)
                if scene=='morning':
                    self.assertNotIn('早间判断',prompt)

    def test_article_selection(self):
        with patch.object(m,'_load_archive',return_value={}),patch.object(m,'notebook',return_value={'off':[m.CASES[0][0]]}):
            prompt=m.context('2026-12-15',{'tags':['缩量']})
            self.assertNotIn(m.CASES[0][2],prompt)
            self.assertIn(m.CASES[4][2],prompt)

    def test_scoped_edits(self):
        db={}
        with patch.object(play,'get_setting',side_effect=db.get),patch.object(play,'set_setting',side_effect=db.__setitem__):
            for phase in ('morning','intraday','review'):
                play.save_ai_draft_snapshot('2026-12-15',stage_verdict=phase,phase=phase)
                play.learn_from_user_edit('2026-12-15',final_verdict='修改稿',phase=phase)
            edits=play.list_learned_memories()
            self.assertEqual(len(edits),3)
            for e in edits:
                self.assertEqual(e["phase"],e["original"]["stage_verdict"])
            self.assertNotIn('修改稿',play.build_playbook_prompt_block(before='2026-12-15'))

    def test_compounding_and_coverage(self):
        ds=[{'a':1,'b':-1} for _ in range(20)]
        self.assertEqual(r.outcomes(ds,5000),{})
        self.assertEqual(r.outcomes(ds,2,2)['20']['win'],50)
        ds[-1]={'a':-2,'b':2}
        self.assertEqual(r.outcomes(ds,2,2)['repair']['recovered'],1)
        ds[-2]={}
        self.assertEqual(r.outcomes(ds,2,2),{})

    def test_capture_and_research(self):
        with TemporaryDirectory() as td:
            path=Path(td)/'market.db'
            with sqlite3.connect(path) as db:
                db.execute('create table market_daily_facts(date text,sh_close real,total_turnover_yi real)')
            days=['2026-12-07','2026-12-08','2026-12-09']
            frame=pd.DataFrame(dict(code=range(3500),price=10,volume=5,amount=50,high=11,name='测试',pct=1,quote_time='20261207093000'))
            r.capture_close(frame,days[0],path)
            self.assertNotIn('samples',r.research({'date':days[0]},path))
            for day in days:
                frame['quote_time']=day.replace('-','')+'150001'
                r.capture_close(frame,day,path)
            with patch('app.services.market_calendar.local_dates',return_value=days):
                self.assertEqual(r.research({'date':days[-1]},path)['earning']['3']['count'],3500)
                self.assertNotIn('3',r.research({'date':days[-2]},path)['earning'])

    def test_explicit_checks(self):
        prior=[{'label':'盘前','signals':['成交额达到1.5万亿','跌停家数少于20家','沪指守住3600点']}]
        facts=dict(breadth={'limit_down':20},total_turnover_yi=16000)
        self.assertEqual(len(checks(prior,facts,True)),1)
        self.assertIn('未达到',checks(prior,facts,True)[0])
        self.assertEqual(len(checks(prior,facts)),2)

    def test_report_is_read_only(self):
        data=dict(date='2026-12-15',client_card={'headline':'旧标题'},breadth={'up':2500,'down':1000},
                  news_catalysts=[dict(title='盘后新闻',pub_time='2026-12-15 15:30:00')])
        with patch.object(c,'get_setting',return_value={}),patch.object(c,'get_saved_review_scenarios',return_value={}),patch.object(m,'_load_archive',return_value={}),patch.object(m,'get_setting',return_value={}):
            d=c.present(data)
            self.assertEqual(data['client_card'],{'headline':'旧标题'})
            self.assertEqual(d['news_catalysts'],[])
            self.assertNotIn('0家涨停',d['client_card']['wechat_text'])
            self.assertNotIn('我',d['client_card']['headline'])

    def test_historical_anchors(self):
        pos=r.position([('2026-12-10',100,1000),('2026-12-11',103,1200),('2026-12-14',101,980)])
        self.assertEqual(pos['expansion']['close_mid'],101.5)
        self.assertEqual(pos['weekly_closes'],[103,101])
        self.assertEqual(pos['volume_rank'],{})
