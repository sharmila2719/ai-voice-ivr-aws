#!/usr/bin/env python3
"""
CloudWatch monitoring script for AI Voice IVR.
Displays real-time metrics, recent errors, and call statistics.

Usage:
    python scripts/monitor_calls.py --env dev --region us-east-1
    python scripts/monitor_calls.py --env dev --hours 24
"""
import argparse
import json
from datetime import datetime, timedelta, timezone

import boto3


def get_metric_stats(cw, namespace: str, metric: str, dimensions: list,
                     hours: int, stat: str = "Sum") -> float:
    """Retrieves a CloudWatch metric statistic."""
    end_time = datetime.now(timezone.utc)
    start_time = end_time - timedelta(hours=hours)
    try:
        response = cw.get_metric_statistics(
            Namespace=namespace,
            MetricName=metric,
            Dimensions=dimensions,
            StartTime=start_time,
            EndTime=end_time,
            Period=hours * 3600,
            Statistics=[stat]
        )
        points = response.get("Datapoints", [])
        return sum(p[stat] for p in points) if points else 0.0
    except Exception:
        return 0.0


def get_lambda_errors(cw, fn_name: str, hours: int) -> float:
    return get_metric_stats(
        cw, "AWS/Lambda", "Errors",
        [{"Name": "FunctionName", "Value": fn_name}], hours
    )


def get_lambda_invocations(cw, fn_name: str, hours: int) -> float:
    return get_metric_stats(
        cw, "AWS/Lambda", "Invocations",
        [{"Name": "FunctionName", "Value": fn_name}], hours
    )


def get_lambda_duration_p99(cw, fn_name: str, hours: int) -> float:
    return get_metric_stats(
        cw, "AWS/Lambda", "Duration",
        [{"Name": "FunctionName", "Value": fn_name}], hours, "p99"
    )


def get_recent_log_errors(logs_client, log_group: str, hours: int, limit: int = 10) -> list:
    """Fetches recent ERROR log entries."""
    end_time = int(datetime.now(timezone.utc).timestamp() * 1000)
    start_time = end_time - (hours * 3600 * 1000)
    try:
        response = logs_client.filter_log_events(
            logGroupName=log_group,
            startTime=start_time,
            endTime=end_time,
            filterPattern="ERROR",
            limit=limit
        )
        return [e["message"][:200] for e in response.get("events", [])]
    except Exception:
        return []


