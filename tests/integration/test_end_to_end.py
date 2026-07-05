"""
Integration tests for the AI Voice IVR Platform.
These tests verify the full pipeline using mocked AWS services.
Tests simulate the Amazon Connect → Lambda → Bedrock → Polly flow.
"""
import json
import sys
import os
import time
import unittest
from decimal import Decimal
from io import BytesIO
from unittest.mock import MagicMock, patch, call

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../lambda/layers/shared/python"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../lambda/bot_orchestrator"))

os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("PROJECT_NAME", "ai-voice-ivr")
os.environ.setdefault("CLAUDE_MODEL_ID", "anthropic.claude-3-sonnet-20240229-v1:0")
os.environ.setdefault("SESSIONS_TABLE", "ai-voice-ivr-sessions-test")
os.environ.setdefault("AUDIO_BUCKET", "ai-voice-ivr-audio-test")
os.environ.setdefault("KNOWLEDGE_BASE_ID", "test-kb-001")
os.environ.setdefault("PROCESSING_QUEUE_URL", "https://sqs.us-east-1.amazonaws.com/123/test-queue")


def _make_connect_event(event_type: str, session_id: str = "",
                        transcript: str = "", caller: str = "+91-9876543210") -> dict:
    """Builds a mock Amazon Connect event."""
    return {
        "Details": {
            "ContactData": {
                "ContactId": "test-contact-001",
                "Channel": "VOICE",
                "CustomerEndpoint": {"Address": caller},
                "Attributes": {
                    "event_type": event_type,
                    "session_id": session_id,
                    "transcript": transcript,
                    "audio_s3_key": ""
                }
            },
            "Parameters": {}
        },
        "Name": "ContactFlowEvent"
    }


def _make_lambda_response(data: dict, status_code: int = 200) -> dict:
    """Simulates a Lambda invocation response payload."""
    return {
        "StatusCode": 200,
        "Payload": BytesIO(json.dumps({
            "statusCode": status_code,
            "body": json.dumps(data)
        }).encode())
    }


class TestNewCallFlow(unittest.TestCase):
    """Tests for new call initialization flow."""

    @patch("handler.lambda_client")
    @patch("handler.sessions_table")
    def test_new_call_creates_session_and_plays_greeting(self, mock_table, mock_lambda):
        import handler as orchestrator

        # Mock session creation
        mock_lambda.invoke.side_effect = [
            # 1. Session CREATE
            _make_lambda_response({"session_id": "new-session-001", "call_id": "test-contact-001"}),
            # 2. Customer lookup (not found)
            _make_lambda_response({"error": "CUSTOMER_NOT_FOUND"}, 404),
            # 3. TTS greeting
            _make_lambda_response({"presigned_url": "https://s3.example.com/greeting.pcm", "cached": False}),
            # 4. ADD_TURN
            _make_lambda_response({"session_id": "new-session-001", "turn_number": 1})
        ]

        event = _make_connect_event("NEW_CALL")
        result = orchestrator.lambda_handler(event, {})

        self.assertEqual(result["action"], "PLAY_AUDIO")
        self.assertIn("session_id", result)
        self.assertIn("response_text", result)
        self.assertIn("Welcome", result["response_text"])
        self.assertTrue(result["continue_conversation"])

    @patch("handler.lambda_client")
    def test_new_call_with_known_customer_personalizes_greeting(self, mock_lambda):
        import handler as orchestrator

        mock_lambda.invoke.side_effect = [
            # Session CREATE
            _make_lambda_response({"session_id": "session-002"}),
            # Customer found
            _make_lambda_response({
                "customer_id": "CUST001",
                "name": "Ravi Kumar",
                "phone_number": "+91-9876543210"
            }),
            # Session UPDATE with customer_id
            _make_lambda_response({"updated": True}),
            # TTS
            _make_lambda_response({"presigned_url": "https://s3.example.com/greet.pcm"}),
            # ADD_TURN
            _make_lambda_response({"turn_number": 1})
        ]

        event = _make_connect_event("NEW_CALL", caller="+91-9876543210")
        result = orchestrator.lambda_handler(event, {})

        self.assertEqual(result["action"], "PLAY_AUDIO")
        # Greeting should contain the customer's first name
        self.assertIn("Ravi", result["response_text"])


