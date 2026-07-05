"""
pytest configuration and shared fixtures for AI Voice IVR test suite.
"""
import json
import os
import sys
import time
import boto3
import pytest
from moto import mock_aws
from decimal import Decimal

# ── Add shared layer to path ─────────────────────────────────────────────────
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../lambda/layers/shared/python"))

# ── Set default test environment variables ───────────────────────────────────
TEST_ENV_VARS = {
    "ENVIRONMENT": "test",
    "PROJECT_NAME": "ai-voice-ivr",
    "AWS_DEFAULT_REGION": "us-east-1",
    "AWS_ACCESS_KEY_ID": "test-key",
    "AWS_SECRET_ACCESS_KEY": "test-secret",
    "CLAUDE_MODEL_ID": "anthropic.claude-3-sonnet-20240229-v1:0",
    "SESSIONS_TABLE": "ai-voice-ivr-sessions-test",
    "CONVERSATIONS_TABLE": "ai-voice-ivr-conversations-test",
    "CUSTOMERS_TABLE": "ai-voice-ivr-customers-test",
    "TICKETS_TABLE": "ai-voice-ivr-tickets-test",
    "AUDIO_BUCKET": "ai-voice-ivr-audio-test-000000000000",
    "KB_BUCKET": "ai-voice-ivr-kb-test-000000000000",
    "KNOWLEDGE_BASE_ID": "test-kb-id-001",
    "PROCESSING_QUEUE_URL": "https://sqs.us-east-1.amazonaws.com/000000000000/test-queue",
    "POLLY_VOICE_ID": "Joanna",
    "POLLY_ENGINE": "neural",
    "LOG_LEVEL": "DEBUG"
}

for key, value in TEST_ENV_VARS.items():
    os.environ.setdefault(key, value)


# ── DynamoDB Fixtures ─────────────────────────────────────────────────────────
@pytest.fixture
def aws_credentials():
    """Mock AWS credentials for moto."""
    os.environ["AWS_ACCESS_KEY_ID"] = "test"
    os.environ["AWS_SECRET_ACCESS_KEY"] = "test"
    os.environ["AWS_SECURITY_TOKEN"] = "test"
    os.environ["AWS_SESSION_TOKEN"] = "test"
    os.environ["AWS_DEFAULT_REGION"] = "us-east-1"


@pytest.fixture
def mock_sessions_table(aws_credentials):
    """Creates a mock DynamoDB sessions table."""
    with mock_aws():
        dynamodb = boto3.resource("dynamodb", region_name="us-east-1")
        table = dynamodb.create_table(
            TableName="ai-voice-ivr-sessions-test",
            KeySchema=[
                {"AttributeName": "session_id", "KeyType": "HASH"},
                {"AttributeName": "created_at", "KeyType": "RANGE"}
            ],
            AttributeDefinitions=[
                {"AttributeName": "session_id", "AttributeType": "S"},
                {"AttributeName": "created_at", "AttributeType": "S"}
            ],
            BillingMode="PAY_PER_REQUEST"
        )
        table.wait_until_exists()
        yield table


@pytest.fixture
def mock_customers_table(aws_credentials):
    """Creates a mock DynamoDB customers table with seed data."""
    with mock_aws():
        dynamodb = boto3.resource("dynamodb", region_name="us-east-1")
        table = dynamodb.create_table(
            TableName="ai-voice-ivr-customers-test",
            KeySchema=[{"AttributeName": "customer_id", "KeyType": "HASH"}],
            AttributeDefinitions=[
                {"AttributeName": "customer_id", "AttributeType": "S"},
                {"AttributeName": "phone_number", "AttributeType": "S"}
            ],
            GlobalSecondaryIndexes=[{
                "IndexName": "phone-index",
                "KeySchema": [{"AttributeName": "phone_number", "KeyType": "HASH"}],
                "Projection": {"ProjectionType": "ALL"}
            }],
            BillingMode="PAY_PER_REQUEST"
        )
        table.wait_until_exists()

        # Seed test data
        table.put_item(Item={
            "customer_id": "CUST001",
            "name": "Ravi Kumar",
            "phone_number": "+91-9876543210",
            "accounts": [
                {
                    "account_number": "SB-001",
                    "account_type": "savings",
                    "balance": Decimal("25000.50"),
                    "currency": "INR"
                }
            ],
            "recent_transactions": [
                {"date": "2025-07-04", "description": "Online purchase", "amount": -1200, "type": "debit"}
            ]
        })
        yield table


@pytest.fixture
def mock_audio_bucket(aws_credentials):
    """Creates a mock S3 audio bucket."""
    with mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1")
        bucket_name = "ai-voice-ivr-audio-test-000000000000"
        s3.create_bucket(Bucket=bucket_name)
        yield s3, bucket_name


@pytest.fixture
def sample_connect_event():
    """Returns a sample Amazon Connect event for testing."""
    return {
        "Details": {
            "ContactData": {
                "ContactId": "test-contact-001",
                "Channel": "VOICE",
                "CustomerEndpoint": {"Address": "+91-9876543210"},
                "Attributes": {
                    "event_type": "NEW_CALL",
                    "session_id": "",
                    "transcript": "",
                    "audio_s3_key": ""
                }
            },
            "Parameters": {}
        },
        "Name": "ContactFlowEvent"
    }
