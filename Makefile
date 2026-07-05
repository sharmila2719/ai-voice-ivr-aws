# ─────────────────────────────────────────────────────────────────────────────
# AI Voice IVR Platform - Makefile
# Developer workflow: build, test, deploy, observe
# Usage: make <target>
# ─────────────────────────────────────────────────────────────────────────────

SHELL          := /bin/bash
ENV            ?= dev
REGION         ?= us-east-1
PROJECT        := ai-voice-ivr
ACCOUNT_ID     := $(shell aws sts get-caller-identity --query Account --output text 2>/dev/null || echo "000000000000")
ARTIFACTS_BUCKET := $(PROJECT)-artifacts-$(ENV)-$(ACCOUNT_ID)
PYTHON         := python3

.PHONY: help install test test-unit test-integration test-coverage \
        build deploy deploy-iam deploy-storage deploy-dynamo deploy-lambda \
        deploy-connect deploy-cloudwatch seed-data \
        update-lambda logs dashboard clean

# ─────────────────────────────────────────────
# Default: show help
# ─────────────────────────────────────────────
help:
	@echo ""
	@echo "  AI Voice IVR Platform - Developer Commands"
	@echo "  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
	@echo ""
	@echo "  Setup:"
	@echo "    make install          Install Python test dependencies"
	@echo ""
	@echo "  Testing:"
	@echo "    make test             Run all tests"
	@echo "    make test-unit        Run unit tests only"
	@echo "    make test-integration Run integration tests only"
	@echo "    make test-coverage    Run tests with HTML coverage report"
	@echo ""
	@echo "  Build & Deploy:"
	@echo "    make build            Package all Lambda functions"
	@echo "    make deploy ENV=dev   Full deployment (all stacks)"
	@echo "    make deploy-lambda    Re-deploy Lambda functions only"
	@echo "    make update-lambda FN=bot-orchestrator  Hot-update one Lambda"
	@echo ""
	@echo "  Operations:"
	@echo "    make seed-data        Seed DynamoDB with mock banking data"
	@echo "    make logs FN=bot-orchestrator  Tail Lambda logs"
	@echo "    make dashboard        Open CloudWatch dashboard"
	@echo "    make clean            Remove build artifacts"
	@echo ""
	@echo "  Options:"
	@echo "    ENV=dev|staging|prod  (default: dev)"
	@echo "    REGION=us-east-1      (default: us-east-1)"
	@echo ""

# ─────────────────────────────────────────────
# Install dependencies
# ─────────────────────────────────────────────
install:
	@echo "▶ Installing test dependencies..."
	$(PYTHON) -m pip install -r tests/requirements-test.txt -q
	@echo "✓ Dependencies installed"

# ─────────────────────────────────────────────
# Testing
# ─────────────────────────────────────────────
test: test-unit test-integration

test-unit:
	@echo "▶ Running unit tests..."
	$(PYTHON) -m pytest tests/unit/ -v --tb=short
	@echo "✓ Unit tests complete"

test-integration:
	@echo "▶ Running integration tests..."
	$(PYTHON) -m pytest tests/integration/ -v --tb=short
	@echo "✓ Integration tests complete"

test-coverage:
	@echo "▶ Running tests with coverage..."
	$(PYTHON) -m pytest tests/ \
		--cov=lambda \
		--cov-report=html:tests/coverage_html \
		--cov-report=term-missing \
		--cov-fail-under=70 \
		-v
	@echo "✓ Coverage report: tests/coverage_html/index.html"

# ─────────────────────────────────────────────
# Build Lambda packages
# ─────────────────────────────────────────────
build:
	@echo "▶ Building Lambda packages..."
	@mkdir -p infrastructure/dist

	@echo "  Building shared layer..."
	@cd lambda/layers/shared && \
		pip install boto3 --target python/ -q && \
		zip -r ../../../infrastructure/dist/shared-layer.zip python/ -q
	@echo "  ✓ shared-layer.zip"

	@for fn in bot_orchestrator asr_processor llm_handler tts_handler rag_handler session_manager integration_service; do \
		echo "  Building $$fn..."; \
		cd lambda/$$fn && \
		zip -j ../../infrastructure/dist/$$fn.zip handler.py __init__.py 2>/dev/null || \
		zip -j ../../infrastructure/dist/$$fn.zip handler.py -q; \
		cd ../..; \
		echo "  ✓ $$fn.zip"; \
	done
	@echo "✓ All Lambda packages built in infrastructure/dist/"

