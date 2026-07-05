"""
LLM Handler Lambda
Interfaces with Amazon Bedrock Claude foundation models for:
  - Intent classification
  - Response generation
  - Entity extraction
  - Multi-turn conversation management
"""
import json
import os
import time
from typing import Any, Dict, List, Optional

import boto3
from botocore.exceptions import ClientError

from ivr_utils import (
    Intent, DialogState, get_logger,
    success_response, error_response, MetricsPublisher
)

logger = get_logger(__name__)
ENVIRONMENT = os.environ.get("ENVIRONMENT", "dev")
PROJECT_NAME = os.environ.get("PROJECT_NAME", "ai-voice-ivr")
CLAUDE_MODEL_ID = os.environ.get(
    "CLAUDE_MODEL_ID",
    "anthropic.claude-3-sonnet-20240229-v1:0"
)
KNOWLEDGE_BASE_ID = os.environ.get("KNOWLEDGE_BASE_ID", "")

bedrock = boto3.client("bedrock-runtime")
metrics = MetricsPublisher(PROJECT_NAME, ENVIRONMENT)

# Claude API version
ANTHROPIC_VERSION = "bedrock-2023-05-31"


# ─────────────────────────────────────────────
# Lambda Entry Point
# ─────────────────────────────────────────────
def lambda_handler(event: Dict, context: Any) -> Dict:
    """
    Handles LLM operations using Amazon Bedrock Claude.

    Event format:
    {
        "operation": "CLASSIFY_INTENT | GENERATE_RESPONSE | EXTRACT_ENTITIES",
        "user_text": "What is my account balance?",
        "session_id": "...",
        "conversation_history": [
            {"role": "user", "content": "..."},
            {"role": "assistant", "content": "..."}
        ],
        "rag_context": "...",          # optional - retrieved KB passages
        "customer_context": {...}       # optional - customer data for personalization
    }
    """
    operation = event.get("operation", "CLASSIFY_INTENT")
    logger.info("LLMHandler operation=%s session_id=%s",
                operation, event.get("session_id", "N/A"))

    start_time = time.time()
    try:
        if operation == "CLASSIFY_INTENT":
            result = classify_intent(event)
        elif operation == "GENERATE_RESPONSE":
            result = generate_response(event)
        elif operation == "EXTRACT_ENTITIES":
            result = extract_entities(event)
        elif operation == "FULL_TURN":
            result = full_conversation_turn(event)
        else:
            return error_response(f"Unknown operation: {operation}", 400, "INVALID_OPERATION")

        latency_ms = (time.time() - start_time) * 1000
        metrics.record_latency("LLMInvocation", latency_ms)
        return result

    except bedrock.exceptions.ThrottlingException as exc:
        logger.warning("Bedrock throttled: %s", exc)
        return error_response("Service temporarily unavailable", 429, "THROTTLED")
    except ClientError as exc:
        logger.error("AWS error in LLMHandler: %s", exc)
        return error_response(str(exc), 500, "AWS_ERROR")
    except Exception as exc:
        logger.error("Unexpected error in LLMHandler: %s", exc, exc_info=True)
        return error_response("Internal LLM error", 500, "INTERNAL_ERROR")


# ─────────────────────────────────────────────
# Intent Classification
# ─────────────────────────────────────────────
def classify_intent(event: Dict) -> Dict:
    """
    Classifies user input into one of the defined IVR intents.
    Returns structured JSON with intent + confidence + entities.
    """
    user_text = event.get("user_text", "")
    if not user_text:
        return error_response("user_text is required", 400, "MISSING_INPUT")

    system_prompt = _intent_classification_system_prompt()
    user_message = f'User said: "{user_text}"\n\nClassify the intent and respond in JSON.'

    response_text = _invoke_claude(
        system_prompt=system_prompt,
        messages=[{"role": "user", "content": user_message}],
        max_tokens=256,
        temperature=0.0  # Deterministic for classification
    )

    try:
        # Claude should return JSON - parse it
        parsed = json.loads(_extract_json(response_text))
        intent = parsed.get("intent", Intent.UNKNOWN)
        confidence = parsed.get("confidence", 0.5)
        entities = parsed.get("entities", {})

        metrics.record_intent(intent)
        logger.info("INTENT_CLASSIFIED intent=%s confidence=%.2f user_text=%s",
                    intent, confidence, user_text[:50])

        return success_response({
            "intent": intent,
            "confidence": confidence,
            "entities": entities,
            "raw_text": user_text
        })

    except (json.JSONDecodeError, KeyError) as exc:
        logger.warning("Failed to parse intent JSON: %s | raw: %s", exc, response_text)
        return success_response({
            "intent": Intent.UNKNOWN,
            "confidence": 0.0,
            "entities": {},
            "raw_text": user_text
        })


