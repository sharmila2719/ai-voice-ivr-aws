#!/bin/bash
# ─────────────────────────────────────────────────────────────────────────────
# AI Voice IVR Platform - AWS Deployment Script
# Deploys all CloudFormation stacks in correct dependency order
# Well-Architected: Operational Excellence - automated, repeatable deployments
# ─────────────────────────────────────────────────────────────────────────────

set -euo pipefail

# ── Configuration ────────────────────────────────────────────────────────────
ENV=${1:-dev}
REGION=${2:-us-east-1}
PROJECT_NAME="ai-voice-ivr"
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
TEMPLATES_BUCKET="${PROJECT_NAME}-cfn-templates-${ENV}-${ACCOUNT_ID}"
ALERT_EMAIL=${3:-"ops@example.com"}

echo "═══════════════════════════════════════════════════════════"
echo "  AI Voice IVR Platform - Deploying to AWS"
echo "  Environment : ${ENV}"
echo "  Region      : ${REGION}"
echo "  Account     : ${ACCOUNT_ID}"
echo "═══════════════════════════════════════════════════════════"

# ── Step 1: Create CFN templates bucket if it doesn't exist ──────────────────
echo ""
echo "▶ [1/8] Setting up CloudFormation templates bucket..."
aws s3 mb "s3://${TEMPLATES_BUCKET}" --region "${REGION}" 2>/dev/null || true
aws s3api put-bucket-versioning \
  --bucket "${TEMPLATES_BUCKET}" \
  --versioning-configuration Status=Enabled
aws s3 sync cloudformation/ "s3://${TEMPLATES_BUCKET}/cloudformation/" --region "${REGION}"
echo "  ✓ Templates uploaded to s3://${TEMPLATES_BUCKET}"

# ── Step 2: Build Lambda packages ────────────────────────────────────────────
echo ""
echo "▶ [2/8] Building Lambda deployment packages..."
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LAMBDA_DIR="${SCRIPT_DIR}/../lambda"
DIST_DIR="${SCRIPT_DIR}/dist"
mkdir -p "${DIST_DIR}"

# Build shared layer
echo "  Building shared layer..."
cd "${LAMBDA_DIR}/layers/shared"
pip install boto3 --target python/ -q
zip -r "${DIST_DIR}/shared-layer.zip" python/ -q
echo "  ✓ shared-layer.zip"

# Build each Lambda function
for fn in bot_orchestrator asr_processor llm_handler tts_handler rag_handler session_manager integration_service; do
  echo "  Building ${fn}..."
  cd "${LAMBDA_DIR}/${fn}"
  zip -j "${DIST_DIR}/${fn}.zip" handler.py -q
  echo "  ✓ ${fn}.zip"
done

# Upload Lambda packages to artifacts bucket (created in stack 02)
# Note: We upload after stack 02 creates the bucket
echo ""
echo "  (Lambda packages will be uploaded after storage stack deploys)"
cd "${SCRIPT_DIR}"

# ── Step 3: Deploy IAM Roles ─────────────────────────────────────────────────
echo ""
echo "▶ [3/8] Deploying IAM roles and policies..."
aws cloudformation deploy \
  --template-file cloudformation/01-iam-roles.yaml \
  --stack-name "${PROJECT_NAME}-iam-${ENV}" \
  --parameter-overrides \
    Environment="${ENV}" \
    ProjectName="${PROJECT_NAME}" \
  --capabilities CAPABILITY_NAMED_IAM \
  --region "${REGION}" \
  --tags Project="${PROJECT_NAME}" Environment="${ENV}"
echo "  ✓ IAM stack deployed"

# ── Step 4: Deploy Storage ───────────────────────────────────────────────────
echo ""
echo "▶ [4/8] Deploying S3 buckets and SQS queues..."
aws cloudformation deploy \
  --template-file cloudformation/02-storage.yaml \
  --stack-name "${PROJECT_NAME}-storage-${ENV}" \
  --parameter-overrides \
    Environment="${ENV}" \
    ProjectName="${PROJECT_NAME}" \
  --region "${REGION}" \
  --tags Project="${PROJECT_NAME}" Environment="${ENV}"
echo "  ✓ Storage stack deployed"

