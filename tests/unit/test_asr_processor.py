"""
Unit tests for ASR Processor Lambda (Amazon Transcribe integration).
All AWS calls are mocked.
"""
import json
import sys
import os
import time
import unittest
from unittest.mock import MagicMock, patch, call

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../lambda/layers/shared/python"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../lambda/asr_processor"))

os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("PROJECT_NAME", "ai-voice-ivr")
os.environ.setdefault("AUDIO_BUCKET", "ai-voice-ivr-audio-test-000000000000")
os.environ.setdefault("LANGUAGE_CODE", "en-US")


class TestASRProcessorTranscribeFromS3(unittest.TestCase):
    """Tests for starting Transcribe jobs from S3 audio."""

    @patch("handler.s3")
    @patch("handler.transcribe")
    def test_transcribe_from_s3_starts_job(self, mock_transcribe, mock_s3):
        import handler as asr_handler
        mock_transcribe.start_transcription_job.return_value = {
            "TranscriptionJob": {"TranscriptionJobName": "ivr-test-001", "TranscriptionJobStatus": "IN_PROGRESS"}
        }

        event = {
            "operation": "TRANSCRIBE_S3",
            "audio_s3_key": "audio/session-001/chunk_0001.wav",
            "session_id": "session-001"
        }
        result = asr_handler.lambda_handler(event, {})

        self.assertEqual(result["statusCode"], 202)
        body = json.loads(result["body"])
        self.assertIn("job_name", body)
        self.assertTrue(body["job_name"].startswith("ivr-"))
        self.assertEqual(body["status"], "IN_PROGRESS")
        mock_transcribe.start_transcription_job.assert_called_once()

    @patch("handler.s3")
    @patch("handler.transcribe")
    def test_transcribe_uses_correct_bucket(self, mock_transcribe, mock_s3):
        import handler as asr_handler
        mock_transcribe.start_transcription_job.return_value = {
            "TranscriptionJob": {"TranscriptionJobStatus": "IN_PROGRESS"}
        }

        event = {
            "operation": "TRANSCRIBE_S3",
            "audio_s3_key": "audio/session-abc/chunk_0001.wav",
            "session_id": "session-abc"
        }
        asr_handler.lambda_handler(event, {})

        call_kwargs = mock_transcribe.start_transcription_job.call_args[1]
        media_uri = call_kwargs["Media"]["MediaFileUri"]
        self.assertIn("ai-voice-ivr-audio-test", media_uri)
        self.assertIn("audio/session-abc/chunk_0001.wav", media_uri)

    @patch("handler.s3")
    @patch("handler.transcribe")
    def test_transcribe_sets_pii_redaction(self, mock_transcribe, mock_s3):
        """Verify PII redaction is always enabled for security compliance."""
        import handler as asr_handler
        mock_transcribe.start_transcription_job.return_value = {
            "TranscriptionJob": {"TranscriptionJobStatus": "IN_PROGRESS"}
        }

        event = {
            "operation": "TRANSCRIBE_S3",
            "audio_s3_key": "audio/session-001/audio.wav",
            "session_id": "session-001"
        }
        asr_handler.lambda_handler(event, {})

        call_kwargs = mock_transcribe.start_transcription_job.call_args[1]
        self.assertIn("ContentRedaction", call_kwargs)
        self.assertEqual(call_kwargs["ContentRedaction"]["RedactionType"], "PII")

    @patch("handler.s3")
    @patch("handler.transcribe")
    def test_transcribe_detects_wav_format(self, mock_transcribe, mock_s3):
        import handler as asr_handler
        mock_transcribe.start_transcription_job.return_value = {
            "TranscriptionJob": {"TranscriptionJobStatus": "IN_PROGRESS"}
        }

        event = {
            "operation": "TRANSCRIBE_S3",
            "audio_s3_key": "audio/session/recording.wav"
        }
        asr_handler.lambda_handler(event, {})

        call_kwargs = mock_transcribe.start_transcription_job.call_args[1]
        self.assertEqual(call_kwargs["MediaFormat"], "wav")

    @patch("handler.s3")
    @patch("handler.transcribe")
    def test_transcribe_detects_mp3_format(self, mock_transcribe, mock_s3):
        import handler as asr_handler
        mock_transcribe.start_transcription_job.return_value = {
            "TranscriptionJob": {"TranscriptionJobStatus": "IN_PROGRESS"}
        }

        event = {
            "operation": "TRANSCRIBE_S3",
            "audio_s3_key": "audio/session/recording.mp3"
        }
        asr_handler.lambda_handler(event, {})

        call_kwargs = mock_transcribe.start_transcription_job.call_args[1]
        self.assertEqual(call_kwargs["MediaFormat"], "mp3")


