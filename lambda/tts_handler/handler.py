"""
TTS Handler Lambda
Converts text responses to speech using Amazon Polly.
Supports neural voices and SSML for natural-sounding IVR responses.
"""
import hashlib
import os
import time
from typing import Any, Dict, Optional

import boto3
from botocore.exceptions import ClientError

from ivr_utils import get_logger, success_response, error_response, MetricsPublisher

logger = get_logger(__name__)
ENVIRONMENT = os.environ.get("ENVIRONMENT", "dev")
PROJECT_NAME = os.environ.get("PROJECT_NAME", "ai-voice-ivr")
AUDIO_BUCKET = os.environ.get("AUDIO_BUCKET", "")
POLLY_VOICE_ID = os.environ.get("POLLY_VOICE_ID", "Joanna")  # Neural English voice
POLLY_ENGINE = os.environ.get("POLLY_ENGINE", "neural")
POLLY_LANGUAGE = os.environ.get("POLLY_LANGUAGE", "en-US")
POLLY_FORMAT = os.environ.get("POLLY_FORMAT", "pcm")  # PCM for telephony

polly = boto3.client("polly")
s3 = boto3.client("s3")
metrics = MetricsPublisher(PROJECT_NAME, ENVIRONMENT)

# Audio format config for Amazon Connect / telephony
AUDIO_CONFIG = {
    "pcm": {"ContentType": "audio/pcm", "SampleRate": "8000"},
    "mp3": {"ContentType": "audio/mpeg", "SampleRate": "22050"},
    "ogg_vorbis": {"ContentType": "audio/ogg", "SampleRate": "22050"}
}


# ─────────────────────────────────────────────
# Lambda Entry Point
# ─────────────────────────────────────────────
def lambda_handler(event: Dict, context: Any) -> Dict:
    """
    Synthesizes text to speech using Amazon Polly.

    Event format:
    {
        "operation": "SYNTHESIZE | SYNTHESIZE_AND_STORE | GET_VOICES",
        "text": "Welcome to AI Banking Assistant.",
        "session_id": "...",
        "use_ssml": false,
        "voice_id": "Joanna",     # optional override
        "cache": true             # whether to cache in S3
    }
    """
    operation = event.get("operation", "SYNTHESIZE_AND_STORE")
    logger.info("TTSHandler operation=%s session_id=%s",
                operation, event.get("session_id", "N/A"))

    start_time = time.time()
    try:
        if operation == "SYNTHESIZE":
            result = synthesize_speech(event)
        elif operation == "SYNTHESIZE_AND_STORE":
            result = synthesize_and_store(event)
        elif operation == "GET_VOICES":
            result = list_voices(event)
        else:
            return error_response(f"Unknown operation: {operation}", 400, "INVALID_OPERATION")

        latency_ms = (time.time() - start_time) * 1000
        metrics.record_latency("TTSSynthesis", latency_ms)
        return result

    except polly.exceptions.InvalidSsmlException as exc:
        logger.error("Invalid SSML: %s", exc)
        return error_response("Invalid SSML markup", 400, "INVALID_SSML")
    except ClientError as exc:
        logger.error("AWS error in TTSHandler: %s", exc)
        return error_response(str(exc), 500, "AWS_ERROR")
    except Exception as exc:
        logger.error("Unexpected error in TTSHandler: %s", exc, exc_info=True)
        return error_response("Internal TTS error", 500, "INTERNAL_ERROR")


# ─────────────────────────────────────────────
# TTS Operations
# ─────────────────────────────────────────────
def synthesize_speech(event: Dict) -> Dict:
    """
    Synthesizes speech and returns audio as base64 (for small payloads).
    """
    import base64
    text = event.get("text", "")
    if not text:
        return error_response("text is required", 400, "MISSING_TEXT")

    text_type, processed_text = _prepare_text(text, event.get("use_ssml", False))
    voice_id = event.get("voice_id", POLLY_VOICE_ID)
    audio_format = event.get("audio_format", POLLY_FORMAT)
    sample_rate = AUDIO_CONFIG.get(audio_format, AUDIO_CONFIG["pcm"])["SampleRate"]

    response = polly.synthesize_speech(
        Text=processed_text,
        TextType=text_type,
        VoiceId=voice_id,
        Engine=POLLY_ENGINE,
        LanguageCode=POLLY_LANGUAGE,
        OutputFormat=audio_format,
        SampleRate=sample_rate
    )

    audio_bytes = response["AudioStream"].read()
    audio_b64 = base64.b64encode(audio_bytes).decode("utf-8")

    metrics.put_metric("TTSSynthesisCount", 1)
    logger.info("TTS_SYNTHESIZED text_len=%d audio_bytes=%d voice=%s",
                len(text), len(audio_bytes), voice_id)

    return success_response({
        "audio_base64": audio_b64,
        "audio_format": audio_format,
        "content_type": AUDIO_CONFIG.get(audio_format, {}).get("ContentType", "audio/pcm"),
        "sample_rate": sample_rate,
        "text_len": len(text)
    })


