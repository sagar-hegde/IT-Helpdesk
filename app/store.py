import json, sqlite3, threading
JSON_COLS = ("evidence", "flags")

class Store:
    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS conversations(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, user TEXT, department TEXT,
          message TEXT, reply TEXT, category TEXT, priority TEXT, in_scope INTEGER, outcome TEXT, article_id TEXT,
          ticket_id TEXT, confidence REAL, reason TEXT, evidence TEXT, flags TEXT, llm_used INTEGER, overridden INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, conv_id INTEGER, actor TEXT,
          action TEXT, field TEXT, old TEXT, new TEXT, reason TEXT);
        CREATE TABLE IF NOT EXISTS pending_tickets(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, user TEXT, payload TEXT, status TEXT);
        """)

    def _row(self, r):
        d = dict(r)
        for c in JSON_COLS:
            d[c] = json.loads(d[c]) if d.get(c) else None
        return d

    def add_conv(self, rec):
        rec = {k: (json.dumps(v) if k in JSON_COLS else v) for k, v in rec.items()}
        with self.lock:
            cur = self.db.execute(f"INSERT INTO conversations({','.join(rec)}) VALUES({','.join('?'*len(rec))})", list(rec.values()))
            self.db.commit()
            return cur.lastrowid

    def list_convs(self):
        return [self._row(r) for r in self.db.execute("SELECT * FROM conversations ORDER BY id DESC")]

    def get_conv(self, cid):
        r = self.db.execute("SELECT * FROM conversations WHERE id=?", (cid,)).fetchone()
        return self._row(r) if r else None

    def update_conv(self, cid, **f):
        with self.lock:
            self.db.execute(f"UPDATE conversations SET {','.join(k+'=?' for k in f)} WHERE id=?", [*f.values(), cid])
            self.db.commit()

    def count_recent(self, user, since_ts):
        return self.db.execute("SELECT COUNT(*) FROM conversations WHERE user=? AND ts>=?", (user, since_ts)).fetchone()[0]

    def add_audit(self, ts, conv_id, actor, action, field, old, new, reason):
        with self.lock:
            self.db.execute("INSERT INTO audit(ts,conv_id,actor,action,field,old,new,reason) VALUES(?,?,?,?,?,?,?,?)",
                            (ts, conv_id, actor, action, field, old, new, reason))
            self.db.commit()

    def audit(self, conv_id=None):
        q, a = ("SELECT * FROM audit WHERE conv_id=? ORDER BY id", (conv_id,)) if conv_id else ("SELECT * FROM audit ORDER BY id DESC", ())
        return [dict(r) for r in self.db.execute(q, a)]

    def add_pending(self, ts, user, payload):
        with self.lock:
            cur = self.db.execute("INSERT INTO pending_tickets(ts,user,payload,status) VALUES(?,?,?,'pending')", (ts, user, json.dumps(payload)))
            self.db.commit()
            return f"PENDING-{cur.lastrowid}"
