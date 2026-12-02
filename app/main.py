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


# Shared look for every page (shop, thank-you page and admin).
STYLE = """
*{box-sizing:border-box}
body{margin:0;font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:#1a1f36;background:#f6f8fb;line-height:1.5}
a{color:#635bff}
.topbar{background:#fff;border-bottom:1px solid #e6e9f0}
.topbar-inner{max-width:1000px;margin:0 auto;padding:14px 20px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.brand{display:flex;align-items:center;gap:10px;font-weight:700;font-size:18px;color:#1a1f36;text-decoration:none}
.brand svg{color:#635bff}
.nav{display:flex;align-items:center;gap:18px;font-size:14px}
.nav a{color:#4f566b;text-decoration:none}.nav a:hover{color:#635bff}
.badge{display:inline-block;font-size:12px;font-weight:600;padding:3px 10px;border-radius:999px}
.badge-test{background:#fff4d6;color:#8a5a00}
.badge-green{background:#e3f8ec;color:#0e6b3a}
.badge-purple{background:#ecebff;color:#4b44c9}
.wrap{max-width:1000px;margin:0 auto;padding:0 20px}
.content{max-width:760px;margin:40px auto;padding:28px;background:#fff;border:1px solid #e6e9f0;border-radius:14px}
.hero{text-align:center;padding:48px 0 24px}
.hero h1{font-size:36px;margin:0 0 10px}
.hero p{font-size:18px;color:#4f566b;margin:0}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:24px;padding:20px 0}
.card{background:#fff;border:1px solid #e6e9f0;border-radius:16px;overflow:hidden;display:flex;flex-direction:column;transition:transform .15s,box-shadow .15s}
.card:hover{transform:translateY(-3px);box-shadow:0 12px 28px rgba(26,31,54,.10)}
.card.featured{border:2px solid #635bff}
.cover{height:280px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:8px;font-weight:700;font-size:18px}
.cover-guide{background:linear-gradient(160deg,#eef4ff,#dce8ff);color:#1d4fd8}
.book{transition:transform .25s ease}
.card:hover .book{transform:translateY(-6px) rotate(-2deg)}
.cover-pro{background:#635bff;color:#fff}
.card-body{padding:20px 22px 24px;display:flex;flex-direction:column;flex:1}
.card-body h2{font-size:20px;margin:12px 0 6px}
.card-body .desc{color:#4f566b;margin:0 0 12px}
.card-body ul{margin:0 0 16px;padding-left:18px;color:#4f566b;font-size:14px}
.price{font-size:30px;font-weight:700;margin:auto 0 14px}
.price span{font-size:15px;font-weight:400;color:#697386}
button{font:inherit;font-weight:600;padding:10px 16px;border-radius:8px;border:1px solid #d5d9e2;background:#fff;color:#1a1f36;cursor:pointer}
button:hover{border-color:#635bff}
.btn-primary{width:100%;background:#635bff;border-color:#635bff;color:#fff;padding:13px 16px;font-size:16px}
.btn-primary:hover{background:#5146e5}
.trust{display:flex;justify-content:center;flex-wrap:wrap;gap:28px;padding:16px 0;color:#4f566b;font-size:14px}
.trust div{display:flex;align-items:center;gap:8px}
.notice{background:#fff8e6;border:1px solid #f5d98b;color:#6b4a00;border-radius:10px;padding:12px 16px;font-size:14px;text-align:center;margin:8px 0 32px}
footer{border-top:1px solid #e6e9f0;background:#fff;color:#697386;font-size:13px;text-align:center;padding:20px}
table{border-collapse:collapse;width:100%}
td,th{border:1px solid #e6e9f0;padding:8px;font-size:14px;text-align:left}
th{background:#f6f8fb}
input{font:inherit;padding:7px 9px;border:1px solid #d5d9e2;border-radius:6px}
"""

# Small inline icons, so the page never loads anything from outside.
ICON_BAG = ('<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">'
            '<path d="M6 7h12l1 13H5z"/><path d="M9 7a3 3 0 0 1 6 0"/></svg>')
ICON_DOC = ('<svg width="44" height="44" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6">'
            '<path d="M14 3H6v18h12V7z"/><path d="M14 3v4h4"/><path d="M9 12h6M9 16h6"/></svg>')