# ─────────────────────────────────────────────
# Response Generation
# ─────────────────────────────────────────────
def generate_response(event: Dict) -> Dict:
    """
    Generates a conversational voice-optimized response using Claude.
    Incorporates RAG context if provided.
    """
    user_text = event.get("user_text", "")
    conversation_history = event.get("conversation_history", [])
    rag_context = event.get("rag_context", "")
    customer_context = event.get("customer_context", {})
    intent = event.get("intent", Intent.UNKNOWN)

    system_prompt = _response_generation_system_prompt(rag_context, customer_context, intent)

    # Build messages array with history
    messages = _build_messages(conversation_history, user_text)

    response_text = _invoke_claude(
        system_prompt=system_prompt,
        messages=messages,
        max_tokens=512,
        temperature=0.3
    )

    logger.info("RESPONSE_GENERATED intent=%s response_len=%d", intent, len(response_text))
    return success_response({
        "response": response_text,
        "intent": intent,
        "user_text": user_text
    })


# ─────────────────────────────────────────────
# Entity Extraction
# ─────────────────────────────────────────────
def extract_entities(event: Dict) -> Dict:
    """Extracts structured entities (account numbers, dates, amounts) from user input."""
    user_text = event.get("user_text", "")

    system_prompt = """Extract named entities from the user's banking query.
Return JSON with these fields (use null if not present):
{
  "account_number": "string or null",
  "amount": "number or null",
  "currency": "string or null",
  "date": "ISO date string or null",
  "transaction_type": "debit|credit|transfer|null",
  "issue_description": "string or null"
}
Only return valid JSON."""

    response_text = _invoke_claude(
        system_prompt=system_prompt,
        messages=[{"role": "user", "content": user_text}],
        max_tokens=256,
        temperature=0.0
    )

    try:
        entities = json.loads(_extract_json(response_text))
    except (json.JSONDecodeError, ValueError):
        entities = {}

    return success_response({"entities": entities, "raw_text": user_text})


# ─────────────────────────────────────────────
# Full Conversation Turn (classify + generate in one call)
# ─────────────────────────────────────────────
def full_conversation_turn(event: Dict) -> Dict:
    """
    Performs both intent classification and response generation in a single
    Claude invocation to minimize latency.
    """
    user_text = event.get("user_text", "")
    conversation_history = event.get("conversation_history", [])
    rag_context = event.get("rag_context", "")
    customer_context = event.get("customer_context", {})

    system_prompt = _full_turn_system_prompt(rag_context, customer_context)
    messages = _build_messages(conversation_history, user_text)

    response_text = _invoke_claude(
        system_prompt=system_prompt,
        messages=messages,
        max_tokens=768,
        temperature=0.2
    )

    try:
        parsed = json.loads(_extract_json(response_text))
        intent = parsed.get("intent", Intent.UNKNOWN)
        response = parsed.get("response", "I'm sorry, I didn't understand that.")
        entities = parsed.get("entities", {})
        action = parsed.get("action")  # e.g., "FETCH_BALANCE", "CREATE_TICKET"

        metrics.record_intent(intent)
        logger.info("FULL_TURN intent=%s action=%s", intent, action)

        return success_response({
            "intent": intent,
            "response": response,
            "entities": entities,
            "action": action,
            "user_text": user_text
        })

    except (json.JSONDecodeError, KeyError) as exc:
        logger.warning("Failed to parse full_turn JSON: %s | raw: %s", exc, response_text[:200])
        return success_response({
            "intent": Intent.UNKNOWN,
            "response": "I'm sorry, could you please repeat that?",
            "entities": {},
            "action": None,
            "user_text": user_text
        })