# ─────────────────────────────────────────────
# Upload build artifacts to S3
# ─────────────────────────────────────────────
upload-artifacts: build
	@echo "▶ Uploading Lambda packages to S3..."
	@aws s3 cp infrastructure/dist/shared-layer.zip \
		s3://$(ARTIFACTS_BUCKET)/layers/shared-layer.zip --region $(REGION)
	@for fn in bot_orchestrator asr_processor llm_handler tts_handler rag_handler session_manager integration_service; do \
		aws s3 cp infrastructure/dist/$$fn.zip \
			s3://$(ARTIFACTS_BUCKET)/lambda/$$fn.zip --region $(REGION); \
		echo "  ✓ Uploaded $$fn.zip"; \
	done
	@echo "✓ All artifacts uploaded"

# ─────────────────────────────────────────────
# Deploy individual stacks
# ─────────────────────────────────────────────
deploy-iam:
	@echo "▶ Deploying IAM stack..."
	@aws cloudformation deploy \
		--template-file infrastructure/cloudformation/01-iam-roles.yaml \
		--stack-name $(PROJECT)-iam-$(ENV) \
		--parameter-overrides Environment=$(ENV) ProjectName=$(PROJECT) \
		--capabilities CAPABILITY_NAMED_IAM \
		--region $(REGION)
	@echo "✓ IAM stack deployed"

deploy-storage:
	@echo "▶ Deploying Storage stack..."
	@aws cloudformation deploy \
		--template-file infrastructure/cloudformation/02-storage.yaml \
		--stack-name $(PROJECT)-storage-$(ENV) \
		--parameter-overrides Environment=$(ENV) ProjectName=$(PROJECT) \
		--region $(REGION)
	@echo "✓ Storage stack deployed"

deploy-dynamo:
	@echo "▶ Deploying DynamoDB stack..."
	@aws cloudformation deploy \
		--template-file infrastructure/cloudformation/03-dynamodb.yaml \
		--stack-name $(PROJECT)-dynamodb-$(ENV) \
		--parameter-overrides Environment=$(ENV) ProjectName=$(PROJECT) \
		--region $(REGION)
	@echo "✓ DynamoDB stack deployed"

deploy-lambda: upload-artifacts
	@echo "▶ Deploying Lambda stack..."
	@aws cloudformation deploy \
		--template-file infrastructure/cloudformation/05-lambda.yaml \
		--stack-name $(PROJECT)-lambda-$(ENV) \
		--parameter-overrides \
			Environment=$(ENV) \
			ProjectName=$(PROJECT) \
			ClaudeModelId=anthropic.claude-3-sonnet-20240229-v1:0 \
		--capabilities CAPABILITY_IAM \
		--region $(REGION)
	@echo "✓ Lambda stack deployed"

deploy-connect:
	@echo "▶ Deploying Amazon Connect stack..."
	@aws cloudformation deploy \
		--template-file infrastructure/cloudformation/06-connect.yaml \
		--stack-name $(PROJECT)-connect-$(ENV) \
		--parameter-overrides \
			Environment=$(ENV) \
			ProjectName=$(PROJECT) \
			ConnectInstanceAlias=$(PROJECT)-$(ENV) \
		--region $(REGION)
	@echo "✓ Connect stack deployed"

deploy-cloudwatch:
	@echo "▶ Deploying CloudWatch stack..."
	@aws cloudformation deploy \
		--template-file infrastructure/cloudformation/07-cloudwatch.yaml \
		--stack-name $(PROJECT)-cloudwatch-$(ENV) \
		--parameter-overrides \
			Environment=$(ENV) \
			ProjectName=$(PROJECT) \
			AlertEmail=$(ALERT_EMAIL) \
		--region $(REGION)
	@echo "✓ CloudWatch stack deployed"

# ─────────────────────────────────────────────
# Full deployment
# ─────────────────────────────────────────────
deploy: deploy-iam deploy-storage deploy-dynamo deploy-lambda deploy-cloudwatch seed-data
	@echo ""
	@echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
	@echo "✅ Full deployment complete: ENV=$(ENV)"
	@echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