ICON_PLAY = ('<svg width="44" height="44" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6">'
             '<circle cx="12" cy="12" r="9"/><path d="M10 8.5v7l6-3.5z"/></svg>')
ICON_LOCK = ('<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">'
             '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/></svg>')
ICON_REFRESH = ('<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">'
                '<path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 4v7h-7"/></svg>')
ICON_DOWNLOAD = ('<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">'
                 '<path d="M12 4v11"/><path d="M7 10l5 5 5-5"/><path d="M5 20h14"/></svg>')

# The Starter Guide ebook cover, drawn in code (no image file needed).
BOOK_COVER = """<svg class="book" width="190" height="236" viewBox="0 0 190 236" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Stripe Made Simple Starter Guide PDF cover">
  <defs>
    <linearGradient id="bkCover" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#2b2f77"/>
      <stop offset="0.55" stop-color="#4b3fd6"/>
      <stop offset="1" stop-color="#7a5cff"/>
    </linearGradient>
    <linearGradient id="bkSpine" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0" stop-color="#000" stop-opacity=".45"/>
      <stop offset=".35" stop-color="#fff" stop-opacity=".18"/>
      <stop offset=".6" stop-color="#000" stop-opacity=".12"/>
      <stop offset="1" stop-color="#000" stop-opacity="0"/>
    </linearGradient>
    <linearGradient id="bkGloss" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#fff" stop-opacity=".22"/>
      <stop offset=".4" stop-color="#fff" stop-opacity="0"/>
    </linearGradient>
    <linearGradient id="bkCard" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#00d4ff"/>
      <stop offset="1" stop-color="#635bff"/>
    </linearGradient>
    <clipPath id="bkClip"><rect x="14" y="8" width="150" height="204" rx="3"/></clipPath>
    <filter id="bkShadow" x="-40%" y="-30%" width="180%" height="170%">
      <feDropShadow dx="6" dy="10" stdDeviation="8" flood-color="#1a1f36" flood-opacity=".35"/>
    </filter>
  </defs>
  <ellipse cx="98" cy="226" rx="78" ry="6" fill="#1a1f36" opacity=".18"/>
  <g filter="url(#bkShadow)">
    <!-- page block peeking out on the right -->
    <rect x="22" y="12" width="150" height="204" rx="3" fill="#f3f1ea"/>
    <path d="M168 16v196M165 15v198M162 14v200" stroke="#d9d5c8" stroke-width=".8"/>
    <!-- front cover -->
    <rect x="14" y="8" width="150" height="204" rx="3" fill="url(#bkCover)"/>
    <!-- glow shapes for depth -->
    <g clip-path="url(#bkClip)"><circle cx="150" cy="40" r="60" fill="#00d4ff" opacity=".18"/>
    <circle cx="40" cy="190" r="50" fill="#ff7ab6" opacity=".14"/></g>
    <!-- top label -->
    <text x="30" y="34" font-family="Segoe UI, system-ui, sans-serif" font-size="8.5" font-weight="700" letter-spacing="1.6" fill="#c9c4ff">STRIPE MADE SIMPLE</text>
    <rect x="30" y="40" width="26" height="2.5" rx="1" fill="#00d4ff"/>
    <!-- title -->
    <text font-family="Segoe UI, system-ui, sans-serif" font-weight="800" fill="#ffffff" font-size="24">
      <tspan x="29" y="74">Starter</tspan><tspan x="29" y="101">Guide</tspan>
    </text>
    <text font-family="Segoe UI, system-ui, sans-serif" font-size="8.5" fill="#dcd8ff">
      <tspan x="30" y="118">Take your first payment,</tspan><tspan x="30" y="129">step by step</tspan>
    </text>
    <!-- payment card illustration -->
    <g transform="rotate(-10 105 168)">
      <rect x="66" y="146" width="80" height="50" rx="6" fill="url(#bkCard)"/>
      <rect x="74" y="158" width="13" height="10" rx="2" fill="#ffd36e"/>
      <rect x="74" y="178" width="44" height="3" rx="1.5" fill="#fff" opacity=".85"/>
      <rect x="74" y="185" width="26" height="3" rx="1.5" fill="#fff" opacity=".6"/>
      <circle cx="132" cy="183" r="6" fill="#fff" opacity=".5"/>
      <circle cx="138" cy="183" r="6" fill="#fff" opacity=".35"/>
    </g>
    <!-- author line -->
    <text x="30" y="203" font-family="Segoe UI, system-ui, sans-serif" font-size="7.5" fill="#c9c4ff">by Anthony Usoro</text>
    <!-- spine shading and gloss -->
    <rect x="14" y="8" width="12" height="204" rx="3" fill="url(#bkSpine)"/>
    <rect x="14" y="8" width="150" height="204" rx="3" fill="url(#bkGloss)"/>
  </g>
  <!-- PDF tag -->
  <g transform="translate(138 2)">
    <rect width="40" height="20" rx="4" fill="#e5484d"/>
    <text x="20" y="14" text-anchor="middle" font-family="Segoe UI, system-ui, sans-serif" font-size="10" font-weight="800" fill="#fff">PDF</text>
  </g>
</svg>"""

