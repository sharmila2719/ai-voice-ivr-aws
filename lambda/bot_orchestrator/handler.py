"""
Bot Orchestrator Lambda - Main IVR Dialog Engine
Coordinates: Amazon Connect → ASR → RAG → Claude (Bedrock) → Polly → Connect

This is the central orchestrator invoked by Amazon Connect contact flows.
It manages the full conversation loop using the AWS Step pattern:
  1. Receive call event from Amazon Connect
  2. Get/create session in DynamoDB
  3. Transcribe speech (via Transcribe)
  4. Retrieve context from Knowledge Base (RAG)
  5. Classify intent + generate response via Bedrock Claude
  6. Execute backend action via Integration Service
  7. Synthesize response via Polly
  8. Return play instruction to Amazon Connect
"""
import json
import os
import time
import uuid
from typing import Any, Dict, List, Optional

import boto3
from botocore.exceptions import ClientError

from ivr_utils import (
    CallSession, DialogState, Intent,
    get_logger, success_response, error_response, MetricsPublisher
)

logger = get_logger(__name__)
ENVIRONMENT = os.environ.get("ENVIRONMENT", "dev")
PROJECT_NAME = os.environ.get("PROJECT_NAME", "ai-voice-ivr")
CLAUDE_MODEL_ID = os.environ.get("CLAUDE_MODEL_ID", "anthropic.claude-3-sonnet-20240229-v1:0")
SESSIONS_TABLE = os.environ.get("SESSIONS_TABLE", f"{PROJECT_NAME}-sessions-{ENVIRONMENT}")
AUDIO_BUCKET = os.environ.get("AUDIO_BUCKET", "")
KNOWLEDGE_BASE_ID = os.environ.get("KNOWLEDGE_BASE_ID", "")
PROCESSING_QUEUE_URL = os.environ.get("PROCESSING_QUEUE_URL", "")

lambda_client = boto3.client("lambda")
dynamodb = boto3.resource("dynamodb")
sessions_table = dynamodb.Table(SESSIONS_TABLE)
metrics = MetricsPublisher(PROJECT_NAME, ENVIRONMENT)

# Lambda function names
FN_SESSION = f"{PROJECT_NAME}-session-manager-{ENVIRONMENT}"
FN_LLM = f"{PROJECT_NAME}-llm-handler-{ENVIRONMENT}"
FN_TTS = f"{PROJECT_NAME}-tts-handler-{ENVIRONMENT}"
FN_ASR = f"{PROJECT_NAME}-asr-processor-{ENVIRONMENT}"
FN_RAG = f"{PROJECT_NAME}-rag-handler-{ENVIRONMENT}"
FN_INTEGRATION = f"{PROJECT_NAME}-integration-service-{ENVIRONMENT}"


# ─────────────────────────────────────────────
# Lambda Entry Point
# ─────────────────────────────────────────────
def lambda_handler(event: Dict, context: Any) -> Dict:
    """
    Main entry point invoked by Amazon Connect.

    Amazon Connect passes the contact attributes and current input.
    Expected event structure from Connect:
    {
        "Name": "ContactFlowEvent",
        "Details": {
            "ContactData": {
                "ContactId": "...",
                "Channel": "VOICE",
                "CustomerEndpoint": {"Address": "+91-9876543210"},
                "Attributes": {
                    "session_id": "...",
                    "transcript": "...",     # from Transcribe
                    "audio_s3_key": "...",   # optional raw audio
                    "event_type": "NEW_CALL | USER_INPUT | CALL_END"
                }
            },
            "Parameters": {}
        }
    }
    """
    start_time = time.time()

    try:
        # Parse Connect event
        contact_data = event.get("Details", {}).get("ContactData", {})
        attributes = contact_data.get("Attributes", {})
        contact_id = contact_data.get("ContactId", str(uuid.uuid4()))
        caller_number = contact_data.get("CustomerEndpoint", {}).get("Address", "unknown")
        event_type = attributes.get("event_type", "NEW_CALL")
        transcript = attributes.get("transcript", "")
        session_id = attributes.get("session_id", "")
        audio_s3_key = attributes.get("audio_s3_key", "")

        logger.info("ORCHESTRATOR_EVENT type=%s contact_id=%s session_id=%s",
                    event_type, contact_id, session_id)

        # Route by event type
        if event_type == "NEW_CALL":
            result = handle_new_call(contact_id, caller_number)
        elif event_type == "USER_INPUT":
            if audio_s3_key and not transcript:
                # Need to transcribe audio first
                transcript = _transcribe_audio(audio_s3_key, session_id)
            result = handle_user_input(session_id, transcript, caller_number)
        elif event_type == "CALL_END":
            result = handle_call_end(session_id, contact_id)
        else:
            result = _error_result("Unknown event type")

        # Record end-to-end latency
        latency_ms = (time.time() - start_time) * 1000
        metrics.record_latency("OrchestratorTurn", latency_ms)
        logger.info("ORCHESTRATOR_COMPLETE type=%s latency_ms=%.0f", event_type, latency_ms)

        return result

    except Exception as exc:
        logger.error("ORCHESTRATOR_ERROR: %s", exc, exc_info=True)
        metrics.put_metric("OrchestratorErrors", 1)
        # Always return a fallback for Connect
        return _error_result("An error occurred. Please hold while we connect you to an agent.")


