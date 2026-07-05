"""
Session Manager Lambda
Handles CRUD operations for IVR call sessions in DynamoDB.
"""
import json
import os
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from ivr_utils import (
    CallSession, DialogState, get_logger,
    success_response, error_response, MetricsPublisher
)

logger = get_logger(__name__)
ENVIRONMENT = os.environ.get("ENVIRONMENT", "dev")
PROJECT_NAME = os.environ.get("PROJECT_NAME", "ai-voice-ivr")
SESSIONS_TABLE = os.environ.get("SESSIONS_TABLE", f"{PROJECT_NAME}-sessions-{ENVIRONMENT}")
CONVERSATIONS_TABLE = os.environ.get("CONVERSATIONS_TABLE", f"{PROJECT_NAME}-conversations-{ENVIRONMENT}")

dynamodb = boto3.resource("dynamodb")
sessions_table = dynamodb.Table(SESSIONS_TABLE)
conversations_table = dynamodb.Table(CONVERSATIONS_TABLE)
metrics = MetricsPublisher(PROJECT_NAME, ENVIRONMENT)


# ─────────────────────────────────────────────
# Lambda Entry Point
# ─────────────────────────────────────────────
def lambda_handler(event: Dict, context: Any) -> Dict:
    """
    Routes session management operations.

    Event format:
    {
        "operation": "CREATE | GET | UPDATE | DELETE | ADD_TURN",
        "session_id": "...",          # required for GET/UPDATE/DELETE/ADD_TURN
        "call_id": "...",             # required for CREATE
        "caller_number": "...",       # required for CREATE
        "state": "...",               # for UPDATE
        "role": "user|assistant",     # for ADD_TURN
        "content": "...",             # for ADD_TURN
        "intent": "..."               # optional for ADD_TURN
    }
    """
    operation = event.get("operation")
    logger.info("SessionManager operation=%s session_id=%s",
                operation, event.get("session_id", "N/A"))

    try:
        if operation == "CREATE":
            return create_session(event)
        elif operation == "GET":
            return get_session(event["session_id"])
        elif operation == "UPDATE":
            return update_session(event)
        elif operation == "DELETE":
            return delete_session(event["session_id"])
        elif operation == "ADD_TURN":
            return add_conversation_turn(event)
        else:
            return error_response(f"Unknown operation: {operation}", 400, "INVALID_OPERATION")
    except KeyError as exc:
        logger.error("Missing required field: %s", exc)
        return error_response(f"Missing required field: {exc}", 400, "MISSING_FIELD")
    except ClientError as exc:
        logger.error("DynamoDB error: %s", exc)
        return error_response(str(exc), 500, "DYNAMODB_ERROR")


# ─────────────────────────────────────────────
# Session Operations
# ─────────────────────────────────────────────
def create_session(event: Dict) -> Dict:
    """Creates a new call session in DynamoDB."""
    session_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()

    session = CallSession(
        session_id=session_id,
        call_id=event["call_id"],
        caller_number=event.get("caller_number", "unknown"),
        customer_id=event.get("customer_id")
    )

    sessions_table.put_item(Item=session.to_dict())
    metrics.put_metric("SessionsCreated", 1)
    logger.info("SESSION_CREATED session_id=%s call_id=%s", session_id, event["call_id"])

    return success_response(session.to_dict(), 201)


def get_session(session_id: str) -> Dict:
    """Retrieves a session from DynamoDB."""
    response = sessions_table.query(
        KeyConditionExpression=Key("session_id").eq(session_id),
        Limit=1,
        ScanIndexForward=False  # latest first
    )

    items = response.get("Items", [])
    if not items:
        return error_response(f"Session {session_id} not found", 404, "SESSION_NOT_FOUND")

    session = CallSession.from_dict(items[0])
    return success_response(session.to_dict())


def update_session(event: Dict) -> Dict:
    """Updates session state and metadata."""
    session_id = event["session_id"]

    # Build update expression dynamically
    update_parts = []
    expr_values = {":updated_at": datetime.now(timezone.utc).isoformat()}
    update_parts.append("updated_at = :updated_at")

    if "state" in event:
        update_parts.append("dialog_state = :state")
        expr_values[":state"] = event["state"]

    if "customer_id" in event:
        update_parts.append("customer_id = :customer_id")
        expr_values[":customer_id"] = event["customer_id"]

    # We need sort key - fetch first to get created_at
    get_resp = get_session(session_id)
    if get_resp["statusCode"] == 404:
        return get_resp
    session_data = json.loads(get_resp["body"])

    sessions_table.update_item(
        Key={
            "session_id": session_id,
            "created_at": session_data["created_at"]
        },
        UpdateExpression="SET " + ", ".join(update_parts),
        ExpressionAttributeValues=expr_values
    )

    logger.info("SESSION_UPDATED session_id=%s state=%s",
                session_id, event.get("state", "unchanged"))
    return success_response({"session_id": session_id, "updated": True})


def delete_session(session_id: str) -> Dict:
    """Marks session as ended (soft delete via TTL = now)."""
    get_resp = get_session(session_id)
    if get_resp["statusCode"] == 404:
        return get_resp
    session_data = json.loads(get_resp["body"])

    sessions_table.update_item(
        Key={
            "session_id": session_id,
            "created_at": session_data["created_at"]
        },
        UpdateExpression="SET #st = :ended, #ttl = :ttl",
        ExpressionAttributeNames={"#st": "state", "#ttl": "ttl"},
        ExpressionAttributeValues={
            ":ended": DialogState.ENDING,
            ":ttl": int(time.time()) + 300  # expire in 5 minutes
        }
    )

    metrics.put_metric("SessionsEnded", 1)
    logger.info("SESSION_ENDED session_id=%s", session_id)
    return success_response({"session_id": session_id, "ended": True})


def add_conversation_turn(event: Dict) -> Dict:
    """Appends a conversation turn to the conversation history table."""
    session_id = event["session_id"]

    # Get current turn number
    get_resp = get_session(session_id)
    if get_resp["statusCode"] == 404:
        return get_resp
    session_data = json.loads(get_resp["body"])
    turn_number = session_data.get("turn_number", 0) + 1

    turn_item = {
        "session_id": session_id,
        "turn_number": turn_number,
        "role": event["role"],
        "content": event["content"],
        "intent": event.get("intent"),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "ttl": int(time.time()) + 86400
    }

    conversations_table.put_item(Item=turn_item)

    # Update turn counter in session
    sessions_table.update_item(
        Key={
            "session_id": session_id,
            "created_at": session_data["created_at"]
        },
        UpdateExpression="SET turn_number = :tn, updated_at = :ua",
        ExpressionAttributeValues={
            ":tn": turn_number,
            ":ua": datetime.now(timezone.utc).isoformat()
        }
    )

    logger.info("TURN_ADDED session_id=%s turn=%d role=%s intent=%s",
                session_id, turn_number, event["role"], event.get("intent", "N/A"))
    return success_response({"session_id": session_id, "turn_number": turn_number})


def get_conversation_history(session_id: str, max_turns: int = 10) -> list:
    """Retrieves conversation history for a session (for LLM context)."""
    response = conversations_table.query(
        KeyConditionExpression=Key("session_id").eq(session_id),
        ScanIndexForward=False,
        Limit=max_turns
    )
    turns = sorted(response.get("Items", []), key=lambda x: x["turn_number"])
    return [{"role": t["role"], "content": t["content"]} for t in turns]
