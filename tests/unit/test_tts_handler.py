"""
Unit tests for TTS Handler Lambda (Amazon Polly).
"""
import base64
import json
import sys
import os
import unittest
from io import BytesIO
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../lambda/layers/shared/python"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../lambda/tts_handler"))

os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("PROJECT_NAME", "ai-voice-ivr")
os.environ.setdefault("AUDIO_BUCKET", "ai-voice-ivr-audio-test-123456789")
os.environ.setdefault("POLLY_VOICE_ID", "Joanna")
os.environ.setdefault("POLLY_ENGINE", "neural")


def _make_polly_response(audio_content: bytes = b"FAKE_PCM_AUDIO") -> dict:
    return {
        "AudioStream": BytesIO(audio_content),
        "ContentType": "audio/pcm",
        "RequestCharacters": 50,
        "ResponseMetadata": {"HTTPStatusCode": 200}
    }


class TestTTSHandlerSynthesize(unittest.TestCase):

    @patch("handler.s3")
    @patch("handler.polly")
    def test_synthesize_returns_base64_audio(self, mock_polly, mock_s3):
        import handler as tts_handler
        audio_bytes = b"\x00\x01\x02\x03" * 100
        mock_polly.synthesize_speech.return_value = _make_polly_response(audio_bytes)

        event = {
            "operation": "SYNTHESIZE",
            "text": "Welcome to AI Banking Assistant.",
            "session_id": "test-session-001"
        }
        result = tts_handler.lambda_handler(event, {})

        self.assertEqual(result["statusCode"], 200)
        body = json.loads(result["body"])
        self.assertIn("audio_base64", body)
        # Verify it's valid base64
        decoded = base64.b64decode(body["audio_base64"])
        self.assertEqual(decoded, audio_bytes)

    @patch("handler.s3")
    @patch("handler.polly")
    def test_synthesize_calls_polly_with_ssml(self, mock_polly, mock_s3):
        import handler as tts_handler
        mock_polly.synthesize_speech.return_value = _make_polly_response()

        event = {
            "operation": "SYNTHESIZE",
            "text": "Hello there.",
            "session_id": "test-001"
        }
        tts_handler.lambda_handler(event, {})

        call_args = mock_polly.synthesize_speech.call_args[1]
        # Should auto-wrap in SSML
        self.assertEqual(call_args["TextType"], "ssml")
        self.assertIn("<speak>", call_args["Text"])

    def test_synthesize_missing_text_returns_400(self):
        import handler as tts_handler
        event = {"operation": "SYNTHESIZE"}
        result = tts_handler.lambda_handler(event, {})
        self.assertEqual(result["statusCode"], 400)
        body = json.loads(result["body"])
        self.assertEqual(body["error"], "MISSING_TEXT")

    @patch("handler.s3")
    @patch("handler.polly")
    def test_synthesize_and_store_saves_to_s3(self, mock_polly, mock_s3):
        import handler as tts_handler
        mock_polly.synthesize_speech.return_value = _make_polly_response(b"audio_data")
        mock_s3.head_object.side_effect = Exception("Not found")  # No cache
        mock_s3.put_object.return_value = {}
        mock_s3.generate_presigned_url.return_value = "https://s3.example.com/tts-cache/abc.pcm"

        event = {
            "operation": "SYNTHESIZE_AND_STORE",
            "text": "Your balance is 25,000 rupees.",
            "session_id": "test-session-001",
            "cache": False
        }
        result = tts_handler.lambda_handler(event, {})

        self.assertEqual(result["statusCode"], 200)
        body = json.loads(result["body"])
        self.assertIn("s3_key", body)
        self.assertIn("presigned_url", body)
        self.assertFalse(body["cached"])
        mock_s3.put_object.assert_called_once()

    @patch("handler.s3")
    @patch("handler.polly")
    def test_synthesize_and_store_cache_hit(self, mock_polly, mock_s3):
        import handler as tts_handler
        # Simulate cache hit
        mock_s3.head_object.return_value = {"ContentLength": 5000}
        mock_s3.generate_presigned_url.return_value = "https://cached.example.com/audio.pcm"

        event = {
            "operation": "SYNTHESIZE_AND_STORE",
            "text": "Welcome to the system.",
            "cache": True
        }
        result = tts_handler.lambda_handler(event, {})

        body = json.loads(result["body"])
        self.assertTrue(body["cached"])
        # Polly should NOT be called on cache hit
        mock_polly.synthesize_speech.assert_not_called()


class TestSSMLWrap(unittest.TestCase):

    def test_wrap_ssml_contains_speak_tags(self):
        import handler as tts_handler
        result = tts_handler.wrap_ssml("Hello world")
        self.assertTrue(result.startswith("<speak>"))
        self.assertIn("Hello world", result)
        self.assertIn("</speak>", result)

    def test_wrap_ssml_with_break(self):
        import handler as tts_handler
        result = tts_handler.wrap_ssml("Goodbye.", pause_after="700ms")
        self.assertIn('break time="700ms"', result)

    def test_prepare_text_plain_wraps_ssml(self):
        import handler as tts_handler
        text_type, processed = tts_handler._prepare_text("Hello", use_ssml=False)
        self.assertEqual(text_type, "ssml")
        self.assertIn("<speak>", processed)

    def test_prepare_text_explicit_ssml_passthrough(self):
        import handler as tts_handler
        ssml = "<speak>Hello <break time='500ms'/></speak>"
        text_type, processed = tts_handler._prepare_text(ssml, use_ssml=True)
        self.assertEqual(text_type, "ssml")
        self.assertEqual(processed, ssml)


if __name__ == "__main__":
    unittest.main(verbosity=2)
