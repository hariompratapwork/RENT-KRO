import hashlib
import hmac
from typing import Any, Dict, Optional

import razorpay
from django.conf import settings


SENSITIVE_GATEWAY_KEYS = frozenset({'card', 'card_id', 'token', 'token_id', 'emi', 'cvv', 'number', 'expiry_month', 'expiry_year'})


def sanitize_gateway_payload(data: Any) -> Any:
    """Strip any card/token/sensitive instrument fields so card data is never persisted."""
    if isinstance(data, dict):
        return {
            k: sanitize_gateway_payload(v)
            for k, v in data.items()
            if str(k).lower() not in SENSITIVE_GATEWAY_KEYS
        }
    if isinstance(data, list):
        return [sanitize_gateway_payload(item) for item in data]
    return data


class PaymentGatewayError(Exception):
    """Base error raised by the payment gateway adapter."""


class PaymentGatewayConfigError(PaymentGatewayError):
    """Raised when Razorpay credentials or mode configuration are missing or unsafe."""


class PaymentSignatureError(PaymentGatewayError):
    """Raised when a Razorpay payment or webhook signature fails verification."""


class RazorpayAdapter:
    """
    Modular Razorpay payment gateway adapter.
    Keeps secrets exclusively on the backend and enforces Test Mode by default.
    """

    def __init__(
        self,
        key_id: Optional[str] = None,
        key_secret: Optional[str] = None,
        webhook_secret: Optional[str] = None,
        mode: Optional[str] = None,
        route_enabled: Optional[bool] = None,
    ):
        self.key_id = (key_id if key_id is not None else getattr(settings, 'RAZORPAY_KEY_ID', '')).strip()
        self.key_secret = (key_secret if key_secret is not None else getattr(settings, 'RAZORPAY_KEY_SECRET', '')).strip()
        self.webhook_secret = (
            webhook_secret if webhook_secret is not None else getattr(settings, 'RAZORPAY_WEBHOOK_SECRET', '')
        ).strip()
        self.mode = (mode if mode is not None else getattr(settings, 'RAZORPAY_MODE', 'test')).strip().lower()
        self.route_enabled = (
            route_enabled if route_enabled is not None else bool(getattr(settings, 'RAZORPAY_ROUTE_ENABLED', False))
        )

    def validate_mode_and_keys(self, require_api_keys: bool = True) -> None:
        if self.mode not in ('test', 'live'):
            raise PaymentGatewayConfigError(f"Unsupported RAZORPAY_MODE '{self.mode}'. Expected 'test' or 'live'.")

        if self.mode == 'live' and not bool(getattr(settings, 'RAZORPAY_LIVE_APPROVED', False)):
            raise PaymentGatewayConfigError(
                'Live Razorpay payments are disabled. Keep RAZORPAY_MODE=test until live testing is approved.'
            )

        if require_api_keys and (not self.key_id or not self.key_secret):
            raise PaymentGatewayConfigError(
                'Razorpay credentials are not configured on the backend (RAZORPAY_KEY_ID / RAZORPAY_KEY_SECRET).'
            )

        if self.key_id:
            if self.mode == 'test' and self.key_id.startswith('rzp_live_'):
                raise PaymentGatewayConfigError(
                    'Refusing to use a live Razorpay key while RAZORPAY_MODE=test.'
                )
            if self.mode == 'live' and self.key_id.startswith('rzp_test_'):
                raise PaymentGatewayConfigError(
                    'Refusing to use a test Razorpay key while RAZORPAY_MODE=live.'
                )

    def _client(self):
        self.validate_mode_and_keys(require_api_keys=True)
        return razorpay.Client(auth=(self.key_id, self.key_secret))

    def create_order(
        self,
        amount_paise: int,
        receipt: str,
        currency: str = 'INR',
        notes: Optional[Dict[str, Any]] = None,
        seller_account_id: str = '',
        seller_route_approved: bool = False,
        seller_transfer_amount_paise: int = 0,
    ) -> Dict[str, Any]:
        if amount_paise <= 0:
            raise PaymentGatewayError('Order amount must be positive.')

        payload: Dict[str, Any] = {
            'amount': int(amount_paise),
            'currency': currency,
            'receipt': receipt[:40],
            'notes': notes or {},
        }

        # Optional Razorpay Route split settlement (subject to provider approval)
        if (
            self.route_enabled
            and seller_route_approved
            and seller_account_id
            and seller_transfer_amount_paise > 0
        ):
            payload['transfers'] = [
                {
                    'account': seller_account_id,
                    'amount': int(seller_transfer_amount_paise),
                    'currency': currency,
                    'notes': {'purpose': 'rental_fee_settlement', 'receipt': receipt[:40]},
                    'on_hold': 0,
                }
            ]

        client = self._client()
        try:
            return client.order.create(data=payload)
        except PaymentGatewayError:
            raise
        except Exception as exc:
            raise PaymentGatewayError(f'Razorpay create order failed: {exc}') from exc

    def verify_payment_signature(
        self,
        razorpay_order_id: str,
        razorpay_payment_id: str,
        razorpay_signature: str,
    ) -> bool:
        self.validate_mode_and_keys(require_api_keys=True)
        if not razorpay_order_id or not razorpay_payment_id or not razorpay_signature:
            raise PaymentSignatureError('Missing Razorpay order_id, payment_id, or signature.')

        message = f'{razorpay_order_id}|{razorpay_payment_id}'.encode('utf-8')
        expected = hmac.new(
            self.key_secret.encode('utf-8'),
            message,
            hashlib.sha256,
        ).hexdigest()

        if not hmac.compare_digest(expected, razorpay_signature.strip()):
            raise PaymentSignatureError('Invalid Razorpay payment signature.')
        return True

    def verify_webhook_signature(self, raw_body: bytes, signature: str) -> bool:
        if not self.webhook_secret:
            raise PaymentGatewayConfigError('RAZORPAY_WEBHOOK_SECRET is not configured on the backend.')
        if not signature:
            raise PaymentSignatureError('Missing X-Razorpay-Signature header.')

        expected = hmac.new(
            self.webhook_secret.encode('utf-8'),
            raw_body,
            hashlib.sha256,
        ).hexdigest()

        if not hmac.compare_digest(expected, signature.strip()):
            raise PaymentSignatureError('Invalid Razorpay webhook signature.')
        return True

    def fetch_payment(self, razorpay_payment_id: str) -> Dict[str, Any]:
        """Fetch authoritative payment status and amount directly from Razorpay."""
        if not razorpay_payment_id:
            raise PaymentGatewayError('Missing razorpay_payment_id.')
        client = self._client()
        try:
            return client.payment.fetch(razorpay_payment_id)
        except PaymentGatewayError:
            raise
        except Exception as exc:
            raise PaymentGatewayError(f'Razorpay fetch payment failed: {exc}') from exc

    def refund_payment(
        self,
        razorpay_payment_id: str,
        amount_paise: int,
        notes: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if not razorpay_payment_id:
            raise PaymentGatewayError('Cannot refund: missing razorpay_payment_id.')
        if amount_paise <= 0:
            raise PaymentGatewayError('Refund amount must be positive.')

        client = self._client()
        try:
            return client.payment.refund(
                razorpay_payment_id,
                {
                    'amount': int(amount_paise),
                    'notes': notes or {},
                },
            )
        except PaymentGatewayError:
            raise
        except Exception as exc:
            raise PaymentGatewayError(f'Razorpay refund failed: {exc}') from exc


def get_razorpay_adapter() -> RazorpayAdapter:
    return RazorpayAdapter()
