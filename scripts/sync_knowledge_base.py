#!/usr/bin/env python3
"""
Knowledge Base Sync Script.
Uploads documents to S3 and triggers Bedrock KB ingestion job.

Usage:
    python scripts/sync_knowledge_base.py --env dev --region us-east-1
    python scripts/sync_knowledge_base.py --env dev --wait
"""
import argparse
import json
import os
import time
import boto3
from pathlib import Path


def get_kb_bucket(env: str, region: str) -> str:
    """Retrieves the KB bucket name from CloudFormation exports."""
    cf = boto3.client("cloudformation", region_name=region)
    export_name = f"ai-voice-ivr-kb-bucket-{env}"
    try:
        paginator = cf.get_paginator("list_exports")
        for page in paginator.paginate():
            for export in page["Exports"]:
                if export["Name"] == export_name:
                    return export["Value"]
    except Exception:
        pass
    # Fallback: construct from account ID
    sts = boto3.client("sts")
    account_id = sts.get_caller_identity()["Account"]
    return f"ai-voice-ivr-kb-{env}-{account_id}"


def get_knowledge_base_id(env: str, region: str) -> str:
    """Retrieves the KB ID from CloudFormation exports."""
    cf = boto3.client("cloudformation", region_name=region)
    export_name = f"ai-voice-ivr-kb-id-{env}"
    try:
        paginator = cf.get_paginator("list_exports")
        for page in paginator.paginate():
            for export in page["Exports"]:
                if export["Name"] == export_name:
                    return export["Value"]
    except Exception:
        pass
    return os.environ.get("KNOWLEDGE_BASE_ID", "")


def upload_documents(bucket: str, docs_path: Path, region: str) -> int:
    """Uploads all documents from local path to S3 KB bucket."""
    s3 = boto3.client("s3", region_name=region)
    uploaded = 0
    for doc_file in docs_path.glob("**/*"):
        if doc_file.is_file():
            key = f"documents/{doc_file.name}"
            print(f"  Uploading: {doc_file.name} → s3://{bucket}/{key}")
            s3.upload_file(
                str(doc_file),
                bucket,
                key,
                ExtraArgs={"ServerSideEncryption": "aws:kms"}
            )
            uploaded += 1
    return uploaded


def start_ingestion_job(kb_id: str, datasource_id: str, region: str) -> str:
    """Starts a Bedrock Knowledge Base ingestion job."""
    bedrock_agent = boto3.client("bedrock-agent", region_name=region)
    response = bedrock_agent.start_ingestion_job(
        knowledgeBaseId=kb_id,
        dataSourceId=datasource_id
    )
    return response["ingestionJob"]["ingestionJobId"]


def wait_for_ingestion(kb_id: str, datasource_id: str, job_id: str,
                       region: str, timeout: int = 600) -> dict:
    """Polls ingestion job until complete or timeout."""
    bedrock_agent = boto3.client("bedrock-agent", region_name=region)
    start = time.time()
    while time.time() - start < timeout:
        response = bedrock_agent.get_ingestion_job(
            knowledgeBaseId=kb_id,
            dataSourceId=datasource_id,
            ingestionJobId=job_id
        )
        job = response["ingestionJob"]
        status = job["status"]
        print(f"  Ingestion status: {status}")
        if status in ("COMPLETE", "FAILED", "STOPPED"):
            return job
        time.sleep(10)
    return {"status": "TIMEOUT"}


def main():
    parser = argparse.ArgumentParser(description="Sync Knowledge Base documents")
    parser.add_argument("--env", default="dev", choices=["dev", "staging", "prod"])
    parser.add_argument("--region", default="us-east-1")
    parser.add_argument("--wait", action="store_true",
                        help="Wait for ingestion job to complete")
    parser.add_argument("--docs-path", default="knowledge_base/documents",
                        help="Path to documents directory")
    args = parser.parse_args()

    # Change to project root
    script_dir = Path(__file__).parent
    project_root = script_dir.parent
    docs_path = project_root / args.docs_path

    print(f"\n{'═'*60}")
    print("  AI Voice IVR - Knowledge Base Sync")
    print(f"  Environment : {args.env}")
    print(f"  Region      : {args.region}")
    print(f"  Documents   : {docs_path}")
    print(f"{'═'*60}\n")

    # Get KB configuration
    kb_bucket = get_kb_bucket(args.env, args.region)
    kb_id = get_knowledge_base_id(args.env, args.region)

    print(f"▶ [1/3] Uploading documents to s3://{kb_bucket}/documents/")
    count = upload_documents(kb_bucket, docs_path, args.region)
    print(f"  ✓ Uploaded {count} documents\n")

    if not kb_id:
        print("  ⚠ KNOWLEDGE_BASE_ID not found. Deploy 04-bedrock-kb.yaml first.")
        print("  Documents are uploaded. Trigger ingestion manually in AWS Console.")
        return

    print(f"▶ [2/3] Starting Bedrock KB ingestion job...")
    print(f"  Knowledge Base ID: {kb_id}")

    # Note: datasource_id needs to be retrieved from Bedrock or CloudFormation
    datasource_id = os.environ.get("KNOWLEDGE_BASE_DATASOURCE_ID", "")
    if not datasource_id:
        print("  ⚠ KNOWLEDGE_BASE_DATASOURCE_ID not set.")
        print("  Go to AWS Console → Bedrock → Knowledge Bases → Sync Data Source")
        return

    job_id = start_ingestion_job(kb_id, datasource_id, args.region)
    print(f"  ✓ Job started: {job_id}\n")

    if args.wait:
        print(f"▶ [3/3] Waiting for ingestion to complete (timeout 600s)...")
        result = wait_for_ingestion(kb_id, datasource_id, job_id, args.region)
        status = result.get("status")
        stats = result.get("statistics", {})
        if status == "COMPLETE":
            print(f"  ✓ Ingestion COMPLETE")
            print(f"    Documents added    : {stats.get('numberOfDocumentsScanned', 0)}")
            print(f"    Chunks indexed     : {stats.get('numberOfNewDocumentsIndexed', 0)}")
            print(f"    Chunks deleted     : {stats.get('numberOfDocumentsDeleted', 0)}")
        else:
            print(f"  ✗ Ingestion ended with status: {status}")
    else:
        print(f"▶ [3/3] Ingestion job started. Check status in AWS Console.")
        print(f"    Console: AWS → Bedrock → Knowledge Bases → {kb_id} → Ingestion Jobs")

    print(f"\n{'═'*60}")
    print("  ✅ Knowledge Base sync initiated")
    print(f"{'═'*60}\n")


if __name__ == "__main__":
    main()