class TestASRProcessorGetStatus(unittest.TestCase):
    """Tests for polling transcription job status."""

    @patch("handler.transcribe")
    def test_get_status_in_progress(self, mock_transcribe):
        import handler as asr_handler
        mock_transcribe.get_transcription_job.return_value = {
            "TranscriptionJob": {
                "TranscriptionJobName": "ivr-test-001",
                "TranscriptionJobStatus": "IN_PROGRESS",
                "LanguageCode": "en-US",
                "CompletionTime": None
            }
        }

        event = {"operation": "GET_STATUS", "job_name": "ivr-test-001"}
        result = asr_handler.lambda_handler(event, {})

        self.assertEqual(result["statusCode"], 200)
        body = json.loads(result["body"])
        self.assertEqual(body["status"], "IN_PROGRESS")

    @patch("handler.transcribe")
    def test_get_status_completed(self, mock_transcribe):
        import handler as asr_handler
        mock_transcribe.get_transcription_job.return_value = {
            "TranscriptionJob": {
                "TranscriptionJobName": "ivr-test-001",
                "TranscriptionJobStatus": "COMPLETED",
                "LanguageCode": "en-US",
                "CompletionTime": "2025-07-05T10:00:00Z",
                "Transcript": {
                    "RedactedTranscriptFileUri": "s3://bucket/transcripts/result.json"
                }
            }
        }

        event = {"operation": "GET_STATUS", "job_name": "ivr-test-001"}
        result = asr_handler.lambda_handler(event, {})

        body = json.loads(result["body"])
        self.assertEqual(body["status"], "COMPLETED")
        self.assertIn("transcript_uri", body)

    @patch("handler.transcribe")
    def test_get_status_failed_includes_reason(self, mock_transcribe):
        import handler as asr_handler
        mock_transcribe.get_transcription_job.return_value = {
            "TranscriptionJob": {
                "TranscriptionJobName": "ivr-test-bad",
                "TranscriptionJobStatus": "FAILED",
                "LanguageCode": "en-US",
                "FailureReason": "Audio file format not supported",
                "CompletionTime": None
            }
        }

        event = {"operation": "GET_STATUS", "job_name": "ivr-test-bad"}
        result = asr_handler.lambda_handler(event, {})

        body = json.loads(result["body"])
        self.assertEqual(body["status"], "FAILED")
        self.assertIn("failure_reason", body)
        self.assertIn("not supported", body["failure_reason"])


