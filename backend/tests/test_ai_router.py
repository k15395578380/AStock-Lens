import unittest
from unittest.mock import patch,Mock
from app.services import ai_router as router, agy_provider as agy,llm


class Routing(unittest.TestCase):
    def setUp(self):
        router.cache.clear()
        self.cfg=router.defaults()
        self.info=dict(models=[router.HEAVY,router.MID,router.SECOND],
                       pools={k:[dict(left=98)] for k in ('claude','gemini')})
        for obj,key,val in [(router,'config',self.cfg),(agy,'status',self.info),(agy,'generate','OK')]:
            m=patch.object(obj,key,return_value=val)
            setattr(self,key,m.start())
            self.addCleanup(m.stop)
        self.msg=[dict(role="user",content='{"limit_down":102}')]

    def test_auto(self):
        text,label=llm.chat(self.msg,scene="market_review")
        self.assertIn(router.SECOND,label)
        self.assertEqual(self.generate.call_count,3)
        self.assertNotIn("独立意见",str(self.generate.call_args_list[1]))
        llm.chat(self.msg,scene="market_review")
        self.assertEqual(self.generate.call_count,3)

    def test_budget(self):
        self.info['pools']['gemini'][0]['left']=5
        with patch.object(llm,'_api_chat') as api:
            with self.assertRaises(llm.LLMError):
                llm.chat(self.msg,scene="market_review")
            api.assert_not_called()
            self.cfg['tasks']['market_review']['backup']='deepseek'
            api.return_value=('ok','api')
            llm.chat(self.msg,scene="market_review")
            self.assertEqual(api.call_args.kwargs['provider'],'deepseek')
            self.cfg['mode']='subscription'
            with self.assertRaises(llm.LLMError):
                llm.chat(self.msg,scene="market_review")
            api.assert_called_once()

    def test_stream(self):
        cb=Mock()
        out=list(llm.chat_stream(self.msg,scene="market_review",on_complete=cb))
        self.assertIn('"done"',out[-1])
        cb.assert_called_once()

    def test_api(self):
        self.cfg['mode']='api'
        with patch.object(llm,'_api_chat',return_value=('ok','api')):
            self.assertEqual(llm.chat(self.msg,scene='market_review'),('ok','api'))
        self.generate.assert_not_called()

    def test_bad_json(self):
        with self.assertRaises(llm.LLMError):
            llm.chat_json(self.msg,scene="market_review")

    def test_clean(self):
        self.assertNotIn("13812345678",agy.clean("电话13812345678"))
        self.assertTrue(router.major([dict(role='user',content='{"name":"沪指","pct":-3.5}')]))
        self.assertFalse(router.major([dict(role='user',content='{"name":"行业","pct":-3.5}')]))

    def test_dual_json(self):
        self.generate.side_effect=["first","second",'{"n":101}']
        self.assertEqual(llm.chat_json(self.msg,scene="market_review")[0],{"n":101})

    def test_single_override(self):
        token=router.override.set(router.SECOND)
        try:
            self.assertEqual(llm.chat(self.msg,scene="market_review")[1],"agy/"+router.SECOND)
            self.generate.assert_called_once()
        finally:
            router.override.reset(token)

    def test_api_first(self):
        self.cfg['mode']='api_first'
        with patch.object(llm,'_api_chat',side_effect=llm.LLMError('budget')):
            self.assertIn("agy/",llm.chat([],scene="market_review")[1])

    def test_gemini_only(self):
        self.cfg['tasks']['market_review'].update(gemini_only=True,backup='deepseek')
        rule=router.policy('market_review')
        self.assertFalse(rule['backup'])
        self.assertEqual(rule['reviewer'],router.MID)
        with patch.object(llm,'_api_chat') as api:
            llm.chat(self.msg,scene='market_review',provider='deepseek')
            api.assert_not_called()
            self.assertEqual([x.args[0] for x in self.generate.call_args_list],
                             [router.HEAVY,router.MID,router.HEAVY])
        token=router.override.set(router.SECOND)
        try:
            with self.assertRaises(llm.LLMError):
                router.policy('market_review')
        finally:
            router.override.reset(token)