# ─────────────────────────────────────────────
# Event Handlers
# ─────────────────────────────────────────────
def handle_new_call(contact_id: str, caller_number: str) -> Dict:
    """Handles a new incoming call - creates session and plays greeting."""
    session_id = str(uuid.uuid4())

    # Create session
    _invoke_lambda(FN_SESSION, {
        "operation": "CREATE",
        "session_id": session_id,
        "call_id": contact_id,
        "caller_number": caller_number
    })

    # Try to identify customer by phone
    customer = _lookup_customer(caller_number)
    customer_name = ""
    customer_id = None

    if customer:
        customer_name = customer.get("name", "")
        customer_id = customer.get("customer_id")
        # Update session with customer info
        _invoke_lambda(FN_SESSION, {
            "operation": "UPDATE",
            "session_id": session_id,
            "customer_id": customer_id,
            "state": DialogState.GREETING
        })

    # Generate personalized greeting
    greeting_text = _build_greeting(customer_name)

    # Synthesize greeting
    tts_resp = _invoke_lambda(FN_TTS, {
        "operation": "SYNTHESIZE_AND_STORE",
        "text": greeting_text,
        "session_id": session_id,
        "cache": True
    })
    tts_data = _parse_lambda_response(tts_resp)

    # Log turn
    _invoke_lambda(FN_SESSION, {
        "operation": "ADD_TURN",
        "session_id": session_id,
        "role": "assistant",
        "content": greeting_text,
        "intent": Intent.GREETING
    })

    metrics.put_metric("NewCalls", 1)
    logger.info("NEW_CALL session_id=%s caller=%s customer_id=%s",
                session_id, caller_number, customer_id or "unknown")

    return {
        "session_id": session_id,
        "action": "PLAY_AUDIO",
        "audio_url": tts_data.get("presigned_url", ""),
        "response_text": greeting_text,
        "intent": Intent.GREETING,
        "continue_conversation": True
    }


