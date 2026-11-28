from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from .pipeline import Core, handle, now, ROOT

core = Core(str(ROOT / "helpdesk.db"))
app = FastAPI(title="IT Helpdesk AI Assistant")

class Chat(BaseModel):
    user: str      # simulated SSO session. In production: taken from the Teams/SSO token, never from the body.
    message: str

class Override(BaseModel):
    agent: str
    field: str     # category | priority | outcome
    value: str
    reason: str

@app.post("/api/chat")
def chat(c: Chat):
    return handle(core, c.user, c.message)

@app.get("/api/users")
def users():
    return core.directory

@app.get("/api/config")
def config():
    cfg = core.cfg
    return {"categories": list(cfg["categories"]), "priorities": cfg["priority_order"],
            "outcomes": ["ANSWERED", "TICKET_RAISED", "DUPLICATE", "PARTIAL", "REFUSED", "TICKET_PENDING", "RATE_LIMITED"]}

@app.get("/api/conversations")
def conversations():
    return core.store.list_convs()

@app.get("/api/conversations/{cid}")
def conversation(cid: int):
    c = core.store.get_conv(cid)
    if not c: raise HTTPException(404)
    return {**c, "audit": core.store.audit(cid)}

@app.post("/api/conversations/{cid}/override")
def override(cid: int, o: Override):
    c, conf = core.store.get_conv(cid), config()
    if not c: raise HTTPException(404)
    allowed = {"category": conf["categories"], "priority": conf["priorities"], "outcome": conf["outcomes"]}
    if o.field not in allowed or o.value not in allowed[o.field]: raise HTTPException(422, "invalid field or value")
    if len(o.reason.strip()) < 5 or not o.agent.strip(): raise HTTPException(422, "agent and a reason (5+ chars) are required")
    core.store.add_audit(now(), cid, o.agent, "override", o.field, c[o.field], o.value, o.reason)
    core.store.update_conv(cid, **{o.field: o.value}, overridden=1)
    if c["ticket_id"] in core.tickets.tickets:
        core.tickets.add_note(c["ticket_id"], f"{o.agent} set {o.field}={o.value}: {o.reason}")
    return core.store.get_conv(cid)

@app.get("/api/audit")
def audit():
    return core.store.audit()

@app.get("/api/kb")
def kb():
    return [{k: a[k] for k in ("id", "title", "category", "dropped")} for a in core.kb.articles]

@app.get("/api/stats")
def stats():
    rows = core.store.list_convs()
    by = {}
    for r in rows: by[r["outcome"]] = by.get(r["outcome"], 0) + 1
    n = len(rows) or 1
    return {"total": len(rows), "by_outcome": by, "deflection_rate": round(by.get("ANSWERED", 0) / n, 2),
            "flagged": sum(1 for r in rows if any(f.startswith(("prompt_injection", "refused", "masked")) for f in r["flags"]))}

app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

@app.get("/")
def index():
    return FileResponse(ROOT / "static/index.html")
