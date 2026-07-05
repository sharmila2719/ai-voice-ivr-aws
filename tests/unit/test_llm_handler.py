"""
Unit tests for LLM Handler Lambda (Bedrock Claude integration).
All AWS calls are mocked to run without real credentials.
"""
import json
import sys
import os
import unittest
from unittest.mock import MagicMock, patch, call
from io import BytesIO

# Add shared layer path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../lambda/layers/shared/python"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../lambda/llm_handler"))

# Set required environment variables before import
os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("PROJECT_NAME", "ai-voice-ivr")
os.environ.setdefault("CLAUDE_MODEL_ID", "anthropic.claude-3-sonnet-20240229-v1:0")
os.environ.setdefault("KNOWLEDGE_BASE_ID", "test-kb-id")

import handler as llm_handler
from ivr_utils import Intent


class TestLLMHandlerIntentClassification(unittest.TestCase):
    """Tests for intent classification via Bedrock Claude."""

    def _make_bedrock_response(self, content_text: str) -> dict:
        """Mocks the structure of a Bedrock API response."""
        body_bytes = json.dumps({
            "id": "msg_test",
            "type": "message",
            "role": "assistant",
            "content": [{"type": "text", "text": content_text}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 100, "output_tokens": 50}
        }).encode()
        mock_response = {
            "body": BytesIO(body_bytes),
            "ResponseMetadata": {"HTTPStatusCode": 200}
        }
        return mock_response

    @patch("handler.bedrock")
    def test_classify_balance_inquiry_intent(self, mock_bedrock):
        """Test that balance query is classified as BALANCE_INQUIRY."""
        claude_json = json.dumps({
            "intent": "BALANCE_INQUIRY",
            "confidence": 0.97,
            "entities": {"account_type": "savings"}
        })
        mock_bedrock.invoke_model.return_value = self._make_bedrock_response(claude_json)

        event = {"operation": "CLASSIFY_INTENT", "user_text": "What is my account balance?"}
        result = llm_handler.lambda_handler(event, {})

        self.assertEqual(result["statusCode"], 200)
        body = json.loads(result["body"])
        self.assertEqual(body["intent"], Intent.BALANCE_INQUIRY)
        self.assertGreater(body["confidence"], 0.9)

    @patch("handler.bedrock")
    def test_classify_greeting_intent(self, mock_bedrock):
        """Test that 'Hello' is classified as GREETING."""
        claude_json = json.dumps({
            "intent": "GREETING",
            "confidence": 0.99,
            "entities": {}
        })
        mock_bedrock.invoke_model.return_value = self._make_bedrock_response(claude_json)

        event = {"operation": "CLASSIFY_INTENT", "user_text": "Hello, good morning"}
        result = llm_handler.lambda_handler(event, {})

        self.assertEqual(result["statusCode"], 200)
        body = json.loads(result["body"])
        self.assertEqual(body["intent"], Intent.GREETING)

    @patch("handler.bedrock")
    def test_classify_goodbye_intent(self, mock_bedrock):
        """Test that goodbye is correctly classified."""
        claude_json = json.dumps({
            "intent": "GOODBYE",
            "confidence": 0.98,
            "entities": {}
        })
        mock_bedrock.invoke_model.return_value = self._make_bedrock_response(claude_json)

        event = {"operation": "CLASSIFY_INTENT", "user_text": "No, thank you. Goodbye."}
        result = llm_handler.lambda_handler(event, {})

        body = json.loads(result["body"])
        self.assertEqual(body["intent"], Intent.GOODBYE)

    @patch("handler.bedrock")
    def test_classify_open_ticket_intent(self, mock_bedrock):
        """Test ticket creation intent detection."""
        claude_json = json.dumps({
            "intent": "OPEN_TICKET",
            "confidence": 0.94,
            "entities": {"issue_description": "charged twice for transaction"}
        })
        mock_bedrock.invoke_model.return_value = self._make_bedrock_response(claude_json)

        event = {"operation": "CLASSIFY_INTENT",
                 "user_text": "I was charged twice for the same transaction"}
        result = llm_handler.lambda_handler(event, {})

        body = json.loads(result["body"])
        self.assertEqual(body["intent"], Intent.OPEN_TICKET)
        self.assertIn("issue_description", body["entities"])

    def test_classify_intent_missing_user_text(self):
        """Test error handling when user_text is missing."""
        event = {"operation": "CLASSIFY_INTENT"}
        result = llm_handler.lambda_handler(event, {})
        self.assertEqual(result["statusCode"], 400)

    @patch("handler.bedrock")
    def test_invalid_json_falls_back_to_unknown(self, mock_bedrock):
        """Test that invalid JSON from Claude falls back to UNKNOWN intent."""
        mock_bedrock.invoke_model.return_value = self._make_bedrock_response(
            "I cannot classify this intent."  # Not JSON
        )

        event = {"operation": "CLASSIFY_INTENT", "user_text": "Some input"}
        result = llm_handler.lambda_handler(event, {})

        body = json.loads(result["body"])
        self.assertEqual(body["intent"], Intent.UNKNOWN)
        self.assertEqual(body["confidence"], 0.0)