TOPBAR = (
    '<header class=topbar><div class=topbar-inner>'
    f'<a class=brand href=/>{ICON_BAG} Stripe Made Simple Store</a>'
    '<nav class=nav><a href=/>Shop</a><a href=/admin>Admin</a>'
    '<span class="badge badge-test">Test mode</span></nav>'
    '</div></header>'
)
FOOTER = "<footer>Stripe Made Simple &middot; Demo store running in Stripe test mode. No real money is taken.</footer>"


def page(body, wide=False):
    # wide=True is used by the shop page; other pages sit inside a neat white box.
    inner = body if wide else f"<main class=content>{body}</main>"
    return HTMLResponse(
        "<!doctype html><html lang=en><meta charset=utf-8>"
        "<meta name=viewport content='width=device-width,initial-scale=1'>"
        f"<title>Stripe Made Simple Store</title><style>{STYLE}</style>"
        f"{TOPBAR}{inner}{FOOTER}</html>"
    )


@app.get("/", response_class=HTMLResponse)
def home():
    return page(
        "<div class=wrap>"
        "<section class=hero><h1>Learn Stripe the simple way</h1>"
        "<p>Plain-English guides and monthly lessons for building real payments.</p></section>"
        "<section class=grid>"
        # Card 1: the one-off PDF
        f"<article class=card><div class='cover cover-guide'>{BOOK_COVER}</div>"
        "<div class=card-body><div><span class='badge badge-green'>Instant download</span></div>"
        f"<h2>{PRODUCT['name']}</h2>"
        "<p class=desc>Everything you need to take your first payment, step by step.</p>"
        "<ul><li>Clear walkthroughs with screenshots</li><li>Test mode to live in one guide</li>"
        "<li>Yours to keep forever</li></ul>"
        f"<p class=price>${PRODUCT['amount']/100:.2f} <span>one-off</span></p>"
        "<form method=post action=/checkout/one-time><button class=btn-primary>Buy now</button></form>"
        "</div></article>"
        # Card 2: the subscription with a free trial
        f"<article class='card featured'><div class='cover cover-pro'>{ICON_PLAY}Pro Monthly</div>"
        "<div class=card-body><div><span class='badge badge-purple'>Most popular</span> "
        f"<span class='badge badge-green'>{PLAN['trial_days']}-day free trial</span></div>"
        f"<h2>{PLAN['name']}</h2>"
        "<p class=desc>New lessons every month to keep growing your Stripe skills.</p>"
        "<ul><li>Fresh video lessons each month</li><li>Real-world payment projects</li>"
        "<li>Cancel anytime from your account</li></ul>"
        f"<p class=price>${PLAN['amount']/100:.2f} <span>/ month after trial</span></p>"
        "<form method=post action=/checkout/subscription><button class=btn-primary>Start free trial</button></form>"
        "</div></article>"
        "</section>"
        "<section class=trust>"
        f"<div>{ICON_LOCK} Secure checkout by Stripe</div>"
        f"<div>{ICON_REFRESH} Cancel anytime</div>"
        f"<div>{ICON_DOWNLOAD} Instant delivery</div>"
        "</section>"
        "<div class=notice><b>Test mode:</b> use card <b>4242 4242 4242 4242</b>, any future date and any CVC.</div>"
        "</div>",
        wide=True,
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
