import unittest
from unittest.mock import patch
from app.services import ai_router,llm


class MonkRouting(unittest.TestCase):
    def setUp(self):
        self.p=dict(model="monk-coding",prefer_stream=False,api_key="test",label="test",
                    base_url="https://example.invalid/v1",proxy_mode="direct")
        self.cfg=dict(default_provider="custom",providers=dict(custom=self.p),fallback_provider="none",
                      monthly_budget=1,scene_models={},auto_fallback_on_free=False)
        for name,value in [('get_llm_config',self.cfg),('month_cost',0)]:
            mocked=patch.object(llm,name,return_value=value)
            mocked.start()
            self.addCleanup(mocked.stop)

    def test_defaults(self):
        with patch.object(ai_router,'is_multi_tenant_enabled',return_value=False):
            tasks=ai_router.defaults()['tasks']
            self.assertEqual(tasks['intraday_catalyst_editor']['model'],ai_router.LIGHT)
            self.assertEqual(tasks['morning_news_editor']['channel'],'subscription')
            self.assertEqual(tasks['general']['channel'],'api')
            self.p['model']='other'
            self.assertEqual(ai_router.defaults()['tasks']['intraday_catalyst_editor']['channel'],'api')

    def test_reject_without_fallback(self):
        with patch.dict(llm._CIRCUIT_STATE,{},clear=True),patch.object(llm,'_record_usage'),patch.object(
            llm,'_invoke_openai_via_stream',side_effect=llm._DowngradedFreeModelError("meta/muse-ember-1.1:free")
        ) as stream:
            for _ in range(2):
                with self.assertRaises(llm.LLMError):
                    llm.chat([dict(role='user',content='demo')],provider='custom')
            stream.assert_called_once()
            self.assertTrue(stream.call_args.kwargs['abort_on_free'])
            self.assertGreater(llm._circuit_remaining_sec('custom'),0)
