"""
Unit tests for RAG Handler Lambda (Bedrock Knowledge Base).
"""
import json
import sys
import os
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../lambda/layers/shared/python"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../lambda/rag_handler"))

os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("PROJECT_NAME", "ai-voice-ivr")
os.environ.setdefault("KNOWLEDGE_BASE_ID", "test-kb-id-001")
os.environ.setdefault("CLAUDE_MODEL_ARN",
                      "arn:aws:bedrock:us-east-1::foundation-model/anthropic.claude-3-sonnet-20240229-v1:0")
os.environ.setdefault("MAX_RAG_RESULTS", "5")


def _make_retrieval_result(text: str, score: float = 0.85, source: str = "s3://kb/doc.md") -> dict:
    """Builds a mock Bedrock retrieval result item."""
    return {
        "content": {"text": text},
        "score": score,
        "location": {"s3Location": {"uri": source}},
        "metadata": {"source_type": "FAQ"}
    }


class TestRAGHandlerRetrieve(unittest.TestCase):
    """Tests for document retrieval operation."""

    @patch("handler.bedrock_agent_runtime")
    def test_retrieve_returns_results(self, mock_agent):
        import handler as rag_handler
        mock_agent.retrieve.return_value = {
            "retrievalResults": [
                _make_retrieval_result("Branch hours are 9:30 AM to 4:00 PM Monday to Friday.", 0.92),
                _make_retrieval_result("Saturday hours are 9:30 AM to 1:00 PM.", 0.88),
            ]
        }

        event = {
            "operation": "RETRIEVE",
            "query": "What are the banking branch hours?",
            "session_id": "session-001"
        }
        result = rag_handler.lambda_handler(event, {})

        self.assertEqual(result["statusCode"], 200)
        body = json.loads(result["body"])
        self.assertIn("results", body)
        self.assertEqual(len(body["results"]), 2)
        self.assertEqual(body["total_results"], 2)

    @patch("handler.bedrock_agent_runtime")
    def test_retrieve_result_has_required_fields(self, mock_agent):
        import handler as rag_handler
        mock_agent.retrieve.return_value = {
            "retrievalResults": [
                _make_retrieval_result("Savings account minimum balance is Rs 1000.", 0.9)
            ]
        }

        event = {"operation": "RETRIEVE", "query": "minimum balance savings account"}
        result = rag_handler.lambda_handler(event, {})

        body = json.loads(result["body"])
        item = body["results"][0]
        self.assertIn("content", item)
        self.assertIn("score", item)
        self.assertIn("source", item)
        self.assertIsInstance(item["score"], float)

    @patch("handler.bedrock_agent_runtime")
    def test_retrieve_empty_results(self, mock_agent):
        import handler as rag_handler
        mock_agent.retrieve.return_value = {"retrievalResults": []}

        event = {"operation": "RETRIEVE", "query": "something not in knowledge base"}
        result = rag_handler.lambda_handler(event, {})

        body = json.loads(result["body"])
        self.assertEqual(body["total_results"], 0)
        self.assertEqual(body["results"], [])

    def test_retrieve_missing_query_returns_400(self):
        import handler as rag_handler
        event = {"operation": "RETRIEVE"}
        result = rag_handler.lambda_handler(event, {})
        self.assertEqual(result["statusCode"], 400)
        body = json.loads(result["body"])
        self.assertEqual(body["error"], "MISSING_QUERY")

    @patch("handler.bedrock_agent_runtime")
    def test_retrieve_uses_hybrid_search(self, mock_agent):
        """Verify hybrid search (semantic + keyword) is used for better accuracy."""
        import handler as rag_handler
        mock_agent.retrieve.return_value = {"retrievalResults": []}

        event = {"operation": "RETRIEVE", "query": "balance inquiry"}
        rag_handler.lambda_handler(event, {})

        call_kwargs = mock_agent.retrieve.call_args[1]
        search_type = (call_kwargs["retrievalConfiguration"]
                       ["vectorSearchConfiguration"]["overrideSearchType"])
        self.assertEqual(search_type, "HYBRID")

    @patch("handler.bedrock_agent_runtime")
    def test_retrieve_passes_knowledge_base_id(self, mock_agent):
        import handler as rag_handler
        mock_agent.retrieve.return_value = {"retrievalResults": []}

        event = {"operation": "RETRIEVE", "query": "test query"}
        rag_handler.lambda_handler(event, {})

        call_kwargs = mock_agent.retrieve.call_args[1]
        self.assertEqual(call_kwargs["knowledgeBaseId"], "test-kb-id-001")


