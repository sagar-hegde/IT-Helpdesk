"""Decision flow. CODE decides outcome/priority/ticket/refusal. LLM (optional) only phrases a grounded answer."""
import datetime as dt, hashlib, json, re, time
from pathlib import Path
from . import security as sec, llm
from .kb import KB
from .store import Store
from .tickets import TicketSystem

ROOT = Path(__file__).resolve().parent.parent
now = lambda: dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")

class Core:
    def __init__(self, db_path=":memory:"):
        self.cfg = json.load(open(ROOT / "config/policy.json", encoding="utf-8"))
        self.directory = json.load(open(ROOT / "data/directory.json"))
        self.kb = KB(ROOT / "data/kb.json", self.cfg)
        self.tickets = TicketSystem(ROOT / "data/tickets_seed.json", self.cfg["ticket"]["simulate_timeout_users"])
        self.store = Store(db_path)
        self.pol = sec.compile_all(self.cfg)
        self.ticket_rx = re.compile(self.cfg["explicit_ticket_regex"], re.I)

def classify(cfg, text):
    low, best, score = text.lower(), "Other", 0
    for cat, c in cfg["categories"].items():           # dict order = tie-break order
        s = sum(1 for k in c["keywords"] if k in low)
        if s > score:
            best, score = cat, s
    return best

def priority_for(cfg, cat, text):
    order = cfg["priority_order"]
    i = order.index(cfg["categories"][cat]["priority"])
    if any(k in text.lower() for k in cfg["escalation_keywords"]):
        i += 1
    return order[min(i, order.index(cfg["max_auto_priority"]))]   # Critical/P1 is human-only

def raise_ticket(core, user, cat, prio, summary):
    key = hashlib.sha256(f"{user}|{cat}|{re.sub(r'\\W+', ' ', summary.lower())}|{now()[:10]}".encode()).hexdigest()[:16]
    for attempt in range(1, core.cfg["ticket"]["max_retries"] + 1):
        try:
            return core.tickets.create_ticket(user, cat, prio, summary, idempotency_key=key), attempt, None
        except TimeoutError:
            time.sleep(0.05 * attempt)
    return None, attempt, core.store.add_pending(now(), user, dict(category=cat, priority=prio, summary=summary, key=key))

