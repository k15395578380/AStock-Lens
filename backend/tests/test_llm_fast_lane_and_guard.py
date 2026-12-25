"""100x LLM 快车道、思考链抑制/早停、分车道熔断与截断 JSON 自愈单元测试。"""
from __future__ import annotations

import json
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from app.services import llm, review_catalyst_service
from app.services.utils import extract_json_safely


class _FakeResponse:
    def __init__(self, status_code: int = 200, json_data: dict | None = None, text: str = "", lines: list[str] | None = None):
        self.status_code = status_code
        self._json_data = json_data or {}
        self.text = text or json.dumps(self._json_data, ensure_ascii=False)
        self.headers = {}
        self._lines = lines or []

    def json(self):
        return self._json_data

    def read(self):
        return self.text.encode("utf-8")

    def iter_lines(self):
        yield from self._lines

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class _FakeClient:
    def __init__(self, responses: list[_FakeResponse]):
        self.responses = list(responses)
        self.calls: list[dict] = []

    def post(self, url, headers=None, json=None, timeout=None):
        self.calls.append({"url": url, "body": dict(json or {})})
        return self.responses.pop(0)

    def stream(self, method, url, headers=None, json=None, timeout=None):
        self.calls.append({"url": url, "body": dict(json or {}), "stream": True})
        return self.responses.pop(0)

    def close(self):
        pass


class TestLlmFastLaneAndGuard(unittest.TestCase):
    def setUp(self):
        with llm._CIRCUIT_LOCK:
            llm._CIRCUIT_STATE.clear()
        with llm._CAP_LOCK:
            llm._UNSUPPORTED_PARAMS.clear()
        llm.invalidate_llm_runtime_caches()

    def test_extract_json_safely_repairs_truncated_tail(self):
        truncated = (
            '```json\n'
            '{"catalysts": [{"id": 101, "title": "央行宣布降准 50bp。"}], '
            '"badge_text": "放量普涨", "stage_verdict": "两市放量走强，主线清晰'
        )
        parsed = extract_json_safely(truncated)
        self.assertIsInstance(parsed, dict)
        self.assertEqual(parsed["badge_text"], "放量普涨")
        self.assertEqual(parsed["catalysts"][0]["id"], 101)
        self.assertIn("两市放量走强", parsed["stage_verdict"])

    def test_fast_lane_injects_thinking_disabled_and_caches_400_strip(self):
        p = {
            "label": "DeepSeek",
            "base_url": "https://api.deepseek.com/v1",
            "model": "deepseek-flash",
            "api_key": "sk-test",
            "prefer_stream": False,
        }
        client = _FakeClient([
            _FakeResponse(status_code=400, text="unknown field: thinking"),
            _FakeResponse(
                status_code=200,
                json_data={
                    "model": "deepseek-flash",
                    "choices": [{"message": {"content": '{"ok": true}'}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 12},
                },
            ),
            _FakeResponse(
                status_code=200,
                json_data={
                    "model": "deepseek-flash",
                    "choices": [{"message": {"content": '{"ok": true}'}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 12},
                },
            ),
        ])

        content, _, _, _ = llm._invoke_provider_once(
            client=client,
            provider_key="deepseek",
            p=p,
            messages=[{"role": "user", "content": "hi"}],
            temperature=0.1,
            max_tokens=1000,
            response_format={"type": "json_object"},
            fast_lane=True,
        )
        self.assertEqual(content, '{"ok": true}')
        # 第 1 次注入了 thinking={"type": "disabled"}，400 后剥离并在第 2 次成功
        self.assertEqual(client.calls[0]["body"].get("thinking"), {"type": "disabled"})
        self.assertNotIn("thinking", client.calls[1]["body"])

        # 第二轮调用应直接命中能力缓存，不再带 thinking，0 次 400 试错
        llm._invoke_provider_once(
            client=client,
            provider_key="deepseek",
            p=p,
            messages=[{"role": "user", "content": "hi2"}],
            temperature=0.1,
            max_tokens=1000,
            response_format={"type": "json_object"},
            fast_lane=True,
        )
        self.assertEqual(len(client.calls), 3)
        self.assertNotIn("thinking", client.calls[2]["body"])

    def test_stream_reasoning_runaway_aborts_immediately(self):
        p = {
            "label": "自定义",
            "base_url": "https://monk.party/v1",
            "model": "monk-coding",
            "api_key": "sk-test",
            "prefer_stream": True,
        }
        # 构造连续吐出 3000 字 reasoning_content 但 0 正文的流
        chunk_line = "data: " + json.dumps({
            "model": "monk-coding",
            "choices": [{"delta": {"reasoning_content": "思考" * 300}}],
        }, ensure_ascii=False)
        client = _FakeClient([_FakeResponse(status_code=200, lines=[chunk_line] * 10)])

        with self.assertRaises(llm._ReasoningRunawayError):
            llm._invoke_openai_via_stream(
                client=client,
                url="https://monk.party/v1/chat/completions",
                headers={"Authorization": "Bearer sk-test"},
                p=p,
                model_id="monk-coding",
                messages=[{"role": "user", "content": "json"}],
                temperature=0.1,
                max_tokens=1100,
                provider_key="custom",
                base_url="https://monk.party/v1",
                fast_lane=True,
            )

    def test_empty_content_trips_lane_circuit_without_blocking_default_lane(self):
        # 连续 2 次 fast_json 车道空正文失败 -> 触发 custom:fast_json 熔断
        llm._record_circuit_failure("custom", "流式拼装未返回有效正文（finish_reason=length）", lane="fast_json")
        self.assertEqual(llm._circuit_remaining_sec("custom", lane="fast_json"), 0.0)
        llm._record_circuit_failure("custom", "流式拼装未返回有效正文（finish_reason=length）", lane="fast_json")

        self.assertGreater(llm._circuit_remaining_sec("custom", lane="fast_json"), 300.0)
        # default 车道（长文研报）不应被误杀
        self.assertEqual(llm._circuit_remaining_sec("custom", lane="default"), 0.0)

    def test_review_catalyst_cluster_cap_prioritizes_p1_and_sector_hits(self):
        # 构造 80 条完全互异的标题（无共同 bigram），验证 max_clusters=60 截断与 P1/板块优先保留
        fake_news = []
        base_cp = 0x4E00
        for i in range(80):
            uniq = "".join(chr(base_cp + i * 6 + k) for k in range(6))
            fake_news.append({
                "id": i + 1,
                "pub_time": f"2026-12-15 10:{i % 60:02d}",
                "hour": "10",
                "source": "财联社",
                "level": "P1" if i == 75 else "P2",
                "sentiment": "中性",
                "title": ("算力硬件重大突破落地" if i == 78 else uniq),
                "detail": "",
            })
        with patch.object(review_catalyst_service, "_load_intraday_turning_points", return_value=[]):
            picked, _ = review_catalyst_service._cluster_and_align_news(
                fake_news,
                "2026-12-15",
                max_clusters=60,
                sector_keywords=["算力"],
            )
        self.assertEqual(len(picked), 60)
        picked_ids = {x["id"] for x in picked}
        self.assertIn(76, picked_ids)  # P1 必保留
        self.assertIn(79, picked_ids)  # 领涨板块相关必保留


if __name__ == "__main__":
    unittest.main()
