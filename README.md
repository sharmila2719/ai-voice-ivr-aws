<div align="center">

# 🤖 AI Voice IVR Platform — AWS Edition

**Production-ready AI-powered Interactive Voice Response system built entirely on AWS**

[![AWS](https://img.shields.io/badge/AWS-Cloud-FF9900?style=for-the-badge&logo=amazonaws&logoColor=white)](https://aws.amazon.com)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://python.org)
[![Bedrock](https://img.shields.io/badge/Amazon_Bedrock-Claude_3-9B59B6?style=for-the-badge&logo=amazonaws&logoColor=white)](https://aws.amazon.com/bedrock)
[![Lambda](https://img.shields.io/badge/AWS_Lambda-Serverless-FF9900?style=for-the-badge&logo=awslambda&logoColor=white)](https://aws.amazon.com/lambda)
[![License](https://img.shields.io/badge/License-MIT-green?style=for-the-badge)](LICENSE)

*ARM EDUCATIONS (OPC) PRIVATE LIMITED — Internship Project*

</div>

---

## 📐 Architecture Diagram

<div align="center">

![AI Voice IVR AWS Architecture](docs/architecture_diagram.png)

</div>

---

## 🗂️ Project Structure

```
ai-voice-ivr-aws/
│
├── 📄 README.md                          ← You are here
├── 📄 Makefile                           ← Developer workflow commands
├── 📄 .env.example                       ← Environment config template
├── 📄 .gitignore
├── 📄 pytest.ini
│
├── 📁 infrastructure/
│   ├── 📁 cloudformation/
│   │   ├── 01-iam-roles.yaml             ← IAM roles & least-privilege policies
│   │   ├── 02-storage.yaml               ← S3 buckets + SQS queues
│   │   ├── 03-dynamodb.yaml              ← DynamoDB tables (sessions, tickets)
│   │   ├── 04-bedrock-kb.yaml            ← Bedrock Knowledge Base (RAG)
│   │   ├── 05-lambda.yaml                ← All 7 Lambda functions
│   │   ├── 06-connect.yaml               ← Amazon Connect instance
│   │   ├── 07-cloudwatch.yaml            ← Dashboards, alarms, metrics
│   │   └── master-stack.yaml             ← Nested master stack
│   └── deploy.sh                         ← One-command deployment script
│
├── 📁 lambda/
│   ├── 📁 layers/shared/python/
│   │   └── ivr_utils.py                  ← Shared utilities layer
│   ├── 📁 bot_orchestrator/
│   │   └── handler.py                    ← Main dialog orchestrator
│   ├── 📁 llm_handler/
│   │   └── handler.py                    ← Bedrock Claude 3 integration
│   ├── 📁 asr_processor/
│   │   └── handler.py                    ← Amazon Transcribe (ASR)
│   ├── 📁 tts_handler/
│   │   └── handler.py                    ← Amazon Polly (TTS)
│   ├── 📁 rag_handler/
│   │   └── handler.py                    ← Bedrock Knowledge Base (RAG)
│   ├── 📁 session_manager/
│   │   └── handler.py                    ← DynamoDB session management
│   └── 📁 integration_service/
│       └── handler.py                    ← Mock banking APIs
│
├── 📁 connect/
│   └── 📁 contact_flows/
│       └── ai_ivr_main_flow.json         ← Amazon Connect contact flow
│
├── 📁 knowledge_base/
│   └── 📁 documents/
│       ├── banking_faq.md                ← Banking FAQs for RAG
│       ├── banking_products.md           ← Products & rates for RAG
│       └── ivr_intents_guide.md          ← Intent recognition guide
│
├── 📁 docs/
│   ├── architecture.md                   ← Well-Architected documentation
│   ├── architecture_diagram.png          ← AWS architecture diagram
│   └── architecture_diagram.py           ← Diagram generator script
│
├── 📁 scripts/
│   ├── invoke_test_call.py               ← Simulate IVR call scenarios
│   ├── sync_knowledge_base.py            ← Upload & trigger KB ingestion
│   └── monitor_calls.py                  ← Live CloudWatch metrics viewer
│
└── 📁 tests/
    ├── conftest.py                        ← pytest fixtures
    ├── requirements-test.txt
    ├── 📁 unit/
    │   ├── test_ivr_utils.py              ← Shared utilities tests
    │   ├── test_llm_handler.py            ← Bedrock Claude tests
    │   ├── test_asr_processor.py          ← Transcribe tests
    │   ├── test_tts_handler.py            ← Polly TTS tests
    │   ├── test_rag_handler.py            ← RAG/KB tests
    │   ├── test_session_manager.py        ← DynamoDB session tests
    │   └── test_integration_service.py    ← Banking API tests
    └── 📁 integration/
        └── test_end_to_end.py             ← Full call flow tests
```

---

## ☁️ AWS Services Used

| Layer | AWS Service | Replaces (Original) | Purpose |
|-------|------------|---------------------|---------|
| **Telephony** | Amazon Connect | FreeSWITCH | SIP/PSTN call handling |
| **ASR** | Amazon Transcribe | OpenAI Whisper | Speech-to-Text + PII redaction |
| **LLM** | Amazon Bedrock (Claude 3) | Ollama / LLaMA3 | Intent classification + response |
| **TTS** | Amazon Polly | Piper TTS | Neural speech synthesis |
| **RAG** | Bedrock Knowledge Base | — | Domain knowledge retrieval |
| **Compute** | AWS Lambda (Python 3.12) | Go Bot Orchestrator | Serverless orchestration |
| **Sessions** | Amazon DynamoDB | In-memory store | Conversation state + TTL |
| **Storage** | Amazon S3 | Local filesystem | Audio files + KB documents |
| **Queue** | Amazon SQS | — | Async processing + DLQ |
| **Observability** | Amazon CloudWatch | Zerolog | Dashboards, alarms, metrics |
| **Security** | AWS IAM | Manual config | Least-privilege roles |
| **IaC** | AWS CloudFormation | Docker Compose | All infrastructure as code |

---

## 🔄 How It Works — Call Flow

```
📱 Caller dials phone number
        │
        ▼
┌───────────────────┐
│  Amazon Connect   │  ← Receives PSTN/SIP call
│  (Contact Flow)   │    Invokes Lambda on each turn
└────────┬──────────┘
         │ Lambda Invoke
         ▼
┌───────────────────────────────────────────────────────┐
│           Bot Orchestrator Lambda (Python)             │
│                                                        │
│  1. GET/CREATE session  →  DynamoDB                   │
│  2. TRANSCRIBE speech   →  Amazon Transcribe (ASR)    │
│  3. RETRIEVE context    →  Bedrock Knowledge Base     │
│  4. CLASSIFY + RESPOND  →  Bedrock Claude 3 (LLM)    │
│  5. EXECUTE action      →  Integration Service        │
│  6. SYNTHESIZE audio    →  Amazon Polly (TTS)         │
│  7. RETURN audio URL    →  Amazon Connect plays it    │
└───────────────────────────────────────────────────────┘
         │
         ▼
📱 Caller hears natural AI response
```

---

## 🧠 Sample Conversation

```
[Call connects]

🤖 BOT : Welcome to AI Banking Assistant. Hello Ravi, I can see
         your account. How may I help you today?

👤 USER: What is my account balance?

🤖 BOT : Your savings account balance is INR 25,000.50.
         Your available balance is INR 24,500.50.
         Is there anything else I can help you with?

👤 USER: I was charged twice for a transaction.

🤖 BOT : I understand you were charged twice. I've created
         ticket TKT-20250705-ABCD1234 for this issue.
         Our team will contact you within 24 hours.
         Is there anything else?

👤 USER: No, thank you. Goodbye.

🤖 BOT : Thank you for calling AI Banking Assistant. Have a great day!

[Call ends]
```

---

## 🚀 Quick Start

### Prerequisites
```bash
# Install tools
aws configure           # AWS credentials
git clone https://github.com/sharmila2719/ai-voice-ivr-aws.git
cd ai-voice-ivr-aws
cp .env.example .env    # Fill in your values
```

### Deploy to AWS
```bash
# Full deployment (all 8 CloudFormation stacks)
cd infrastructure
bash deploy.sh dev us-east-1 your-email@example.com

# Or using Makefile
make deploy ENV=dev REGION=us-east-1
```

### Run Tests
```bash
# Install test dependencies
make install

# Run all 131 tests
make test

# Unit tests only
make test-unit

# With coverage report
make test-coverage
```

### Simulate a Test Call
```bash
python scripts/invoke_test_call.py --env dev --scenario balance_inquiry
python scripts/invoke_test_call.py --env dev --scenario create_ticket
python scripts/invoke_test_call.py --env dev --scenario faq
```

### Monitor Live Calls
```bash
python scripts/monitor_calls.py --env dev --hours 1
make logs FN=bot-orchestrator
make dashboard
```

---

## 📊 Project Stats

| Metric | Value |
|--------|-------|
| Total files | 54 |
| Lines of code | 7,200+ |
| Lambda functions | 7 |
| CloudFormation stacks | 8 |
| Test cases | 131 |
| AWS services | 12 |

---

## 🔒 AWS Well-Architected Framework

### ✅ Security
- Each Lambda has its own **least-privilege IAM role**
- All data encrypted at rest (DynamoDB SSE, S3 KMS, SQS KMS)
- All data encrypted in transit (TLS enforced via S3 bucket policy)
- Amazon Transcribe **PII redaction** enabled on all jobs
- No secrets in code — all via environment variables

### ✅ Reliability
- Fully **serverless** — no single point of failure
- DynamoDB **Point-in-Time Recovery** on all tables
- SQS **Dead-Letter Queue** captures failed events
- **Retry logic** with exponential backoff on all AWS calls
- **Graceful degradation** — orchestrator always returns safe response

### ✅ Performance
- Lambda scales to **1000 concurrent** executions automatically
- **TTS audio caching** in S3 by content hash (avoids repeat Polly calls)
- **Hybrid search** (semantic + keyword) on Bedrock Knowledge Base
- Only **last 6 conversation turns** sent to LLM (minimises tokens)

### ✅ Cost Optimization
- **Zero cost when idle** — pure serverless
- Reserved Lambda concurrency **prevents runaway costs**
- S3 **lifecycle rules** delete audio after 30 days
- DynamoDB **TTL** auto-expires sessions — no manual cleanup

### ✅ Operational Excellence
- All infrastructure defined in **CloudFormation** (IaC)
- **Structured JSON logging** with consistent fields
- **CloudWatch dashboard** with business + technical metrics
- **Makefile** for one-command build, test, deploy, observe

---

## 📁 Key Files Reference

| File | Description |
|------|-------------|
| `lambda/bot_orchestrator/handler.py` | Main IVR dialog engine — coordinates all services |
| `lambda/llm_handler/handler.py` | Bedrock Claude 3 — intent + response + entities |
| `lambda/rag_handler/handler.py` | Bedrock KB — hybrid semantic + keyword retrieval |
| `lambda/asr_processor/handler.py` | Transcribe — speech-to-text with PII redaction |
| `lambda/tts_handler/handler.py` | Polly — neural TTS with SSML + S3 caching |
| `lambda/session_manager/handler.py` | DynamoDB — session CRUD with TTL |
| `lambda/integration_service/handler.py` | Mock banking APIs — balance, tickets |
| `lambda/layers/shared/python/ivr_utils.py` | Shared models, helpers, retry decorator |
| `infrastructure/cloudformation/01-iam-roles.yaml` | All IAM roles — least privilege |
| `infrastructure/cloudformation/master-stack.yaml` | Nested stack — deploys everything |
| `connect/contact_flows/ai_ivr_main_flow.json` | Amazon Connect contact flow |
| `docs/architecture_diagram.png` | AWS architecture diagram |

---

## 🧪 Use Cases Supported

| Industry | Use Cases |
|----------|-----------|
| 🏦 **Banking** | Balance inquiry, transaction history, card blocking, ticket creation |
| 🏥 **Healthcare** | Appointment scheduling, prescription refills, lab results |
| 📡 **Telecom** | Bill payments, plan changes, service requests |
| 🛒 **E-commerce** | Order tracking, returns, product information |

---

## 📜 License

MIT License — see [LICENSE](LICENSE) for details.

---

<div align="center">

**Built with ❤️ by ARM EDUCATIONS (OPC) PRIVATE LIMITED**

[🌐 GitHub](https://github.com/sharmila2719/ai-voice-ivr-aws) &nbsp;|&nbsp;
[📐 Architecture](docs/architecture.md) &nbsp;|&nbsp;
[🚀 Deploy Guide](infrastructure/deploy.sh)

</div>
