"""
Integration Service Lambda
Provides mock banking APIs backed by DynamoDB.
Handles: customer lookup, balance inquiry, transaction history, ticket creation.
"""
import json
import os
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

import boto3
from boto3.dynamodb.conditions import Key, Attr
from botocore.exceptions import ClientError

from ivr_utils import get_logger, success_response, error_response, MetricsPublisher

logger = get_logger(__name__)
ENVIRONMENT = os.environ.get("ENVIRONMENT", "dev")
PROJECT_NAME = os.environ.get("PROJECT_NAME", "ai-voice-ivr")
CUSTOMERS_TABLE = os.environ.get("CUSTOMERS_TABLE", f"{PROJECT_NAME}-customers-{ENVIRONMENT}")
TICKETS_TABLE = os.environ.get("TICKETS_TABLE", f"{PROJECT_NAME}-tickets-{ENVIRONMENT}")

dynamodb = boto3.resource("dynamodb")
customers_table = dynamodb.Table(CUSTOMERS_TABLE)
tickets_table = dynamodb.Table(TICKETS_TABLE)
metrics = MetricsPublisher(PROJECT_NAME, ENVIRONMENT)


# ─────────────────────────────────────────────
# Lambda Entry Point
# ─────────────────────────────────────────────
def lambda_handler(event: Dict, context: Any) -> Dict:
    """
    Routes banking API calls.

    Event format (from Amazon Connect / Bot Orchestrator):
    {
        "operation": "GET_CUSTOMER | GET_BALANCE | GET_TRANSACTIONS | CREATE_TICKET | SEED_DATA",
        "customer_id": "CUST001",
        "phone_number": "+91-9876543210",
        "ticket_data": {...}
    }
    """
    operation = event.get("operation")
    logger.info("IntegrationService operation=%s customer_id=%s",
                operation, event.get("customer_id", "N/A"))

    try:
        if operation == "GET_CUSTOMER":
            return get_customer(event)
        elif operation == "GET_CUSTOMER_BY_PHONE":
            return get_customer_by_phone(event["phone_number"])
        elif operation == "GET_BALANCE":
            return get_balance(event["customer_id"])
        elif operation == "GET_TRANSACTIONS":
            return get_transactions(event["customer_id"], event.get("limit", 5))
        elif operation == "CREATE_TICKET":
            return create_ticket(event)
        elif operation == "GET_TICKET":
            return get_ticket(event["ticket_id"])
        elif operation == "SEED_DATA":
            return seed_mock_data()
        else:
            return error_response(f"Unknown operation: {operation}", 400, "INVALID_OPERATION")
    except KeyError as exc:
        return error_response(f"Missing required field: {exc}", 400, "MISSING_FIELD")
    except ClientError as exc:
        logger.error("DynamoDB error: %s", exc)
        return error_response(str(exc), 500, "DYNAMODB_ERROR")


# ─────────────────────────────────────────────
# Customer Operations
# ─────────────────────────────────────────────
def get_customer(event: Dict) -> Dict:
    """Retrieves customer profile by customer_id."""
    customer_id = event.get("customer_id")
    if not customer_id:
        return error_response("customer_id is required", 400, "MISSING_ID")

    response = customers_table.get_item(Key={"customer_id": customer_id})
    customer = response.get("Item")

    if not customer:
        return error_response(f"Customer {customer_id} not found", 404, "CUSTOMER_NOT_FOUND")

    return success_response(_serialize(customer))


def get_customer_by_phone(phone_number: str) -> Dict:
    """Looks up customer by phone number using GSI."""
    response = customers_table.query(
        IndexName="phone-index",
        KeyConditionExpression=Key("phone_number").eq(phone_number)
    )
    items = response.get("Items", [])
    if not items:
        return error_response(f"No customer found for phone {phone_number}", 404, "CUSTOMER_NOT_FOUND")

    return success_response(_serialize(items[0]))


# ─────────────────────────────────────────────
# Account / Balance Operations
# ─────────────────────────────────────────────
def get_balance(customer_id: str) -> Dict:
    """Returns mock account balance for a customer."""
    # Retrieve customer to validate existence
    cust_resp = get_customer({"customer_id": customer_id})
    if cust_resp["statusCode"] == 404:
        return cust_resp

    customer = json.loads(cust_resp["body"])
    accounts = customer.get("accounts", [])

    if not accounts:
        return error_response("No accounts found", 404, "NO_ACCOUNTS")

    balance_info = []
    for account in accounts:
        balance_info.append({
            "account_number": account["account_number"],
            "account_type": account["account_type"],
            "balance": float(account["balance"]),
            "currency": account.get("currency", "INR"),
            "available_balance": float(account.get("available_balance", account["balance"])),
            "last_transaction_date": account.get("last_transaction_date", ""),
        })

    metrics.put_metric("BalanceInquiries", 1)
    logger.info("BALANCE_INQUIRY customer_id=%s accounts=%d", customer_id, len(balance_info))

    return success_response({
        "customer_id": customer_id,
        "customer_name": customer.get("name", ""),
        "accounts": balance_info
    })