def handle_user_input(session_id: str, transcript: str, caller_number: str) -> Dict:
    """
    Main conversation turn handler.
    Orchestrates: RAG → Claude → Backend Action → TTS
    """
    if not transcript:
        # No speech detected - re-prompt
        return _build_reprompt_response(session_id, "I didn't catch that.")

    # 1. Get session & conversation history
    session_resp = _invoke_lambda(FN_SESSION, {
        "operation": "GET",
        "session_id": session_id
    })
    session_data = _parse_lambda_response(session_resp)
    conversation_history = session_data.get("conversation_history", [])

    # Build history in Claude format (last 6 turns)
    claude_history = [
        {"role": t["role"], "content": t["content"]}
        for t in conversation_history[-6:]
    ]

    # 2. Retrieve RAG context from Knowledge Base
    rag_context = _retrieve_rag_context(transcript)

    # 3. Get customer context for personalization
    customer_context = _get_customer_context(session_data.get("customer_id"))

    # 4. Classify intent + generate response via Claude
    llm_resp = _invoke_lambda(FN_LLM, {
        "operation": "FULL_TURN",
        "user_text": transcript,
        "session_id": session_id,
        "conversation_history": claude_history,
        "rag_context": rag_context,
        "customer_context": customer_context
    })
    llm_data = _parse_lambda_response(llm_resp)

    intent = llm_data.get("intent", Intent.UNKNOWN)
    response_text = llm_data.get("response", "I'm sorry, I didn't understand that.")
    action = llm_data.get("action")
    entities = llm_data.get("entities", {})

    # 5. Execute backend action if needed
    action_result = None
    if action and action != "NONE":
        action_result = _execute_action(
            action, session_data.get("customer_id"), entities, session_id
        )
        if action_result:
            # Re-generate response with actual data
            response_text = _enrich_response(response_text, action, action_result, customer_context)

    # 6. Handle special intents
    continue_conversation = True
    if intent == Intent.TRANSFER_AGENT:
        return _transfer_to_agent(session_id, response_text)
    elif intent == Intent.GOODBYE:
        continue_conversation = False
        response_text += " Thank you for calling. Goodbye!"

    # 7. Synthesize response via Polly
    tts_resp = _invoke_lambda(FN_TTS, {
        "operation": "SYNTHESIZE_AND_STORE",
        "text": response_text,
        "session_id": session_id,
        "cache": False  # Don't cache dynamic responses
    })
    tts_data = _parse_lambda_response(tts_resp)

    # 8. Save conversation turn
    _invoke_lambda(FN_SESSION, {
        "operation": "ADD_TURN",
        "session_id": session_id,
        "role": "user",
        "content": transcript,
        "intent": intent
    })
    _invoke_lambda(FN_SESSION, {
        "operation": "ADD_TURN",
        "session_id": session_id,
        "role": "assistant",
        "content": response_text,
        "intent": intent
    })

    # Update session state
    new_state = DialogState.ENDING if not continue_conversation else DialogState.RESPONDING
    _invoke_lambda(FN_SESSION, {
        "operation": "UPDATE",
        "session_id": session_id,
        "state": new_state
    })

    metrics.put_metric("ConversationTurns", 1)
    logger.info("USER_INPUT_HANDLED session_id=%s intent=%s action=%s",
                session_id, intent, action or "NONE")

    return {
        "session_id": session_id,
        "action": "PLAY_AUDIO",
        "audio_url": tts_data.get("presigned_url", ""),
        "response_text": response_text,
        "intent": intent,
        "continue_conversation": continue_conversation
    }


def handle_call_end(session_id: str, contact_id: str) -> Dict:
    """Handles call termination - updates session state."""
    if session_id:
        _invoke_lambda(FN_SESSION, {
            "operation": "DELETE",
            "session_id": session_id
        })

    metrics.put_metric("CallsEnded", 1)
    logger.info("CALL_ENDED session_id=%s contact_id=%s", session_id, contact_id)

    return {
        "session_id": session_id,
        "action": "END_CALL",
        "continue_conversation": False
    }


# ─────────────────────────────────────────────
# Action Execution
# ─────────────────────────────────────────────
def _execute_action(action: str, customer_id: Optional[str],
                    entities: Dict, session_id: str) -> Optional[Dict]:
    """Routes backend action to Integration Service."""
    if not customer_id:
        return None

    action_map = {
        "FETCH_BALANCE": lambda: _invoke_lambda(FN_INTEGRATION, {
            "operation": "GET_BALANCE",
            "customer_id": customer_id
        }),
        "FETCH_TRANSACTIONS": lambda: _invoke_lambda(FN_INTEGRATION, {
            "operation": "GET_TRANSACTIONS",
            "customer_id": customer_id,
            "limit": 5
        }),
        "CREATE_TICKET": lambda: _invoke_lambda(FN_INTEGRATION, {
            "operation": "CREATE_TICKET",
            "customer_id": customer_id,
            "issue_description": entities.get("issue_description", "Customer reported issue via IVR"),
            "category": entities.get("category", "GENERAL")
        })
    }

    action_fn = action_map.get(action)
    if action_fn:
        resp = action_fn()
        return _parse_lambda_response(resp)
    return None


def _enrich_response(base_response: str, action: str,
                     action_result: Dict, customer_context: Dict) -> str:
    """Enriches LLM response with actual data from backend."""
    customer_name = customer_context.get("name", "")
    name_prefix = f"{customer_name.split()[0]}, " if customer_name else ""

    if action == "FETCH_BALANCE":
        accounts = action_result.get("accounts", [])
        if accounts:
            primary = accounts[0]
            bal = primary.get("balance", 0)
            acc_type = primary.get("account_type", "account")
            return (f"{name_prefix}your {acc_type} account balance is "
                    f"{primary.get('currency', 'INR')} {bal:,.2f}. "
                    f"Is there anything else I can help you with?")

    elif action == "FETCH_TRANSACTIONS":
        txns = action_result.get("transactions", [])
        if txns:
            latest = txns[0]
            amt = abs(latest.get("amount", 0))
            txn_type = "credited" if latest.get("type") == "credit" else "debited"
            desc = latest.get("description", "transaction")
            return (f"{name_prefix}your last transaction was {desc}, "
                    f"an amount of {amt:,.0f} rupees was {txn_type}. "
                    f"I can share more details if you'd like.")

    elif action == "CREATE_TICKET":
        ticket_id = action_result.get("ticket_id", "")
        return (f"I've created a support ticket {ticket_id} for you. "
                f"Our team will contact you within 24 hours. "
                f"Is there anything else I can help with?")

    return base_response


