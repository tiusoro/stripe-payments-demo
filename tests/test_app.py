"""Tests run without internet or real Stripe keys: Stripe calls are faked, webhooks are signed locally."""
import hashlib
import hmac
import json
import os
import time
from types import SimpleNamespace

import pytest

os.environ["STRIPE_SECRET_KEY"] = "sk_test_dummy"
os.environ["STRIPE_WEBHOOK_SECRET"] = "whsec_test_secret"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "test.db"))
    import importlib
    from app import db, main
    importlib.reload(db)
    importlib.reload(main)
    main.WEBHOOK_SECRET = "whsec_test_secret"
    from fastapi.testclient import TestClient
    with TestClient(main.app) as c:
        c.db = db
        yield c


def signed(payload: dict, secret="whsec_test_secret"):
    body = json.dumps(payload)
    ts = int(time.time())
    sig = hmac.new(secret.encode(), f"{ts}.{body}".encode(), hashlib.sha256).hexdigest()
    return body, {"Stripe-Signature": f"t={ts},v1={sig}", "Content-Type": "application/json"}


def event(eid, etype, obj):
    return {"id": eid, "object": "event", "type": etype, "data": {"object": obj}}


def fake_checkout(monkeypatch, captured):
    import stripe

    def create(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(id="cs_test_123", url="https://checkout.stripe.com/test")
    monkeypatch.setattr(stripe.checkout.Session, "create", staticmethod(create))


def test_one_time_checkout_uses_server_price_metadata_and_idempotency(client, monkeypatch):
    captured = {}
    fake_checkout(monkeypatch, captured)
    r = client.post("/checkout/one-time", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("https://checkout.stripe.com")
    order_id = captured["metadata"]["order_id"]
    assert captured["line_items"][0]["price_data"]["unit_amount"] == 1500
    assert captured["idempotency_key"] == f"checkout-{order_id}"
    assert client.db.get_order(order_id)["status"] == "pending"


def test_subscription_checkout_has_trial(client, monkeypatch):
    captured = {}
    fake_checkout(monkeypatch, captured)
    client.post("/checkout/subscription", follow_redirects=False)
    assert captured["mode"] == "subscription"
    assert captured["subscription_data"]["trial_period_days"] == 7


def test_webhook_rejects_bad_signature(client):
    body, headers = signed(event("evt_1", "checkout.session.completed", {}), secret="whsec_wrong")
    r = client.post("/webhook", content=body, headers=headers)
    assert r.status_code == 400


def test_paid_webhook_marks_order_paid_and_duplicates_are_ignored(client):
    order_id = client.db.create_order("one_time", 1500, "usd")
    obj = {"id": "cs_1", "payment_status": "paid", "payment_intent": "pi_1", "metadata": {"order_id": order_id}}
    body, headers = signed(event("evt_paid", "checkout.session.completed", obj))
    assert client.post("/webhook", content=body, headers=headers).json()["result"] == "updated"
    assert client.db.get_order(order_id)["status"] == "paid"
    # Stripe sends the same event again: nothing should happen twice.
    body, headers = signed(event("evt_paid", "checkout.session.completed", obj))
    assert client.post("/webhook", content=body, headers=headers).json()["result"] == "duplicate"


def test_success_page_does_not_mark_order_paid(client):
    order_id = client.db.create_order("one_time", 1500, "usd")
    client.get(f"/success?order_id={order_id}")
    assert client.db.get_order(order_id)["status"] == "pending"


def test_partial_then_full_refund_webhooks(client):
    order_id = client.db.create_order("one_time", 1500, "usd")
    client.db.update_order(order_id, payment_intent_id="pi_9", status="paid")
    body, h = signed(event("evt_r1", "charge.refunded", {"payment_intent": "pi_9", "amount": 1500, "amount_refunded": 500}))
    client.post("/webhook", content=body, headers=h)
    assert client.db.get_order(order_id)["status"] == "partially_refunded"
    body, h = signed(event("evt_r2", "charge.refunded", {"payment_intent": "pi_9", "amount": 1500, "amount_refunded": 1500}))
    client.post("/webhook", content=body, headers=h)
    o = client.db.get_order(order_id)
    assert o["status"] == "refunded" and o["refunded_amount"] == 1500


def test_unknown_events_are_acknowledged(client):
    body, h = signed(event("evt_x", "customer.created", {"id": "cus_1"}))
    r = client.post("/webhook", content=body, headers=h)
    assert r.status_code == 200 and r.json()["result"] == "ignored"


def test_refund_sends_amount_in_cents_with_idempotency_key(client, monkeypatch):
    import stripe
    order_id = client.db.create_order("one_time", 1500, "usd")
    client.db.update_order(order_id, payment_intent_id="pi_5", status="paid")
    captured = {}
    monkeypatch.setattr(stripe.Refund, "create", staticmethod(lambda **kw: captured.update(kw)))
    r = client.post("/admin/refund", data={"order_id": order_id, "amount": "5.00"}, follow_redirects=False)
    assert r.status_code == 303
    assert captured["amount"] == 500 and captured["payment_intent"] == "pi_5"
    assert captured["idempotency_key"].startswith(f"refund-{order_id}-500")


def test_trial_subscription_shows_trialing_not_paid(client, monkeypatch):
    import stripe
    monkeypatch.setattr(stripe.Subscription, "retrieve", staticmethod(lambda sid: {"id": sid, "status": "trialing"}))
    order_id = client.db.create_order("subscription", 900, "usd")
    # Stripe reports payment_status 'paid' for a trial checkout, even though nothing was charged.
    obj = {"id": "cs_sub", "mode": "subscription", "payment_status": "paid", "subscription": "sub_1",
           "customer": "cus_1", "metadata": {"order_id": order_id}}
    body, h = signed(event("evt_sub", "checkout.session.completed", obj))
    client.post("/webhook", content=body, headers=h)
    o = client.db.get_order(order_id)
    assert o["status"] == "trialing" and o["subscription_id"] == "sub_1" and o["customer_id"] == "cus_1"


def test_subscription_cancel_and_updates_are_tracked(client):
    order_id = client.db.create_order("subscription", 900, "usd")
    client.db.update_order(order_id, subscription_id="sub_2", status="trialing")
    body, h = signed(event("evt_u1", "customer.subscription.updated",
                           {"id": "sub_2", "status": "trialing", "cancel_at_period_end": True}))
    client.post("/webhook", content=body, headers=h)
    assert client.db.get_order(order_id)["status"] == "trialing (cancels at period end)"
    body, h = signed(event("evt_d1", "customer.subscription.deleted", {"id": "sub_2", "status": "canceled"}))
    client.post("/webhook", content=body, headers=h)
    assert client.db.get_order(order_id)["status"] == "canceled"
