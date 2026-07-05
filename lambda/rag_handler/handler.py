"""
RAG Handler Lambda
Performs Retrieval-Augmented Generation using Amazon Bedrock Knowledge Base.
Retrieves relevant context from the knowledge base before sending to Claude.
"""
import json
import os
import time
from typing import Any, Dict, List, Optional

import boto3
from botocore.exceptions import ClientError

from ivr_utils import get_logger, success_response, error_response, MetricsPublisher

logger = get_logger(__name__)
ENVIRONMENT = os.environ.get("ENVIRONMENT", "dev")
PROJECT_NAME = os.environ.get("PROJECT_NAME", "ai-voice-ivr")
KNOWLEDGE_BASE_ID = os.environ.get("KNOWLEDGE_BASE_ID", "")
CLAUDE_MODEL_ARN = os.environ.get(
    "CLAUDE_MODEL_ARN",
    "arn:aws:bedrock:us-east-1::foundation-model/anthropic.claude-3-sonnet-20240229-v1:0"
)
MAX_RESULTS = int(os.environ.get("MAX_RAG_RESULTS", "5"))

bedrock_agent_runtime = boto3.client("bedrock-agent-runtime")
metrics = MetricsPublisher(PROJECT_NAME, ENVIRONMENT)


# ─────────────────────────────────────────────
# Lambda Entry Point
# ─────────────────────────────────────────────
def lambda_handler(event: Dict, context: Any) -> Dict:
    """
    Performs RAG retrieval from Bedrock Knowledge Base.

    Event format:
    {
        "operation": "RETRIEVE | RETRIEVE_AND_GENERATE",
        "query": "What are the banking hours?",
        "session_id": "...",
        "conversation_history": [...],   # for RETRIEVE_AND_GENERATE
        "system_prompt": "..."           # optional override
    }
    """
    operation = event.get("operation", "RETRIEVE")
    logger.info("RAGHandler operation=%s session_id=%s",
                operation, event.get("session_id", "N/A"))

    start_time = time.time()
    try:
        if operation == "RETRIEVE":
            result = retrieve_documents(event)
        elif operation == "RETRIEVE_AND_GENERATE":
            result = retrieve_and_generate(event)
        else:
            return error_response(f"Unknown operation: {operation}", 400, "INVALID_OPERATION")

        latency_ms = (time.time() - start_time) * 1000
        metrics.record_latency("RAGRetrieval", latency_ms)
        return result

    except ClientError as exc:
        logger.error("AWS error in RAGHandler: %s", exc)
        return error_response(str(exc), 500, "AWS_ERROR")
    except Exception as exc:
        logger.error("Unexpected error in RAGHandler: %s", exc, exc_info=True)
        return error_response("Internal RAG error", 500, "INTERNAL_ERROR")


# ─────────────────────────────────────────────
# RAG Operations
# ─────────────────────────────────────────────
def retrieve_documents(event: Dict) -> Dict:
    """
    Retrieves relevant document chunks from the Knowledge Base.
    Returns scored passages without LLM generation.
    """
    query = event.get("query", "")
    if not query:
        return error_response("Query is required", 400, "MISSING_QUERY")

    response = bedrock_agent_runtime.retrieve(
        knowledgeBaseId=KNOWLEDGE_BASE_ID,
        retrievalQuery={"text": query},
        retrievalConfiguration={
            "vectorSearchConfiguration": {
                "numberOfResults": MAX_RESULTS,
                "overrideSearchType": "HYBRID"  # combines semantic + keyword
            }
        }
    )

    results = []
    for item in response.get("retrievalResults", []):
        results.append({
            "content": item["content"]["text"],
            "score": item.get("score", 0.0),
            "source": item.get("location", {}).get("s3Location", {}).get("uri", ""),
            "metadata": item.get("metadata", {})
        })

    logger.info("RAG_RETRIEVE query_len=%d results=%d", len(query), len(results))
    return success_response({
        "query": query,
        "results": results,
        "total_results": len(results)
    })


