"""
Unit tests for ivr_utils shared layer - models, helpers, and utilities.
"""
import json
import sys
import os
import time
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../lambda/layers/shared/python"))

os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("PROJECT_NAME", "ai-voice-ivr")

from ivr_utils import (
    CallSession, DialogState, Intent,
    get_logger, success_response, error_response,
    MetricsPublisher, with_retry
)


class TestCallSessionCreation(unittest.TestCase):

    def test_creates_with_required_fields(self):
        s = CallSession("s1", "c1", "+91-9999999999")
        self.assertEqual(s.session_id, "s1")
        self.assertEqual(s.call_id, "c1")
        self.assertEqual(s.caller_number, "+91-9999999999")
        self.assertIsNone(s.customer_id)

    def test_creates_with_customer_id(self):
        s = CallSession("s1", "c1", "+91-9999999999", customer_id="CUST001")
        self.assertEqual(s.customer_id, "CUST001")

    def test_initial_state_is_greeting(self):
        s = CallSession("s1", "c1", "+91-0")
        self.assertEqual(s.state, DialogState.GREETING)

    def test_initial_turn_number_is_zero(self):
        s = CallSession("s1", "c1", "+91-0")
        self.assertEqual(s.turn_number, 0)

    def test_initial_history_is_empty(self):
        s = CallSession("s1", "c1", "+91-0")
        self.assertEqual(s.conversation_history, [])

    def test_ttl_set_approximately_one_hour_ahead(self):
        now = int(time.time())
        s = CallSession("s1", "c1", "+91-0")
        self.assertGreater(s.ttl, now + 3500)
        self.assertLess(s.ttl, now + 3700)


class TestCallSessionAddTurn(unittest.TestCase):

    def setUp(self):
        self.session = CallSession("s1", "c1", "+91-0")

    def test_add_user_turn(self):
        self.session.add_turn("user", "Hello there")
        self.assertEqual(self.session.turn_number, 1)
        self.assertEqual(self.session.conversation_history[0]["role"], "user")
        self.assertEqual(self.session.conversation_history[0]["content"], "Hello there")

    def test_add_assistant_turn(self):
        self.session.add_turn("assistant", "Welcome!")
        self.assertEqual(self.session.conversation_history[0]["role"], "assistant")

    def test_turn_includes_timestamp(self):
        self.session.add_turn("user", "Test")
        turn = self.session.conversation_history[0]
        self.assertIn("timestamp", turn)
        self.assertIsNotNone(turn["timestamp"])

    def test_turn_includes_intent_when_provided(self):
        self.session.add_turn("user", "Check balance", intent="BALANCE_INQUIRY")
        self.assertEqual(self.session.conversation_history[0]["intent"], "BALANCE_INQUIRY")

    def test_turn_increments_sequentially(self):
        for i in range(5):
            self.session.add_turn("user", f"Message {i}")
        self.assertEqual(self.session.turn_number, 5)
        for i, turn in enumerate(self.session.conversation_history):
            self.assertEqual(turn["turn"], i + 1)

    def test_updated_at_changes_after_turn(self):
        original_updated = self.session.updated_at
        time.sleep(0.01)
        self.session.add_turn("user", "Test")
        self.assertNotEqual(self.session.updated_at, original_updated)


class TestCallSessionSerialization(unittest.TestCase):

    def test_to_dict_contains_all_fields(self):
        s = CallSession("s1", "c1", "+91-0", customer_id="CUST001")
        d = s.to_dict()
        required = ["session_id", "call_id", "caller_number", "customer_id",
                    "state", "turn_number", "conversation_history",
                    "created_at", "updated_at", "ttl"]
        for field in required:
            self.assertIn(field, d, f"Missing field: {field}")

    def test_to_dict_is_json_serializable(self):
        s = CallSession("s1", "c1", "+91-0")
        s.add_turn("user", "Hello")
        d = s.to_dict()
        # Should not raise
        json_str = json.dumps(d, default=str)
        self.assertIsInstance(json_str, str)

    def test_from_dict_round_trip_all_fields(self):
        original = CallSession("s-round-trip", "c1", "+91-9876543210", customer_id="CUST999")
        original.add_turn("user", "Hello", intent="GREETING")
        original.add_turn("assistant", "Welcome!", intent="GREETING")
        original.state = DialogState.RESPONDING

        d = original.to_dict()
        restored = CallSession.from_dict(d)

        self.assertEqual(restored.session_id, original.session_id)
        self.assertEqual(restored.call_id, original.call_id)
        self.assertEqual(restored.caller_number, original.caller_number)
        self.assertEqual(restored.customer_id, original.customer_id)
        self.assertEqual(restored.state, original.state)
        self.assertEqual(restored.turn_number, original.turn_number)
        self.assertEqual(len(restored.conversation_history), 2)
        self.assertEqual(restored.ttl, original.ttl)

    def test_from_dict_handles_missing_optional_fields(self):
        minimal = {
            "session_id": "s-minimal",
            "call_id": "c-minimal",
            "caller_number": "+91-0"
        }
        session = CallSession.from_dict(minimal)
        self.assertEqual(session.state, DialogState.GREETING)
        self.assertEqual(session.turn_number, 0)
        self.assertEqual(session.conversation_history, [])


