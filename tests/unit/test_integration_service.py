"""
Unit tests for Integration Service Lambda (mock banking APIs).
"""
import json
import sys
import os
import unittest
from decimal import Decimal
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../lambda/layers/shared/python"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../lambda/integration_service"))

os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("PROJECT_NAME", "ai-voice-ivr")
os.environ.setdefault("CUSTOMERS_TABLE", "ai-voice-ivr-customers-test")
os.environ.setdefault("TICKETS_TABLE", "ai-voice-ivr-tickets-test")


class TestIntegrationService(unittest.TestCase):

    def _make_mock_customer(self):
        return {
            "customer_id": "CUST001",
            "name": "Ravi Kumar",
            "phone_number": "+91-9876543210",
            "accounts": [
                {
                    "account_number": "SB-001",
                    "account_type": "savings",
                    "balance": Decimal("25000.50"),
                    "available_balance": Decimal("24500.50"),
                    "currency": "INR",
                    "last_transaction_date": "2025-07-04"
                }
            ],
            "recent_transactions": [
                {"date": "2025-07-04", "description": "Online purchase",
                 "amount": -1200, "type": "debit"},
                {"date": "2025-07-03", "description": "Salary credit",
                 "amount": 45000, "type": "credit"},
            ]
        }

    @patch("handler.customers_table")
    def test_get_customer_success(self, mock_table):
        import handler as integration_handler
        mock_table.get_item.return_value = {"Item": self._make_mock_customer()}

        event = {"operation": "GET_CUSTOMER", "customer_id": "CUST001"}
        result = integration_handler.lambda_handler(event, {})

        self.assertEqual(result["statusCode"], 200)
        body = json.loads(result["body"])
        self.assertEqual(body["customer_id"], "CUST001")
        self.assertEqual(body["name"], "Ravi Kumar")

    @patch("handler.customers_table")
    def test_get_customer_not_found(self, mock_table):
        import handler as integration_handler
        mock_table.get_item.return_value = {}

        event = {"operation": "GET_CUSTOMER", "customer_id": "NONEXISTENT"}
        result = integration_handler.lambda_handler(event, {})

        self.assertEqual(result["statusCode"], 404)
        body = json.loads(result["body"])
        self.assertEqual(body["error"], "CUSTOMER_NOT_FOUND")

    def test_get_customer_missing_id(self):
        import handler as integration_handler
        event = {"operation": "GET_CUSTOMER"}
        result = integration_handler.lambda_handler(event, {})
        self.assertEqual(result["statusCode"], 400)

    @patch("handler.customers_table")
    def test_get_balance_returns_account_info(self, mock_table):
        import handler as integration_handler
        mock_table.get_item.return_value = {"Item": self._make_mock_customer()}

        event = {"operation": "GET_BALANCE", "customer_id": "CUST001"}
        result = integration_handler.lambda_handler(event, {})

        self.assertEqual(result["statusCode"], 200)
        body = json.loads(result["body"])
        self.assertIn("accounts", body)
        self.assertGreater(len(body["accounts"]), 0)
        account = body["accounts"][0]
        self.assertIn("balance", account)
        self.assertIn("account_type", account)
        self.assertIsInstance(account["balance"], float)

    @patch("handler.customers_table")
    def test_get_balance_balance_is_float(self, mock_table):
        """Ensure Decimal is properly serialized to float."""
        import handler as integration_handler
        mock_table.get_item.return_value = {"Item": self._make_mock_customer()}

        event = {"operation": "GET_BALANCE", "customer_id": "CUST001"}
        result = integration_handler.lambda_handler(event, {})

        body = json.loads(result["body"])
        balance = body["accounts"][0]["balance"]
        self.assertIsInstance(balance, float)
        self.assertAlmostEqual(balance, 25000.50, places=1)

    @patch("handler.customers_table")
    def test_get_transactions_returns_list(self, mock_table):
        import handler as integration_handler
        mock_table.get_item.return_value = {"Item": self._make_mock_customer()}

        event = {"operation": "GET_TRANSACTIONS", "customer_id": "CUST001", "limit": 5}
        result = integration_handler.lambda_handler(event, {})

        self.assertEqual(result["statusCode"], 200)
        body = json.loads(result["body"])
        self.assertIn("transactions", body)
        self.assertIsInstance(body["transactions"], list)
        self.assertLessEqual(len(body["transactions"]), 5)

    @patch("handler.tickets_table")
    @patch("handler.customers_table")
    def test_create_ticket_success(self, mock_customers, mock_tickets):
        import handler as integration_handler
        mock_tickets.put_item.return_value = {}

        event = {
            "operation": "CREATE_TICKET",
            "customer_id": "CUST001",
            "issue_description": "Charged twice for the same transaction",
            "category": "DUPLICATE_CHARGE"
        }
        result = integration_handler.lambda_handler(event, {})

        self.assertEqual(result["statusCode"], 201)
        body = json.loads(result["body"])
        self.assertIn("ticket_id", body)
        self.assertTrue(body["ticket_id"].startswith("TKT-"))
        self.assertEqual(body["status"], "OPEN")

    @patch("handler.tickets_table")
    @patch("handler.customers_table")
    def test_create_fraud_ticket_is_high_priority(self, mock_customers, mock_tickets):
        import handler as integration_handler
        created_item = {}

        def capture_put_item(Item):
            created_item.update(Item)

        mock_tickets.put_item.side_effect = capture_put_item

        event = {
            "operation": "CREATE_TICKET",
            "customer_id": "CUST001",
            "issue_description": "Unauthorized card transaction",
            "category": "FRAUD"
        }
        integration_handler.lambda_handler(event, {})

        self.assertEqual(created_item.get("priority"), "HIGH")

    def test_unknown_operation_returns_400(self):
        import handler as integration_handler
        event = {"operation": "UNKNOWN_OP"}
        result = integration_handler.lambda_handler(event, {})
        self.assertEqual(result["statusCode"], 400)

    @patch("handler.customers_table")
    @patch("handler.tickets_table")
    def test_seed_data_populates_customers(self, mock_tickets, mock_customers):
        import handler as integration_handler
        mock_customers.put_item.return_value = {}

        event = {"operation": "SEED_DATA"}
        result = integration_handler.lambda_handler(event, {})

        self.assertEqual(result["statusCode"], 200)
        body = json.loads(result["body"])
        self.assertGreater(body["seeded_customers"], 0)
        self.assertEqual(body["status"], "success")