class TestRAGHandlerRetrieveAndGenerate(unittest.TestCase):
    """Tests for retrieve-and-generate (full RAG) operation."""

    @patch("handler.bedrock_agent_runtime")
    def test_retrieve_and_generate_returns_response(self, mock_agent):
        import handler as rag_handler
        mock_agent.retrieve_and_generate.return_value = {
            "output": {"text": "Banking hours are Monday to Friday 9:30 AM to 4 PM."},
            "sessionId": "rag-session-001",
            "citations": [
                {
                    "retrievedReferences": [
                        {
                            "content": {"text": "Branch Hours: Monday to Friday 9:30AM-4PM"},
                            "location": {"s3Location": {"uri": "s3://kb/banking_faq.md"}}
                        }
                    ]
                }
            ]
        }

        event = {
            "operation": "RETRIEVE_AND_GENERATE",
            "query": "What are the banking hours?",
            "session_id": "session-001"
        }
        result = rag_handler.lambda_handler(event, {})

        self.assertEqual(result["statusCode"], 200)
        body = json.loads(result["body"])
        self.assertIn("response", body)
        self.assertIn("citations", body)
        self.assertIn("hours", body["response"].lower())

    @patch("handler.bedrock_agent_runtime")
    def test_retrieve_and_generate_has_citations(self, mock_agent):
        import handler as rag_handler
        mock_agent.retrieve_and_generate.return_value = {
            "output": {"text": "The minimum balance is Rs 1000."},
            "sessionId": "rag-session-002",
            "citations": [
                {
                    "retrievedReferences": [
                        {
                            "content": {"text": "Minimum balance is Rs 1000 for savings."},
                            "location": {"s3Location": {"uri": "s3://kb/faq.md"}}
                        }
                    ]
                }
            ]
        }

        event = {
            "operation": "RETRIEVE_AND_GENERATE",
            "query": "What is minimum balance?",
            "session_id": "session-002"
        }
        result = rag_handler.lambda_handler(event, {})

        body = json.loads(result["body"])
        self.assertGreater(len(body["citations"]), 0)
        citation = body["citations"][0]
        self.assertIn("content", citation)
        self.assertIn("source", citation)

    @patch("handler.bedrock_agent_runtime")
    def test_retrieve_and_generate_maintains_session(self, mock_agent):
        """Verify session ID is passed for multi-turn RAG context."""
        import handler as rag_handler
        mock_agent.retrieve_and_generate.return_value = {
            "output": {"text": "Yes, your balance is Rs 25000."},
            "sessionId": "existing-session",
            "citations": []
        }

        event = {
            "operation": "RETRIEVE_AND_GENERATE",
            "query": "What about my savings balance?",
            "session_id": "existing-session"
        }
        rag_handler.lambda_handler(event, {})

        call_kwargs = mock_agent.retrieve_and_generate.call_args[1]
        self.assertEqual(call_kwargs.get("sessionId"), "existing-session")

    def test_retrieve_and_generate_missing_query(self):
        import handler as rag_handler
        event = {"operation": "RETRIEVE_AND_GENERATE", "session_id": "s1"}
        result = rag_handler.lambda_handler(event, {})
        self.assertEqual(result["statusCode"], 400)


class TestGetContextualDocs(unittest.TestCase):
    """Tests for the contextual docs helper used by LLM handler."""

    @patch("handler.bedrock_agent_runtime")
    def test_returns_high_score_passages_only(self, mock_agent):
        import handler as rag_handler
        mock_agent.retrieve.return_value = {
            "retrievalResults": [
                _make_retrieval_result("High relevance passage.", score=0.92),
                _make_retrieval_result("Low relevance passage.", score=0.20),
                _make_retrieval_result("Medium relevance passage.", score=0.55),
            ]
        }

        context = rag_handler.get_contextual_docs("test query", max_results=3)

        # Only high-score passages (>0.4) should be included
        self.assertIn("High relevance passage", context)
        self.assertIn("Medium relevance passage", context)
        self.assertNotIn("Low relevance passage", context)

    @patch("handler.bedrock_agent_runtime")
    def test_returns_empty_string_on_failure(self, mock_agent):
        import handler as rag_handler
        mock_agent.retrieve.side_effect = Exception("Service unavailable")

        context = rag_handler.get_contextual_docs("test query")
        self.assertEqual(context, "")

    @patch("handler.bedrock_agent_runtime")
    def test_passages_joined_with_double_newline(self, mock_agent):
        import handler as rag_handler
        mock_agent.retrieve.return_value = {
            "retrievalResults": [
                _make_retrieval_result("Passage one.", score=0.9),
                _make_retrieval_result("Passage two.", score=0.85),
            ]
        }

        context = rag_handler.get_contextual_docs("query")
        self.assertIn("\n\n", context)


class TestRAGDefaultPrompts(unittest.TestCase):
    """Tests for RAG prompt construction."""

    def test_default_system_prompt_mentions_banking(self):
        import handler as rag_handler
        prompt = rag_handler._default_system_prompt()
        self.assertIn("banking", prompt.lower())
        self.assertIn("voice", prompt.lower())

    def test_rag_prompt_contains_placeholders(self):
        import handler as rag_handler
        prompt = rag_handler._build_rag_prompt("You are an assistant.")
        self.assertIn("$search_results$", prompt)
        self.assertIn("$query$", prompt)

    def test_unknown_operation_returns_400(self):
        import handler as rag_handler
        event = {"operation": "UNKNOWN", "query": "test"}
        result = rag_handler.lambda_handler(event, {})
        self.assertEqual(result["statusCode"], 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)