class TestResponseHelpers(unittest.TestCase):

    def test_success_response_status_200(self):
        resp = success_response({"key": "value"})
        self.assertEqual(resp["statusCode"], 200)

    def test_success_response_body_is_json(self):
        resp = success_response({"message": "ok"})
        body = json.loads(resp["body"])
        self.assertEqual(body["message"], "ok")

    def test_success_response_custom_status(self):
        resp = success_response({"created": True}, 201)
        self.assertEqual(resp["statusCode"], 201)

    def test_success_response_has_content_type(self):
        resp = success_response({})
        self.assertEqual(resp["headers"]["Content-Type"], "application/json")

    def test_success_response_has_request_id(self):
        resp = success_response({})
        self.assertIn("X-Request-Id", resp["headers"])

    def test_error_response_status_500(self):
        resp = error_response("Something went wrong")
        self.assertEqual(resp["statusCode"], 500)

    def test_error_response_has_error_code(self):
        resp = error_response("Not found", 404, "NOT_FOUND")
        body = json.loads(resp["body"])
        self.assertEqual(body["error"], "NOT_FOUND")
        self.assertEqual(body["message"], "Not found")

    def test_error_response_has_timestamp(self):
        resp = error_response("Test error")
        body = json.loads(resp["body"])
        self.assertIn("timestamp", body)

    def test_error_response_custom_status(self):
        resp = error_response("Throttled", 429, "THROTTLED")
        self.assertEqual(resp["statusCode"], 429)


class TestIntentConstants(unittest.TestCase):

    def test_all_intents_in_list(self):
        expected = [
            "GREETING", "BALANCE_INQUIRY", "TRANSACTION_HISTORY",
            "OPEN_TICKET", "TRANSFER_AGENT", "GOODBYE", "UNKNOWN", "FAQ"
        ]
        for intent in expected:
            self.assertIn(intent, Intent.ALL)

    def test_intent_values_are_strings(self):
        self.assertIsInstance(Intent.BALANCE_INQUIRY, str)
        self.assertIsInstance(Intent.UNKNOWN, str)

    def test_all_list_has_no_duplicates(self):
        self.assertEqual(len(Intent.ALL), len(set(Intent.ALL)))


class TestMetricsPublisher(unittest.TestCase):

    @patch("ivr_utils.boto3")
    def test_put_metric_calls_cloudwatch(self, mock_boto3):
        mock_cw = MagicMock()
        mock_boto3.client.return_value = mock_cw
        publisher = MetricsPublisher("ai-voice-ivr", "test")
        publisher.put_metric("TestMetric", 1.0)
        mock_cw.put_metric_data.assert_called_once()

    @patch("ivr_utils.boto3")
    def test_put_metric_includes_environment_dimension(self, mock_boto3):
        mock_cw = MagicMock()
        mock_boto3.client.return_value = mock_cw
        publisher = MetricsPublisher("ai-voice-ivr", "prod")
        publisher.put_metric("CallsCompleted", 1.0)
        call_kwargs = mock_cw.put_metric_data.call_args[1]
        dims = call_kwargs["MetricData"][0]["Dimensions"]
        env_dim = next((d for d in dims if d["Name"] == "Environment"), None)
        self.assertIsNotNone(env_dim)
        self.assertEqual(env_dim["Value"], "prod")

    @patch("ivr_utils.boto3")
    def test_put_metric_failure_is_non_fatal(self, mock_boto3):
        """CloudWatch failure should not crash the application."""
        mock_cw = MagicMock()
        mock_cw.put_metric_data.side_effect = Exception("CloudWatch unavailable")
        mock_boto3.client.return_value = mock_cw
        publisher = MetricsPublisher("ai-voice-ivr", "test")
        # Should not raise
        publisher.put_metric("TestMetric", 1.0)

    @patch("ivr_utils.boto3")
    def test_record_intent_calls_put_metric(self, mock_boto3):
        mock_cw = MagicMock()
        mock_boto3.client.return_value = mock_cw
        publisher = MetricsPublisher("ai-voice-ivr", "test")
        publisher.record_intent("BALANCE_INQUIRY")
        mock_cw.put_metric_data.assert_called_once()

    @patch("ivr_utils.boto3")
    def test_record_latency_uses_milliseconds_unit(self, mock_boto3):
        mock_cw = MagicMock()
        mock_boto3.client.return_value = mock_cw
        publisher = MetricsPublisher("ai-voice-ivr", "test")
        publisher.record_latency("ASRTranscription", 350.5)
        call_kwargs = mock_cw.put_metric_data.call_args[1]
        unit = call_kwargs["MetricData"][0]["Unit"]
        self.assertEqual(unit, "Milliseconds")


class TestWithRetryDecorator(unittest.TestCase):

    def test_succeeds_on_first_attempt(self):
        call_count = [0]

        @with_retry(max_attempts=3)
        def my_fn():
            call_count[0] += 1
            return "success"

        result = my_fn()
        self.assertEqual(result, "success")
        self.assertEqual(call_count[0], 1)

    def test_retries_on_throttling(self):
        from botocore.exceptions import ClientError
        call_count = [0]

        @with_retry(max_attempts=3, delay_seconds=0.01)
        def my_fn():
            call_count[0] += 1
            if call_count[0] < 3:
                error = ClientError(
                    {"Error": {"Code": "ThrottlingException", "Message": "Throttled"}},
                    "InvokeModel"
                )
                raise error
            return "success_after_retry"

        result = my_fn()
        self.assertEqual(result, "success_after_retry")
        self.assertEqual(call_count[0], 3)

    def test_raises_non_throttle_errors_immediately(self):
        from botocore.exceptions import ClientError

        @with_retry(max_attempts=3)
        def my_fn():
            raise ClientError(
                {"Error": {"Code": "ValidationException", "Message": "Invalid"}},
                "InvokeModel"
            )

        with self.assertRaises(ClientError):
            my_fn()


if __name__ == "__main__":
    unittest.main(verbosity=2)