class TestUserInputFlow(unittest.TestCase):
    """Tests for user input handling (main conversation turns)."""

    def _mock_balance_flow(self, mock_lambda):
        """Sets up mocks for a balance inquiry flow."""
        mock_lambda.invoke.side_effect = [
            # GET session
            _make_lambda_response({
                "session_id": "session-001",
                "call_id": "contact-001",
                "caller_number": "+91-9876543210",
                "customer_id": "CUST001",
                "state": "RESPONDING",
                "turn_number": 2,
                "conversation_history": [
                    {"role": "user", "content": "Hello", "intent": "GREETING", "turn": 1},
                    {"role": "assistant", "content": "Welcome! How can I help?", "intent": "GREETING", "turn": 2}
                ]
            }),
            # RAG retrieval
            _make_lambda_response({"results": [], "total_results": 0}),
            # Customer context
            _make_lambda_response({"customer_id": "CUST001", "name": "Ravi Kumar"}),
            # LLM full turn
            _make_lambda_response({
                "intent": "BALANCE_INQUIRY",
                "response": "Let me check your balance.",
                "action": "FETCH_BALANCE",
                "entities": {}
            }),
            # Integration - GET_BALANCE
            _make_lambda_response({
                "customer_id": "CUST001",
                "customer_name": "Ravi Kumar",
                "accounts": [{"account_type": "savings", "balance": 25000.50, "currency": "INR"}]
            }),
            # TTS
            _make_lambda_response({"presigned_url": "https://s3.example.com/response.pcm"}),
            # ADD_TURN user
            _make_lambda_response({"turn_number": 3}),
            # ADD_TURN assistant
            _make_lambda_response({"turn_number": 4}),
            # UPDATE session
            _make_lambda_response({"updated": True})
        ]

    @patch("handler.lambda_client")
    def test_balance_inquiry_returns_balance(self, mock_lambda):
        import handler as orchestrator
        self._mock_balance_flow(mock_lambda)

        event = _make_connect_event(
            "USER_INPUT",
            session_id="session-001",
            transcript="What is my account balance?"
        )
        result = orchestrator.lambda_handler(event, {})

        self.assertEqual(result["action"], "PLAY_AUDIO")
        self.assertEqual(result["intent"], "BALANCE_INQUIRY")
        self.assertTrue(result["continue_conversation"])
        # Response should contain balance
        self.assertIn("25,000.50", result["response_text"])

    @patch("handler.lambda_client")
    def test_goodbye_ends_conversation(self, mock_lambda):
        import handler as orchestrator

        mock_lambda.invoke.side_effect = [
            _make_lambda_response({
                "session_id": "session-001", "call_id": "c1",
                "caller_number": "+91-0000000000", "customer_id": None,
                "state": "RESPONDING", "turn_number": 4, "conversation_history": []
            }),
            _make_lambda_response({"results": []}),   # RAG
            _make_lambda_response({}),                 # customer context
            _make_lambda_response({                    # LLM
                "intent": "GOODBYE",
                "response": "Thank you for calling.",
                "action": None,
                "entities": {}
            }),
            _make_lambda_response({"presigned_url": "https://s3.example.com/bye.pcm"}),  # TTS
            _make_lambda_response({"turn_number": 5}),   # ADD_TURN user
            _make_lambda_response({"turn_number": 6}),   # ADD_TURN assistant
            _make_lambda_response({"updated": True})     # UPDATE
        ]

        event = _make_connect_event("USER_INPUT", session_id="session-001", transcript="No, goodbye")
        result = orchestrator.lambda_handler(event, {})

        self.assertFalse(result["continue_conversation"])
        self.assertEqual(result["intent"], "GOODBYE")

    @patch("handler.lambda_client")
    def test_transfer_agent_returns_transfer_action(self, mock_lambda):
        import handler as orchestrator

        mock_lambda.invoke.side_effect = [
            _make_lambda_response({
                "session_id": "session-001", "call_id": "c1",
                "caller_number": "+91-0000000000", "customer_id": None,
                "state": "RESPONDING", "turn_number": 2, "conversation_history": []
            }),
            _make_lambda_response({"results": []}),  # RAG
            _make_lambda_response({}),               # customer context
            _make_lambda_response({                  # LLM
                "intent": "TRANSFER_AGENT",
                "response": "Connecting you to an agent.",
                "action": None,
                "entities": {}
            }),
        ]

        event = _make_connect_event("USER_INPUT", session_id="session-001",
                                    transcript="I want to speak to a real person")
        result = orchestrator.lambda_handler(event, {})

        self.assertEqual(result["action"], "TRANSFER_TO_AGENT")
        self.assertFalse(result["continue_conversation"])

    @patch("handler.lambda_client")
    def test_empty_transcript_returns_reprompt(self, mock_lambda):
        import handler as orchestrator

        event = _make_connect_event("USER_INPUT", session_id="session-001", transcript="")
        result = orchestrator.lambda_handler(event, {})

        self.assertEqual(result["action"], "PLAY_AND_LISTEN")
        self.assertTrue(result["continue_conversation"])


