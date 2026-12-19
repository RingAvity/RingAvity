"""Per-principal rate control for model calls. Store no messages or session secrets."""
import hashlib
import os
import sqlite3
import time
from contextlib import closing
from . import settings
from .errors import AppError

PER_MINUTE = max(1, int(os.getenv("RINGAGENT_TOKENS_PER_MINUTE", "100000")))
CAPACITY = max(1, int(os.getenv("RINGAGENT_TOKEN_BURST", "240000")))


def total(usage):
    def count(name):
        v = usage.get(name) if isinstance(usage, dict) else getattr(usage, name, None)
        return v if isinstance(v, int) and v > 0 else 0
    return count("total_tokens") or count("input_tokens") + count("output_tokens")


def _debit(key, amount, *, admission):
    # One atomic read/refill/debit, shared across workers and application restarts.
    path = settings.DATA_ROOT / "db" / "agent-rate.sqlite"
    path.parent.mkdir(exist_ok=True, parents=True)
    with closing(sqlite3.connect(path, timeout=1)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS buckets (subject TEXT PRIMARY KEY, balance REAL NOT NULL, stamp REAL NOT NULL)")
        db.execute("BEGIN IMMEDIATE")
        now = time.time()
        row = db.execute("SELECT balance,stamp FROM buckets WHERE subject=?", (key,)).fetchone()
        balance = CAPACITY
        if row:
            now = max(now, row[1])
            balance = min(CAPACITY, row[0] + (now-row[1])*PER_MINUTE/60)
        else:
            db.execute("DELETE FROM buckets WHERE stamp < ? AND balance + (? - stamp)*?/60 >= ?",
                       (now-86400, now, PER_MINUTE, CAPACITY))
        if admission and balance < amount:
            raise AppError("AGENT_BUSY", "请稍后再试。", 429)
        db.execute("INSERT OR REPLACE INTO buckets VALUES(?,?,?)",
                   (key, min(CAPACITY, balance-amount), now))


class Meter:
    """Hold an estimate per provider request and reconcile cumulative SDK usage."""
    def __init__(self, identity):
        self.key = hashlib.sha256(identity.encode()).hexdigest()
        self.accounted = 0
        self.held = 0

    def reserve(self, estimate):
        if self.held:
            raise RuntimeError("call already reserved")
        amount = min(CAPACITY, max(1, estimate))
        _debit(self.key, amount, admission=True)
        self.held = amount

    def settle(self, usage):
        if not self.held:
            return
        used = total(usage)
        # Interrupted requests without reported usage retain the estimate.
        if used > self.accounted:
            _debit(self.key, used-self.accounted-self.held, admission=False)
            self.accounted = used
        self.held = 0

    def refund(self):
        if self.held:
            _debit(self.key, -self.held, admission=False)
            self.held = 0
