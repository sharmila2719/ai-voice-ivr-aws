"""
Unit tests for Session Manager Lambda (DynamoDB CRUD).
"""
import json
import sys
import os
import time
import unittest
from unittest.mock import MagicMock, patch, ANY

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../lambda/layers/shared/python"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../lambda/session_manager"))

os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("PROJECT_NAME", "ai-voice-ivr")
os.environ.setdefault("SESSIONS_TABLE", "ai-voice-ivr-sessions-test")
os.environ.setdefault("CONVERSATIONS_TABLE", "ai-voice-ivr-conversations-test")

from ivr_utils import CallSession, DialogState


class TestCallSessionModel(unittest.TestCase):
    """Unit tests for CallSession data model."""

    def test_create_session(self):
        session = CallSession(
            session_id="test-001",
            call_id="call-001",
            caller_number="+91-9876543210"
        )
        self.assertEqual(session.session_id, "test-001")
        self.assertEqual(session.call_id, "call-001")
        self.assertEqual(session.state, DialogState.GREETING)
        self.assertEqual(session.turn_number, 0)
        self.assertEqual(session.conversation_history, [])
        self.assertIsNotNone(session.created_at)
        self.assertGreater(session.ttl, int(time.time()))

    def test_add_turn_increments_counter(self):
        session = CallSession("s1", "c1", "+91-0000000000")
        session.add_turn("user", "Hello", Intent="GREETING")
        self.assertEqual(session.turn_number, 1)
        self.assertEqual(len(session.conversation_history), 1)

    def test_add_multiple_turns(self):
        session = CallSession("s1", "c1", "+91-0000000000")
        session.add_turn("user", "Hello")
        session.add_turn("assistant", "Welcome!")
        session.add_turn("user", "What is my balance?")
        self.assertEqual(session.turn_number, 3)
        self.assertEqual(len(session.conversation_history), 3)

    def test_to_dict_serializable(self):
        session = CallSession("s1", "c1", "+91-0000000000")
        session.add_turn("user", "Test")
        data = session.to_dict()
        # Should be JSON serializable
        json_str = json.dumps(data, default=str)
        self.assertIsInstance(json_str, str)

    def test_from_dict_round_trip(self):
        original = CallSession("s1", "c1", "+91-0000000000", customer_id="CUST001")
        original.add_turn("user", "Hello", intent="GREETING")
        original.state = DialogState.RESPONDING

        data = original.to_dict()
        restored = CallSession.from_dict(data)

        self.assertEqual(restored.session_id, original.session_id)
        self.assertEqual(restored.call_id, original.call_id)
        self.assertEqual(restored.customer_id, original.customer_id)
        self.assertEqual(restored.state, original.state)
        self.assertEqual(restored.turn_number, original.turn_number)
        self.assertEqual(len(restored.conversation_history), 1)

    def test_ttl_is_in_future(self):
        session = CallSession("s1", "c1", "+91-0000000000")
        self.assertGreater(session.ttl, int(time.time()))
        # TTL should be ~1 hour in future
        self.assertLess(session.ttl, int(time.time()) + 7200)


class TestSessionManagerHandler(unittest.TestCase):
    """Tests for Session Manager Lambda handler."""

    def _mock_get_response(self, session_id: str) -> dict:
        """Builds a mock DynamoDB query response."""
        return {
            "Items": [{
                "session_id": session_id,
                "call_id": "call-001",
                "caller_number": "+91-1234567890",
                "state": DialogState.GREETING,
                "turn_number": 2,
                "conversation_history": [],
                "created_at": "2025-07-05T10:00:00+00:00",
                "updated_at": "2025-07-05T10:01:00+00:00",
                "ttl": int(time.time()) + 3600
            }]
        }

    @patch("handler.sessions_table")
    def test_create_session(self, mock_table):
        import handler as session_handler
        mock_table.put_item.return_value = {}

        event = {
            "operation": "CREATE",
            "call_id": "call-001",
            "caller_number": "+91-9876543210"
        }
        result = session_handler.lambda_handler(event, {})

        self.assertEqual(result["statusCode"], 201)
        body = json.loads(result["body"])
        self.assertIn("session_id", body)
        self.assertIsNotNone(body["session_id"])
        mock_table.put_item.assert_called_once()

    @patch("handler.sessions_table")
    def test_get_session_found(self, mock_table):
        import handler as session_handler
        session_id = "test-session-001"
        mock_table.query.return_value = self._mock_get_response(session_id)

        event = {"operation": "GET", "session_id": session_id}
        result = session_handler.lambda_handler(event, {})

        self.assertEqual(result["statusCode"], 200)
        body = json.loads(result["body"])
        self.assertEqual(body["session_id"], session_id)

    @patch("handler.sessions_table")
    def test_get_session_not_found(self, mock_table):
        import handler as session_handler
        mock_table.query.return_value = {"Items": []}

        event = {"operation": "GET", "session_id": "nonexistent"}
        result = session_handler.lambda_handler(event, {})

        self.assertEqual(result["statusCode"], 404)
        body = json.loads(result["body"])
        self.assertEqual(body["error"], "SESSION_NOT_FOUND")

    @patch("handler.conversations_table")
    @patch("handler.sessions_table")
    def test_add_conversation_turn(self, mock_sessions, mock_conversations):
        import handler as session_handler
        mock_sessions.query.return_value = self._mock_get_response("session-001")
        mock_conversations.put_item.return_value = {}
        mock_sessions.update_item.return_value = {}

        event = {
            "operation": "ADD_TURN",
            "session_id": "session-001",
            "role": "user",
            "content": "What is my balance?",
            "intent": "BALANCE_INQUIRY"
        }
        result = session_handler.lambda_handler(event, {})

        self.assertEqual(result["statusCode"], 200)
        body = json.loads(result["body"])
        self.assertIn("turn_number", body)
        self.assertEqual(body["turn_number"], 3)  # was 2, now 3
        mock_conversations.put_item.assert_called_once()

    def test_missing_operation_returns_error(self):
        import handler as session_handler
        event = {}
        result = session_handler.lambda_handler(event, {})
        self.assertEqual(result["statusCode"], 500)  # Unknown operation

    def test_unknown_operation(self):
        import handler as session_handler
        event = {"operation": "INVALID"}
        result = session_handler.lambda_handler(event, {})
        self.assertEqual(result["statusCode"], 400)
        body = json.loads(result["body"])
        self.assertEqual(body["error"], "INVALID_OPERATION")


if __name__ == "__main__":
    unittest.main(verbosity=2)