def synthesize_and_store(event: Dict) -> Dict:
    """
    Synthesizes speech and stores audio file in S3.
    Returns a pre-signed URL for Amazon Connect to play.
    Implements caching by hashing the text to reuse existing files.
    """
    text = event.get("text", "")
    session_id = event.get("session_id", "shared")
    use_cache = event.get("cache", True)
    audio_format = event.get("audio_format", POLLY_FORMAT)
    voice_id = event.get("voice_id", POLLY_VOICE_ID)

    if not text:
        return error_response("text is required", 400, "MISSING_TEXT")

    # Generate cache key based on text + voice
    cache_key = hashlib.sha256(f"{text}{voice_id}{audio_format}".encode()).hexdigest()[:16]
    ext_map = {"pcm": "pcm", "mp3": "mp3", "ogg_vorbis": "ogg"}
    s3_key = f"tts-cache/{cache_key}.{ext_map.get(audio_format, 'pcm')}"

    # Check cache first
    if use_cache:
        cached_url = _get_cached_audio(s3_key)
        if cached_url:
            logger.info("TTS_CACHE_HIT key=%s", cache_key)
            return success_response({
                "s3_key": s3_key,
                "presigned_url": cached_url,
                "cached": True
            })

    # Synthesize
    text_type, processed_text = _prepare_text(text, event.get("use_ssml", False))
    sample_rate = AUDIO_CONFIG.get(audio_format, AUDIO_CONFIG["pcm"])["SampleRate"]

    response = polly.synthesize_speech(
        Text=processed_text,
        TextType=text_type,
        VoiceId=voice_id,
        Engine=POLLY_ENGINE,
        LanguageCode=POLLY_LANGUAGE,
        OutputFormat=audio_format,
        SampleRate=sample_rate
    )

    audio_bytes = response["AudioStream"].read()

    # Store in S3 with server-side encryption
    content_type = AUDIO_CONFIG.get(audio_format, {}).get("ContentType", "audio/pcm")
    s3.put_object(
        Bucket=AUDIO_BUCKET,
        Key=s3_key,
        Body=audio_bytes,
        ContentType=content_type,
        ServerSideEncryption="aws:kms",
        Metadata={
            "voice-id": voice_id,
            "sample-rate": sample_rate,
            "text-hash": cache_key
        }
    )

    # Generate pre-signed URL (valid 1 hour)
    presigned_url = s3.generate_presigned_url(
        "get_object",
        Params={"Bucket": AUDIO_BUCKET, "Key": s3_key},
        ExpiresIn=3600
    )

    metrics.put_metric("TTSSynthesisCount", 1)
    logger.info("TTS_SYNTHESIZED_STORED text_len=%d s3_key=%s", len(text), s3_key)

    return success_response({
        "s3_key": s3_key,
        "presigned_url": presigned_url,
        "audio_bytes": len(audio_bytes),
        "cached": False
    })


def list_voices(event: Dict) -> Dict:
    """Returns available Polly neural voices for the configured language."""
    response = polly.describe_voices(
        Engine=POLLY_ENGINE,
        LanguageCode=POLLY_LANGUAGE,
        IncludeAdditionalLanguageCodes=False
    )
    voices = [{
        "id": v["Id"],
        "name": v["Name"],
        "gender": v["Gender"],
        "language": v["LanguageCode"]
    } for v in response.get("Voices", [])]

    return success_response({"voices": voices, "total": len(voices)})


# ─────────────────────────────────────────────
# SSML Helpers for Natural IVR Speech
# ─────────────────────────────────────────────
def wrap_ssml(text: str, rate: str = "medium", pause_after: str = "500ms") -> str:
    """Wraps text in SSML for more natural IVR delivery."""
    return (
        f'<speak>'
        f'<prosody rate="{rate}">'
        f'{text}'
        f'</prosody>'
        f'<break time="{pause_after}"/>'
        f'</speak>'
    )


def _prepare_text(text: str, use_ssml: bool) -> tuple:
    """Returns (text_type, processed_text) for Polly."""
    if use_ssml or text.strip().startswith("<speak>"):
        return "ssml", text
    # Auto-wrap in SSML for better voice quality
    return "ssml", wrap_ssml(text)


def _get_cached_audio(s3_key: str) -> Optional[str]:
    """Checks if a cached audio file exists and returns pre-signed URL."""
    try:
        s3.head_object(Bucket=AUDIO_BUCKET, Key=s3_key)
        return s3.generate_presigned_url(
            "get_object",
            Params={"Bucket": AUDIO_BUCKET, "Key": s3_key},
            ExpiresIn=3600
        )
    except ClientError:
        return None
