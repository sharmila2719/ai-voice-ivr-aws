"""
ASR Processor Lambda
Converts speech audio to text using Amazon Transcribe.
Supports both batch (TranscriptionJob) and streaming modes.
"""
import json
import os
import time
import uuid
from typing import Any, Dict, Optional

import boto3
from botocore.exceptions import ClientError

from ivr_utils import get_logger, success_response, error_response, MetricsPublisher, with_retry

logger = get_logger(__name__)
ENVIRONMENT = os.environ.get("ENVIRONMENT", "dev")
PROJECT_NAME = os.environ.get("PROJECT_NAME", "ai-voice-ivr")
AUDIO_BUCKET = os.environ.get("AUDIO_BUCKET", "")
LANGUAGE_CODE = os.environ.get("LANGUAGE_CODE", "en-US")

transcribe = boto3.client("transcribe")
s3 = boto3.client("s3")
metrics = MetricsPublisher(PROJECT_NAME, ENVIRONMENT)


# ─────────────────────────────────────────────
# Lambda Entry Point
# ─────────────────────────────────────────────
def lambda_handler(event: Dict, context: Any) -> Dict:
    """
    Transcribes audio to text.

    Event format:
    {
        "operation": "TRANSCRIBE_S3 | GET_STATUS | TRANSCRIBE_TEXT",
        "audio_s3_key": "audio/session-id/chunk.wav",    # for TRANSCRIBE_S3
        "job_name": "...",                                # for GET_STATUS
        "session_id": "...",
    }
    """
    operation = event.get("operation", "TRANSCRIBE_S3")
    logger.info("ASRProcessor operation=%s session_id=%s",
                operation, event.get("session_id", "N/A"))

    start_time = time.time()
    try:
        if operation == "TRANSCRIBE_S3":
            result = transcribe_from_s3(event)
        elif operation == "GET_STATUS":
            result = get_transcription_status(event["job_name"])
        elif operation == "TRANSCRIBE_AND_WAIT":
            result = transcribe_and_wait(event)
        else:
            return error_response(f"Unknown operation: {operation}", 400, "INVALID_OPERATION")

        latency_ms = (time.time() - start_time) * 1000
        metrics.record_latency("ASRTranscription", latency_ms)
        return result

    except ClientError as exc:
        logger.error("AWS error in ASRProcessor: %s", exc)
        return error_response(str(exc), 500, "AWS_ERROR")
    except Exception as exc:
        logger.error("Unexpected error in ASRProcessor: %s", exc, exc_info=True)
        return error_response("Internal ASR error", 500, "INTERNAL_ERROR")


# ─────────────────────────────────────────────
# Transcription Operations
# ─────────────────────────────────────────────
def transcribe_from_s3(event: Dict) -> Dict:
    """Starts an Amazon Transcribe job for audio stored in S3."""
    audio_s3_key = event["audio_s3_key"]
    session_id = event.get("session_id", str(uuid.uuid4()))
    job_name = f"ivr-{session_id}-{int(time.time())}"

    media_uri = f"s3://{AUDIO_BUCKET}/{audio_s3_key}"

    transcribe.start_transcription_job(
        TranscriptionJobName=job_name,
        Media={"MediaFileUri": media_uri},
        MediaFormat=_detect_format(audio_s3_key),
        LanguageCode=LANGUAGE_CODE,
        OutputBucketName=AUDIO_BUCKET,
        OutputKey=f"transcripts/{session_id}/{job_name}.json",
        Settings={
            "ShowSpeakerLabels": False,
            "ChannelIdentification": False,
            "ShowAlternatives": False
        },
        ContentRedaction={
            "RedactionType": "PII",
            "RedactionOutput": "redacted"
        }
    )

    logger.info("TRANSCRIPTION_STARTED job=%s media=%s", job_name, media_uri)
    return success_response({
        "job_name": job_name,
        "session_id": session_id,
        "status": "IN_PROGRESS",
        "media_uri": media_uri
    }, 202)