# ─────────────────────────────────────────────
# Bedrock Claude Invocation
# ─────────────────────────────────────────────
def _invoke_claude(
    system_prompt: str,
    messages: List[Dict],
    max_tokens: int = 512,
    temperature: float = 0.3,
    top_p: float = 0.9
) -> str:
    """
    Invokes Amazon Bedrock Claude with the Messages API.
    Returns the assistant's response text.
    """
    request_body = {
        "anthropic_version": ANTHROPIC_VERSION,
        "max_tokens": max_tokens,
        "system": system_prompt,
        "messages": messages,
        "temperature": temperature,
        "top_p": top_p
    }

    response = bedrock.invoke_model(
        modelId=CLAUDE_MODEL_ID,
        contentType="application/json",
        accept="application/json",
        body=json.dumps(request_body)
    )

    response_body = json.loads(response["body"].read())
    return response_body["content"][0]["text"]


# ─────────────────────────────────────────────
# System Prompts
# ─────────────────────────────────────────────
def _intent_classification_system_prompt() -> str:
    return f"""You are an IVR intent classifier for an AI banking assistant.

Classify user input into exactly one of these intents:
{json.dumps(Intent.ALL, indent=2)}

Intent definitions:
- GREETING: User greeting or starting the conversation
- BALANCE_INQUIRY: User wants to know account balance
- TRANSACTION_HISTORY: User wants to see past transactions
- OPEN_TICKET: User wants to file a complaint or support request
- TRANSFER_AGENT: User wants to speak to a human agent
- GOODBYE: User is ending the call
- FAQ: General information question
- UNKNOWN: Cannot determine intent

Respond ONLY with valid JSON in this format:
{{
  "intent": "INTENT_NAME",
  "confidence": 0.95,
  "entities": {{
    "account_type": "savings|checking|null",
    "amount": "number or null"
  }}
}}"""


def _response_generation_system_prompt(rag_context: str, customer_context: dict, intent: str) -> str:
    base = """You are a professional AI banking IVR assistant.
Generate concise, helpful responses optimized for text-to-speech delivery.
Rules:
- Keep responses under 3 sentences
- Use natural spoken language (no markdown, lists, or special characters)
- Be warm, professional, and empathetic
- Confirm actions you are taking
- Do not mention internal systems or technical details"""

    if rag_context:
        base += f"\n\nRelevant information from knowledge base:\n{rag_context}"

    if customer_context:
        name = customer_context.get("name", "")
        if name:
            base += f"\n\nCustomer name: {name}"

    if intent:
        base += f"\n\nDetected intent: {intent}"

    return base


def _full_turn_system_prompt(rag_context: str, customer_context: dict) -> str:
    customer_name = customer_context.get("name", "")
    kb_section = f"\n\nKnowledge Base Context:\n{rag_context}" if rag_context else ""
    customer_section = f"\n\nCustomer: {customer_name}" if customer_name else ""

    return f"""You are an AI banking IVR assistant. For each user message:
1. Classify the intent
2. Extract relevant entities
3. Determine the backend action needed
4. Generate a concise voice-optimized response
{kb_section}{customer_section}

Available intents: {', '.join(Intent.ALL)}

Available actions:
- FETCH_BALANCE: retrieve account balance
- FETCH_TRANSACTIONS: retrieve transaction history
- CREATE_TICKET: open support ticket
- TRANSFER_TO_AGENT: connect to human agent
- NONE: no backend action needed

Respond ONLY with valid JSON:
{{
  "intent": "INTENT_NAME",
  "entities": {{"key": "value"}},
  "action": "ACTION_NAME or null",
  "response": "Voice response text here"
}}"""


# ─────────────────────────────────────────────
# Utilities
# ─────────────────────────────────────────────
def _build_messages(history: List[Dict], current_user_text: str) -> List[Dict]:
    """Builds the messages array, respecting Claude's alternating turn requirement."""
    messages = []
    for turn in history[-10:]:  # Keep last 10 turns for context window management
        role = turn.get("role", "user")
        content = turn.get("content", "")
        if role in ("user", "assistant") and content:
            messages.append({"role": role, "content": content})

    # Ensure we end with a user message
    if messages and messages[-1]["role"] == "user":
        # Merge with current
        messages[-1]["content"] += f" {current_user_text}"
    else:
        messages.append({"role": "user", "content": current_user_text})

    return messages


def _extract_json(text: str) -> str:
    """Extracts JSON block from Claude response text."""
    # Try to find JSON between ```json ... ``` or { ... }
    text = text.strip()
    if text.startswith("{"):
        return text
    start = text.find("```json")
    if start != -1:
        start += 7
        end = text.find("```", start)
        return text[start:end].strip()
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1:
        return text[start:end + 1]
    return text