# Now upload Lambda packages to artifacts bucket
ARTIFACTS_BUCKET="${PROJECT_NAME}-artifacts-${ENV}-${ACCOUNT_ID}"
echo "  Uploading Lambda packages to ${ARTIFACTS_BUCKET}..."
aws s3 cp "${DIST_DIR}/shared-layer.zip" "s3://${ARTIFACTS_BUCKET}/layers/shared-layer.zip"
for fn in bot_orchestrator asr_processor llm_handler tts_handler rag_handler session_manager integration_service; do
  aws s3 cp "${DIST_DIR}/${fn}.zip" "s3://${ARTIFACTS_BUCKET}/lambda/${fn}.zip"
  echo "  ✓ Uploaded ${fn}.zip"
done

# Upload Knowledge Base documents
KB_BUCKET="${PROJECT_NAME}-kb-${ENV}-${ACCOUNT_ID}"
echo "  Uploading Knowledge Base documents..."
aws s3 sync ../knowledge_base/documents/ "s3://${KB_BUCKET}/documents/"
echo "  ✓ Knowledge Base documents uploaded"

# ── Step 5: Deploy DynamoDB ──────────────────────────────────────────────────
echo ""
echo "▶ [5/8] Deploying DynamoDB tables..."
aws cloudformation deploy \
  --template-file cloudformation/03-dynamodb.yaml \
  --stack-name "${PROJECT_NAME}-dynamodb-${ENV}" \
  --parameter-overrides \
    Environment="${ENV}" \
    ProjectName="${PROJECT_NAME}" \
  --region "${REGION}" \
  --tags Project="${PROJECT_NAME}" Environment="${ENV}"
echo "  ✓ DynamoDB stack deployed"

# ── Step 6: Deploy Lambda Functions ─────────────────────────────────────────
echo ""
echo "▶ [6/8] Deploying Lambda functions..."
aws cloudformation deploy \
  --template-file cloudformation/05-lambda.yaml \
  --stack-name "${PROJECT_NAME}-lambda-${ENV}" \
  --parameter-overrides \
    Environment="${ENV}" \
    ProjectName="${PROJECT_NAME}" \
    ClaudeModelId="anthropic.claude-3-sonnet-20240229-v1:0" \
  --capabilities CAPABILITY_IAM \
  --region "${REGION}" \
  --tags Project="${PROJECT_NAME}" Environment="${ENV}"
echo "  ✓ Lambda stack deployed"

# ── Step 7: Deploy CloudWatch ────────────────────────────────────────────────
echo ""
echo "▶ [7/8] Deploying CloudWatch dashboards and alarms..."
aws cloudformation deploy \
  --template-file cloudformation/07-cloudwatch.yaml \
  --stack-name "${PROJECT_NAME}-cloudwatch-${ENV}" \
  --parameter-overrides \
    Environment="${ENV}" \
    ProjectName="${PROJECT_NAME}" \
    AlertEmail="${ALERT_EMAIL}" \
  --region "${REGION}" \
  --tags Project="${PROJECT_NAME}" Environment="${ENV}"
echo "  ✓ CloudWatch stack deployed"

# ── Step 8: Seed mock data ───────────────────────────────────────────────────
echo ""
echo "▶ [8/8] Seeding mock customer data..."
BOT_FN="${PROJECT_NAME}-integration-service-${ENV}"
aws lambda invoke \
  --function-name "${BOT_FN}" \
  --payload '{"operation": "SEED_DATA"}' \
  --region "${REGION}" \
  /tmp/seed_response.json > /dev/null
echo "  ✓ Mock data seeded"

# ── Summary ──────────────────────────────────────────────────────────────────
echo ""
echo "═══════════════════════════════════════════════════════════"
echo "  ✅ DEPLOYMENT COMPLETE"
echo "═══════════════════════════════════════════════════════════"
echo ""
echo "  Bot Orchestrator Lambda:"
aws cloudformation describe-stacks \
  --stack-name "${PROJECT_NAME}-lambda-${ENV}" \
  --query "Stacks[0].Outputs[?OutputKey=='BotOrchestratorFunctionArn'].OutputValue" \
  --output text --region "${REGION}"
echo ""
echo "  CloudWatch Dashboard:"
echo "  https://${REGION}.console.aws.amazon.com/cloudwatch/home?region=${REGION}#dashboards:name=${PROJECT_NAME}-dashboard-${ENV}"
echo ""
echo "  Next Steps:"
echo "  1. Create Amazon Connect instance in AWS Console"
echo "  2. Import contact flow: connect/contact_flows/ai_ivr_main_flow.json"
echo "  3. Associate the Bot Orchestrator Lambda with your Connect instance"
echo "  4. Claim a phone number and attach the contact flow"
echo "  5. Call the number to test!"
echo ""