def retrieve_and_generate(event: Dict) -> Dict:
    """
    Combines RAG retrieval with Bedrock Claude generation.
    Produces a grounded response with citations.
    """
    query = event.get("query", "")
    session_id = event.get("session_id", "")

    if not query:
        return error_response("Query is required", 400, "MISSING_QUERY")

    system_prompt = event.get("system_prompt", _default_system_prompt())
    conversation_history = event.get("conversation_history", [])

    # Build the RetrieveAndGenerate request
    request_params = {
        "input": {"text": query},
        "retrieveAndGenerateConfiguration": {
            "type": "KNOWLEDGE_BASE",
            "knowledgeBaseConfiguration": {
                "knowledgeBaseId": KNOWLEDGE_BASE_ID,
                "modelArn": CLAUDE_MODEL_ARN,
                "retrievalConfiguration": {
                    "vectorSearchConfiguration": {
                        "numberOfResults": MAX_RESULTS,
                        "overrideSearchType": "HYBRID"
                    }
                },
                "generationConfiguration": {
                    "promptTemplate": {
                        "textPromptTemplate": _build_rag_prompt(system_prompt)
                    },
                    "inferenceConfig": {
                        "textInferenceConfig": {
                            "temperature": 0.1,
                            "topP": 0.9,
                            "maxTokens": 512
                        }
                    }
                }
            }
        }
    }

    # Maintain session state for multi-turn RAG
    if session_id:
        request_params["sessionId"] = session_id

    response = bedrock_agent_runtime.retrieve_and_generate(**request_params)

    output_text = response.get("output", {}).get("text", "")
    citations = _extract_citations(response)

    metrics.put_metric("RAGGenerations", 1)
    logger.info("RAG_GENERATE session_id=%s response_len=%d citations=%d",
                session_id, len(output_text), len(citations))

    return success_response({
        "response": output_text,
        "citations": citations,
        "session_id": response.get("sessionId", session_id)
    })


def get_contextual_docs(query: str, max_results: int = 3) -> str:
    """
    Helper used by LLM handler to get context as a formatted string.
    Returns document passages as a single context block.
    """
    try:
        response = bedrock_agent_runtime.retrieve(
            knowledgeBaseId=KNOWLEDGE_BASE_ID,
            retrievalQuery={"text": query},
            retrievalConfiguration={
                "vectorSearchConfiguration": {
                    "numberOfResults": max_results,
                    "overrideSearchType": "HYBRID"
                }
            }
        )
        passages = []
        for item in response.get("retrievalResults", []):
            score = item.get("score", 0)
            if score > 0.4:  # Only high-relevance passages
                passages.append(item["content"]["text"])
        return "\n\n".join(passages)
    except Exception as exc:
        logger.warning("RAG retrieval failed, proceeding without context: %s", exc)
        return ""


# ─────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────
def _default_system_prompt() -> str:
    return (
        "You are a helpful AI banking assistant for IVR calls. "
        "Use the provided context to answer questions accurately and briefly. "
        "Responses should be clear and suitable for text-to-speech. "
        "If the answer is not in the context, say so honestly."
    )


def _build_rag_prompt(system_prompt: str) -> str:
    return (
        f"{system_prompt}\n\n"
        "Use the following context to answer the question:\n"
        "$search_results$\n\n"
        "Question: $query$\n\n"
        "Answer concisely in 1-3 sentences suitable for voice response:"
    )


def _extract_citations(response: Dict) -> List[Dict]:
    """Extracts citation references from the RAG response."""
    citations = []
    for citation in response.get("citations", []):
        for ref in citation.get("retrievedReferences", []):
            citations.append({
                "content": ref.get("content", {}).get("text", "")[:200],
                "source": ref.get("location", {}).get("s3Location", {}).get("uri", "")
            })
    return citations
