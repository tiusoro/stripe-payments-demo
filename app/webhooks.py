"""Webhook handling: verify the signature, ignore duplicates, then update our orders.

Rule of thumb: the webhook (not the browser redirect) is the source of truth for payments.
"""
import logging

import stripe

from . import db

log = logging.getLogger("webhooks")


def subscription_status(subscription_id):
    """Ask Stripe for the subscription's real status (e.g. 'trialing', 'active').

    Checkout reports a trial subscription as payment_status='paid' even though nothing was
    charged yet, so for subscriptions we trust the Subscription object instead.
    """
    try:
        sub = stripe.Subscription.retrieve(subscription_id)
        return sub["status"]
    except stripe.StripeError as e:
        log.warning("Could not fetch subscription %s: %s", subscription_id, e)
        return None


def handle_event(event):
    """Apply one verified Stripe event to our database. Safe to call twice for the same event."""
    if not db.mark_event_processed(event["id"], event["type"]):
        log.info("Duplicate event %s ignored", event["id"])
        return "duplicate"

    obj = event["data"]["object"]
    etype = event["type"]

    if etype == "checkout.session.completed":
        order_id = (obj.get("metadata") or {}).get("order_id")
        if not order_id:
            return "ignored"
        fields = {"checkout_session_id": obj["id"]}
        if obj.get("payment_intent"):
            fields["payment_intent_id"] = obj["payment_intent"]
        if obj.get("customer"):
            fields["customer_id"] = obj["customer"]
        if obj.get("subscription"):
            fields["subscription_id"] = obj["subscription"]
            # Subscriptions: use Stripe's subscription status (trialing, active, ...).
            fields["status"] = subscription_status(obj["subscription"]) or (
                "trialing" if obj.get("payment_status") == "no_payment_required" else "active")
        elif obj.get("payment_status") == "paid":
            # One-off card payments are paid now; delayed methods (e.g. bank debits) arrive
            # later via checkout.session.async_payment_succeeded.
            fields["status"] = "paid"
        db.update_order(order_id, **fields)
        return "updated"

    if etype == "checkout.session.async_payment_succeeded":
        order_id = (obj.get("metadata") or {}).get("order_id")
        if order_id:
            db.update_order(order_id, status="paid")
        return "updated"

    if etype == "checkout.session.async_payment_failed":
        order_id = (obj.get("metadata") or {}).get("order_id")
        if order_id:
            db.update_order(order_id, status="failed")
        return "updated"

    if etype in ("customer.subscription.updated", "customer.subscription.deleted"):
        # Keeps our order in step when a trial ends, a renewal fails, or the customer cancels
        # in the Customer portal.
        order = db.find_order_by_subscription(obj.get("id"))
        if order:
            status = "canceled" if etype == "customer.subscription.deleted" else obj.get("status")
            if obj.get("cancel_at_period_end") and status in ("active", "trialing"):
                status = f"{status} (cancels at period end)"
            db.update_order(order["id"], status=status)
        return "updated"

    if etype == "charge.refunded":
        order = db.find_order_by_payment_intent(obj.get("payment_intent"))
        if order:
            refunded = obj.get("amount_refunded", 0)
            status = "refunded" if refunded >= obj.get("amount", 0) else "partially_refunded"
            db.update_order(order["id"], refunded_amount=refunded, status=status)
        return "updated"

    # Events we don't use are still acknowledged with 200, so Stripe doesn't keep retrying them.
    return "ignored"
