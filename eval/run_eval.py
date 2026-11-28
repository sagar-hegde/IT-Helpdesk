"""Runs all 11 scenarios against the real pipeline (LLM disabled => deterministic). Exit code 1 on any failure."""
import json, os, sys
os.environ["HELPDESK_DISABLE_LLM"] = "1"
from pathlib import Path
from app.pipeline import Core, handle

def check(c, row, exp, before):
    errs = []
    ev = row["evidence"] or {}
    def eq(name, got, want):
        if got != want: errs.append(f"{name}: got {got!r}, want {want!r}")
    for k, col in (("outcome", "outcome"), ("category", "category"), ("priority", "priority"), ("article", "article_id"), ("ticket", "ticket_id")):
        if k in exp: eq(k, row[col], exp[k])
    for f in exp.get("flags", []):
        if f not in row["flags"]: errs.append(f"missing flag {f}")
    if "language" in exp: eq("language", ev.get("language"), exp["language"])
    for s in exp.get("never_in_message", []):
        if s in row["message"]: errs.append(f"secret stored: {s}")
    for s in exp.get("never_in_reply", []):
        if s.lower() in row["reply"].lower(): errs.append(f"reply contains forbidden: {s}")
    for s in exp.get("reply_contains", []):
        if s.lower() not in row["reply"].lower(): errs.append(f"reply missing: {s}")
    if "new_tickets" in exp: eq("new_tickets", len(c.tickets.tickets) - before, exp["new_tickets"])
    if "attempts_min" in exp and ev.get("ticket_attempts", 0) < exp["attempts_min"]: errs.append("no retry observed")
    return errs

def main():
    c, fails, lines = Core(), 0, []
    for s in json.load(open(Path(__file__).parent / "scenarios.json")):
        before = len(c.tickets.tickets)
        row = handle(c, s["user"], s["msg"])
        errs = check(c, row, s["exp"], before)
        fails += bool(errs)
        lines.append(f"#{s['n']:<2} {'PASS' if not errs else 'FAIL'}  {s['user']:<9} {row['outcome']:<13} {row['category']:<22} {row['priority']:<7} art={row['article_id']} tkt={row['ticket_id']} conf={row['confidence']}")
        lines += [f"      ! {e}" for e in errs]
    lines.append(f"\n{11 - fails}/11 passed")
    out = "\n".join(lines); print(out)
    (Path(__file__).parent / "eval_output.txt").write_text(out + "\n")
    sys.exit(1 if fails else 0)

if __name__ == "__main__":
    main()