class TestCallEndFlow(unittest.TestCase):
    """Tests for call termination."""

    @patch("handler.lambda_client")
    def test_call_end_closes_session(self, mock_lambda):
        import handler as orchestrator
        mock_lambda.invoke.return_value = _make_lambda_response({"ended": True})

        event = _make_connect_event("CALL_END", session_id="session-001")
        result = orchestrator.lambda_handler(event, {})

        self.assertEqual(result["action"], "END_CALL")
        self.assertFalse(result["continue_conversation"])
        mock_lambda.invoke.assert_called_once()

    @patch("handler.lambda_client")
    def test_error_returns_safe_fallback(self, mock_lambda):
        """Ensure orchestrator always returns a safe response even on error."""
        import handler as orchestrator
        mock_lambda.invoke.side_effect = Exception("Unexpected DynamoDB error")

        event = _make_connect_event("USER_INPUT", session_id="session-001",
                                    transcript="Check balance")
        result = orchestrator.lambda_handler(event, {})

        # Must always return a valid response for Connect
        self.assertIn("action", result)
        self.assertIn("response_text", result)
        # On error, should transfer to agent
        self.assertEqual(result["action"], "PLAY_AND_TRANSFER")


class TestEnrichResponse(unittest.TestCase):
    """Tests for response enrichment with backend data."""

    def test_enrich_balance_response(self):
        import handler as orchestrator

        action_result = {
            "accounts": [{
                "account_type": "savings",
                "balance": 25000.50,
                "currency": "INR"
            }],
            "customer_name": "Ravi Kumar"
        }
        response = orchestrator._enrich_response(
            "Let me check your balance.", "FETCH_BALANCE",
            action_result, {"name": "Ravi Kumar"}
        )
        self.assertIn("25,000.50", response)
        self.assertIn("savings", response)

    def test_enrich_ticket_response_includes_ticket_id(self):
        import handler as orchestrator

        action_result = {"ticket_id": "TKT-20250705-ABCD1234"}
        response = orchestrator._enrich_response(
            "Creating ticket.", "CREATE_TICKET",
            action_result, {}
        )
        self.assertIn("TKT-20250705-ABCD1234", response)
        self.assertIn("24 hours", response)


if __name__ == "__main__":
    unittest.main(verbosity=2)
