"""
Shared utilities for AI Voice IVR Lambda functions.
Used across all Lambda handlers as a shared layer.
"""
import json
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import boto3
from botocore.exceptions import ClientError

# ─────────────────────────────────────────────
# Logging Setup
# ─────────────────────────────────────────────
LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO")

def get_logger(name: str) -> logging.Logger:
    """Returns a structured logger with consistent formatting."""
    logger = logging.getLogger(name)
    logger.setLevel(getattr(logging, LOG_LEVEL, logging.INFO))
    if not logger.handlers:
        handler = logging.StreamHandler()
        formatter = logging.Formatter(
            '%(asctime)s %(name)s %(levelname)s %(message)s',
            datefmt='%Y-%m-%dT%H:%M:%S'
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    return logger


# ─────────────────────────────────────────────
# Response Helpers
# ─────────────────────────────────────────────
def success_response(data: Any, status_code: int = 200) -> Dict:
    """Standard success Lambda response."""
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "X-Request-Id": str(uuid.uuid4())
        },
        "body": json.dumps(data, default=str)
    }


def error_response(message: str, status_code: int = 500, error_code: str = "INTERNAL_ERROR") -> Dict:
    """Standard error Lambda response."""
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "X-Request-Id": str(uuid.uuid4())
        },
        "body": json.dumps({
            "error": error_code,
            "message": message,
            "timestamp": datetime.now(timezone.utc).isoformat()
        })
    }


# ─────────────────────────────────────────────
# IVR Intent & State Models
# ─────────────────────────────────────────────
class Intent:
    GREETING = "GREETING"
    BALANCE_INQUIRY = "BALANCE_INQUIRY"
    TRANSACTION_HISTORY = "TRANSACTION_HISTORY"
    OPEN_TICKET = "OPEN_TICKET"
    TRANSFER_AGENT = "TRANSFER_AGENT"
    GOODBYE = "GOODBYE"
    UNKNOWN = "UNKNOWN"
    FAQ = "FAQ"

    ALL = [
        GREETING, BALANCE_INQUIRY, TRANSACTION_HISTORY,
        OPEN_TICKET, TRANSFER_AGENT, GOODBYE, UNKNOWN, FAQ
    ]


class DialogState:
    GREETING = "GREETING"
    COLLECTING_INFO = "COLLECTING_INFO"
    PROCESSING = "PROCESSING"
    RESPONDING = "RESPONDING"
    ENDING = "ENDING"
    TRANSFER = "TRANSFER"


class CallSession:
    """Represents an active IVR call session."""

    def __init__(
        self,
        session_id: str,
        call_id: str,
        caller_number: str,
        customer_id: Optional[str] = None,
    ):
        self.session_id = session_id
        self.call_id = call_id
        self.caller_number = caller_number
        self.customer_id = customer_id
        self.state = DialogState.GREETING
        self.turn_number = 0
        self.conversation_history: List[Dict] = []
        self.created_at = datetime.now(timezone.utc).isoformat()
        self.updated_at = self.created_at
        self.ttl = int(time.time()) + 3600  # 1 hour TTL

    def add_turn(self, role: str, content: str, intent: Optional[str] = None) -> None:
        """Adds a conversation turn."""
        self.turn_number += 1
        self.updated_at = datetime.now(timezone.utc).isoformat()
        self.conversation_history.append({
            "turn": self.turn_number,
            "role": role,
            "content": content,
            "intent": intent,
            "timestamp": self.updated_at
        })

    def to_dict(self) -> Dict:
        return {
            "session_id": self.session_id,
            "call_id": self.call_id,
            "caller_number": self.caller_number,
            "customer_id": self.customer_id,
            "state": self.state,
            "turn_number": self.turn_number,
            "conversation_history": self.conversation_history,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "ttl": self.ttl
        }

    @classmethod
    def from_dict(cls, data: Dict) -> "CallSession":
        session = cls(
            session_id=data["session_id"],
            call_id=data["call_id"],
            caller_number=data.get("caller_number", ""),
            customer_id=data.get("customer_id")
        )
        session.state = data.get("state", DialogState.GREETING)
        session.turn_number = data.get("turn_number", 0)
        session.conversation_history = data.get("conversation_history", [])
        session.created_at = data.get("created_at", session.created_at)
        session.updated_at = data.get("updated_at", session.updated_at)
        session.ttl = data.get("ttl", session.ttl)
        return session


# ─────────────────────────────────────────────
# AWS Helper - CloudWatch Metrics
# ─────────────────────────────────────────────
class MetricsPublisher:
    """Publishes custom CloudWatch metrics."""

    def __init__(self, namespace: str, environment: str):
        self.namespace = f"{namespace}/IVR"
        self.environment = environment
        self._client = None

    @property
    def client(self):
        if not self._client:
            self._client = boto3.client("cloudwatch")
        return self._client

    def put_metric(self, name: str, value: float, unit: str = "Count",
                   dimensions: Optional[List[Dict]] = None) -> None:
        """Publishes a single metric data point."""
        dims = [{"Name": "Environment", "Value": self.environment}]
        if dimensions:
            dims.extend(dimensions)
        try:
            self.client.put_metric_data(
                Namespace=self.namespace,
                MetricData=[{
                    "MetricName": name,
                    "Value": value,
                    "Unit": unit,
                    "Dimensions": dims,
                    "Timestamp": datetime.now(timezone.utc)
                }]
            )
        except ClientError as exc:
            # Non-fatal - log and continue
            logging.warning("Failed to publish metric %s: %s", name, exc)

    def record_latency(self, operation: str, latency_ms: float) -> None:
        self.put_metric(
            name=f"{operation}Latency",
            value=latency_ms,
            unit="Milliseconds",
            dimensions=[{"Name": "Operation", "Value": operation}]
        )

    def record_intent(self, intent: str) -> None:
        self.put_metric(
            name="IntentClassified",
            value=1,
            dimensions=[{"Name": "Intent", "Value": intent}]
        )


# ─────────────────────────────────────────────
# Retry Decorator
# ─────────────────────────────────────────────
def with_retry(max_attempts: int = 3, delay_seconds: float = 1.0):
    """Decorator for retrying AWS API calls with exponential backoff."""
    def decorator(func):
        def wrapper(*args, **kwargs):
            last_exc = None
            for attempt in range(max_attempts):
                try:
                    return func(*args, **kwargs)
                except ClientError as exc:
                    error_code = exc.response["Error"]["Code"]
                    if error_code in ("ThrottlingException", "ServiceUnavailableException"):
                        wait = delay_seconds * (2 ** attempt)
                        logging.warning("Attempt %d/%d throttled, retrying in %.1fs",
                                        attempt + 1, max_attempts, wait)
                        time.sleep(wait)
                        last_exc = exc
                    else:
                        raise
            raise last_exc
        return wrapper
    return decorator