def get_transactions(customer_id: str, limit: int = 5) -> Dict:
    """Returns recent mock transactions for a customer."""
    cust_resp = get_customer({"customer_id": customer_id})
    if cust_resp["statusCode"] == 404:
        return cust_resp

    customer = json.loads(cust_resp["body"])
    transactions = customer.get("recent_transactions", [])[:limit]

    metrics.put_metric("TransactionHistoryRequests", 1)
    return success_response({
        "customer_id": customer_id,
        "transactions": transactions,
        "count": len(transactions)
    })


# ─────────────────────────────────────────────
# Support Ticket Operations
# ─────────────────────────────────────────────
def create_ticket(event: Dict) -> Dict:
    """Creates a support ticket in DynamoDB."""
    customer_id = event.get("customer_id", "UNKNOWN")
    issue_description = event.get("issue_description", "")
    category = event.get("category", "GENERAL")

    ticket_id = f"TKT-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{str(uuid.uuid4())[:8].upper()}"
    now = datetime.now(timezone.utc).isoformat()

    ticket = {
        "ticket_id": ticket_id,
        "customer_id": customer_id,
        "issue_description": issue_description,
        "category": category,
        "status": "OPEN",
        "priority": _determine_priority(category),
        "created_at": now,
        "updated_at": now,
        "resolution_sla_hours": 24,
        "ttl": int(time.time()) + (90 * 86400)  # 90-day retention
    }

    tickets_table.put_item(Item=ticket)
    metrics.put_metric("TicketsCreated", 1)
    logger.info("TICKET_CREATED ticket_id=%s customer_id=%s category=%s",
                ticket_id, customer_id, category)

    return success_response({
        "ticket_id": ticket_id,
        "status": "OPEN",
        "message": f"Ticket {ticket_id} created. Our team will contact you within 24 hours.",
        "estimated_resolution": "Within 24 hours"
    }, 201)


def get_ticket(ticket_id: str) -> Dict:
    """Retrieves a support ticket by ID."""
    response = tickets_table.get_item(Key={"ticket_id": ticket_id})
    ticket = response.get("Item")
    if not ticket:
        return error_response(f"Ticket {ticket_id} not found", 404, "TICKET_NOT_FOUND")
    return success_response(_serialize(ticket))


# ─────────────────────────────────────────────
# Mock Data Seeding
# ─────────────────────────────────────────────
def seed_mock_data() -> Dict:
    """Seeds DynamoDB with mock banking customer data for testing."""
    customers = [
        {
            "customer_id": "CUST001",
            "name": "Ravi Kumar",
            "phone_number": "+91-9876543210",
            "email": "ravi.kumar@example.com",
            "kyc_status": "VERIFIED",
            "accounts": [
                {
                    "account_number": "SB-0001234567",
                    "account_type": "savings",
                    "balance": Decimal("25000.50"),
                    "available_balance": Decimal("24500.50"),
                    "currency": "INR",
                    "last_transaction_date": "2025-07-04"
                },
                {
                    "account_number": "FD-0007654321",
                    "account_type": "fixed_deposit",
                    "balance": Decimal("100000.00"),
                    "available_balance": Decimal("100000.00"),
                    "currency": "INR",
                    "last_transaction_date": "2025-01-01"
                }
            ],
            "recent_transactions": [
                {"date": "2025-07-04", "description": "Online purchase", "amount": -1200, "type": "debit"},
                {"date": "2025-07-03", "description": "Salary credit", "amount": 45000, "type": "credit"},
                {"date": "2025-07-02", "description": "ATM withdrawal", "amount": -5000, "type": "debit"},
                {"date": "2025-07-01", "description": "UPI transfer", "amount": -2500, "type": "debit"},
                {"date": "2025-06-30", "description": "Interest credit", "amount": 125, "type": "credit"}
            ]
        },
        {
            "customer_id": "CUST002",
            "name": "Priya Sharma",
            "phone_number": "+91-9123456789",
            "email": "priya.sharma@example.com",
            "kyc_status": "VERIFIED",
            "accounts": [
                {
                    "account_number": "SB-0009876543",
                    "account_type": "savings",
                    "balance": Decimal("78500.00"),
                    "available_balance": Decimal("78000.00"),
                    "currency": "INR",
                    "last_transaction_date": "2025-07-05"
                }
            ],
            "recent_transactions": [
                {"date": "2025-07-05", "description": "Bill payment", "amount": -3500, "type": "debit"},
                {"date": "2025-07-04", "description": "Transfer received", "amount": 10000, "type": "credit"}
            ]
        }
    ]

    count = 0
    for customer in customers:
        customers_table.put_item(Item=customer)
        count += 1

    logger.info("SEED_DATA_COMPLETE customers=%d", count)
    return success_response({"seeded_customers": count, "status": "success"})


# ─────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────
def _determine_priority(category: str) -> str:
    high_priority = ["FRAUD", "UNAUTHORIZED_TRANSACTION", "CARD_BLOCKED", "SECURITY"]
    return "HIGH" if category.upper() in high_priority else "NORMAL"


def _serialize(obj):
    """Converts DynamoDB Decimal types to float/int for JSON serialization."""
    if isinstance(obj, dict):
        return {k: _serialize(v) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [_serialize(i) for i in obj]
    elif isinstance(obj, Decimal):
        return float(obj)
    return obj