# ─────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────
def _build_greeting(customer_name: str) -> str:
    """Builds a personalized IVR greeting."""
    if customer_name:
        first_name = customer_name.split()[0]
        return (f"Welcome to AI Banking Assistant. "
                f"Hello {first_name}, I can see your account. "
                f"How may I help you today?")
    return ("Welcome to AI Banking Assistant. "
            "I'm your AI-powered banking assistant. "
            "How may I help you today?")


def _build_reprompt_response(session_id: str, text: str) -> Dict:
    """Returns a re-prompt when no speech is detected."""
    return {
        "session_id": session_id,
        "action": "PLAY_AND_LISTEN",
        "response_text": text,
        "intent": Intent.UNKNOWN,
        "continue_conversation": True
    }


def _transfer_to_agent(session_id: str, farewell_text: str) -> Dict:
    """Initiates transfer to a human agent."""
    logger.info("TRANSFER_TO_AGENT session_id=%s", session_id)
    metrics.put_metric("AgentTransfers", 1)
    return {
        "session_id": session_id,
        "action": "TRANSFER_TO_AGENT",
        "response_text": farewell_text,
        "intent": Intent.TRANSFER_AGENT,
        "continue_conversation": False
    }


def _error_result(message: str) -> Dict:
    """Returns a safe error response for Connect."""
    return {
        "session_id": "",
        "action": "PLAY_AND_TRANSFER",
        "response_text": message,
        "intent": Intent.TRANSFER_AGENT,
        "continue_conversation": False
    }


def _retrieve_rag_context(query: str) -> str:
    """Retrieves relevant context from Bedrock Knowledge Base."""
    if not KNOWLEDGE_BASE_ID:
        return ""
    try:
        resp = _invoke_lambda(FN_RAG, {
            "operation": "RETRIEVE",
            "query": query
        })
        data = _parse_lambda_response(resp)
        results = data.get("results", [])
        passages = [r["content"] for r in results if r.get("score", 0) > 0.4]
        return "\n\n".join(passages[:3])
    except Exception as exc:
        logger.warning("RAG retrieval failed: %s", exc)
        return ""


def _lookup_customer(phone_number: str) -> Optional[Dict]:
    """Looks up customer by phone number."""
    try:
        resp = _invoke_lambda(FN_INTEGRATION, {
            "operation": "GET_CUSTOMER_BY_PHONE",
            "phone_number": phone_number
        })
        if resp.get("statusCode") == 200:
            return _parse_lambda_response(resp)
    except Exception:
        pass
    return None


def _get_customer_context(customer_id: Optional[str]) -> Dict:
    """Retrieves customer profile for LLM context."""
    if not customer_id:
        return {}
    try:
        resp = _invoke_lambda(FN_INTEGRATION, {
            "operation": "GET_CUSTOMER",
            "customer_id": customer_id
        })
        if resp.get("statusCode") == 200:
            data = _parse_lambda_response(resp)
            return {"name": data.get("name", ""), "customer_id": customer_id}
    except Exception:
        pass
    return {}


def _transcribe_audio(audio_s3_key: str, session_id: str) -> str:
    """Transcribes audio from S3 using ASR processor."""
    try:
        resp = _invoke_lambda(FN_ASR, {
            "operation": "TRANSCRIBE_AND_WAIT",
            "audio_s3_key": audio_s3_key,
            "session_id": session_id
        })
        data = _parse_lambda_response(resp)
        return data.get("transcript", "")
    except Exception as exc:
        logger.warning("Transcription failed: %s", exc)
        return ""


def _invoke_lambda(function_name: str, payload: Dict) -> Dict:
    """Invokes another Lambda function synchronously."""
    response = lambda_client.invoke(
        FunctionName=function_name,
        InvocationType="RequestResponse",
        Payload=json.dumps(payload).encode()
    )
    return json.loads(response["Payload"].read())


def _parse_lambda_response(response: Dict) -> Dict:
    """Parses a Lambda response body."""
    body = response.get("body", "{}")
    if isinstance(body, str):
        try:
            return json.loads(body)
        except json.JSONDecodeError:
            return {}
    return body or {}
