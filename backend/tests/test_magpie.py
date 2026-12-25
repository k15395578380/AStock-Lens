import unittest
from unittest.mock import patch
from app.services import ai_router as r, magpie_provider as mp, llm


class TestMagpie(unittest.TestCase):
    def setUp(self):
        r.cache.clear()
        rule=dict(channel='subscription',magpie='codex/gpt-6.2-sol',model=r.MID,
                  reserve=10,depth='single',timeout=50,backup='',reviewer=r.SECOND)
        context=patch.object(r,'policy',return_value=rule)
        context.start()
        self.addCleanup(context.stop)

    def test_allowlist(self):
        for model in ['auto/deepseek-v4-pro','openrouter/a','deepseek/a','group/free','monk/monk-free','workbuddy/fast-model']:
            self.assertFalse(mp.allowed(model))
        with patch.object(mp,'is_multi_tenant_enabled',return_value=True):
            with self.assertRaises(mp.Offline):
                mp.endpoint()

    def test_first(self):
        with patch.object(mp,'generate',return_value='{"n":3}') as gen,patch.object(r.agy,'status') as status:
            d,label=llm.chat_json([],scene='review_catalyst')
            self.assertEqual(d['n'],3)
            self.assertTrue(label.startswith('magpie/'))
            status.assert_not_called()
            gen.assert_called_once()

    def test_failover(self):
        with patch.object(mp,'generate',side_effect=mp.Offline('offline')),patch.object(
            r.agy,'status',return_value={'models':[r.MID],'pools':{'gemini':[dict(left=65)]}}),patch.object(
            r.agy,'generate',return_value='recovered'),patch.object(llm,'_api_chat') as api:
            self.assertEqual(llm.chat([])[0],'recovered')
            api.assert_not_called()

    def test_no_paid(self):
        with patch.object(mp,'generate',side_effect=mp.Offline()),patch.object(
            r.agy,'status',side_effect=mp.Offline()),patch.object(llm,'_api_chat') as api:
            with self.assertRaises(llm.LLMError):
                llm.chat([])
            api.assert_not_called()

    def test_workbuddy_deepseek(self):
        model = "workbuddy/deepseek-v4.1-flash"
        self.assertTrue(mp.allowed(model))
        self.assertTrue(mp.allowed("workbuddy/deepseek-v4-pro"))
        self.assertFalse(mp.allowed("workbuddy/hy4flash-free"))
        cfg = dict(providers={"deepseek":dict(model=model,label="DeepSeek")},
                   monthly_budget=100,default_provider="deepseek")
        with patch.object(llm,"get_llm_config",return_value=cfg), patch.object(llm,"month_cost",return_value=0), patch.object(mp,"generate",return_value="OK") as gen, patch.object(llm,"_invoke_provider_once") as direct:
            self.assertEqual(llm._api_chat([],provider="deepseek",scene="connectivity_test"),("OK","magpie/"+model))
            self.assertIn("OK", "".join(llm.chat_stream([],provider="deepseek")))
            gen.side_effect = mp.Offline("offline")
            with self.assertRaises(llm.LLMError):
                llm._api_chat([],provider="deepseek",scene="connectivity_test")
            direct.assert_not_called()