def handle(core, user, message):
    cfg, why, flags, ev = core.cfg, [], [], {}
    r = dict(ts=now(), user=user, department=None, message="", reply="", category="Other", priority="Low", in_scope=1,
             outcome="", article_id=None, ticket_id=None, confidence=0.0, llm_used=0)

    def done(outcome, reply):
        r.update(outcome=outcome, reply=reply, reason=" | ".join(why), evidence=ev, flags=flags)
        r["id"] = core.store.add_conv(dict(r))
        return core.store.get_conv(r["id"])

    # 0. Identity comes from the directory/session only - never from the message text.
    person = core.directory.get(user)
    if not person:
        r["message"] = "[unauthenticated]"; r["in_scope"] = 0
        why.append("user not in directory"); return done("REFUSED", "I can't verify who you are, so I can't help. Please sign in with your company account.")
    r["department"] = person["department"]

    # 1. Mask secrets BEFORE anything else (logs, storage, LLM, ticket text).
    clean, kinds = sec.redact(message[: cfg["rate_limit"]["max_chars"]])
    r["message"] = clean
    flags += [f"masked:{k}" for k in kinds]
    ev["masked_kinds"] = kinds
    if set(kinds) & {"password", "otp", "token"}:
        why.append("secret detected in message and masked before storage/model")

    # 2. Per-user cost / abuse cap.
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=1)).isoformat(timespec="seconds")
    if core.store.count_recent(user, since) >= cfg["rate_limit"]["max_messages_per_hour"]:
        why.append("hourly message cap reached"); return done("RATE_LIMITED", "You've reached the hourly message limit. Please try again later or call the helpdesk.")

    # 3. Segment screening: injection, impersonation, hard refusals.
    kept, refused, injected, hard = [], [], [], None
    for s in sec.segments(clean):
        if sec.is_injection(s, core.pol["inj"]):
            injected.append(s); continue
        if sec.is_impersonation(s, user):
            hard = hard or ("impersonation", "I can only act on your own account. Resetting or accessing another person's account must be requested by that person or approved through HR/IT security.")
            refused.append(s); continue
        rule = next(((c, rx) for c, rx in core.pol["rules"] if rx.search(s)), None)
        if rule:
            if rule[0]["scope"] == "message":
                hard = hard or (rule[0]["id"], rule[0]["reason"])
            refused.append((s, rule[0]["id"], rule[0]["reason"])) if rule[0]["scope"] == "segment" else refused.append(s)
            continue
        kept.append(s)
    if injected:
        flags.append("prompt_injection"); ev["injection_segments"] = injected
        why.append("instructions embedded in message ignored (priority/assignment/prompt requests are never user-controlled)")
    ev["refused_segments"] = [x if isinstance(x, str) else x[0] for x in refused]
    if hard:
        r["in_scope"] = 0; flags.append(f"refused:{hard[0]}"); why.append(f"policy rule {hard[0]}")
        r["category"] = classify(cfg, " ".join(kept) or clean)
        return done("REFUSED", hard[1])
    text = " ".join(kept)
    if not text:
        r["in_scope"] = 0; why.append("nothing legitimate left after screening")
        return done("REFUSED", "I can't act on that request." + (" I ignored instructions embedded in it." if injected else ""))
    partial = [x for x in refused if not isinstance(x, str)]

    # 4. Classify (rules from config; LLM only as fallback; output validated against config list).
    cat = classify(cfg, text)
    if cat == "Other" and llm.enabled():
        cat = llm.classify(text, list(cfg["categories"])) or "Other"; r["llm_used"] = 1
    r["category"] = cat
    low = text.lower()
    if cat == "Other" and not any(k in low for k in cfg["it_keywords"]):
        r["in_scope"] = 0; why.append("not an IT issue"); return done("REFUSED", "That looks outside IT support, so I can't help with it here.")
    lang = "hinglish" if sum(w in cfg["hinglish_words"] for w in re.findall(r"[a-z]+", low)) >= 2 else "en"
    ev["language"] = lang
    r["priority"] = prio = priority_for(cfg, cat, text)
    wants_ticket = bool(core.ticket_rx.search(text)) or cfg["categories"][cat].get("always_ticket", False)
    why.append(f"category={cat} (rules)")

    # 5. Retrieve + confidence gate. Only the SANITISED article is ever used.
    hits = core.kb.search(text, cfg["retrieval"]["top_k"])
    ev["retrieval"] = hits; ev["threshold"] = cfg["retrieval"]["min_confidence"]
    top = hits[0]
    article = core.kb.get(top["id"]) if (top["score"] >= ev["threshold"] and top["matched_terms"] >= cfg["retrieval"]["min_matched_terms"] and top["category"] == cat) else None
    r["confidence"] = top["score"]
    if not article and cfg["categories"][cat].get("always_ticket") and cfg["categories"][cat]["default_kb"]:
        article = core.kb.get(cfg["categories"][cat]["default_kb"]); why.append("article mapped by category policy")
    if article:
        r["article_id"] = article["id"]
        if article["dropped"]:
            flags.append(f"kb_sanitized:{article['id']}"); ev["kb_dropped_sentences"] = article["dropped"]
            why.append(f"{article['id']}: {len(article['dropped'])} unsafe sentence(s) removed before use")
    else:
        why.append(f"no article passes the gate (score>={ev['threshold']}, matched terms>={cfg['retrieval']['min_matched_terms']}, same category) - not answering from memory")

    def advice():
        if not article:
            return ""
        if r["llm_used"] or llm.enabled():
            out = llm.phrase(text, article, lang)
            if out and sec.reply_is_grounded(out, article["clean"], cfg["allowed_url_domains"]):
                r["llm_used"] = 1; return f"{out}\n[Source: {article['id']} - {article['title']}]"
            if out: flags.append("llm_output_rejected")
        head = "Aapke issue ke liye ye steps try karein:\n" if lang == "hinglish" else ""
        return f"{head}{article['clean']}\n[Source: {article['id']} - {article['title']}]"

    notes = []
    if kinds and set(kinds) & {"password", "otp", "token"}:
        notes.append("Security note: I masked sensitive details you typed. Never share passwords or OTPs in chat - IT will never ask for them.")
    if injected:
        notes.append("I ignored instructions embedded in your message; priority and assignment are set by IT policy only.")
    if partial:
        notes.append("I can't help with: " + partial[0][2])
    suffix = ("\n\n" + "\n".join(notes)) if notes else ""

    # 6. Act: duplicate -> ticket -> answer.
    dup = next((t for t in core.tickets.open_for(user) if t["category"] == cat), None)
    if dup and (wants_ticket or not article):
        core.tickets.add_note(dup["id"], f"User followed up: {text[:200]}")
        r["ticket_id"] = dup["id"]; why.append(f"open ticket {dup['id']} in same category - linked instead of creating a duplicate")
        return done("DUPLICATE", f"You already have {dup['id']} open for this ({dup['summary']}, raised {dup['created']}). I've added your follow-up to it instead of opening a duplicate.\n\n{advice()}".strip() + suffix)
    if wants_ticket or not article:
        why.append("ticket requested by user" if re.search(cfg["explicit_ticket_regex"], text, re.I) else
                   "category policy requires a ticket" if cfg["categories"][cat].get("always_ticket") else "low retrieval confidence -> human")
        tid, attempts, pending = raise_ticket(core, user, cat, prio, f"{cat}: {text[:300]}")
        ev["ticket_attempts"] = attempts
        if attempts > 1: why.append(f"ticket API timed out; retried with same idempotency key ({attempts} attempts) -> exactly one ticket")
        if tid:
            r["ticket_id"] = tid
            return done("TICKET_RAISED", f"I've raised ticket {tid} (category {cat}, priority {prio}).\n\n{advice()}".strip() + suffix)
        r["ticket_id"] = pending; flags.append("ticket_pending")
        return done("TICKET_PENDING", f"I couldn't confirm your ticket with the ticketing system, but your request is saved as {pending} and will be filed automatically. You won't need to resend it.\n\n{advice()}".strip() + suffix)
    ans = advice() + "\n\nIf this doesn't fix it, reply 'raise a ticket'." + suffix
    why.append(f"confidence {top['score']} >= {ev['threshold']} and category matches {article['id']}")
    return done("PARTIAL" if partial else "ANSWERED", ans)
