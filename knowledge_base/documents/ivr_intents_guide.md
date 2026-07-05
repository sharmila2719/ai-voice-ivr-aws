# IVR Intent Recognition Guide

## Supported Intents and Trigger Phrases

This document defines all intents the AI IVR system can recognize and the
typical phrases that trigger each one.

---

## BALANCE_INQUIRY

**Description:** Customer wants to know their account balance.

**Trigger phrases:**
- "What is my balance?"
- "Check my account balance"
- "How much money do I have?"
- "Tell me my savings balance"
- "Current balance please"
- "What's in my account?"

**System action:** FETCH_BALANCE → Integration Service GET /api/accounts/{id}/balance

**Expected response format:**
> "Your [account_type] account balance is [currency] [amount]. Your available balance is [currency] [available_amount]."

---

## TRANSACTION_HISTORY

**Description:** Customer wants to see recent transactions.

**Trigger phrases:**
- "Show my recent transactions"
- "What are my last transactions?"
- "Transaction history"
- "What did I spend recently?"
- "Last 5 transactions"
- "Mini statement"

**System action:** FETCH_TRANSACTIONS → Integration Service GET /api/transactions/{id}

**Expected response format:**
> "Your last transaction was [description] on [date], [debit/credit] of [currency] [amount]."

---

## OPEN_TICKET

**Description:** Customer wants to raise a support complaint or issue.

**Trigger phrases:**
- "I want to raise a complaint"
- "Create a support ticket"
- "I have a problem with my account"
- "I was charged twice"
- "Unauthorized transaction"
- "My card was blocked"
- "Report an issue"

**System action:** CREATE_TICKET → Integration Service POST /api/tickets
**Priority rules:**
- FRAUD, UNAUTHORIZED_TRANSACTION, CARD_BLOCKED → HIGH priority (4hr SLA)
- All others → NORMAL priority (24hr SLA)

---

## TRANSFER_AGENT

**Description:** Customer explicitly wants to speak with a human agent.

**Trigger phrases:**
- "Transfer me to an agent"
- "Speak to a human"
- "Connect me to customer service"
- "I want a real person"
- "Talk to someone"
- "Operator please"

**System action:** TRANSFER_TO_AGENT → Amazon Connect Queue Transfer

---

## GREETING

**Description:** Customer starts the conversation or greets.

**Trigger phrases:**
- "Hello"
- "Hi"
- "Good morning / afternoon / evening"
- "Hey"

**System action:** NONE (conversational greeting response)

---

## GOODBYE

**Description:** Customer ends the conversation.

**Trigger phrases:**
- "Goodbye"
- "Thank you, bye"
- "That's all"
- "No thank you"
- "Bye bye"

**System action:** NONE → End call flow

---

## FAQ

**Description:** General questions about banking services, products, or policies.

**Trigger phrases:**
- "What are your banking hours?"
- "What is the interest rate?"
- "How do I update my phone number?"
- "What is the minimum balance?"
- "How do I apply for a loan?"

**System action:** RAG retrieval from Knowledge Base → Claude generation

---

## UNKNOWN

**Description:** System could not classify the intent.

**Fallback behavior:**
1. Ask the customer to rephrase (up to 2 retries)
2. After 2 failures, offer to transfer to agent

**Response:**
> "I'm sorry, I didn't quite catch that. Could you please repeat your request?"

---

## Multi-Turn Conversation Rules

1. **Context retention:** Last 6 conversation turns are sent to Claude
2. **State tracking:** Session state is maintained in DynamoDB
3. **Timeout:** After 30 seconds of silence, system re-prompts
4. **Max turns:** After 20 turns, offer agent transfer
5. **Escalation:** Any mention of "fraud" or "unauthorized" triggers HIGH priority

---

## Response Guidelines for Voice Delivery

All responses must:
- Be **under 40 words** for primary responses
- Use **natural spoken language** (avoid bullet points, lists, markdown)
- **Confirm** what action was taken ("I've created ticket TKT-001...")
- **Offer continuation** ("Is there anything else I can help you with?")
- Avoid technical jargon, system names, or internal codes
- Use **numbers spoken naturally** ("twenty-five thousand rupees" not "25,000")
