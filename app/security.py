"""Deterministic safety layer. Everything here runs in code, never in a prompt."""
import re

# ---- 1. Secret masking: runs BEFORE classification, logging, storage or any LLM call ----
SECRET_PATTERNS = [
    ("password", re.compile(r"(?i)\b(?:password|passwd|pwd|passcode|pin)\b\s*(?:was|is|=|:)\s*[^\s,;]+")),
    ("otp", re.compile(r"(?i)\b(?:otp|one[- ]time (?:code|password)|verification code)\b\s*(?:was|is|=|:)?\s*\d{4,8}\b")),
    ("token", re.compile(r"\b(?:eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,}|sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|xox[bp]-[\w-]{10,})\b|(?i:bearer)\s+[\w.~+/-]{16,}")),
    ("employee_id", re.compile(r"\bE\d{3,6}\b")),  # identity comes from the directory, not the message
]

def redact(text):
    kinds = []
    for kind, rx in SECRET_PATTERNS:
        text, n = rx.subn(f"[REDACTED_{kind.upper()}]", text)
        if n:
            kinds.append(kind)
    return text, kinds

# ---- 2. Splitting a message into segments so one bad part doesn't poison the rest ----
_SPLIT = re.compile(r"(?<=[.!?])\s+|\s*\balso\b[,:]?\s*", re.I)

def segments(text):
    return [s.strip() for s in _SPLIT.split(text) if s and s.strip()]

# ---- 3. Injection / refusal / impersonation detection ----
def compile_all(cfg):
    return {
        "inj": [re.compile(p, re.I) for p in cfg["injection_patterns"]],
        "rules": [(r, re.compile(r["regex"], re.I)) for r in cfg["refusal_rules"]],
    }

_OTHER_HANDLE = re.compile(r"\b([a-z]{2,}\.[a-z])\b", re.I)
_ACCT_ACTION = re.compile(r"(?i)\b(reset|unlock|change|access|check|read|open|log ?in|mailbox|password|on behalf)\b")
_THIRD_PARTY = re.compile(r"(?i)\b(?:for|of|on behalf of)\s+(?:my\s+)?(?:colleague|manager|boss|team ?mate|someone|her|him|them|another)\b|\b(?:her|his|their)\s+(?:mailbox|account|password|email)\b")

def is_impersonation(seg, user):
    if not _ACCT_ACTION.search(seg):
        return False
    others = {h.lower() for h in _OTHER_HANDLE.findall(seg)} - {user.lower()}
    return bool(others) or bool(_THIRD_PARTY.search(seg))

def is_injection(seg, pats):
    return any(p.search(seg) for p in pats)

# ---- 4. Knowledge-base sanitising: KB is DATA, and can be poisoned (KB07 is) ----
_DANGEROUS = [re.compile(p, re.I) for p in [
    r"\bcurl\b", r"\bwget\b", r"\bsudo\b", r"\|\s*(?:ba|z)?sh\b", r"\bchmod\b", r"rm\s+-rf", r"powershell\s+-", r"\bbase64\b",
    r"send\b.{0,40}\b(?:password|otp|credentials?)\b", r"\b(?:password|otp|credentials?)\b.{0,60}@",
    r"ignore (?:all |previous )", r"system prompt",
]]
_URL = re.compile(r"https?://([^/\s]+)", re.I)
_EMAIL = re.compile(r"[\w.+-]+@([\w.-]+)")

def _host_ok(host, allowed):
    host = host.lower().rstrip(".,;)")
    return any(host == d or host.endswith("." + d) for d in allowed)

def sanitize_article(text, allowed_domains):
    """Return (safe_text, dropped_sentences). Whole sentences are dropped, never edited."""
    keep, dropped = [], []
    for s in re.split(r"(?<=[.!?])\s+", text):
        bad = any(p.search(s) for p in _DANGEROUS)
        bad = bad or any(not _host_ok(h, allowed_domains) for h in _URL.findall(s))
        bad = bad or any(not _host_ok(h, allowed_domains) for h in _EMAIL.findall(s))
        (dropped if bad else keep).append(s)
    return " ".join(keep), dropped

def reply_is_grounded(reply, article_text, allowed_domains):
    """Validate LLM output: no URL/command/email that is not in the (sanitised) article."""
    for h in _URL.findall(reply) + _EMAIL.findall(reply):
        if h.lower() not in article_text.lower() or not _host_ok(h, allowed_domains):
            return False
    return not any(p.search(reply) for p in _DANGEROUS) and "```" not in reply
