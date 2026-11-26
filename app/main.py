"""Stripe Payments Demo: one-off payment, subscription with trial, webhooks, refunds.

Runs in Stripe TEST mode only. Start it with:  uvicorn app.main:app --reload
"""
import html
import json
import os
from contextlib import asynccontextmanager

import stripe
from dotenv import load_dotenv
from fastapi import FastAPI, Form, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from . import db
from .webhooks import handle_event

load_dotenv()
stripe.api_key = os.getenv("STRIPE_SECRET_KEY", "")
WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET", "")
BASE_URL = os.getenv("BASE_URL", "http://localhost:8000")

if stripe.api_key.startswith("sk_live"):
    raise RuntimeError("This demo must only run with TEST keys (sk_test_...).")

# Prices are kept on the server, so a customer can never change what they pay.
PRODUCT = {"name": "Stripe Made Simple: Starter Guide (PDF)", "amount": 1500, "currency": "usd"}
PLAN = {"name": "Stripe Made Simple: Pro Monthly", "amount": 900, "currency": "usd", "trial_days": 7}

@asynccontextmanager
async def lifespan(_app):
    db.init_db()
    yield


app = FastAPI(title="Stripe Payments Demo", lifespan=lifespan)


def page(body):
    return HTMLResponse(
        "<!doctype html><meta charset=utf-8><title>Stripe Payments Demo</title>"
        "<style>body{font-family:system-ui;max-width:760px;margin:40px auto;padding:0 16px}"
        "button{padding:8px 14px}table{border-collapse:collapse;width:100%}"
        "td,th{border:1px solid #ccc;padding:6px;font-size:14px;text-align:left}</style>" + body
    )


@app.get("/", response_class=HTMLResponse)
def home():
    return page(
        f"<h1>Stripe Payments Demo</h1><p>Test mode only. Use card <b>4242 4242 4242 4242</b>, "
        f"any future date and any CVC.</p>"
        f"<h2>{PRODUCT['name']}</h2><p>${PRODUCT['amount']/100:.2f} one-off</p>"
        f"<form method=post action=/checkout/one-time><button>Buy now</button></form>"
        f"<h2>{PLAN['name']}</h2><p>${PLAN['amount']/100:.2f} per month, {PLAN['trial_days']}-day free trial</p>"
        f"<form method=post action=/checkout/subscription><button>Start free trial</button></form>"
        f"<p><a href=/admin>Admin: orders &amp; refunds</a></p>"
    )


@app.post("/checkout/one-time")
def checkout_one_time():
    order_id = db.create_order("one_time", PRODUCT["amount"], PRODUCT["currency"])
    session = stripe.checkout.Session.create(
        mode="payment",
        line_items=[{
            "quantity": 1,
            "price_data": {"currency": PRODUCT["currency"], "unit_amount": PRODUCT["amount"],
                           "product_data": {"name": PRODUCT["name"]}},
        }],
        # Our own order ID travels with the payment, which makes reconciliation easy.
        metadata={"order_id": order_id},
        payment_intent_data={"metadata": {"order_id": order_id}},
        success_url=f"{BASE_URL}/success?order_id={order_id}",
        cancel_url=f"{BASE_URL}/",
        # Same order -> same key: a retried request can never create a second Checkout Session.
        idempotency_key=f"checkout-{order_id}",
    )
    db.update_order(order_id, checkout_session_id=session.id)
    return RedirectResponse(session.url, status_code=303)


@app.post("/checkout/subscription")
def checkout_subscription():
    order_id = db.create_order("subscription", PLAN["amount"], PLAN["currency"])
    session = stripe.checkout.Session.create(
        mode="subscription",
        line_items=[{
            "quantity": 1,
            "price_data": {"currency": PLAN["currency"], "unit_amount": PLAN["amount"],
                           "recurring": {"interval": "month"},
                           "product_data": {"name": PLAN["name"]}},
        }],
        subscription_data={"trial_period_days": PLAN["trial_days"], "metadata": {"order_id": order_id}},
        metadata={"order_id": order_id},
        success_url=f"{BASE_URL}/success?order_id={order_id}",
        cancel_url=f"{BASE_URL}/",
        idempotency_key=f"checkout-{order_id}",
    )
    db.update_order(order_id, checkout_session_id=session.id)
    return RedirectResponse(session.url, status_code=303)


