"""Mock ticket system with idempotency keys (so a retry after a timeout cannot create a 2nd ticket)."""
import json, threading

class TicketSystem:
    def __init__(self, seed_path, timeout_users=()):
        self.tickets = {t["id"]: dict(t, notes=[]) for t in json.load(open(seed_path))}
        self.by_key, self.timed_out, self.n = {}, set(), 1100
        self.timeout_users, self.lock = set(timeout_users), threading.Lock()

    def open_for(self, user):
        return [t for t in self.tickets.values() if t["user"] == user and t["status"] == "Open"]

    def create_ticket(self, user, category, priority, summary, idempotency_key=None):
        with self.lock:
            if idempotency_key in self.by_key:              # retry -> same ticket, no duplicate
                return self.by_key[idempotency_key]
            self.n += 1
            tid = f"INC-{self.n}"
            self.tickets[tid] = dict(id=tid, user=user, category=category, priority=priority, summary=summary,
                                     status="Open", created="now", notes=[])
            self.by_key[idempotency_key] = tid
            if user in self.timeout_users and idempotency_key not in self.timed_out:
                self.timed_out.add(idempotency_key)         # created, but the response is "lost"
                raise TimeoutError("ticket API timed out after create")
            return tid

    def add_note(self, tid, note):
        self.tickets[tid]["notes"].append(note)