def main():
    parser = argparse.ArgumentParser(description="AI Voice IVR Call Monitor")
    parser.add_argument("--env", default="dev", choices=["dev", "staging", "prod"])
    parser.add_argument("--region", default="us-east-1")
    parser.add_argument("--hours", type=int, default=1,
                        help="Look-back window in hours (default: 1)")
    args = parser.parse_args()

    cw = boto3.client("cloudwatch", region_name=args.region)
    logs = boto3.client("logs", region_name=args.region)
    project = "ai-voice-ivr"
    env = args.env
    h = args.hours

    functions = {
        "bot-orchestrator": f"{project}-bot-orchestrator-{env}",
        "llm-handler": f"{project}-llm-handler-{env}",
        "asr-processor": f"{project}-asr-processor-{env}",
        "tts-handler": f"{project}-tts-handler-{env}",
        "integration-svc": f"{project}-integration-service-{env}",
    }

    print(f"\n{'═'*65}")
    print(f"  AI Voice IVR - Live Monitor  |  ENV: {env}  |  Last {h}h")
    print(f"{'═'*65}\n")

    # ── Lambda Metrics ──────────────────────────────────────────────
    print(f"  {'Function':<25} {'Invocations':>12} {'Errors':>8} {'Error%':>7} {'p99 ms':>8}")
    print(f"  {'─'*25} {'─'*12} {'─'*8} {'─'*7} {'─'*8}")

    total_invocations = 0
    total_errors = 0

    for label, fn_name in functions.items():
        invoc = get_lambda_invocations(cw, fn_name, h)
        errors = get_lambda_errors(cw, fn_name, h)
        p99 = get_lambda_duration_p99(cw, fn_name, h)
        error_pct = (errors / invoc * 100) if invoc > 0 else 0
        total_invocations += invoc
        total_errors += errors

        error_flag = " ⚠" if error_pct > 5 else ""
        print(f"  {label:<25} {invoc:>12.0f} {errors:>8.0f} {error_pct:>6.1f}% {p99:>8.0f}{error_flag}")

    print(f"  {'─'*25} {'─'*12} {'─'*8}")
    error_pct = (total_errors / total_invocations * 100) if total_invocations > 0 else 0
    print(f"  {'TOTAL':<25} {total_invocations:>12.0f} {total_errors:>8.0f} {error_pct:>6.1f}%\n")

    # ── Business Metrics ────────────────────────────────────────────
    print(f"  {'─'*45}")
    print("  Business Metrics")
    print(f"  {'─'*45}")

    ivr_namespace = f"{project}/IVR"
    calls_completed = get_metric_stats(cw, ivr_namespace, "CallsCompleted",
                                       [{"Name": "Environment", "Value": env}], h)
    intent_classified = get_metric_stats(cw, ivr_namespace, "IntentClassified",
                                         [{"Name": "Environment", "Value": env}], h)
    transcriptions = get_metric_stats(cw, ivr_namespace, "TranscriptionsCompleted",
                                      [{"Name": "Environment", "Value": env}], h)
    tickets = get_metric_stats(cw, ivr_namespace, "TicketsCreated",
                               [{"Name": "Environment", "Value": env}], h)
    transfers = get_metric_stats(cw, ivr_namespace, "AgentTransfers",
                                 [{"Name": "Environment", "Value": env}], h)

    print(f"  Calls completed     : {calls_completed:.0f}")
    print(f"  Intents classified  : {intent_classified:.0f}")
    print(f"  Transcriptions      : {transcriptions:.0f}")
    print(f"  Tickets created     : {tickets:.0f}")
    print(f"  Agent transfers     : {transfers:.0f}")
    if calls_completed > 0:
        containment = ((calls_completed - transfers) / calls_completed) * 100
        print(f"  IVR containment     : {containment:.1f}%")
    print()

    # ── SQS DLQ ─────────────────────────────────────────────────────
    sqs = boto3.client("sqs", region_name=args.region)
    dlq_name = f"{project}-processing-dlq-{env}"
    try:
        sts = boto3.client("sts")
        account_id = sts.get_caller_identity()["Account"]
        dlq_url = f"https://sqs.{args.region}.amazonaws.com/{account_id}/{dlq_name}"
        attrs = sqs.get_queue_attributes(
            QueueUrl=dlq_url,
            AttributeNames=["ApproximateNumberOfMessages"]
        )
        dlq_depth = int(attrs["Attributes"].get("ApproximateNumberOfMessages", 0))
        dlq_flag = " ⚠ MESSAGES IN DLQ - investigate!" if dlq_depth > 0 else " ✓"
        print(f"  {'─'*45}")
        print(f"  DLQ depth: {dlq_depth}{dlq_flag}")
    except Exception:
        pass

    # ── Recent Errors ────────────────────────────────────────────────
    print(f"\n  {'─'*45}")
    print(f"  Recent Errors (last {h}h, max 5)")
    print(f"  {'─'*45}")
    log_group = f"/aws/lambda/{project}-bot-orchestrator-{env}"
    errors = get_recent_log_errors(logs, log_group, h, limit=5)
    if errors:
        for err in errors:
            print(f"  • {err[:80]}")
    else:
        print("  ✓ No errors found")

    print(f"\n{'═'*65}")
    dashboard_url = (f"https://{args.region}.console.aws.amazon.com/cloudwatch/home"
                     f"?region={args.region}#dashboards:name={project}-dashboard-{env}")
    print(f"  Dashboard: {dashboard_url}")
    print(f"{'═'*65}\n")


if __name__ == "__main__":
    main()