def transcribe_and_wait(event: Dict, poll_interval: int = 2, max_wait: int = 60) -> Dict:
    """Starts a transcription job and polls until complete (synchronous)."""
    start_resp = transcribe_from_s3(event)
    if start_resp["statusCode"] != 202:
        return start_resp

    job_name = json.loads(start_resp["body"])["job_name"]
    session_id = event.get("session_id", "unknown")
    start_time = time.time()

    while time.time() - start_time < max_wait:
        status_resp = get_transcription_status(job_name)
        status_data = json.loads(status_resp["body"])
        status = status_data.get("status")

        if status == "COMPLETED":
            transcript = _fetch_transcript(
                AUDIO_BUCKET,
                f"transcripts/{session_id}/{job_name}.json"
            )
            metrics.put_metric("TranscriptionsCompleted", 1)
            logger.info("TRANSCRIPTION_COMPLETE job=%s", job_name)
            return success_response({
                "job_name": job_name,
                "session_id": session_id,
                "status": "COMPLETED",
                "transcript": transcript
            })

        elif status == "FAILED":
            reason = status_data.get("failure_reason", "Unknown reason")
            logger.error("TRANSCRIPTION_FAILED job=%s reason=%s", job_name, reason)
            return error_response(f"Transcription failed: {reason}", 500, "TRANSCRIPTION_FAILED")

        time.sleep(poll_interval)

    return error_response("Transcription timed out", 504, "TRANSCRIPTION_TIMEOUT")


def get_transcription_status(job_name: str) -> Dict:
    """Polls the status of a Transcribe job."""
    try:
        response = transcribe.get_transcription_job(
            TranscriptionJobName=job_name
        )
        job = response["TranscriptionJob"]
        result = {
            "job_name": job_name,
            "status": job["TranscriptionJobStatus"],
            "language_code": job.get("LanguageCode"),
            "completion_time": str(job.get("CompletionTime", ""))
        }
        if job["TranscriptionJobStatus"] == "FAILED":
            result["failure_reason"] = job.get("FailureReason", "Unknown")
        if job["TranscriptionJobStatus"] == "COMPLETED":
            result["transcript_uri"] = job.get("Transcript", {}).get("RedactedTranscriptFileUri", "")

        return success_response(result)
    except transcribe.exceptions.BadRequestException as exc:
        return error_response(str(exc), 404, "JOB_NOT_FOUND")


# ─────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────
def _detect_format(s3_key: str) -> str:
    """Detects audio format from S3 key extension."""
    ext = s3_key.rsplit(".", 1)[-1].lower()
    format_map = {
        "wav": "wav",
        "mp3": "mp3",
        "mp4": "mp4",
        "flac": "flac",
        "ogg": "ogg",
        "webm": "webm"
    }
    return format_map.get(ext, "wav")


def _fetch_transcript(bucket: str, key: str) -> str:
    """Downloads and parses the Transcribe output JSON to extract transcript text."""
    try:
        obj = s3.get_object(Bucket=bucket, Key=key)
        data = json.loads(obj["Body"].read())
        return data["results"]["transcripts"][0]["transcript"]
    except (ClientError, KeyError, json.JSONDecodeError) as exc:
        logger.error("Failed to fetch transcript: %s", exc)
        return ""


def upload_audio_chunk(audio_bytes: bytes, session_id: str, chunk_index: int) -> str:
    """Uploads a raw PCM/WAV audio chunk to S3 and returns the S3 key."""
    s3_key = f"audio/{session_id}/chunk_{chunk_index:04d}.wav"
    s3.put_object(
        Bucket=AUDIO_BUCKET,
        Key=s3_key,
        Body=audio_bytes,
        ContentType="audio/wav",
        ServerSideEncryption="aws:kms"
    )
    logger.debug("Uploaded audio chunk: %s", s3_key)
    return s3_key
