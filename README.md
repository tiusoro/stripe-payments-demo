# Stripe Payments Demo

A small, well-tested **Stripe integration in Python (FastAPI)** showing how to take payments the safe way:
one-off payments, subscriptions with a free trial, signature-verified webhooks, duplicate-safe processing,
idempotent retries and refunds. Runs in **Stripe test mode only**.

The demo is a small **Stripe Made Simple Store** selling two products: a **Starter Guide (PDF)** for a
$15 one-off payment, and a **Pro Monthly** plan at $9/month after a 7-day free trial.

Built by [Anthony Usoro](https://github.com/tiusoro), **Stripe Certified Associate Architect**
([verify](https://www.credential.net/faaa26d1-e8dc-46f4-94a0-89a928371731)) and creator of the
[Stripe Made Simple](https://www.youtube.com/watch?v=72GP6kTIdNk&list=PLIsQU56WFbYs) series.

⭐ **If this project helped you, please give it a star — it helps others find it.**

![tests](https://github.com/tiusoro/stripe-payments-demo/actions/workflows/tests.yml/badge.svg)

## What this shows

| Practice | Where | Why it matters |
|---|---|---|
| Prices set on the server | `app/main.py` | Customers can't change what they pay |
| Stripe Checkout (payment + subscription modes) | `/checkout/one-time`, `/checkout/subscription` | PCI scope stays minimal: card details never touch this server |
| 7-day free trial + Customer portal | `subscription_data`, `/portal` | Customers manage their own plan |
| Real subscription status | `customer.subscription.*` webhooks | Orders show **trialing / active / canceled** exactly as Stripe does |
| Webhooks are the source of truth | `app/webhooks.py` | Orders are marked paid by Stripe's event, not the browser redirect |
| Signature verification on the raw body | `/webhook` | Fake "payment succeeded" requests are rejected |
| Duplicate events ignored | `processed_events` table | Stripe may send an event twice; we never process it twice |
| Idempotency keys | Checkout and refund calls | A retry or double-click can't charge or refund twice |
| Our order ID in Stripe metadata | `metadata.order_id` | Easy reconciliation between Stripe and our database |
| Delayed payment methods handled | `async_payment_succeeded / failed` | Bank debits are only "paid" when Stripe confirms |
| Full and partial refunds | `/admin` | Refund status is updated from `charge.refunded` webhooks |
| Store-style UI built with no outside files | `app/main.py` (`STYLE`, `BOOK_COVER`) | The page looks like a real shop and loads nothing from other sites |
| Automated tests (no real keys needed) | `tests/`, GitHub Actions | Every push is checked |

## Screenshots

| Stripe Made Simple Store | Stripe Checkout with 7-day trial |
|---|---|
| ![Stripe Made Simple Store](docs/screenshots/1-shop.png) | ![Checkout](docs/screenshots/2-checkout-trial.png) |

| Subscription started: status **trialing** | Customer cancelled in the portal: status updated by webhook |
|---|---|
| ![Subscription success](docs/screenshots/2-subscription-success.png) | ![Cancels at period end](docs/screenshots/5-admin-cancels-at-period-end.png) |

| Admin: paid, partially refunded and abandoned orders | Server log: checkout, webhooks (200 OK) and refund |
|---|---|
| ![Admin orders](docs/screenshots/3-admin-orders.png) | ![Server log](docs/screenshots/4-server-log.png) |

*All screenshots are from real runs in a Stripe sandbox (test mode).*

## How it works

```mermaid
flowchart LR
    A[Customer clicks Buy] --> B[Server creates Checkout Session<br/>price + order_id + idempotency key]
    B --> C[Stripe Checkout page]
    C --> D[Stripe sends webhook]
    D --> E{Signature valid?}
    E -- No --> F[400 rejected]
    E -- Yes --> G{Event seen before?}
    G -- Yes --> H[Ignored as duplicate]
    G -- No --> I[Order marked paid, or subscription status saved]
    I --> J[Admin: full or partial refund]
    J --> K[charge.refunded webhook updates the order]
```

## Run it yourself (about 10 minutes)

These are the exact steps used on Windows with VS Code and Git Bash (they work the same on Mac/Linux without `.exe`).

1. **Get test keys:** in the [Stripe Dashboard](https://dashboard.stripe.com/test/apikeys), switch to your **sandbox / test mode** and copy the secret key (`sk_test_...`).
2. **Install and configure**
   ```bash
   git clone https://github.com/tiusoro/stripe-payments-demo.git
   cd stripe-payments-demo
   pip install -r requirements.txt
   cp .env.example .env     # then paste your sk_test_ key into .env
   ```
3. **Install the [Stripe CLI](https://docs.stripe.com/stripe-cli):** on Windows, download the `windows_x86_64.zip` from the
   [releases page](https://github.com/stripe/stripe-cli/releases/latest) and put `stripe.exe` in the project folder
   (it's already in `.gitignore`). In Git Bash run it as `./stripe.exe`.
4. **Log in to your sandbox**
   ```bash
   ./stripe.exe login
   ```
5. **Forward webhooks to your laptop** (newer CLI versions require the event list):
   ```bash
   ./stripe.exe listen --events checkout.session.completed,checkout.session.async_payment_succeeded,checkout.session.async_payment_failed,customer.subscription.updated,customer.subscription.deleted,charge.refunded --forward-to localhost:8000/webhook
   ```
   Copy the `whsec_...` value it prints into `STRIPE_WEBHOOK_SECRET` in `.env`, and keep this terminal open.
6. **Start the app** in a second terminal
   ```bash
   uvicorn app.main:app --reload
   ```
7. Open http://localhost:8000. Click **Buy now** on the Starter Guide, or **Start free trial** on Pro Monthly,
   and pay with test card **4242 4242 4242 4242** (any future date, any CVC).
   Then open `/admin`: one-off orders turn **paid**, trials show **trialing**. Try a partial refund, and cancel a
   trial from **Manage my subscription** to see it turn **canceled**.

Try `4000 0025 0000 3155` to see 3D Secure, and `4000 0000 0000 0002` for a declined card.

Never commit `.env` or share screenshots that show `sk_test_...` or `whsec_...` values.

## Run the tests

```bash
pytest -q
```

The tests fake Stripe's API and sign webhooks locally, so they need no internet and no real keys.

## Notes

- Test mode only: the app refuses to start with an `sk_live_` key.
- `/admin` has no login. It's a local demo, so don't deploy it publicly as-is.
- In production you'd add authentication, a real database, logging/alerting on webhook failures,
  and Stripe Tax and Radar rules as needed.
