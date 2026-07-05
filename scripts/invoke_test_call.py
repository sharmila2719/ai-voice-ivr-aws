#!/usr/bin/env python3
"""
Test script: simulate a full IVR call through the deployed Lambda functions.
Runs a scripted multi-turn conversation locally, invoking real AWS Lambdas.

Usage:
    python scripts/invoke_test_call.py --env dev --region us-east-1
    python scripts/invoke_test_call.py --env dev --scenario balance_inquiry
"""
import argparse
import json
import os
import sys
import time
import boto3

# ─────────────────────────────────────────────
# Test Scenarios
# ─────────────────────────────────────────────
SCENARIOS = {
    "balance_inquiry": [
        ("NEW_CALL", ""),
        ("USER_INPUT", "Hello"),
        ("USER_INPUT", "What is my account balance?"),
        ("USER_INPUT", "No, thank you. Goodbye."),
        ("CALL_END", ""),
    ],
    "create_ticket": [
        ("NEW_CALL", ""),
        ("USER_INPUT", "Hi there"),
        ("USER_INPUT", "I was charged twice for the same transaction"),
        ("USER_INPUT", "Yes, please create a ticket for me"),
        ("USER_INPUT", "That's all, goodbye"),
        ("CALL_END", ""),
    ],
    "transfer_agent": [
        ("NEW_CALL", ""),
        ("USER_INPUT", "Hello"),
        ("USER_INPUT", "I want to speak to a human agent please"),
        ("CALL_END", ""),
    ],
    "faq": [
        ("NEW_CALL", ""),
        ("USER_INPUT", "What are the banking branch hours?"),
        ("USER_INPUT", "What is the interest rate on savings account?"),
        ("USER_INPUT", "How do I apply for a home loan?"),
        ("USER_INPUT", "Goodbye"),
        ("CALL_END", ""),
    ]
}


def build_connect_event(event_type: str, transcript: str,
                        session_id: str, caller: str = "+91-9876543210") -> dict:
    """Builds a mock Amazon Connect event payload."""
    return {
        "Details": {
            "ContactData": {
                "ContactId": "test-contact-simulate-001",
                "Channel": "VOICE",
                "CustomerEndpoint": {"Address": caller},
                "Attributes": {
                    "event_type": event_type,
                    "session_id": session_id,
                    "transcript": transcript,
                    "audio_s3_key": ""
                }
            },
            "Parameters": {}
        },
        "Name": "ContactFlowEvent"
    }


def invoke_lambda(client, function_name: str, payload: dict) -> dict:
    """Invokes a Lambda function and returns the parsed response."""
    response = client.invoke(
        FunctionName=function_name,
        InvocationType="RequestResponse",
        Payload=json.dumps(payload).encode(),
        LogType="None"
    )
    return json.loads(response["Payload"].read())


def run_scenario(env: str, region: str, scenario: str, caller: str):
    """Runs a scripted test conversation scenario."""
    lambda_client = boto3.client("lambda", region_name=region)
    fn_name = f"ai-voice-ivr-bot-orchestrator-{env}"
    steps = SCENARIOS.get(scenario, SCENARIOS["balance_inquiry"])

    print(f"\n{'═'*60}")
    print(f"  AI Voice IVR - Test Call Simulation")
    print(f"  Scenario : {scenario}")
    print(f"  Function : {fn_name}")
    print(f"  Caller   : {caller}")
    print(f"{'═'*60}\n")

    session_id = ""
    total_latency = 0

    for i, (event_type, transcript) in enumerate(steps):
        event = build_connect_event(event_type, transcript, session_id, caller)
        print(f"── Turn {i+1}: {event_type}" + (f' | "{transcript}"' if transcript else ""))

        start = time.time()
        result = invoke_lambda(lambda_client, fn_name, event)
        latency = (time.time() - start) * 1000
        total_latency += latency

        if "FunctionError" in result:
            print(f"   ✗ Lambda error: {result.get('FunctionError')}")
            break

        # Extract session_id from first turn
        if event_type == "NEW_CALL" and not session_id:
            session_id = result.get("session_id", "")
            print(f"   ✓ Session created: {session_id}")

        action = result.get("action", "UNKNOWN")
        response_text = result.get("response_text", "")
        intent = result.get("intent", "")
        continue_conv = result.get("continue_conversation", True)

        print(f"   Action   : {action}")
        print(f"   Intent   : {intent}")
        print(f"   Response : {response_text[:80]}{'...' if len(response_text) > 80 else ''}")
        print(f"   Latency  : {latency:.0f}ms")
        print()

        if not continue_conv:
            print("   [Call ended by system]")
            break

        time.sleep(0.5)  # Small delay between turns

    print(f"{'─'*60}")
    print(f"  Total turns    : {i+1}")
    print(f"  Total latency  : {total_latency:.0f}ms")
    print(f"  Avg per turn   : {total_latency/(i+1):.0f}ms")
    print(f"{'═'*60}\n")


def main():
    parser = argparse.ArgumentParser(description="AI Voice IVR Test Call Simulator")
    parser.add_argument("--env", default="dev", choices=["dev", "staging", "prod"])
    parser.add_argument("--region", default="us-east-1")
    parser.add_argument("--scenario", default="balance_inquiry",
                        choices=list(SCENARIOS.keys()))
    parser.add_argument("--caller", default="+91-9876543210",
                        help="Caller phone number (must match seeded customer)")
    args = parser.parse_args()

    run_scenario(args.env, args.region, args.scenario, args.caller)


if __name__ == "__main__":
    main()
