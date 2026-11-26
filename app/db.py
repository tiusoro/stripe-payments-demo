"""A tiny SQLite store for orders and processed webhook events."""
import os
import sqlite3
import uuid
from contextlib import contextmanager

DB_PATH = os.getenv("DB_PATH", "orders.db")


@contextmanager
def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with connect() as c:
        c.execute(
            """CREATE TABLE IF NOT EXISTS orders (
                id TEXT PRIMARY KEY,           -- our own order ID (also saved in Stripe metadata)
                kind TEXT NOT NULL,            -- 'one_time' or 'subscription'
                amount INTEGER NOT NULL,       -- smallest currency unit, e.g. cents
                currency TEXT NOT NULL,
                status TEXT NOT NULL,          -- pending, paid, partially_refunded, refunded, failed
                checkout_session_id TEXT,
                payment_intent_id TEXT,
                subscription_id TEXT,
                customer_id TEXT,
                refunded_amount INTEGER NOT NULL DEFAULT 0,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        # Stripe can deliver the same event more than once, so we remember the IDs we've handled.
        c.execute("CREATE TABLE IF NOT EXISTS processed_events (id TEXT PRIMARY KEY, type TEXT)")


def create_order(kind, amount, currency):
    order_id = "ord_" + uuid.uuid4().hex[:12]
    with connect() as c:
        c.execute(
            "INSERT INTO orders (id, kind, amount, currency, status) VALUES (?,?,?,?, 'pending')",
            (order_id, kind, amount, currency),
        )
    return order_id


def update_order(order_id, **fields):
    if not fields:
        return
    cols = ", ".join(f"{k} = ?" for k in fields)
    with connect() as c:
        c.execute(f"UPDATE orders SET {cols} WHERE id = ?", (*fields.values(), order_id))


def get_order(order_id):
    with connect() as c:
        row = c.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    return dict(row) if row else None


def find_order_by_payment_intent(pi_id):
    with connect() as c:
        row = c.execute("SELECT * FROM orders WHERE payment_intent_id = ?", (pi_id,)).fetchone()
    return dict(row) if row else None


def find_order_by_subscription(sub_id):
    with connect() as c:
        row = c.execute("SELECT * FROM orders WHERE subscription_id = ?", (sub_id,)).fetchone()
    return dict(row) if row else None


def list_orders():
    with connect() as c:
        return [dict(r) for r in c.execute("SELECT * FROM orders ORDER BY created_at DESC")]


def mark_event_processed(event_id, event_type):
    """Returns True the first time we see an event, False for duplicates."""
    with connect() as c:
        try:
            c.execute("INSERT INTO processed_events (id, type) VALUES (?, ?)", (event_id, event_type))
            return True
        except sqlite3.IntegrityError:
            return False
