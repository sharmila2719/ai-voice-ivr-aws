# AI Voice IVR Platform - Architecture Document

## 1. System Overview

The AI Voice IVR Platform is a fully serverless, cloud-native conversational IVR
system built on AWS. It replaces traditional DTMF menu trees with natural language
understanding powered by Amazon Bedrock's Claude foundation model.

```
Caller Phone
     │
     │ PSTN / SIP
     ▼
┌─────────────────────┐
│   Amazon Connect    │  ← Managed telephony, SIP trunking, call recording
│   (Telephony PBX)   │
└──────────┬──────────┘
           │ Lambda Invoke (Contact Flow)
           ▼
┌─────────────────────────────────────────────────────────┐
│              Bot Orchestrator Lambda (Python)            │
│  ┌──────────┐  ┌──────────┐  ┌──────────┐  ┌────────┐  │
│  │ Session  │  │   RAG    │  │   LLM    │  │  TTS   │  │
│  │ Manager  │  │ Handler  │  │ Handler  │  │Handler │  │
│  │(DynamoDB)│  │(Bedrock  │  │(Bedrock  │  │(Polly) │  │
│  │          │  │  KB)     │  │ Claude)  │  │        │  │
│  └──────────┘  └──────────┘  └──────────┘  └────────┘  │
│                                                          │
│  ┌──────────┐  ┌─────────────────────────────────────┐  │
│  │   ASR    │  │       Integration Service            │  │
│  │Processor │  │  (DynamoDB: Customers, Tickets)      │  │
│  │(Transcribe│  └─────────────────────────────────────┘  │
│  └──────────┘                                            │
└──────────────────────────────────────────────────────────┘
           │
           │ Audio URL (S3 pre-signed)
           ▼
     Amazon Connect
     plays audio to caller
```

---

## 2. AWS Well-Architected Framework Alignment

### 2.1 Security Pillar

| Control | Implementation |
|---------|---------------|
| **Least Privilege IAM** | Each Lambda has its own IAM role with only required permissions |
| **Encryption at rest** | DynamoDB (SSE), S3 (KMS), SQS (KMS) all encrypted |
| **Encryption in transit** | All API calls over TLS; S3 bucket policies deny HTTP |
| **PII Redaction** | Amazon Transcribe ContentRedaction enabled for all jobs |
| **No secrets in code** | All config via environment variables and SSM Parameter Store |
| **Resource isolation** | S3 buckets block all public access |
| **Audit trail** | CloudTrail enabled; CloudWatch Logs for all Lambda invocations |

### 2.2 Reliability Pillar

| Control | Implementation |
|---------|---------------|
| **No single point of failure** | All compute is Lambda (multi-AZ by default) |
| **Managed telephony** | Amazon Connect - AWS-managed SLA |
| **DynamoDB PITR** | Point-in-time recovery enabled on all tables |
| **SQS DLQ** | Dead-letter queue captures failed processing events |
| **Retry logic** | `with_retry` decorator with exponential backoff |
| **Graceful degradation** | Orchestrator returns safe fallback on any error |
| **Session TTL** | Stale sessions auto-expire, no resource leaks |

### 2.3 Performance Efficiency Pillar

| Control | Implementation |
|---------|---------------|
| **On-demand scaling** | Lambda scales to 1000 concurrent executions |
| **DynamoDB on-demand** | PAY_PER_REQUEST - no capacity planning |
| **TTS caching** | Polly audio cached in S3 by content hash |
| **RAG score filtering** | Only passages with score > 0.4 passed to LLM |
| **Hybrid search** | Bedrock KB uses HYBRID (semantic + keyword) search |
| **Model selection** | Claude 3 Haiku for classification, Sonnet for generation |
| **Context window** | Last 6 turns only sent to LLM (reduces tokens + latency) |

### 2.4 Cost Optimization Pillar

| Control | Implementation |
|---------|---------------|
| **Serverless** | Zero cost when idle, pay only per call |
| **Lambda reserved concurrency** | Prevents runaway costs from traffic spikes |
| **S3 lifecycle rules** | Audio files deleted after 30 days |
| **DynamoDB TTL** | Sessions expire automatically, no manual cleanup cost |
| **TTS caching** | Reuses synthesized audio, reduces Polly API calls |
| **Smaller Claude model** | Haiku (~20x cheaper) for simple classification |

### 2.5 Operational Excellence Pillar

| Control | Implementation |
|---------|---------------|
| **IaC** | All resources defined in CloudFormation templates |
| **Structured logging** | JSON logs with consistent fields in all Lambdas |
| **Custom metrics** | Business metrics (intents, calls, latencies) in CloudWatch |
| **Dashboard** | Unified CloudWatch dashboard across all services |
| **Alarms** | Error rate, latency, DLQ depth alarms with SNS notification |
| **Makefile** | Single-command build, test, deploy, observe workflows |
| **Log retention** | 30-day retention on all Lambda log groups |

### 2.6 Sustainability Pillar

