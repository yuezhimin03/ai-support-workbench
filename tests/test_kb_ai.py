import io
import json
import unittest

from app.ai_client import DeepSeekClient, MockAIClient, ai_client_from_env
from app.bm25 import BM25Index, tokenize
from tests.helpers import AGENT_A, make_service, seed_kb


class Bm25Test(unittest.TestCase):
    def setUp(self):
        self.service = make_service()
        seed_kb(self.service)

    def test_tokenize_cjk_bigrams_and_english(self):
        tokens = tokenize("退款 refund 到账")
        self.assertIn("退款", tokens)
        self.assertIn("到账", tokens)
        self.assertIn("refund", tokens)

    def test_chinese_query_ranks_relevant_article_first(self):
        hits = self.service.search_kb(AGENT_A, "退款多久到账")
        self.assertTrue(hits)
        self.assertEqual(hits[0]["title"], "退款到账时间")
        self.assertGreater(hits[0]["score"], 0)

    def test_citation_fields_present(self):
        hit = self.service.search_kb(AGENT_A, "物流单号配送")[0]
        self.assertEqual(hit["title"], "物流配送说明")
        self.assertIn(hit["article_id"], hit["citation"])
        self.assertTrue(hit["snippet"])

    def test_no_match_returns_empty(self):
        self.assertEqual(self.service.search_kb(AGENT_A, "火星殖民计划"), [])

    def test_bm25_index_direct(self):
        index = BM25Index([
            {"id": "1", "title": "apple banana", "content": "fruit salad"},
            {"id": "2", "title": "database index", "content": "sql query tuning"},
        ])
        results = index.search("sql database")
        self.assertEqual(results[0]["document"]["id"], "2")


class AiReplyTest(unittest.TestCase):
    def setUp(self):
        self.service = make_service()
        seed_kb(self.service)

    def test_mock_reply_cites_sources(self):
        client = MockAIClient()
        citations = self.service.search_kb(AGENT_A, "退款多久到账")
        result = client.generate_reply("退款多久到账？", citations)
        self.assertEqual(result["provider"], "mock")
        self.assertIn("退款到账时间", result["text"])
        self.assertIn("[1]", result["text"])

    def test_mock_without_citations_suggests_handoff_not_fabrication(self):
        result = MockAIClient().generate_reply("火星殖民计划？", [])
        self.assertIn("转人工", result["text"])
        self.assertIn("无法确认", result["text"])

    def test_ai_reply_end_to_end_persists_message_and_citations(self):
        conv = self.service.create_conversation(AGENT_A, "客户甲", "退款咨询")
        self.service.add_message(AGENT_A, conv["id"], "customer", "退款多久到账？")
        outcome = self.service.generate_ai_reply(AGENT_A, conv["id"])
        self.assertEqual(outcome["provider"], "mock")
        self.assertTrue(outcome["citations"])
        stored = self.service.get_conversation(AGENT_A, conv["id"])
        self.assertEqual(stored["status"], "ai_handling")
        ai_msg = stored["messages"][-1]
        self.assertEqual(ai_msg["sender_type"], "ai")
        self.assertEqual(ai_msg["citations"][0]["title"], "退款到账时间")

    def test_env_without_key_uses_mock(self):
        self.assertIsInstance(ai_client_from_env({}), MockAIClient)
        self.assertIsInstance(
            ai_client_from_env({"DEEPSEEK_API_KEY": "  "}), MockAIClient)

    def test_env_with_key_builds_deepseek_with_default_model(self):
        client = ai_client_from_env({"DEEPSEEK_API_KEY": "test-key-not-real"})
        self.assertIsInstance(client, DeepSeekClient)
        self.assertEqual(client.model, "deepseek-flash")
        self.assertEqual(client.base_url, "https://api.deepseek.com")
        custom = ai_client_from_env({
            "DEEPSEEK_API_KEY": "test-key-not-real",
            "DEEPSEEK_MODEL": "custom-model"})
        self.assertEqual(custom.model, "custom-model")

    def test_deepseek_request_shape_and_parsing(self):
        captured = {}

        def fake_opener(request, timeout=None):
            captured["url"] = request.full_url
            captured["auth_present"] = request.headers.get("Authorization", "").startswith("Bearer ")
            captured["payload"] = json.loads(request.data.decode("utf-8"))
            body = json.dumps({"choices": [
                {"message": {"content": "退款 3 到 5 个工作日到账 [1]。"}}]})
            return io.BytesIO(body.encode("utf-8"))

        client = DeepSeekClient("test-key-not-real", opener=fake_opener)
        citations = self.service.search_kb(AGENT_A, "退款多久到账")
        result = client.generate_reply("退款多久到账？", citations)
        self.assertEqual(result["provider"], "deepseek")
        self.assertIn("3 到 5", result["text"])
        self.assertTrue(captured["url"].endswith("/chat/completions"))
        self.assertTrue(captured["auth_present"])
        self.assertEqual(captured["payload"]["model"], "deepseek-flash")
        self.assertFalse(captured["payload"]["stream"])
        self.assertIn("退款到账时间",
                      captured["payload"]["messages"][1]["content"])

    def test_deepseek_failure_falls_back_to_mock(self):
        def broken_opener(request, timeout=None):
            raise OSError("network down")

        client = DeepSeekClient("test-key-not-real", opener=broken_opener)
        citations = self.service.search_kb(AGENT_A, "退款多久到账")
        result = client.generate_reply("退款多久到账？", citations)
        self.assertEqual(result["provider"], "mock-fallback")
        self.assertIn("退款到账时间", result["text"])


if __name__ == "__main__":
    unittest.main()
