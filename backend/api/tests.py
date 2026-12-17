from datetime import date, timedelta
import hashlib
import hmac
import json
import re
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from .models import (
    AuditLog,
    Availability,
    Campus,
    CommissionRecord,
    EmailOTP,
    Favorite,
    Notification,
    Payment,
    PaymentWebhookEvent,
    PlatformConfig,
    Refund,
    RentalItem,
    RentalOrder,
    RentalRequest,
    StudentProfile,
)

User = get_user_model()


def _extract_otp_from_outbox(index=-1) -> str:
    body = mail.outbox[index].body
    match = re.search(r'\b(\d{6})\b', body)
    assert match, f'Expected 6-digit OTP in email body: {body}'
    return match.group(1)


def _sign_razorpay_payment(order_id: str, payment_id: str, secret: str) -> str:
    return hmac.new(
        secret.encode('utf-8'),
        f'{order_id}|{payment_id}'.encode('utf-8'),
        hashlib.sha256,
    ).hexdigest()


def _sign_razorpay_webhook(raw_body: bytes, secret: str) -> str:
    return hmac.new(
        secret.encode('utf-8'),
        raw_body,
        hashlib.sha256,
    ).hexdigest()


@override_settings(
    RAZORPAY_MODE='test',
    RAZORPAY_KEY_ID='rzp_test_rentozi_key',
    RAZORPAY_KEY_SECRET='test_secret_rentozi_12345',
    RAZORPAY_WEBHOOK_SECRET='test_webhook_secret_67890',
    OTP_RESEND_COOLDOWN_SECONDS=0,
)
class RentoziEndToEndTests(APITestCase):
    def setUp(self):
        self.campus = Campus.objects.create(
            id='marwadi',
            name='Marwadi University',
            short_name='MU Rajkot',
            city='Rajkot',
            student_count='12,000+',
        )
        self.admin_user = User.objects.create_superuser(
            username='admin@marwadi.ac.in',
            email='admin@marwadi.ac.in',
            password='AdminStrongPassword!99',
        )
        self.admin_profile = StudentProfile.objects.create(
            user=self.admin_user,
            email='admin@marwadi.ac.in',
            name='Campus Admin',
            enrollment_number='ADMIN0001',
            gr_number='GRADMIN01',
            verified_student=True,
            is_otp_verified=True,
        )

    def _register_and_verify(self, email: str, name: str, enroll: str, gr: str, password: str = 'StrongPass!23'):
        reg_resp = self.client.post(
            '/api/auth/register/',
            {
                'full_name': name,
                'email': email,
                'enrollment_number': enroll,
                'gr_number': gr,
                'password': password,
            },
            format='json',
        )
        self.assertEqual(reg_resp.status_code, status.HTTP_201_CREATED, reg_resp.data)
        self.assertNotIn('test_otp', reg_resp.data)

        # Must remain unverified until OTP verification succeeds
        profile = StudentProfile.objects.get(email=email)
        self.assertFalse(profile.verified_student)
        self.assertFalse(profile.is_otp_verified)
        self.assertFalse(profile.user.is_active)

        # Login before OTP verification must be rejected
        pre_login = self.client.post('/api/auth/login/', {'email': email, 'password': password}, format='json')
        self.assertEqual(pre_login.status_code, status.HTTP_403_FORBIDDEN)

        # Fixed fallback OTP '1234' must fail
        bad_otp = self.client.post('/api/auth/verify-email/', {'email': email, 'otp': '1234'}, format='json')
        self.assertEqual(bad_otp.status_code, status.HTTP_400_BAD_REQUEST)

        # Verify with actual emailed OTP
        otp_code = _extract_otp_from_outbox()
        verify_resp = self.client.post('/api/auth/verify-email/', {'email': email, 'otp': otp_code}, format='json')
        self.assertEqual(verify_resp.status_code, status.HTTP_200_OK, verify_resp.data)
        self.assertIn('access', verify_resp.data)

        profile.refresh_from_db()
        self.assertTrue(profile.verified_student)
        self.assertTrue(profile.is_otp_verified)
        self.assertTrue(profile.user.is_active)

        # Single-use OTP: reusing same OTP must fail
        reuse_resp = self.client.post('/api/auth/verify-email/', {'email': email, 'otp': otp_code}, format='json')
        self.assertEqual(reuse_resp.status_code, status.HTTP_400_BAD_REQUEST)

        return verify_resp.data['access'], profile

    def _auth_header(self, token: str):
        self.client.force_authenticate(user=None)
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')

    def test_auth_registration_login_otp_expiry_and_rate_limit(self):
        # Reject non-.ac.in email
        bad_domain = self.client.post(
            '/api/auth/register/',
            {
                'full_name': 'External User',
                'email': 'user@gmail.com',
                'enrollment_number': '22EN0001',
                'gr_number': 'GR0001',
                'password': 'StrongPass!23',
            },
            format='json',
        )
        self.assertEqual(bad_domain.status_code, status.HTTP_400_BAD_REQUEST)

        token, owner_profile = self._register_and_verify(
            'owner@marwadi.ac.in', 'Aarav Owner', '22EN1001', 'GR1001'
        )
        # Login succeeds after verification
        login_resp = self.client.post(
            '/api/auth/login/',
            {'email': 'owner@marwadi.ac.in', 'password': 'StrongPass!23'},
            format='json',
        )
        self.assertEqual(login_resp.status_code, status.HTTP_200_OK)
        self.assertIn('access', login_resp.data)

        # Public me endpoint requires auth
        self.client.credentials()
        self.assertEqual(self.client.get('/api/auth/me/').status_code, status.HTTP_401_UNAUTHORIZED)

        self._auth_header(token)
        me = self.client.get('/api/auth/me/')
        self.assertEqual(me.status_code, status.HTTP_200_OK)
        self.assertEqual(me.data['email'], 'owner@marwadi.ac.in')
        self.assertNotIn('enrollment_number', me.data)
        self.assertNotIn('gr_number', me.data)

        # OTP expiry check
        self.client.credentials()
        self.client.post('/api/auth/send-otp/', {'email': 'owner@marwadi.ac.in'}, format='json')
        expired_code = _extract_otp_from_outbox()
        otp_obj = EmailOTP.objects.filter(email='owner@marwadi.ac.in', is_used=False).first()
        otp_obj.expires_at = timezone.now() - timedelta(minutes=1)
        otp_obj.save(update_fields=['expires_at'])
        exp_resp = self.client.post(
            '/api/auth/verify-otp/', {'email': 'owner@marwadi.ac.in', 'otp': expired_code}, format='json'
        )
        self.assertEqual(exp_resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('expired', exp_resp.data['error'].lower())

        # Cooldown rate limit test (fresh email to verify first send succeeds and immediate second hits 429)
        with override_settings(OTP_RESEND_COOLDOWN_SECONDS=60):
            r1 = self.client.post('/api/auth/send-otp/', {'email': 'ratelimit@marwadi.ac.in'}, format='json')
            self.assertEqual(r1.status_code, status.HTTP_200_OK)
            r2 = self.client.post('/api/auth/send-otp/', {'email': 'ratelimit@marwadi.ac.in'}, format='json')
            self.assertEqual(r2.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    def test_listing_permissions_and_private_fields(self):
        owner_token, _ = self._register_and_verify('owner1@marwadi.ac.in', 'Owner One', '22EN2001', 'GR2001')
        other_token, _ = self._register_and_verify('other@marwadi.ac.in', 'Other Student', '22EN2002', 'GR2002')

        # Unauthenticated listing create blocked
        self.client.credentials()
        unauth_create = self.client.post(
            '/api/items/',
            {
                'title': 'Canon EOS M50',
                'category': 'Photography',
                'price_per_day': 300,
                'security_deposit': 1500,
                'location': 'Library',
                'image_url': '/instax-camera.png',
            },
            format='json',
        )
        self.assertEqual(unauth_create.status_code, status.HTTP_401_UNAUTHORIZED)

        # Authenticated listing creation succeeds
        self._auth_header(owner_token)
        create_resp = self.client.post(
            '/api/items/',
            {
                'title': 'Canon EOS M50',
                'category': 'Photography',
                'price_per_day': 300,
                'security_deposit': 1500,
                'location': 'Library',
                'image_url': '/instax-camera.png',
            },
            format='json',
        )
        self.assertEqual(create_resp.status_code, status.HTTP_201_CREATED, create_resp.data)
        item_id = create_resp.data['id']

        # Public list omits private owner details
        self.client.credentials()
        public_detail = self.client.get(f'/api/items/{item_id}/')
        self.assertEqual(public_detail.status_code, status.HTTP_200_OK)
        owner_data = public_detail.data['owner']
        self.assertNotIn('email', owner_data)
        self.assertNotIn('enrollment_number', owner_data)
        self.assertNotIn('gr_number', owner_data)
        self.assertNotIn('upi_id', owner_data)

        # Non-owner cannot edit listing
        self._auth_header(other_token)
        forbidden_edit = self.client.patch(f'/api/items/{item_id}/', {'price_per_day': 1}, format='json')
        self.assertEqual(forbidden_edit.status_code, status.HTTP_403_FORBIDDEN)

        # Owner can edit listing
        self._auth_header(owner_token)
        owner_edit = self.client.patch(f'/api/items/{item_id}/', {'price_per_day': 350}, format='json')
        self.assertEqual(owner_edit.status_code, status.HTTP_200_OK)
        self.assertEqual(float(owner_edit.data['pricePerDay']), 350.0)

    def test_marketplace_requests_overlap_and_full_razorpay_lifecycle(self):
        owner_token, owner_profile = self._register_and_verify(
            'seller@marwadi.ac.in', 'Seller Student', '22EN3001', 'GR3001'
        )
        renter_token, renter_profile = self._register_and_verify(
            'buyer@marwadi.ac.in', 'Buyer Student', '22EN3002', 'GR3002'
        )
        stranger_token, _ = self._register_and_verify(
            'stranger@marwadi.ac.in', 'Stranger Student', '22EN3003', 'GR3003'
        )

        # Owner creates item
        self._auth_header(owner_token)
        item_resp = self.client.post(
            '/api/items/',
            {
                'title': 'MacBook Air M2',
                'category': 'Electronics',
                'price_per_day': 400,
                'security_deposit': 2000,
                'location': 'Hostel Block B',
                'image_url': '/laptop.png',
            },
            format='json',
        )
        self.assertEqual(item_resp.status_code, status.HTTP_201_CREATED)
        item_id = item_resp.data['id']

        start_d = (date.today() + timedelta(days=2)).isoformat()
        end_d = (date.today() + timedelta(days=4)).isoformat()  # 2 days -> ₹800 + ₹2000 deposit = ₹2800

        # Renter creates rental request
        self._auth_header(renter_token)
        req_resp = self.client.post(
            '/api/requests/',
            {
                'itemId': item_id,
                'durationMode': 'DAILY',
                'durationValue': 2,
                'startDate': start_d,
                'endDate': end_d,
            },
            format='json',
        )
        self.assertEqual(req_resp.status_code, status.HTTP_201_CREATED, req_resp.data)
        req_id = req_resp.data['id']
        self.assertEqual(float(req_resp.data['quotedRentalFee']), 800.0)
        self.assertEqual(float(req_resp.data['quotedSecurityDeposit']), 2000.0)

        # Renter cannot accept own request
        self.assertEqual(self.client.post(f'/api/requests/{req_id}/accept/', {}, format='json').status_code, 403)

        # Owner accepts request -> creates RentalOrder
        self._auth_header(owner_token)
        accept_resp = self.client.post(f'/api/requests/{req_id}/accept/', {}, format='json')
        self.assertEqual(accept_resp.status_code, status.HTTP_200_OK, accept_resp.data)
        order_id = accept_resp.data['order']['orderId']
        self.assertEqual(float(accept_resp.data['order']['totalPaid']), 2800.0)
        self.assertEqual(float(accept_resp.data['order']['commissionAmount']), 40.0)  # 5% of 800 only

        # Overlapping booking on same dates must be blocked (409)
        self._auth_header(stranger_token)
        overlap_req = self.client.post(
            '/api/requests/',
            {
                'itemId': item_id,
                'durationMode': 'DAILY',
                'durationValue': 1,
                'startDate': (date.today() + timedelta(days=3)).isoformat(),
                'endDate': (date.today() + timedelta(days=5)).isoformat(),
            },
            format='json',
        )
        self.assertEqual(overlap_req.status_code, status.HTTP_409_CONFLICT)

        overlap_direct_order = self.client.post(
            '/api/orders/',
            {
                'itemId': item_id,
                'durationMode': 'DAILY',
                'durationValue': 1,
                'startDate': start_d,
                'endDate': end_d,
                # Attempt price tampering
                'rentalFee': 1,
                'securityDeposit': 0,
                'totalPaid': 1,
            },
            format='json',
        )
        self.assertEqual(overlap_direct_order.status_code, status.HTTP_409_CONFLICT)

        # Non-overlapping future dates should still allow order creation with server-side prices ignoring frontend totals
        future_start = (date.today() + timedelta(days=10)).isoformat()
        future_end = (date.today() + timedelta(days=12)).isoformat()
        tamper_order = self.client.post(
            '/api/orders/',
            {
                'itemId': item_id,
                'durationMode': 'DAILY',
                'durationValue': 1,  # tampered durationValue vs 2-day date span
                'startDate': future_start,
                'endDate': future_end,
                'rentalFee': 1,
                'securityDeposit': 1,
                'totalPaid': 2,
                'commissionAmount': 0,
            },
            format='json',
        )
        self.assertEqual(tamper_order.status_code, status.HTTP_201_CREATED, tamper_order.data)
        self.assertEqual(float(tamper_order.data['rentalFee']), 800.0)
        self.assertEqual(float(tamper_order.data['securityDeposit']), 2000.0)
        self.assertEqual(float(tamper_order.data['totalPaid']), 2800.0)
        self.assertEqual(float(tamper_order.data['commissionAmount']), 40.0)

        # Unauthorized access checks on original order
        self.client.credentials()
        self.assertEqual(self.client.get(f'/api/orders/{order_id}/').status_code, status.HTTP_401_UNAUTHORIZED)
        self._auth_header(stranger_token)
        self.assertIn(
            self.client.get(f'/api/orders/{order_id}/').status_code,
            (status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND),
        )

        # Handover MUST fail before verified payment capture
        self._auth_header(renter_token)
        blocked_handover = self.client.post(f'/api/orders/{order_id}/confirm-handover/', {}, format='json')
        self.assertEqual(blocked_handover.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(blocked_handover.data['code'], 'PAYMENT_NOT_VERIFIED')

        # Razorpay create-order (mocking gateway HTTP call)
        with patch('api.payments.razorpay_adapter.razorpay.Client') as MockClient:
            MockClient.return_value.order.create.return_value = {
                'id': 'order_RzpTest001',
                'amount': 280000,
                'currency': 'INR',
                'status': 'created',
            }
            rzp_create = self.client.post('/api/payments/create-order/', {'orderId': order_id}, format='json')
        self.assertEqual(rzp_create.status_code, status.HTTP_201_CREATED, rzp_create.data)
        payment_id = rzp_create.data['payment']['id']
        self.assertEqual(rzp_create.data['razorpay']['amount'], 280000)
        self.assertEqual(rzp_create.data['razorpay']['mode'], 'test')

        # Stranger cannot read private payment details
        self._auth_header(stranger_token)
        self.assertEqual(self.client.get(f'/api/payments/{payment_id}/').status_code, status.HTTP_403_FORBIDDEN)

        # Invalid signature rejection
        self._auth_header(renter_token)
        bad_verify = self.client.post(
            '/api/payments/verify/',
            {
                'razorpay_order_id': 'order_RzpTest001',
                'razorpay_payment_id': 'pay_RzpTest001',
                'razorpay_signature': 'invalid_tampered_sig',
            },
            format='json',
        )
        self.assertEqual(bad_verify.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(bad_verify.data['code'], 'INVALID_SIGNATURE')
        payment_obj = Payment.objects.get(pk=payment_id)
        self.assertEqual(payment_obj.status, 'FAILED')

        # Valid Razorpay signature verification + authoritative Razorpay payment status fetch (card info stripped)
        valid_sig = _sign_razorpay_payment('order_RzpTest001', 'pay_RzpTest001', 'test_secret_rentozi_12345')
        with patch('api.payments.razorpay_adapter.razorpay.Client') as MockClient:
            MockClient.return_value.payment.fetch.return_value = {
                'id': 'pay_RzpTest001',
                'order_id': 'order_RzpTest001',
                'amount': 280000,
                'currency': 'INR',
                'status': 'captured',
                'method': 'card',
                'card': {'id': 'card_secret_123', 'last4': '1111', 'network': 'Visa'},
            }
            good_verify = self.client.post(
                '/api/payments/verify/',
                {
                    'razorpay_order_id': 'order_RzpTest001',
                    'razorpay_payment_id': 'pay_RzpTest001',
                    'razorpay_signature': valid_sig,
                },
                format='json',
            )
        self.assertEqual(good_verify.status_code, status.HTTP_200_OK, good_verify.data)
        self.assertEqual(good_verify.data['payment']['status'], 'CAPTURED')
        self.assertEqual(good_verify.data['order']['paymentStatus'], 'CAPTURED')
        self.assertEqual(good_verify.data['order']['status'], 'READY_FOR_PICKUP')

        # Confirm card data was NEVER stored & CommissionRecord was recorded separately from deposit
        payment_obj.refresh_from_db()
        self.assertNotIn('card', payment_obj.raw_gateway_response)
        self.assertEqual(CommissionRecord.objects.filter(order_id=order_id).count(), 1)
        comm_rec = CommissionRecord.objects.get(order_id=order_id)
        self.assertEqual(comm_rec.commission_paise, 4000)
        self.assertEqual(comm_rec.security_deposit_paise, 200000)

        # Renter & Owner can retrieve GET /api/payments/{id}/
        pay_get = self.client.get(f'/api/payments/{payment_id}/')
        self.assertEqual(pay_get.status_code, status.HTTP_200_OK)
        self.assertEqual(pay_get.data['status'], 'CAPTURED')
        self.assertTrue(pay_get.data['signatureVerified'])

        # Webhook idempotency & invalid signature test
        self.client.credentials()
        webhook_payload = json.dumps(
            {
                'event': 'payment.captured',
                'created_at': 1796000000,
                'payload': {
                    'payment': {
                        'entity': {
                            'id': 'pay_RzpTest001',
                            'order_id': 'order_RzpTest001',
                            'amount': 280000,
                        }
                    }
                },
            }
        ).encode('utf-8')
        bad_wh = self.client.post(
            '/api/payments/webhook/',
            data=webhook_payload,
            content_type='application/json',
            HTTP_X_RAZORPAY_SIGNATURE='bad_webhook_sig',
        )
        self.assertEqual(bad_wh.status_code, status.HTTP_400_BAD_REQUEST)

        wh_sig = _sign_razorpay_webhook(webhook_payload, 'test_webhook_secret_67890')
        wh1 = self.client.post(
            '/api/payments/webhook/',
            data=webhook_payload,
            content_type='application/json',
            HTTP_X_RAZORPAY_SIGNATURE=wh_sig,
            HTTP_X_RAZORPAY_EVENT_ID='evt_unique_001',
        )
        self.assertEqual(wh1.status_code, status.HTTP_200_OK)
        self.assertEqual(wh1.data['status'], 'processed')

        # Duplicate webhook delivery is idempotent (no duplicate webhook/commission records)
        wh2 = self.client.post(
            '/api/payments/webhook/',
            data=webhook_payload,
            content_type='application/json',
            HTTP_X_RAZORPAY_SIGNATURE=wh_sig,
            HTTP_X_RAZORPAY_EVENT_ID='evt_unique_001',
        )
        self.assertEqual(wh2.status_code, status.HTTP_200_OK)
        self.assertTrue(wh2.data.get('idempotent'))
        self.assertEqual(PaymentWebhookEvent.objects.filter(event_id='evt_unique_001').count(), 1)
        self.assertEqual(CommissionRecord.objects.filter(order_id=order_id).count(), 1)

        # Handover now allowed: renter confirms, then owner confirms -> timer starts
        self._auth_header(renter_token)
        h1 = self.client.post(
            f'/api/orders/{order_id}/confirm-handover/',
            {'checklist': {'screenCondition': True}},
            format='json',
        )
        self.assertEqual(h1.status_code, status.HTTP_200_OK)
        self.assertTrue(h1.data['order']['renterHandoverConfirmed'])
        self.assertFalse(h1.data['order']['ownerHandoverConfirmed'])

        self._auth_header(owner_token)
        h2 = self.client.post(
            f'/api/orders/{order_id}/confirm-handover/',
            {'checklist': {'accessoriesIncluded': True}},
            format='json',
        )
        self.assertEqual(h2.status_code, status.HTTP_200_OK)
        self.assertEqual(h2.data['order']['status'], 'RENTAL_IN_PROGRESS')
        self.assertIsNotNone(h2.data['order']['rentalStartTime'])

        # Return inspection by both parties
        self._auth_header(renter_token)
        r_ret = self.client.post(
            f'/api/orders/{order_id}/return-gadget/',
            {'checklist': {'undamagedReturn': True}},
            format='json',
        )
        self.assertEqual(r_ret.status_code, status.HTTP_200_OK)
        self.assertEqual(r_ret.data['order']['status'], 'RETURN_PENDING_CONFIRMATION')

        self._auth_header(owner_token)
        o_ret = self.client.post(
            f'/api/orders/{order_id}/return-gadget/',
            {'checklist': {'functionalReturn': True}},
            format='json',
        )
        self.assertEqual(o_ret.status_code, status.HTTP_200_OK)
        self.assertEqual(o_ret.data['order']['status'], 'DEPOSIT_REFUND_PENDING_CONFIRMATION')

        # Cannot fake deposit return without verified Razorpay refund
        fake_dep = self.client.post(f'/api/orders/{order_id}/return-deposit-owner/', {}, format='json')
        self.assertEqual(fake_dep.status_code, status.HTTP_400_BAD_REQUEST)

        # Renter cannot trigger Razorpay refund (403)
        self._auth_header(renter_token)
        renter_refund = self.client.post('/api/payments/refund/', {'orderId': order_id}, format='json')
        self.assertEqual(renter_refund.status_code, status.HTTP_403_FORBIDDEN)

        # Owner triggers Razorpay security deposit refund
        self._auth_header(owner_token)
        with patch('api.payments.razorpay_adapter.razorpay.Client') as MockClient:
            MockClient.return_value.payment.refund.return_value = {
                'id': 'rfnd_RzpTest001',
                'payment_id': 'pay_RzpTest001',
                'amount': 200000,
                'status': 'processed',
            }
            ref_resp = self.client.post('/api/payments/refund/', {'orderId': order_id}, format='json')
        self.assertEqual(ref_resp.status_code, status.HTTP_200_OK, ref_resp.data)
        self.assertEqual(ref_resp.data['payment']['status'], 'PARTIALLY_REFUNDED')
        self.assertEqual(ref_resp.data['order']['paymentStatus'], 'PARTIALLY_REFUNDED')
        self.assertEqual(ref_resp.data['order']['depositStatus'], 'REFUND_COMPLETED')

        # Admin-only endpoints blocked for non-admin
        self._auth_header(owner_token)
        self.assertEqual(self.client.post(f'/api/orders/{order_id}/settle-commission/', {}, format='json').status_code, 403)
        self.assertEqual(self.client.get('/api/audit-logs/').status_code, 403)

        # Admin can settle commission and view audit logs
        self.client.force_authenticate(user=self.admin_user)
        settle_resp = self.client.post(f'/api/orders/{order_id}/settle-commission/', {}, format='json')
        self.assertEqual(settle_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(settle_resp.data['order']['commissionStatus'], 'SETTLED')

        audit_resp = self.client.get('/api/audit-logs/')
        self.assertEqual(audit_resp.status_code, status.HTTP_200_OK)
        self.assertGreater(len(audit_resp.data), 5)

    def test_payment_failure_and_refund_webhook_events(self):
        owner_token, _ = self._register_and_verify('own2@marwadi.ac.in', 'Owner Two', '22EN4001', 'GR4001')
        renter_token, _ = self._register_and_verify('ren2@marwadi.ac.in', 'Renter Two', '22EN4002', 'GR4002')

        self._auth_header(owner_token)
        item_resp = self.client.post(
            '/api/items/',
            {
                'title': 'Casio FX-991CW',
                'category': 'Study',
                'price_per_day': 50,
                'security_deposit': 300,
                'location': 'Library',
                'image_url': '/calculator.png',
            },
            format='json',
        )
        item_id = item_resp.data['id']

        self._auth_header(renter_token)
        order_resp = self.client.post(
            '/api/orders/',
            {
                'itemId': item_id,
                'durationMode': 'DAILY',
                'durationValue': 2,
                'startDate': (date.today() + timedelta(days=1)).isoformat(),
                'endDate': (date.today() + timedelta(days=3)).isoformat(),
            },
            format='json',
        )
        order_id = order_resp.data['orderId']

        with patch('api.payments.razorpay_adapter.razorpay.Client') as MockClient:
            MockClient.return_value.order.create.return_value = {
                'id': 'order_Fail001',
                'amount': 40000,
                'currency': 'INR',
                'status': 'created',
            }
            p_resp = self.client.post('/api/payments/create-order/', {'orderId': order_id}, format='json')
        self.assertEqual(p_resp.status_code, status.HTTP_201_CREATED)

        # Simulate payment.failed webhook
        self.client.credentials()
        fail_payload = json.dumps(
            {
                'event': 'payment.failed',
                'created_at': 1796000100,
                'payload': {
                    'payment': {
                        'entity': {
                            'id': 'pay_Fail001',
                            'order_id': 'order_Fail001',
                            'error_description': 'Insufficient balance',
                        }
                    }
                },
            }
        ).encode('utf-8')
        sig = _sign_razorpay_webhook(fail_payload, 'test_webhook_secret_67890')
        fail_wh = self.client.post(
            '/api/payments/webhook/',
            data=fail_payload,
            content_type='application/json',
            HTTP_X_RAZORPAY_SIGNATURE=sig,
            HTTP_X_RAZORPAY_EVENT_ID='evt_fail_001',
        )
        self.assertEqual(fail_wh.status_code, status.HTTP_200_OK)

        order = RentalOrder.objects.get(order_id=order_id)
        self.assertEqual(order.payment_status, 'FAILED')
        payment = Payment.objects.get(razorpay_order_id='order_Fail001')
        self.assertEqual(payment.status, 'FAILED')
        self.assertEqual(payment.failure_reason, 'Insufficient balance')

        # Simulate order.paid + refund.processed webhooks on a retry order
        self._auth_header(renter_token)
        with patch('api.payments.razorpay_adapter.razorpay.Client') as MockClient:
            MockClient.return_value.order.create.return_value = {
                'id': 'order_Retry002',
                'amount': 40000,
                'currency': 'INR',
                'status': 'created',
            }
            p2 = self.client.post('/api/payments/create-order/', {'orderId': order_id}, format='json')
        self.assertEqual(p2.status_code, status.HTTP_201_CREATED)

        self.client.credentials()
        paid_payload = json.dumps(
            {
                'event': 'order.paid',
                'created_at': 1796000200,
                'payload': {
                    'order': {'entity': {'id': 'order_Retry002'}},
                    'payment': {'entity': {'id': 'pay_Retry002', 'order_id': 'order_Retry002'}},
                },
            }
        ).encode('utf-8')
        paid_wh = self.client.post(
            '/api/payments/webhook/',
            data=paid_payload,
            content_type='application/json',
            HTTP_X_RAZORPAY_SIGNATURE=_sign_razorpay_webhook(paid_payload, 'test_webhook_secret_67890'),
            HTTP_X_RAZORPAY_EVENT_ID='evt_order_paid_002',
        )
        self.assertEqual(paid_wh.status_code, status.HTTP_200_OK)
        order.refresh_from_db()
        self.assertEqual(order.payment_status, 'CAPTURED')

        refund_payload = json.dumps(
            {
                'event': 'refund.processed',
                'created_at': 1796000300,
                'payload': {
                    'refund': {
                        'entity': {
                            'id': 'rfnd_Wh002',
                            'payment_id': 'pay_Retry002',
                            'amount': 40000,
                            'status': 'processed',
                        }
                    }
                },
            }
        ).encode('utf-8')
        ref_wh = self.client.post(
            '/api/payments/webhook/',
            data=refund_payload,
            content_type='application/json',
            HTTP_X_RAZORPAY_SIGNATURE=_sign_razorpay_webhook(refund_payload, 'test_webhook_secret_67890'),
            HTTP_X_RAZORPAY_EVENT_ID='evt_refund_002',
        )
        self.assertEqual(ref_wh.status_code, status.HTTP_200_OK)
        order.refresh_from_db()
        self.assertEqual(order.payment_status, 'REFUNDED')
        self.assertEqual(order.deposit_status, 'REFUND_COMPLETED')

    def test_dispute_request_reject_cancel_and_razorpay_mode_guard(self):
        from .payments import PaymentGatewayConfigError, RazorpayAdapter

        # Live key must be rejected when RAZORPAY_MODE=test
        guard_adapter = RazorpayAdapter(key_id='rzp_live_12345', key_secret='secret', mode='test')
        with self.assertRaises(PaymentGatewayConfigError):
            guard_adapter.validate_mode_and_keys()

        owner_token, _ = self._register_and_verify('own3@marwadi.ac.in', 'Owner Three', '22EN5001', 'GR5001')
        renter_token, _ = self._register_and_verify('ren3@marwadi.ac.in', 'Renter Three', '22EN5002', 'GR5002')

        self._auth_header(owner_token)
        item_resp = self.client.post(
            '/api/items/',
            {
                'title': 'JBL Speaker',
                'category': 'Electronics',
                'price_per_day': 100,
                'security_deposit': 500,
                'location': 'Hostel D',
                'image_url': '/speaker.png',
            },
            format='json',
        )
        item_id = item_resp.data['id']

        # Renter creates and cancels a request
        self._auth_header(renter_token)
        r1 = self.client.post(
            '/api/requests/',
            {
                'itemId': item_id,
                'durationMode': 'DAILY',
                'durationValue': 1,
                'startDate': (date.today() + timedelta(days=1)).isoformat(),
                'endDate': (date.today() + timedelta(days=2)).isoformat(),
            },
            format='json',
        )
        self.assertEqual(r1.status_code, status.HTTP_201_CREATED)
        cancel_resp = self.client.post(f"/api/requests/{r1.data['id']}/cancel/", {}, format='json')
        self.assertEqual(cancel_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(cancel_resp.data['request']['status'], 'CANCELLED')

        # Renter creates second request; owner rejects
        r2 = self.client.post(
            '/api/requests/',
            {
                'itemId': item_id,
                'durationMode': 'DAILY',
                'durationValue': 1,
                'startDate': (date.today() + timedelta(days=1)).isoformat(),
                'endDate': (date.today() + timedelta(days=2)).isoformat(),
            },
            format='json',
        )
        self._auth_header(owner_token)
        reject_resp = self.client.post(f"/api/requests/{r2.data['id']}/reject/", {'reason': 'Using for fest'}, format='json')
        self.assertEqual(reject_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(reject_resp.data['request']['status'], 'REJECTED')

        # Create order, report dispute, admin resolves dispute
        self._auth_header(renter_token)
        o_resp = self.client.post(
            '/api/orders/',
            {
                'itemId': item_id,
                'durationMode': 'DAILY',
                'durationValue': 1,
                'startDate': (date.today() + timedelta(days=3)).isoformat(),
                'endDate': (date.today() + timedelta(days=4)).isoformat(),
            },
            format='json',
        )
        oid = o_resp.data['orderId']
        disp = self.client.post(
            f'/api/orders/{oid}/report-problem/',
            {'reason': 'Accessory missing at meetup'},
            format='json',
        )
        self.assertEqual(disp.status_code, status.HTTP_200_OK)
        self.assertEqual(disp.data['order']['status'], 'DISPUTED')

        # Non-admin cannot resolve dispute
        self.assertEqual(
            self.client.post(f'/api/orders/{oid}/resolve-dispute/', {'resolution': 'ok'}, format='json').status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.client.force_authenticate(user=self.admin_user)
        res = self.client.post(
            f'/api/orders/{oid}/resolve-dispute/',
            {'resolution': 'Cancelled with full clarity', 'status': 'CANCELLED'},
            format='json',
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data['order']['status'], 'CANCELLED')

    def test_security_college_id_conversations_reviews_otp_attempts_and_password_reset(self):
        from .models import RentalOrder

        owner_token, owner_profile = self._register_and_verify(
            'sec_owner@marwadi.ac.in', 'Sec Owner', '22EN6001', 'GR6001'
        )
        renter_token, renter_profile = self._register_and_verify(
            'sec_renter@marwadi.ac.in', 'Sec Renter', '22EN6002', 'GR6002'
        )
        outsider_token, _ = self._register_and_verify(
            'sec_outsider@marwadi.ac.in', 'Sec Outsider', '22EN6003', 'GR6003'
        )

        # 1. OTP attempt limit enforcement & password reset
        self.client.credentials()
        fp_resp = self.client.post('/api/auth/forgot-password/', {'email': 'sec_renter@marwadi.ac.in'}, format='json')
        self.assertEqual(fp_resp.status_code, status.HTTP_200_OK)
        reset_otp = _extract_otp_from_outbox()

        # Exhaust 5 invalid attempts -> OTP must lock out even if real code used on 6th attempt
        for _ in range(5):
            bad_reset = self.client.post(
                '/api/auth/reset-password/',
                {'email': 'sec_renter@marwadi.ac.in', 'otp': '000000', 'password': 'NewStrongPass!88'},
                format='json',
            )
            self.assertEqual(bad_reset.status_code, status.HTTP_400_BAD_REQUEST)

        locked_reset = self.client.post(
            '/api/auth/reset-password/',
            {'email': 'sec_renter@marwadi.ac.in', 'otp': reset_otp, 'password': 'NewStrongPass!88'},
            format='json',
        )
        self.assertEqual(locked_reset.status_code, status.HTTP_400_BAD_REQUEST)

        # Request fresh reset OTP and complete reset
        self.client.post('/api/auth/forgot-password/', {'email': 'sec_renter@marwadi.ac.in'}, format='json')
        fresh_reset_otp = _extract_otp_from_outbox()
        ok_reset = self.client.post(
            '/api/auth/reset-password/',
            {'email': 'sec_renter@marwadi.ac.in', 'otp': fresh_reset_otp, 'password': 'NewStrongPass!88'},
            format='json',
        )
        self.assertEqual(ok_reset.status_code, status.HTTP_200_OK)
        new_login = self.client.post(
            '/api/auth/login/',
            {'email': 'sec_renter@marwadi.ac.in', 'password': 'NewStrongPass!88'},
            format='json',
        )
        self.assertEqual(new_login.status_code, status.HTTP_200_OK)
        renter_token = new_login.data['access']

        # 2. College ID submission & admin-only verification
        self._auth_header(renter_token)
        sub_id = self.client.post(
            '/api/auth/submit-id/',
            {'studentIdCardUrl': 'https://example.com/id-card-1.png'},
            format='json',
        )
        self.assertEqual(sub_id.status_code, status.HTTP_200_OK)
        self.assertEqual(sub_id.data['user']['collegeIdStatus'], 'PENDING_REVIEW')

        # Non-admin cannot verify student IDs
        self._auth_header(owner_token)
        self.assertEqual(
            self.client.post(
                f'/api/auth/admin/students/{renter_profile.id}/verify-id/',
                {'decision': 'approve'},
                format='json',
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # Admin can verify student IDs
        self.client.force_authenticate(user=self.admin_user)
        admin_ver = self.client.post(
            f'/api/auth/admin/students/{renter_profile.id}/verify-id/',
            {'decision': 'approve'},
            format='json',
        )
        self.assertEqual(admin_ver.status_code, status.HTTP_200_OK)
        self.assertEqual(admin_ver.data['user']['collegeIdStatus'], 'VERIFIED')

        # 3. Conversation & participant-only messages
        self._auth_header(owner_token)
        item_resp = self.client.post(
            '/api/items/',
            {
                'title': 'Sony Alpha A6400',
                'category': 'Photography',
                'price_per_day': 500,
                'security_deposit': 2500,
                'location': 'Media Lab',
                'image_url': '/instax-camera.png',
            },
            format='json',
        )
        item_id = item_resp.data['id']

        self._auth_header(renter_token)
        conv_resp = self.client.post(
            '/api/conversations/',
            {'itemId': item_id, 'message': 'Is battery included?'},
            format='json',
        )
        self.assertEqual(conv_resp.status_code, status.HTTP_201_CREATED, conv_resp.data)
        conv_id = conv_resp.data['id']

        # Owner can read & reply
        self._auth_header(owner_token)
        owner_msgs = self.client.get(f'/api/conversations/{conv_id}/messages/')
        self.assertEqual(owner_msgs.status_code, status.HTTP_200_OK)
        self.assertEqual(len(owner_msgs.data), 1)
        reply = self.client.post(
            f'/api/conversations/{conv_id}/messages/',
            {'body': 'Yes, two batteries included.'},
            format='json',
        )
        self.assertEqual(reply.status_code, status.HTTP_201_CREATED)

        # Outsider & unauthenticated users CANNOT read or send messages
        self.client.force_authenticate(user=None)
        self.client.credentials()
        self.assertEqual(self.client.get(f'/api/conversations/{conv_id}/messages/').status_code, status.HTTP_401_UNAUTHORIZED)
        self._auth_header(outsider_token)
        self.assertIn(
            self.client.get(f'/api/conversations/{conv_id}/messages/').status_code,
            (status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND),
        )
        self.assertIn(
            self.client.post(f'/api/conversations/{conv_id}/messages/', {'body': 'snooping'}, format='json').status_code,
            (status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND),
        )

        # 4. Transaction Review authorization (eligible completed renter only)
        self._auth_header(renter_token)
        order_resp = self.client.post(
            '/api/orders/',
            {
                'itemId': item_id,
                'durationMode': 'DAILY',
                'durationValue': 1,
                'startDate': (date.today() + timedelta(days=1)).isoformat(),
                'endDate': (date.today() + timedelta(days=2)).isoformat(),
            },
            format='json',
        )
        oid = order_resp.data['orderId']

        # Unreturned order -> review blocked (403)
        early_rev = self.client.post(
            '/api/reviews/',
            {'orderId': oid, 'rating': 5, 'comment': 'Great camera'},
            format='json',
        )
        self.assertEqual(early_rev.status_code, status.HTTP_403_FORBIDDEN)

        # Outsider & Owner cannot submit review
        self._auth_header(outsider_token)
        self.assertEqual(
            self.client.post('/api/reviews/', {'orderId': oid, 'rating': 5, 'comment': 'Fake'}, format='json').status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self._auth_header(owner_token)
        self.assertEqual(
            self.client.post('/api/reviews/', {'orderId': oid, 'rating': 5, 'comment': 'Self review'}, format='json').status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # Mark order COMPLETED -> eligible renter can review once
        RentalOrder.objects.filter(order_id=oid).update(status='COMPLETED')
        self._auth_header(renter_token)
        ok_rev = self.client.post(
            '/api/reviews/',
            {'orderId': oid, 'rating': 5, 'comment': 'Clean lens and great battery life.'},
            format='json',
        )
        self.assertEqual(ok_rev.status_code, status.HTTP_201_CREATED, ok_rev.data)

        # Duplicate review for same order blocked
        dup_rev = self.client.post(
            '/api/reviews/',
            {'orderId': oid, 'rating': 4, 'comment': 'Second try'},
            format='json',
        )
        self.assertEqual(dup_rev.status_code, status.HTTP_400_BAD_REQUEST)

    def test_health_categories_listings_crud_persistence_and_permissions(self):
        # 1. Public health endpoint
        health_resp = self.client.get('/api/health/')
        self.assertEqual(health_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(health_resp.data.get('status'), 'ok')
        self.assertEqual(health_resp.data.get('database'), 'ok')

        # 2. Unauthenticated listing creation blocked
        unauth_post = self.client.post(
            '/api/listings/',
            {'title': 'Unauthorized Item', 'category': 'Electronics', 'price_per_day': 100, 'security_deposit': 500},
            format='json',
        )
        self.assertEqual(unauth_post.status_code, status.HTTP_401_UNAUTHORIZED)

        # Register owner & another student
        owner_token, _ = self._register_and_verify('listowner@marwadi.ac.in', 'List Owner', 'EN2001', 'GR2001')
        other_token, _ = self._register_and_verify('otheruser@marwadi.ac.in', 'Other Student', 'EN2002', 'GR2002')

        # 3. Create listing via /api/listings/ and verify DB persistence & frontend schema
        self._auth_header(owner_token)
        create_resp = self.client.post(
            '/api/listings/',
            {
                'title': 'Sony WH-1000XM5 Headphones',
                'category': 'Electronics',
                'price_per_day': 180,
                'security_deposit': 2500,
                'location': 'Hostel C',
                'campus': 'Marwadi University, Rajkot',
                'image_url': 'https://images.unsplash.com/photo-1505740420928-5e560c06d30e',
                'condition': 'Like New',
                'description': 'Noise cancelling headphones for study.',
            },
            format='json',
        )
        self.assertEqual(create_resp.status_code, status.HTTP_201_CREATED, create_resp.data)
        listing_id = create_resp.data['id']
        self.assertEqual(create_resp.data['pricePerDay'], 180)
        self.assertEqual(create_resp.data['securityDeposit'], 2500)
        self.assertEqual(create_resp.data['campus'], 'Marwadi University, Rajkot')
        self.assertTrue(RentalItem.objects.filter(id=listing_id).exists())

        # Invalid negative price rejected (400 Bad Request)
        bad_create = self.client.post(
            '/api/listings/',
            {'title': 'Free Zero Item', 'category': 'Electronics', 'price_per_day': 0, 'security_deposit': 0},
            format='json',
        )
        self.assertEqual(bad_create.status_code, status.HTTP_400_BAD_REQUEST)

        # 4. Retrieve listing collection, single listing & categories
        self.client.credentials()
        list_resp = self.client.get('/api/listings/')
        self.assertEqual(list_resp.status_code, status.HTTP_200_OK)
        self.assertTrue(any(item['id'] == listing_id for item in list_resp.data))

        detail_resp = self.client.get(f'/api/listings/{listing_id}/')
        self.assertEqual(detail_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(detail_resp.data['title'], 'Sony WH-1000XM5 Headphones')

        self.assertEqual(self.client.get('/api/listings/does-not-exist-999/').status_code, status.HTTP_404_NOT_FOUND)

        cat_resp = self.client.get('/api/categories/')
        self.assertEqual(cat_resp.status_code, status.HTTP_200_OK)
        electronics_cat = next((c for c in cat_resp.data if c['name'] == 'Electronics'), None)
        self.assertIsNotNone(electronics_cat)
        self.assertEqual(electronics_cat['count'], 1)

        # 5. Non-owner cannot PATCH or DELETE listing; owner can PATCH and DELETE
        self._auth_header(other_token)
        self.assertEqual(
            self.client.patch(f'/api/listings/{listing_id}/', {'price_per_day': 10}, format='json').status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.delete(f'/api/listings/{listing_id}/').status_code,
            status.HTTP_403_FORBIDDEN,
        )

        self._auth_header(owner_token)
        patch_resp = self.client.patch(
            f'/api/listings/{listing_id}/',
            {'price_per_day': 210, 'location': 'Library Desk'},
            format='json',
        )
        self.assertEqual(patch_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(patch_resp.data['pricePerDay'], 210)
        db_item = RentalItem.objects.get(id=listing_id)
        self.assertEqual(db_item.price_per_day, 210)
        self.assertEqual(db_item.location, 'Library Desk')

        del_resp = self.client.delete(f'/api/listings/{listing_id}/')
        self.assertEqual(del_resp.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(RentalItem.objects.filter(id=listing_id).exists())

    @override_settings(CORS_ALLOWED_ORIGINS=['https://hariompratapwork.github.io'], CORS_ALLOW_ALL_ORIGINS=False)
    def test_favorites_notifications_availability_and_cors(self):
        owner_token, _ = self._register_and_verify('availowner@marwadi.ac.in', 'Avail Owner', 'EN3001', 'GR3001')
        renter_token, _ = self._register_and_verify('availrenter@marwadi.ac.in', 'Avail Renter', 'EN3002', 'GR3002')

        # CORS check: allowed origin receives header, untrusted origin does not
        ok_cors = self.client.get('/api/health/', HTTP_ORIGIN='https://hariompratapwork.github.io')
        self.assertEqual(ok_cors.status_code, status.HTTP_200_OK)
        self.assertEqual(ok_cors.headers.get('Access-Control-Allow-Origin'), 'https://hariompratapwork.github.io')

        bad_cors = self.client.get('/api/health/', HTTP_ORIGIN='https://evil.example.com')
        self.assertIsNone(bad_cors.headers.get('Access-Control-Allow-Origin'))

        # Create listing
        self._auth_header(owner_token)
        item_resp = self.client.post(
            '/api/listings/',
            {
                'title': 'TI-84 Graphing Calculator',
                'category': 'Study',
                'price_per_day': 90,
                'security_deposit': 800,
                'location': 'Library Block',
                'image_url': 'https://images.unsplash.com/photo-1610563166150-b34df4f3bcd6',
            },
            format='json',
        )
        self.assertEqual(item_resp.status_code, status.HTTP_201_CREATED)
        item_id = item_resp.data['id']

        # Owner creates availability blackout window; non-owner cannot
        start_blk = (date.today() + timedelta(days=10)).isoformat()
        end_blk = (date.today() + timedelta(days=12)).isoformat()
        self._auth_header(renter_token)
        self.assertEqual(
            self.client.post(
                f'/api/listings/{item_id}/availability/',
                {'startDate': start_blk, 'endDate': end_blk, 'isAvailable': False, 'note': 'Exam block'},
                format='json',
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )

        self._auth_header(owner_token)
        blk_resp = self.client.post(
            f'/api/listings/{item_id}/availability/',
            {'startDate': start_blk, 'endDate': end_blk, 'isAvailable': False, 'note': 'Midsem exams'},
            format='json',
        )
        self.assertEqual(blk_resp.status_code, status.HTTP_201_CREATED, blk_resp.data)
        self.assertEqual(Availability.objects.filter(item_id=item_id, is_available=False).count(), 1)

        # Availability check and booking attempt against blackout window reject overlap
        self._auth_header(renter_token)
        chk = self.client.get(f'/api/listings/{item_id}/availability/?start_date={start_blk}&end_date={end_blk}')
        self.assertEqual(chk.status_code, status.HTTP_200_OK)
        self.assertFalse(chk.data['available'])

        blocked_order = self.client.post(
            '/api/orders/',
            {
                'itemId': item_id,
                'durationMode': 'DAILY',
                'durationValue': 2,
                'startDate': start_blk,
                'endDate': end_blk,
            },
            format='json',
        )
        self.assertEqual(blocked_order.status_code, status.HTTP_409_CONFLICT)

        # Favorites persistence & toggle
        fav_add = self.client.post('/api/favorites/', {'itemId': item_id}, format='json')
        self.assertEqual(fav_add.status_code, status.HTTP_200_OK)
        self.assertTrue(fav_add.data['saved'])
        self.assertIn(item_id, fav_add.data['savedItemIds'])
        self.assertEqual(Favorite.objects.filter(item_id=item_id).count(), 1)

        fav_get = self.client.get('/api/favorites/')
        self.assertEqual(fav_get.status_code, status.HTTP_200_OK)
        self.assertEqual(fav_get.data['savedItemIds'], [item_id])

        fav_rm = self.client.post('/api/favorites/', {'itemId': item_id}, format='json')
        self.assertEqual(fav_rm.status_code, status.HTTP_200_OK)
        self.assertFalse(fav_rm.data['saved'])
        self.assertEqual(Favorite.objects.filter(item_id=item_id).count(), 0)

        self.assertEqual(
            self.client.post('/api/favorites/', {'itemId': 'nonexistent'}, format='json').status_code,
            status.HTTP_404_NOT_FOUND,
        )

        # Rental request triggers notification scoped strictly to owner
        req_start = (date.today() + timedelta(days=1)).isoformat()
        req_end = (date.today() + timedelta(days=2)).isoformat()
        req_resp = self.client.post(
            '/api/requests/',
            {
                'itemId': item_id,
                'startDate': req_start,
                'endDate': req_end,
                'durationMode': 'DAILY',
                'durationValue': 1,
                'message': 'Need for Physics lab',
            },
            format='json',
        )
        self.assertEqual(req_resp.status_code, status.HTTP_201_CREATED, req_resp.data)

        # Renter does NOT see owner's notification
        renter_notifs = self.client.get('/api/notifications/')
        self.assertEqual(renter_notifs.status_code, status.HTTP_200_OK)
        self.assertEqual(len(renter_notifs.data), 0)

        # Owner sees notification & can mark read
        self._auth_header(owner_token)
        owner_notifs = self.client.get('/api/notifications/')
        self.assertEqual(owner_notifs.status_code, status.HTTP_200_OK)
        self.assertGreaterEqual(len(owner_notifs.data), 1)
        notif_id = owner_notifs.data[0]['id']
        self.assertFalse(owner_notifs.data[0]['isRead'])

        read_resp = self.client.post(f'/api/notifications/{notif_id}/read/')
        self.assertEqual(read_resp.status_code, status.HTTP_200_OK)
        self.assertTrue(read_resp.data['isRead'])
        self.assertTrue(Notification.objects.get(id=notif_id).is_read)

    def test_razorpay_checkout_guards_incorrect_total_unavailable_and_authorized_state(self):
        from .payments import PaymentGatewayConfigError, RazorpayAdapter

        # 1. Production/Live mode disabled by default even if live keys were provided
        live_guard = RazorpayAdapter(key_id='rzp_live_123', key_secret='secret', mode='live')
        with self.assertRaises(PaymentGatewayConfigError):
            live_guard.validate_mode_and_keys()

        # 2. Configurable DB PlatformConfig (e.g. 2.5% renter platform fee + 5% owner commission)
        PlatformConfig.objects.create(
            key='default',
            owner_commission_rate=5.00,
            renter_platform_fee_rate=2.50,
            razorpay_route_enabled=False,
        )

        owner_token, _ = self._register_and_verify('rzpown@marwadi.ac.in', 'Rzp Owner', '22EN9001', 'GR9001')
        renter_token, _ = self._register_and_verify('rzpren@marwadi.ac.in', 'Rzp Renter', '22EN9002', 'GR9002')
        stranger_token, _ = self._register_and_verify('rzpstr@marwadi.ac.in', 'Rzp Stranger', '22EN9003', 'GR9003')

        self._auth_header(owner_token)
        item_resp = self.client.post(
            '/api/listings/',
            {
                'title': 'Garmin Forerunner Watch',
                'category': 'Sports',
                'price_per_day': 200,
                'security_deposit': 1000,
                'location': 'Sports Complex',
                'image_url': '/watch.png',
            },
            format='json',
        )
        self.assertEqual(item_resp.status_code, status.HTTP_201_CREATED)
        item_id = item_resp.data['id']

        # Create 2-day order: Rental=400, PlatformFee=2.5%*400=10, Deposit=1000 => Total=1410 (141000 paise)
        self._auth_header(renter_token)
        order_resp = self.client.post(
            '/api/orders/',
            {
                'itemId': item_id,
                'durationMode': 'DAILY',
                'durationValue': 2,
                'startDate': (date.today() + timedelta(days=3)).isoformat(),
                'endDate': (date.today() + timedelta(days=5)).isoformat(),
                'totalPaid': 50,  # tampered total ignored
            },
            format='json',
        )
        self.assertEqual(order_resp.status_code, status.HTTP_201_CREATED)
        order_id = order_resp.data['orderId']
        self.assertEqual(float(order_resp.data['rentalFee']), 400.0)
        self.assertEqual(float(order_resp.data['platformFee']), 10.0)
        self.assertEqual(float(order_resp.data['securityDeposit']), 1000.0)
        self.assertEqual(float(order_resp.data['totalPaid']), 1410.0)

        # 3. Incorrect total explicitly passed to create-order is rejected (400 AMOUNT_MISMATCH)
        bad_total = self.client.post(
            '/api/payments/create-order/',
            {'orderId': order_id, 'amountPaise': 5000},
            format='json',
        )
        self.assertEqual(bad_total.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(bad_total.data['code'], 'AMOUNT_MISMATCH')

        # 4. Unauthorized user cannot create Razorpay order for another user's rental order
        self._auth_header(stranger_token)
        unauth_create = self.client.post('/api/payments/create-order/', {'orderId': order_id}, format='json')
        self.assertEqual(unauth_create.status_code, status.HTTP_403_FORBIDDEN)

        # 5. Listing becomes unavailable before checkout -> 409 Conflict
        RentalItem.objects.filter(id=item_id).update(available_now=False)
        self._auth_header(renter_token)
        unavail_create = self.client.post('/api/payments/create-order/', {'orderId': order_id}, format='json')
        self.assertEqual(unavail_create.status_code, status.HTTP_409_CONFLICT)
        RentalItem.objects.filter(id=item_id).update(available_now=True)

        # 6. Create valid Razorpay order -> initial Payment status is PENDING, amount is 141000 paise
        with patch('api.payments.razorpay_adapter.razorpay.Client') as MockClient:
            MockClient.return_value.order.create.return_value = {
                'id': 'order_Guard001',
                'amount': 141000,
                'currency': 'INR',
                'status': 'created',
            }
            ok_create = self.client.post('/api/payments/create-order/', {'orderId': order_id}, format='json')
        self.assertEqual(ok_create.status_code, status.HTTP_201_CREATED, ok_create.data)
        self.assertEqual(ok_create.data['payment']['status'], 'PENDING')
        self.assertEqual(ok_create.data['payment']['amountPaise'], 141000)
        self.assertEqual(ok_create.data['payment']['platformFeeInr'], 10.0)
        pay_uuid = ok_create.data['payment']['id']

        # 7. Gateway returning AUTHORIZED keeps Payment in AUTHORIZED & does NOT advance rental to READY_FOR_PICKUP
        sig = _sign_razorpay_payment('order_Guard001', 'pay_Guard001', 'test_secret_rentozi_12345')
        with patch('api.payments.razorpay_adapter.razorpay.Client') as MockClient:
            MockClient.return_value.payment.fetch.return_value = {
                'id': 'pay_Guard001',
                'order_id': 'order_Guard001',
                'amount': 141000,
                'currency': 'INR',
                'status': 'authorized',
            }
            auth_verify = self.client.post(
                '/api/payments/verify/',
                {
                    'razorpay_order_id': 'order_Guard001',
                    'razorpay_payment_id': 'pay_Guard001',
                    'razorpay_signature': sig,
                },
                format='json',
            )
        self.assertEqual(auth_verify.status_code, status.HTTP_200_OK)
        self.assertFalse(auth_verify.data['captured'])
        self.assertEqual(auth_verify.data['payment']['status'], 'AUTHORIZED')
        self.assertEqual(auth_verify.data['order']['paymentStatus'], 'AUTHORIZED')
        self.assertEqual(auth_verify.data['order']['status'], 'AWAITING_PAYMENT')

        # 8. Dispute transition sets payment_status and Payment.status to DISPUTED cleanly
        disp = self.client.post(
            f'/api/orders/{order_id}/report-problem/',
            {'reason': 'Renter reported authorization mismatch'},
            format='json',
        )
        self.assertEqual(disp.status_code, status.HTTP_200_OK)
        self.assertEqual(disp.data['order']['paymentStatus'], 'DISPUTED')
        self.assertEqual(Payment.objects.get(pk=pay_uuid).status, 'DISPUTED')

        # 9. Payment history scoping (renter & owner see theirs, stranger sees empty, anon gets 401)
        self.client.credentials()
        self.assertEqual(self.client.get('/api/payments/').status_code, status.HTTP_401_UNAUTHORIZED)

        self._auth_header(renter_token)
        renter_hist = self.client.get('/api/payments/')
        self.assertEqual(renter_hist.status_code, status.HTTP_200_OK)
        self.assertEqual(len(renter_hist.data), 1)
        self.assertEqual(renter_hist.data[0]['id'], pay_uuid)

        self._auth_header(owner_token)
        owner_hist = self.client.get('/api/payments/')
        self.assertEqual(owner_hist.status_code, status.HTTP_200_OK)
        self.assertEqual(len(owner_hist.data), 1)

        self._auth_header(stranger_token)
        stranger_hist = self.client.get('/api/payments/')
        self.assertEqual(stranger_hist.status_code, status.HTTP_200_OK)
        self.assertEqual(len(stranger_hist.data), 0)

    def test_upload_restrictions_and_database_backup_restore_consistency(self):
        from io import StringIO
        from django.core import serializers as django_serializers
        from django.core.management import call_command

        owner_token, _ = self._register_and_verify('uploadown@marwadi.ac.in', 'Upload Owner', '22EN9101', 'GR9101')

        # Unsafe upload schemes & MIME types must be rejected
        self._auth_header(owner_token)
        bad_id_xss = self.client.post(
            '/api/auth/submit-id/',
            {'studentIdCardUrl': 'javascript:alert(1)'},
            format='json',
        )
        self.assertEqual(bad_id_xss.status_code, status.HTTP_400_BAD_REQUEST)

        bad_id_svg = self.client.post(
            '/api/auth/submit-id/',
            {'studentIdCardUrl': 'data:image/svg+xml;base64,PHN2Zz48L3N2Zz4='},
            format='json',
        )
        self.assertEqual(bad_id_svg.status_code, status.HTTP_400_BAD_REQUEST)

        # Safe PNG data URI upload accepted
        good_id = self.client.post(
            '/api/auth/submit-id/',
            {'studentIdCardUrl': 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=='},
            format='json',
        )
        self.assertEqual(good_id.status_code, status.HTTP_200_OK)

        # Listing unsafe image_url rejected
        bad_item = self.client.post(
            '/api/listings/',
            {
                'title': 'Bad Image Listing',
                'category': 'Electronics',
                'price_per_day': 100,
                'security_deposit': 500,
                'location': 'Hostel A',
                'image_url': 'data:text/html;base64,PGh0bWw+',
            },
            format='json',
        )
        self.assertEqual(bad_item.status_code, status.HTTP_400_BAD_REQUEST)

        # Valid listing + database dumpdata backup serialization & deserialization check
        good_item = self.client.post(
            '/api/listings/',
            {
                'title': 'Backup Verified DSLR',
                'category': 'Photography',
                'price_per_day': 350,
                'security_deposit': 2500,
                'location': 'Main Block',
                'image_url': 'https://images.unsplash.com/photo-1516035069371-29a1b244cc32',
            },
            format='json',
        )
        self.assertEqual(good_item.status_code, status.HTTP_201_CREATED)

        dump_buf = StringIO()
        call_command('dumpdata', 'api', indent=2, stdout=dump_buf)
        dumped_json = dump_buf.getvalue()
        self.assertIn('Backup Verified DSLR', dumped_json)
        deserialized = list(django_serializers.deserialize('json', dumped_json))
        self.assertGreaterEqual(len(deserialized), 2)





