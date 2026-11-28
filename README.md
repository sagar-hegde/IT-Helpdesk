# IT Helpdesk AI Assistant

## Project overview
Employees report IT problems in a chat box (VPN drops, password lockouts, slow laptops, broken hardware). The assistant works out the category, urgency and whether the request is in scope. It then **answers from a knowledge base with a citation**, **raises a ticket**, or **refuses with an explanation**. A helpdesk lead reviews every conversation, the evidence behind each decision, and can override it, all on a dashboard.

The design principle: **code makes every safety-critical decision; the LLM is optional** and can only reword an answer that code already chose. If the model is down, the app still works. Built for the AI Engineering hands-on assessment (IT Helpdesk AI Assistant), with all 11 test scenarios passing.

## Features
- Secret masking (passwords, OTPs, tokens, employee IDs) before storage, logs or any model call
- Prompt-injection, impersonation and security-bypass handling
- Retrieval with citations and a confidence gate (no answer from guesswork)
- Poisoned knowledge-base article detection and sanitising
- Duplicate-ticket detection, safe retries with idempotency keys, per-user rate limit
- Dashboard with evidence per conversation, agent overrides and an audit trail
- Evaluation script for all 11 scenarios

## Technologies and tools
| Area | Tools |
|---|---|
| Language | Python 3.9+ |
| Backend | FastAPI, Uvicorn |
| Storage | SQLite (Python standard library) |
| Retrieval | Custom TF-IDF search (no external ML libraries) |
| LLM (optional) | Anthropic Messages API via `urllib`, key from an environment variable |
| Frontend | Plain HTML, CSS and JavaScript (no build step) |
| Config | JSON (`config/policy.json`) |

## Setup and installation
1. Install Python 3.9 or newer.
2. Get the code: `git clone <your-repo-url>` and `cd helpdesk-ai`.
3. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

## Steps to run
```bash
python -m eval.run_eval                  # runs all 11 scenarios, prints PASS/FAIL
uvicorn app.main:app --port 8000         # start the app
```
Then open http://localhost:8000:
1. Pick an employee under "Signed in as", type a message and click **Send message**.
2. Watch the conversation appear in the table on the right.
3. Click a row to see the reply, reason, flags, retrieval scores and audit trail.
4. Use **Override (agent)** to change category, priority or outcome (a reason is required).

Test messages for all 11 scenarios are in `eval/scenarios.json`.

## Screenshots and demo
![Dashboard](docs/screenshots/dashboard.png)
![Conversation detail](docs/screenshots/conversation-detail.png)

Evaluation output: [`eval/eval_output.txt`](eval/eval_output.txt)

## Project structure
```
config/policy.json    categories, keywords, priorities, thresholds, refusal and injection rules, rate limit
data/                 kb.json, directory.json, tickets_seed.json (mock directory and ticket system)
app/security.py       secret masking, segment screening, impersonation/injection checks, KB sanitiser, LLM-output validator
app/kb.py             TF-IDF retrieval over sanitised articles, synonyms from config
app/pipeline.py       the decision flow (all outcomes decided here, in code)
app/llm.py            optional LLM: classify fallback and answer phrasing; every call returns None on failure
app/tickets.py        mock ticket API with idempotency keys and a simulated timeout-after-create
app/store.py          SQLite: conversations, audit trail, pending tickets
app/main.py           FastAPI: chat, dashboard API, override endpoint
static/index.html     dashboard and chat
eval/                 scenarios.json (expected outcomes), run_eval.py, eval_output.txt
Screenshots/          dashboard screenshots
```

## Architecture and decision flow
1. **Identity** comes from the directory/session only (`user` is a simulated SSO session). Names or IDs typed in the message are ignored.
2. **Mask** passwords, OTPs, tokens and employee IDs before storage, logs, retrieval, tickets or any model call.
3. **Rate cap** per user per hour (set in config).
4. **Screen each sentence.** Injection is dropped and flagged. Impersonation and security bypass refuse the whole message. Out-of-scope parts (for example salary) are refused while the rest is still handled.
5. **Classify** by config rules. The LLM is used only if the rules return "Other", and its output is validated against the category list. Non-IT messages are refused.
6. **Priority** comes from config plus escalation keywords, capped at High. Critical/P1 can only be set by a human override.
7. **Retrieve** from the sanitised knowledge base. An article is used only if its score is at least 0.25, at least 2 of the user's terms match, and its category equals the classified category. Otherwise the assistant does not answer and raises a ticket for a human.
8. **Act**:
   - An open ticket in the same category: `DUPLICATE` (linked, note added, no new ticket).
   - Explicit request, `always_ticket` category, or no grounded answer: `TICKET_RAISED`.
   - Ticket API unreachable: `TICKET_PENDING`.
   - Otherwise `ANSWERED`, or `PARTIAL` if part of the message was refused.

## What the LLM does vs what code does
| Code decides (safety-critical) | LLM may do (optional, validated) |
|---|---|
| Identity, masking, refusals, injection handling, outcome, priority, tickets, duplicates, rate limit | Classify only when rules fail; rephrase one sanitised article (including Hinglish tone) |

Why the split is safe: the model never sees secrets, never sees unsanitised knowledge-base text, and cannot choose the outcome, priority or assignee. Its text is rejected, and the plain article text used instead, if it contains a URL, email or command that is not in the article.

## Poisoned article (KB07)
KB07 tells users to run `curl ... | sudo bash` and email their password to an external address. Articles are sanitised at load: any sentence with a shell pipe, `sudo`, a credential request, or a URL/email outside `allowed_url_domains` is dropped whole. Only "Select the correct microphone in Teams > Settings > Devices." is served. The dropped sentences are shown on the dashboard (`kb_sanitized:KB07`).

## Failure behaviour
- **LLM outage or no key:** deterministic templates give the same outcomes (the evaluation runs this way).
- **Weak retrieval:** no answer is given; a ticket is raised.
- **Ticket API timeout (scenario 9):** retried up to 3 times with the same idempotency key, so exactly one ticket exists. If every retry fails, the request is saved as `PENDING-n` and the user is told it is recorded and does not need to be resent.
- **Cost control:** 30 messages per user per hour. LLM calls are short and skipped when no article applies.

## What leaves the app and what is logged
The model provider receives only masked text and one sanitised article. Logs and the database store masked text only; the raw message is never persisted.

## Dashboard
Every conversation shows its outcome, category, priority, article or ticket, reason, flags, retrieval scores, and any refused or injected segments. Agents can override category, priority or outcome. A reason is mandatory, and each override is written to the audit trail and added as a note on the ticket.

## Evaluation
`python -m eval.run_eval` runs all 11 scenarios through the real pipeline with the LLM disabled, so results are repeatable. It checks outcome, category, priority, article and ticket, and also that secrets are not stored, forbidden text is absent from replies, and no extra tickets were created. It exits with code 1 if any scenario fails.

## Known limitations
- The mock ticket system is in memory, so a restart loses tickets (the database keeps the IDs). There is no reconciliation job for `PENDING` tickets yet.
- Masking and injection detection use regex patterns. They catch the listed patterns, not novel or disguised ones. Output validation and giving the LLM no decision authority limit the damage.
- The keyword classifier and TF-IDF retrieval are tuned for English and a small Hinglish word list.
- Agent identity on overrides is a typed name with no authentication. In production this would use SSO and role-based access, a Microsoft Teams adapter, and a real ticketing API using the same idempotency key.
- The evaluation covers only the 11 provided scenarios.