class TestPriorityDetermination(unittest.TestCase):
    """Tests for ticket priority logic."""

    def test_fraud_is_high_priority(self):
        import handler as integration_handler
        self.assertEqual(integration_handler._determine_priority("FRAUD"), "HIGH")

    def test_unauthorized_transaction_is_high(self):
        import handler as integration_handler
        self.assertEqual(integration_handler._determine_priority("UNAUTHORIZED_TRANSACTION"), "HIGH")

    def test_general_is_normal(self):
        import handler as integration_handler
        self.assertEqual(integration_handler._determine_priority("GENERAL"), "NORMAL")

    def test_case_insensitive(self):
        import handler as integration_handler
        self.assertEqual(integration_handler._determine_priority("fraud"), "HIGH")


class TestSerialize(unittest.TestCase):
    """Tests for DynamoDB Decimal serialization."""

    def test_decimal_to_float(self):
        import handler as integration_handler
        data = {"balance": Decimal("1234.56"), "name": "Test"}
        result = integration_handler._serialize(data)
        self.assertIsInstance(result["balance"], float)
        self.assertAlmostEqual(result["balance"], 1234.56, places=2)

    def test_nested_decimal(self):
        import handler as integration_handler
        data = {"accounts": [{"balance": Decimal("100.00")}]}
        result = integration_handler._serialize(data)
        self.assertIsInstance(result["accounts"][0]["balance"], float)


if __name__ == "__main__":
    unittest.main(verbosity=2)