@app.get("/success", response_class=HTMLResponse)
def success(order_id: str):
    order = db.get_order(order_id)
    if not order:
        raise HTTPException(404, "Order not found")
    # We only SHOW the status here. The order is marked paid by the webhook, never by this page.
    extra = ""
    if order["kind"] == "subscription" and order.get("customer_id"):
        extra = f"<form method=post action=/portal><input type=hidden name=order_id value={order_id}>" \
                f"<button>Manage my subscription</button></form>"
    return page(f"<h1>Thank you!</h1><p>Order <b>{order_id}</b> status: <b>{order['status']}</b> "
                f"(refresh if it still says pending; the webhook may take a second).</p>{extra}"
                f"<p><a href=/>Back to shop</a></p>")


@app.post("/portal")
def customer_portal(order_id: str = Form(...)):
    order = db.get_order(order_id)
    if not order or not order.get("customer_id"):
        raise HTTPException(400, "No customer for this order yet")
    portal = stripe.billing_portal.Session.create(customer=order["customer_id"], return_url=f"{BASE_URL}/")
    return RedirectResponse(portal.url, status_code=303)


@app.post("/webhook")
async def webhook(request: Request, stripe_signature: str = Header(None)):
    payload = await request.body()  # the RAW body is needed to check the signature
    try:
        stripe.Webhook.construct_event(payload, stripe_signature, WEBHOOK_SECRET)
    except (ValueError, stripe.SignatureVerificationError):
        raise HTTPException(400, "Invalid payload or signature")
    # Signature is valid, so the body is genuinely from Stripe; work with it as a plain dict.
    result = handle_event(json.loads(payload))
    return {"received": True, "result": result}


@app.get("/admin", response_class=HTMLResponse)
def admin():
    rows = "".join(
        f"<tr><td>{o['id']}</td><td>{o['kind']}</td><td>${o['amount']/100:.2f}</td><td>{o['status']}</td>"
        f"<td>${o['refunded_amount']/100:.2f}</td><td>"
        + (f"<form method=post action=/admin/refund><input type=hidden name=order_id value={o['id']}>"
           f"<input name=amount size=6 placeholder='all'> <button>Refund</button></form>"
           if o["payment_intent_id"] and o["status"] in ("paid", "partially_refunded") else "")
        + "</td></tr>"
        for o in db.list_orders()
    )
    return page("<h1>Orders</h1><p>Local demo admin (no login: do not deploy publicly).</p>"
                "<table><tr><th>Order</th><th>Type</th><th>Amount</th><th>Status</th><th>Refunded</th><th></th></tr>"
                f"{rows}</table><p><a href=/>Shop</a></p>")


@app.post("/admin/refund")
def refund(order_id: str = Form(...), amount: str = Form("")):
    order = db.get_order(order_id)
    if not order or not order["payment_intent_id"]:
        raise HTTPException(400, "Order has no captured payment to refund")
    params = {"payment_intent": order["payment_intent_id"], "metadata": {"order_id": order_id}}
    if amount.strip():
        params["amount"] = int(round(float(amount) * 100))  # partial refund in dollars -> cents
    try:
        stripe.Refund.create(
            **params,
            # A double-click or retry with the same amount can't refund twice.
            idempotency_key=f"refund-{order_id}-{params.get('amount', 'full')}-{order['refunded_amount']}",
        )
    except stripe.StripeError as e:
        return page(f"<p>Refund failed: {html.escape(str(e.user_message or e))}</p><a href=/admin>Back</a>")
    # The order's refunded amount is updated by the charge.refunded webhook.
    return RedirectResponse("/admin", status_code=303)