class TestASRProcessorTranscribeAndWait(unittest.TestCase):
    """Tests for the synchronous transcribe-and-wait pattern."""

    @patch("handler.s3")
    @patch("handler.transcribe")
    def test_transcribe_and_wait_returns_transcript(self, mock_transcribe, mock_s3):
        import handler as asr_handler

        # Start job succeeds
        mock_transcribe.start_transcription_job.return_value = {
            "TranscriptionJob": {"TranscriptionJobStatus": "IN_PROGRESS"}
        }

        # First poll: still in progress; second poll: completed
        mock_transcribe.get_transcription_job.side_effect = [
            {"TranscriptionJob": {
                "TranscriptionJobName": "job-001",
                "TranscriptionJobStatus": "IN_PROGRESS",
                "LanguageCode": "en-US",
                "CompletionTime": None
            }},
            {"TranscriptionJob": {
                "TranscriptionJobName": "job-001",
                "TranscriptionJobStatus": "COMPLETED",
                "LanguageCode": "en-US",
                "CompletionTime": "2025-07-05T10:00:00Z",
                "Transcript": {"RedactedTranscriptFileUri": "s3://bucket/result.json"}
            }}
        ]

        # Mock S3 fetch of transcript JSON
        import json as _json
        from io import BytesIO
        transcript_json = _json.dumps({
            "results": {
                "transcripts": [{"transcript": "What is my account balance?"}]
            }
        }).encode()
        mock_s3.get_object.return_value = {"Body": BytesIO(transcript_json)}

        with patch("handler.time") as mock_time:
            mock_time.time.side_effect = [0, 1, 2, 3, 4, 5]  # simulate elapsed time
            mock_time.sleep = MagicMock()
            event = {
                "operation": "TRANSCRIBE_AND_WAIT",
                "audio_s3_key": "audio/session-001/audio.wav",
                "session_id": "session-001"
            }
            result = asr_handler.lambda_handler(event, {})

        self.assertEqual(result["statusCode"], 200)
        body = json.loads(result["body"])
        self.assertEqual(body["status"], "COMPLETED")
        self.assertEqual(body["transcript"], "What is my account balance?")

    @patch("handler.s3")
    @patch("handler.transcribe")
    def test_transcribe_and_wait_job_failed(self, mock_transcribe, mock_s3):
        import handler as asr_handler

        mock_transcribe.start_transcription_job.return_value = {
            "TranscriptionJob": {"TranscriptionJobStatus": "IN_PROGRESS"}
        }
        mock_transcribe.get_transcription_job.return_value = {
            "TranscriptionJob": {
                "TranscriptionJobName": "job-fail",
                "TranscriptionJobStatus": "FAILED",
                "LanguageCode": "en-US",
                "FailureReason": "Unsupported audio codec",
                "CompletionTime": None
            }
        }

        with patch("handler.time") as mock_time:
            mock_time.time.side_effect = [0, 1, 2]
            mock_time.sleep = MagicMock()
            event = {
                "operation": "TRANSCRIBE_AND_WAIT",
                "audio_s3_key": "audio/session-001/audio.wav",
                "session_id": "session-001"
            }
            result = asr_handler.lambda_handler(event, {})

        self.assertEqual(result["statusCode"], 500)
        body = json.loads(result["body"])
        self.assertEqual(body["error"], "TRANSCRIPTION_FAILED")


class TestASRFormatDetection(unittest.TestCase):
    """Tests for audio format detection utility."""

    def test_wav_detection(self):
        import handler as asr_handler
        self.assertEqual(asr_handler._detect_format("audio/session/recording.wav"), "wav")

    def test_mp3_detection(self):
        import handler as asr_handler
        self.assertEqual(asr_handler._detect_format("audio/file.mp3"), "mp3")

    def test_flac_detection(self):
        import handler as asr_handler
        self.assertEqual(asr_handler._detect_format("audio/file.flac"), "flac")

    def test_unknown_defaults_to_wav(self):
        import handler as asr_handler
        self.assertEqual(asr_handler._detect_format("audio/file.xyz"), "wav")

    def test_uppercase_extension(self):
        import handler as asr_handler
        self.assertEqual(asr_handler._detect_format("audio/file.WAV"), "wav")

    def test_unknown_operation_returns_400(self):
        import handler as asr_handler
        event = {"operation": "INVALID_OP", "audio_s3_key": "audio/test.wav"}
        result = asr_handler.lambda_handler(event, {})
        self.assertEqual(result["statusCode"], 400)


class TestASRUploadChunk(unittest.TestCase):
    """Tests for audio chunk upload helper."""

    @patch("handler.s3")
    def test_upload_audio_chunk_returns_key(self, mock_s3):
        import handler as asr_handler
        mock_s3.put_object.return_value = {}

        key = asr_handler.upload_audio_chunk(b"\x00" * 1024, "session-001", 5)

        self.assertIn("session-001", key)
        self.assertIn("0005", key)
        self.assertTrue(key.endswith(".wav"))

    @patch("handler.s3")
    def test_upload_uses_kms_encryption(self, mock_s3):
        """Verify all audio uploads use server-side KMS encryption."""
        import handler as asr_handler
        mock_s3.put_object.return_value = {}

        asr_handler.upload_audio_chunk(b"audio_data", "session-001", 1)

        call_kwargs = mock_s3.put_object.call_args[1]
        self.assertEqual(call_kwargs["ServerSideEncryption"], "aws:kms")


if __name__ == "__main__":
    unittest.main(verbosity=2)