# ─────────────────────────────────────────────
# Hot-update a single Lambda function
# ─────────────────────────────────────────────
update-lambda:
	@if [ -z "$(FN)" ]; then echo "Usage: make update-lambda FN=bot-orchestrator"; exit 1; fi
	@echo "▶ Hot-updating Lambda: $(PROJECT)-$(FN)-$(ENV)..."
	@cd lambda/$(FN) && zip -j /tmp/$(FN).zip handler.py -q
	@aws lambda update-function-code \
		--function-name $(PROJECT)-$(FN)-$(ENV) \
		--zip-file fileb:///tmp/$(FN).zip \
		--region $(REGION) \
		--output text --query 'LastModified'
	@echo "✓ $(FN) updated"

# ─────────────────────────────────────────────
# Seed mock data
# ─────────────────────────────────────────────
seed-data:
	@echo "▶ Seeding mock banking data..."
	@aws lambda invoke \
		--function-name $(PROJECT)-integration-service-$(ENV) \
		--payload '{"operation": "SEED_DATA"}' \
		--region $(REGION) \
		/tmp/seed_response.json
	@cat /tmp/seed_response.json
	@echo "\n✓ Mock data seeded"

# ─────────────────────────────────────────────
# Sync Knowledge Base documents
# ─────────────────────────────────────────────
sync-kb:
	@echo "▶ Syncing Knowledge Base documents..."
	@KB_BUCKET=$(PROJECT)-kb-$(ENV)-$(ACCOUNT_ID); \
	aws s3 sync knowledge_base/documents/ s3://$$KB_BUCKET/documents/ \
		--region $(REGION) \
		--sse aws:kms
	@echo "✓ Documents synced"
	@echo "  Run KB ingestion job in AWS Console > Bedrock > Knowledge Bases"

# ─────────────────────────────────────────────
# Tail Lambda logs
# ─────────────────────────────────────────────
logs:
	@if [ -z "$(FN)" ]; then FN=bot-orchestrator; fi
	@echo "▶ Tailing logs for $(PROJECT)-$(FN)-$(ENV)..."
	@aws logs tail /aws/lambda/$(PROJECT)-$(FN)-$(ENV) \
		--follow \
		--region $(REGION)

# ─────────────────────────────────────────────
# Open CloudWatch Dashboard
# ─────────────────────────────────────────────
dashboard:
	@echo "Opening CloudWatch Dashboard..."
	@DASHBOARD_URL="https://$(REGION).console.aws.amazon.com/cloudwatch/home?region=$(REGION)#dashboards:name=$(PROJECT)-dashboard-$(ENV)"; \
	echo "  URL: $$DASHBOARD_URL"; \
	open "$$DASHBOARD_URL" 2>/dev/null || xdg-open "$$DASHBOARD_URL" 2>/dev/null || \
	echo "  (Open the URL above in your browser)"

# ─────────────────────────────────────────────
# Invoke Bot Orchestrator locally (test)
# ─────────────────────────────────────────────
invoke-test:
	@echo "▶ Invoking Bot Orchestrator with test NEW_CALL event..."
	@aws lambda invoke \
		--function-name $(PROJECT)-bot-orchestrator-$(ENV) \
		--payload '{"Details":{"ContactData":{"ContactId":"test-001","Channel":"VOICE","CustomerEndpoint":{"Address":"+91-9876543210"},"Attributes":{"event_type":"NEW_CALL","session_id":"","transcript":"","audio_s3_key":""}},"Parameters":{}}}' \
		--region $(REGION) \
		--log-type Tail \
		/tmp/invoke_response.json
	@echo "Response:"
	@cat /tmp/invoke_response.json | python3 -m json.tool 2>/dev/null || cat /tmp/invoke_response.json

# ─────────────────────────────────────────────
# Describe all stack outputs
# ─────────────────────────────────────────────
outputs:
	@echo "▶ Stack outputs for ENV=$(ENV):"
	@for stack in iam storage dynamodb lambda cloudwatch; do \
		echo "\n── $(PROJECT)-$$stack-$(ENV) ──"; \
		aws cloudformation describe-stacks \
			--stack-name $(PROJECT)-$$stack-$(ENV) \
			--query "Stacks[0].Outputs" \
			--output table \
			--region $(REGION) 2>/dev/null || echo "  (not deployed)"; \
	done

# ─────────────────────────────────────────────
# Clean build artifacts
# ─────────────────────────────────────────────
clean:
	@echo "▶ Cleaning build artifacts..."
	@rm -rf infrastructure/dist/
	@rm -rf tests/coverage_html/
	@rm -f /tmp/seed_response.json /tmp/invoke_response.json
	@find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	@find . -name "*.pyc" -delete 2>/dev/null || true
	@echo "✓ Clean complete"
