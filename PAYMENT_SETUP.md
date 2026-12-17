# RENTOZI / RENT-KRO — Razorpay Payment Integration Guide

> **Important Mode Notice:** Payments default to **Razorpay Test Mode** (`RAZORPAY_MODE=test`, `RAZORPAY_LIVE_APPROVED=False`). Manual UPI confirmation is a legacy fallback only and is **not** an automated payment gateway. Live payments remain disabled until Razorpay KYB/account verification and explicit `RAZORPAY_LIVE_APPROVED=True` sign-off.

---

## 1. Environment Variables

Configure these strictly on the Django backend:

```bash
RAZORPAY_MODE=test
RAZORPAY_LIVE_APPROVED=False
RAZORPAY_KEY_ID=rzp_test_your_key_id
RAZORPAY_KEY_SECRET=your_razorpay_test_key_secret
RAZORPAY_WEBHOOK_SECRET=your_razorpay_webhook_secret
RAZORPAY_ROUTE_ENABLED=False

# Configurable fee rates (stored in backend env / PlatformConfig table)
RENTOZI_COMMISSION_RATE=5.0
RENTOZI_PLATFORM_FEE_RATE=0.0
```

Never place `RAZORPAY_KEY_SECRET` or `RAZORPAY_WEBHOOK_SECRET` inside frontend `.env` files or React code.

---

## 2. Backend Endpoints

| Endpoint | Method | Access | Purpose |
| :--- | :--- | :--- | :--- |
| `/api/payments/` | `GET` | Renter / Owner / Admin | List payment history scoped to participant orders |
| `/api/payments/{id}/` | `GET` | Renter / Owner / Admin | Retrieve single payment status, fee breakdown & timestamps |
| `/api/payments/create-order/` | `POST` | Order Renter / Admin | Lock item, verify availability, compute DB paise total, create Razorpay order |
| `/api/payments/verify/` | `POST` | Order Renter / Admin | Verify HMAC-SHA256 signature + fetch live Razorpay status before updating state |
| `/api/payments/webhook/` | `POST` | Razorpay (Signed) | Idempotent webhook processing (`payment.captured`, `payment.failed`, `order.paid`, `refund.processed`) |
| `/api/payments/refund/` | `POST` | Item Owner / Admin | Initiate Razorpay refund for deposit return or pre-handover cancellation |

---

## 3. Server-Side Pricing & Financial Records

All currency math uses `Decimal` and integer **paise** (`1 INR = 100 paise`) computed exclusively from database records:

$$\text{Total Payable} = \text{Rental Price} + \text{Applicable Platform Fee} + \text{Security Deposit}$$

- Rates come from the active `PlatformConfig` row in `backend/api/models.py` (falling back to `RENTOZI_COMMISSION_RATE` / `RENTOZI_PLATFORM_FEE_RATE`).
- Owner commission is calculated **strictly on the rental fee**—never on the refundable security deposit.
- `Payment`, `Refund`, `PaymentWebhookEvent`, and `CommissionRecord` store separated totals (`rental_fee_paise`, `platform_fee_paise`, `security_deposit_paise`, `commission_paise`) and strip any card/token fields from gateway payloads.
- Security deposits are tracked separately with refund state; RENTOZI does **not** claim licensed escrow functionality.

---

## 4. Payment States vs. Rental Lifecycle States

Payment status is tracked independently (`PENDING`, `AUTHORIZED`, `CAPTURED`, `FAILED`, `REFUND_PENDING`, `PARTIALLY_REFUNDED`, `REFUNDED`, `DISPUTED`) from rental lifecycle state (`AWAITING_PAYMENT`, `READY_FOR_PICKUP`, `RENTAL_IN_PROGRESS`, `RETURN_PENDING_CONFIRMATION`, `DEPOSIT_REFUND_PENDING_CONFIRMATION`, `DEPOSIT_REFUND_COMPLETED`, `DISPUTED`, `CANCELLED`).

- Physical pickup (`confirm-handover` / `verify-pickup`) is blocked (`PAYMENT_NOT_VERIFIED`) until payment reaches `CAPTURED`.
- If Razorpay returns `AUTHORIZED`, the order waits until capture (`payment.captured` / `order.paid` webhook) before unlocking pickup.

---

## 5. Razorpay Dashboard & Route Checklist

1. Create a Razorpay Test Mode API Key pair (`rzp_test_...`) in **Settings -> API Keys**.
2. Create a Webhook in **Settings -> Webhooks** pointing to:
   `https://<your-backend-domain>/api/payments/webhook/`
3. Subscribe to:
   - `payment.captured`
   - `payment.failed`
   - `order.paid`
   - `refund.processed`
4. **Razorpay Route / Marketplace Settlement**: Split transfers remain disabled (`RAZORPAY_ROUTE_ENABLED=False`) until Razorpay approves your marketplace onboarding, linked seller KYC (`StudentProfile.razorpay_account_id`), and `razorpay_route_approved` status per owner.
