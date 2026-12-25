import json
import subprocess
import unittest
from unittest.mock import patch, Mock
from app.services import agy_provider as a, review_catalyst_service as r


class TestCatalystTimeout(unittest.TestCase):
    def test_recovery(self):
        for status in ('SUCCESS','ERROR'):
            proc=Mock(pid=999)
            out=json.dumps(dict(event='result',result=dict(status=status,response='ok')))+'\n{"broken"'
            proc.communicate.side_effect=[subprocess.TimeoutExpired('agy',1),(out,'')]
            with patch.object(a,'binary',return_value='agy'),patch.object(a.subprocess,'Popen',return_value=proc),patch.object(a.os,'killpg'):
                if status=='SUCCESS':
                    self.assertEqual(a.run([],1,'prompt'),out)
                else:
                    with self.assertRaises(a.Offline):
                        a.run([],1,'prompt')
        self.assertFalse(a.final_result('{"event":"step_update"}'))

    def test_no_background_close_before_close(self):
        with patch.object(r,'_is_closed_trading_day',return_value=False),patch.object(r,'set_setting') as write,patch.object(r.llm,'available') as available:
            items,note,pending=r.extract_market_catalysts_async("2026-12-16",[],[],[])
            self.assertFalse(pending)
            self.assertIn('盘后',note)
            r._persist_clean_result("2026-12-16",dict(ok=True,catalysts=[]))
            write.assert_not_called()
            available.assert_not_called()