| Control | Implementation |
|---------|---------------|
| **Serverless architecture** | No idle EC2 instances consuming energy |
| **Managed services** | AWS optimizes data center efficiency |
| **Auto-scaling** | No over-provisioning of compute resources |

---

## 3. Data Flow

```
User speaks
    │
    ▼ (Amazon Connect captures audio)
Amazon Transcribe
    │ transcript text
    ▼
Bedrock Knowledge Base (RAG)
    │ relevant context passages
    ▼
Amazon Bedrock (Claude 3)
    │ {intent, response, action, entities}
    ▼
Integration Service Lambda
    │ real data (balance, transactions, ticket ID)
    ▼
Response enrichment
    │ final response text
    ▼
Amazon Polly (TTS)
    │ audio WAV
    ▼
S3 pre-signed URL
    │
    ▼
Amazon Connect plays audio to caller
```

---

## 4. Call Sequence (detailed)

```
Caller → Connect → Contact Flow → Bot Orchestrator Lambda
                                        │
                    ┌───────────────────┤
                    │                   │
              NEW_CALL              USER_INPUT
                    │                   │
              Create Session       Get Session
              Lookup Customer      Get Conv. History
              Generate Greeting    ──────────────────
              Polly → S3           RAG (Bedrock KB)
              Return audio URL     LLM (Claude 3)
                                   Action Execution
                                   Response Enrich
                                   Polly → S3
                                   Return audio URL
                                        │
                                   GOODBYE / TRANSFER
                                        │
                                   End / Queue
```

---

## 5. Lambda Function Responsibilities

| Function | Trigger | Timeout | Memory |
|----------|---------|---------|--------|
| `bot-orchestrator` | Amazon Connect | 60s | 512MB |
| `llm-handler` | Orchestrator | 60s | 512MB |
| `asr-processor` | Orchestrator | 120s | 256MB |
| `tts-handler` | Orchestrator | 30s | 256MB |
| `rag-handler` | Orchestrator | 30s | 256MB |
| `session-manager` | Orchestrator | 15s | 128MB |
| `integration-service` | Orchestrator | 30s | 256MB |

---

## 6. DynamoDB Table Design

### sessions table
```
PK: session_id (String)
SK: created_at (String ISO8601)
GSI: call-id-index (call_id → created_at)
TTL: ttl (auto-expire after 1 hour)
```

### conversations table
```
PK: session_id (String)
SK: turn_number (Number)
TTL: ttl (auto-expire after 24 hours)
```

### customers table
```
PK: customer_id (String)
GSI: phone-index (phone_number → customer_id)
```

### tickets table
```
PK: ticket_id (String)
GSI: customer-tickets-index (customer_id → created_at)
TTL: ttl (90 day retention)
```

---

## 7. Security Architecture

```
IAM Boundary
┌──────────────────────────────────────────────────────────┐
│                                                          │
│  BotOrchestratorRole                                     │
│  ├── bedrock:InvokeModel (Claude models only)            │
│  ├── bedrock:Retrieve (KB only)                          │
│  ├── transcribe:Start/GetTranscriptionJob                │
│  ├── polly:SynthesizeSpeech                              │
│  ├── dynamodb:CRUD (specific tables only)                │
│  ├── s3:GetObject/PutObject (specific bucket only)       │
│  ├── sqs:Send/Receive/Delete (specific queue only)       │
│  └── ssm:GetParameter (project prefix only)              │
│                                                          │
│  IntegrationServiceRole                                  │
│  └── dynamodb:CRUD (customers + tickets tables only)     │
│                                                          │
│  BedrockKnowledgeBaseRole                                │
│  ├── s3:GetObject (KB bucket only)                       │
│  └── bedrock:InvokeModel (Titan embeddings only)         │
└──────────────────────────────────────────────────────────┘
```

---

## 8. Estimated AWS Costs (Dev Environment)

| Service | Usage Estimate | Monthly Cost |
|---------|---------------|-------------|
| Amazon Connect | 100 calls × 5 min | ~$1.00 |
| Bedrock Claude 3 Sonnet | 500 API calls | ~$3.00 |
| Bedrock Knowledge Base | 1,000 retrievals | ~$0.50 |
| Amazon Transcribe | 500 min audio | ~$2.00 |
| Amazon Polly | 10,000 chars | ~$0.04 |
| Lambda | 1,000 invocations | ~$0.00 |
| DynamoDB | On-demand, low traffic | ~$0.50 |
| S3 | 1 GB storage | ~$0.02 |
| **Total estimate** | | **~$7/month** |

*Production costs scale linearly with call volume.*

---

## 9. Disaster Recovery

- **RTO (Recovery Time Objective):** < 5 minutes (Lambda cold start + warm-up)
- **RPO (Recovery Point Objective):** < 1 minute (DynamoDB PITR, SQS persistence)
- **Multi-AZ:** Lambda, DynamoDB, S3, SQS all multi-AZ by default
- **Session recovery:** If Lambda fails mid-call, Connect retries automatically
- **Data backup:** DynamoDB PITR enables restore to any second in last 35 days