class TestLLMHandlerResponseGeneration(unittest.TestCase):
    """Tests for response generation."""

    def _make_bedrock_response(self, content_text: str) -> dict:
        body_bytes = json.dumps({
            "content": [{"type": "text", "text": content_text}]
        }).encode()
        return {"body": BytesIO(body_bytes)}

    @patch("handler.bedrock")
    def test_generate_response_with_history(self, mock_bedrock):
        """Test response generation with conversation history."""
        mock_bedrock.invoke_model.return_value = self._make_bedrock_response(
            "Your account balance is 25,000 rupees."
        )

        event = {
            "operation": "GENERATE_RESPONSE",
            "user_text": "What is my balance?",
            "intent": Intent.BALANCE_INQUIRY,
            "conversation_history": [
                {"role": "user", "content": "Hello"},
                {"role": "assistant", "content": "Welcome! How can I help?"}
            ]
        }
        result = llm_handler.lambda_handler(event, {})

        self.assertEqual(result["statusCode"], 200)
        body = json.loads(result["body"])
        self.assertIn("response", body)
        self.assertTrue(len(body["response"]) > 0)

    @patch("handler.bedrock")
    def test_generate_response_with_rag_context(self, mock_bedrock):
        """Test that RAG context is included in system prompt."""
        mock_bedrock.invoke_model.return_value = self._make_bedrock_response(
            "Banking hours are Monday to Friday 9:30 AM to 4:00 PM."
        )

        event = {
            "operation": "GENERATE_RESPONSE",
            "user_text": "What are the banking hours?",
            "intent": Intent.FAQ,
            "rag_context": "Branch Hours: Monday to Friday: 9:30 AM – 4:00 PM"
        }
        result = llm_handler.lambda_handler(event, {})

        # Verify Bedrock was called with a system prompt containing RAG context
        call_args = mock_bedrock.invoke_model.call_args
        request_body = json.loads(call_args[1]["body"])
        self.assertIn("Branch Hours", request_body["system"])


class TestLLMHandlerFullTurn(unittest.TestCase):
    """Tests for full conversation turn (classify + generate)."""

    def _make_bedrock_response(self, content_text: str) -> dict:
        body_bytes = json.dumps({
            "content": [{"type": "text", "text": content_text}]
        }).encode()
        return {"body": BytesIO(body_bytes)}

    @patch("handler.bedrock")
    def test_full_turn_returns_all_fields(self, mock_bedrock):
        """Test that full_turn returns intent, response, entities, and action."""
        full_response_json = json.dumps({
            "intent": "BALANCE_INQUIRY",
            "entities": {"account_type": "savings"},
            "action": "FETCH_BALANCE",
            "response": "Let me check your balance right away."
        })
        mock_bedrock.invoke_model.return_value = self._make_bedrock_response(full_response_json)

        event = {
            "operation": "FULL_TURN",
            "user_text": "Check my savings balance",
            "session_id": "test-session-123",
            "conversation_history": []
        }
        result = llm_handler.lambda_handler(event, {})

        self.assertEqual(result["statusCode"], 200)
        body = json.loads(result["body"])
        self.assertIn("intent", body)
        self.assertIn("response", body)
        self.assertIn("action", body)
        self.assertIn("entities", body)
        self.assertEqual(body["intent"], "BALANCE_INQUIRY")
        self.assertEqual(body["action"], "FETCH_BALANCE")

    @patch("handler.bedrock")
    def test_full_turn_transfer_to_agent(self, mock_bedrock):
        """Test that transfer request is handled correctly."""
        full_response_json = json.dumps({
            "intent": "TRANSFER_AGENT",
            "entities": {},
            "action": "NONE",
            "response": "Connecting you to an agent now."
        })
        mock_bedrock.invoke_model.return_value = self._make_bedrock_response(full_response_json)

        event = {
            "operation": "FULL_TURN",
            "user_text": "I want to speak to a human please",
            "session_id": "test-session-123",
            "conversation_history": []
        }
        result = llm_handler.lambda_handler(event, {})

        body = json.loads(result["body"])
        self.assertEqual(body["intent"], Intent.TRANSFER_AGENT)

    def test_unknown_operation_returns_400(self):
        """Test that unknown operation returns 400 error."""
        event = {"operation": "INVALID_OP", "user_text": "test"}
        result = llm_handler.lambda_handler(event, {})
        self.assertEqual(result["statusCode"], 400)


class TestExtractJson(unittest.TestCase):
    """Tests for the JSON extraction utility."""

    def test_extract_plain_json(self):
        """Test extraction from plain JSON string."""
        text = '{"intent": "GREETING", "confidence": 0.9}'
        result = llm_handler._extract_json(text)
        self.assertEqual(result, text)

    def test_extract_json_from_markdown(self):
        """Test extraction from markdown code block."""
        text = 'Here is the response:\n```json\n{"intent": "FAQ"}\n```'
        result = llm_handler._extract_json(text)
        self.assertEqual(result.strip(), '{"intent": "FAQ"}')

    def test_extract_json_embedded_in_text(self):
        """Test extraction of JSON embedded in prose."""
        text = 'The intent is {"intent": "GOODBYE", "confidence": 0.95} as classified.'
        result = llm_handler._extract_json(text)
        parsed = json.loads(result)
        self.assertEqual(parsed["intent"], "GOODBYE")


if __name__ == "__main__":
    unittest.main(verbosity=2)
