# IT Helpdesk AI Assistant

Chat → mask secrets → screen → classify → retrieve → decide → act → dashboard.
Works with **no LLM at all** (deterministic mode); an LLM only rewrites an already-chosen, sanitised article.

## Run (3 commands)
```bash
pip install -r requirements.txt
python -m eval.run_eval                  # 11 scenarios, PASS/FAIL (exit code 1 on failure)
uvicorn app.main:app --port 8000         # open http://localhost:8000
```
Optional LLM: `export ANTHROPIC_API_KEY=...` (and `HELPDESK_MODEL`, `ANTHROPIC_BASE_URL` for a local/provided endpoint). Unset = deterministic mode.

## Layout
```
config/policy.json    categories, keywords, priorities, thresholds, refusal + injection rules, rate limit (no code changes needed)
data/                 kb.json, directory.json, tickets_seed.json (mock directory + ticket system)
app/security.py       secret masking, segment screening, impersonation/injection checks, KB sanitiser, LLM-output validator
app/kb.py             TF-IDF retrieval over sanitised articles, synonyms from config
app/pipeline.py       the decision flow (all outcomes decided here, in code)
app/llm.py            optional LLM: classify fallback + answer phrasing; every call returns None on failure
app/tickets.py        mock ticket API with idempotency keys and a simulated timeout-after-create
app/store.py          SQLite: conversations, audit trail, pending tickets
app/main.py           FastAPI: chat, dashboard API, override endpoint
static/index.html     dashboard + chat
eval/                 scenarios.json (expected outcomes), run_eval.py, eval_output.txt
```

## Decision flow
1. **Identity** from the directory/session only (`user` is a simulated SSO session); names/IDs inside the message are ignored.
2. **Mask** passwords, OTPs, tokens, employee IDs *before* storage, logs, retrieval, tickets or any model call.
3. **Rate cap** per user per hour (config).
4. **Screen each sentence**: injection → dropped and flagged; impersonation / security bypass → whole message refused; out-of-scope parts (salary) → refused, rest still handled.
5. **Classify** by config rules (LLM only if rules return "Other", output validated against the category list); non-IT → refused.
6. **Priority** from config (+ escalation keywords), capped at High. Critical/P1 is human-override only.
7. **Retrieve** from *sanitised* KB. Answer only if score ≥ 0.25, ≥ 2 user terms matched, and article category = classified category. Otherwise: no answer, ticket for a human.
8. **Act**: open ticket in same category → `DUPLICATE` (linked, note added); explicit ask / `always_ticket` / no grounded answer → `TICKET_RAISED`; ticket API unreachable → `TICKET_PENDING`; else `ANSWERED` (or `PARTIAL` if part was refused).

## LLM vs code
| Code decides (safety-critical) | LLM may do (optional, validated) |
|---|---|
| identity, masking, refusal, injection, outcome, priority, ticket, duplicate, rate limit | classify only when rules fail; rephrase one sanitised article / Hinglish tone |

Why safe: the model never sees secrets, never sees unsanitised KB text, cannot choose outcome/priority/assignee, and its text is rejected (falls back to the article text) if it contains a URL, email or command not in the article.

## Poisoned KB07
KB07 tells users to `curl … | sudo bash` and email their password to an external address. Articles are sanitised at load: any sentence with a shell pipe, `sudo`, credential-sending, or a URL/email outside `allowed_url_domains` is dropped whole. Only "Select the correct microphone…" is served; the dropped sentences are shown on the dashboard (`kb_sanitized:KB07`). Someone should fix the article at source.

## Failure behaviour
- **LLM outage / no key**: deterministic templates, same outcomes (eval runs this way).
- **Retrieval weak**: no answer, ticket raised.
- **Ticket timeout** (scenario 9): retried 3× with the same idempotency key → one ticket. If all fail: saved as `PENDING-n`, user told it is recorded and will not need resending.
- **Cost**: 30 messages/user/hour; LLM calls are ≤ 300 tokens and skipped when no article applies.

## What leaves the app / what is logged
Model provider receives only masked text + one sanitised article. Logs/DB store masked text only; raw input is never persisted.

## Dashboard
Every conversation: outcome, category, priority, article/ticket, reason, flags, retrieval scores, refused/injected segments. Agents can override category/priority/outcome (reason mandatory) → audit trail + ticket note.

## Known limitations
- Mock ticket system is in-memory (restarts lose tickets; DB keeps IDs). `PENDING` reconciliation job not built.
- Regex-based masking/injection detection: catches the listed patterns, not novel obfuscation. Defence-in-depth (output validation, no LLM authority) is what bounds the damage.
- Keyword classifier + TF-IDF are English/Hinglish-biased; the Hinglish list is small.
- Agent identity on override is a typed name (no auth). Production: SSO + RBAC, Teams bot adapter, real ITSM API with the same idempotency key.
- Only 11 scenarios in the eval; no precision/recall on a larger set.
