import json
from decimal import Decimal
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from .models import Payment, PaymentWebhookEvent, Refund, RentalItem, RentalOrder
from .payments import (
    PaymentGatewayConfigError,
    PaymentGatewayError,
    PaymentSignatureError,
    get_razorpay_adapter,
    sanitize_gateway_payload,
)
from .permissions import get_student_profile
from .serializers import CommissionRecordSerializer, PaymentSerializer, RentalOrderSerializer
from .services import (
    calculate_order_pricing,
    check_item_availability,
    parse_iso_date,
    record_audit_log,
    record_commission_for_payment,
)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def create_razorpay_order(request):
    """
    Create a Razorpay order on the backend using database prices only.
    Never trusts frontend-submitted totals or commissions.
    """
    order_id = request.data.get('orderId') or request.data.get('order_id')
    if not order_id:
        return Response({'error': 'orderId is required.'}, status=status.HTTP_400_BAD_REQUEST)

    profile = get_student_profile(request.user)
    if not profile:
        return Response({'error': 'Student profile required.'}, status=status.HTTP_403_FORBIDDEN)

    with transaction.atomic():
        order = (
            RentalOrder.objects.select_for_update()
            .select_related('item', 'item__owner', 'renter')
            .filter(order_id=order_id)
            .first()
        )
        if not order:
            return Response({'error': 'Rental order not found.'}, status=status.HTTP_404_NOT_FOUND)

        if order.renter_id != profile.id and not request.user.is_staff:
            return Response(
                {'error': 'Only the renter of this order can initiate checkout.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        if order.status == 'CANCELLED':
            return Response({'error': 'Cannot pay for a cancelled order.'}, status=status.HTTP_400_BAD_REQUEST)

        if order.payment_status == 'CAPTURED':
            return Response({'error': 'Payment has already been captured for this order.'}, status=status.HTTP_400_BAD_REQUEST)

        # Lock item & re-verify availability before creating payment order
        item = RentalItem.objects.select_for_update().select_related('owner').get(pk=order.item_id)
        start_d = order.booking_start_date or parse_iso_date(order.start_date)
        end_d = order.booking_end_date or parse_iso_date(order.end_date)
        available, reason = check_item_availability(
            item,
            start_d,
            end_d,
            exclude_order_id=order.order_id,
            exclude_request_id=order.rental_request_id,
        )
        if not available:
            return Response({'error': reason}, status=status.HTTP_409_CONFLICT)

        # Authoritative DB-only pricing calculation (Rental price + platform fee + deposit in paise)
        pricing = calculate_order_pricing(
            item=item,
            duration_mode=order.duration_mode,
            duration_value=order.duration_value,
            start_date=start_d,
            end_date=end_d,
        )

        # Reject tampered client-supplied payment amounts if explicitly submitted
        submitted_paise = request.data.get('amountPaise') or request.data.get('amount_paise')
        submitted_inr = request.data.get('totalPaid') or request.data.get('amount')
        if submitted_paise is not None and submitted_paise != '':
            try:
                if int(submitted_paise) != pricing['amount_paise']:
                    return Response(
                        {
                            'error': 'Submitted payment amount does not match server-calculated database total.',
                            'code': 'AMOUNT_MISMATCH',
                            'expectedAmountPaise': pricing['amount_paise'],
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )
            except (TypeError, ValueError):
                return Response({'error': 'Invalid amountPaise parameter.'}, status=status.HTTP_400_BAD_REQUEST)
        elif submitted_inr is not None and submitted_inr != '':
            try:
                submitted_inr_paise = int((Decimal(str(submitted_inr)) * Decimal('100')).to_integral_value())
                if submitted_inr_paise != pricing['amount_paise']:
                    return Response(
                        {
                            'error': 'Submitted payment total does not match server-calculated database total.',
                            'code': 'AMOUNT_MISMATCH',
                            'expectedAmountPaise': pricing['amount_paise'],
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )
            except Exception:
                return Response({'error': 'Invalid amount parameter.'}, status=status.HTTP_400_BAD_REQUEST)

        # Synchronize order totals from DB calculation
        order.rental_fee = pricing['rental_fee']
        order.platform_fee = pricing['platform_fee']
        order.security_deposit = pricing['security_deposit']
        order.commission_rate = pricing['commission_rate']
        order.commission_amount = pricing['commission_amount']
        order.total_paid = pricing['total_amount']
        order.payment_method = 'RAZORPAY'

        adapter = get_razorpay_adapter()
        try:
            adapter.validate_mode_and_keys(require_api_keys=True)
            seller_transfer_paise = max(0, pricing['rental_fee_paise'] - pricing['commission_paise'])
            rzp_order = adapter.create_order(
                amount_paise=pricing['amount_paise'],
                receipt=order.order_id,
                currency='INR',
                notes={
                    'rental_order_id': order.order_id,
                    'item_id': item.id,
                    'renter_id': str(profile.id),
                    'mode': adapter.mode,
                },
                seller_account_id=item.owner.razorpay_account_id,
                seller_route_approved=item.owner.razorpay_route_approved,
                seller_transfer_amount_paise=seller_transfer_paise,
            )
        except PaymentGatewayConfigError as exc:
            return Response(
                {'error': str(exc), 'code': 'PAYMENT_GATEWAY_NOT_CONFIGURED'},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except PaymentGatewayError as exc:
            return Response(
                {'error': str(exc), 'code': 'PAYMENT_GATEWAY_ERROR'},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        route_status = (
            'TRANSFER_SCHEDULED'
            if (adapter.route_enabled and item.owner.razorpay_route_approved and item.owner.razorpay_account_id)
            else 'PENDING_PROVIDER_APPROVAL' if adapter.route_enabled else 'NOT_ENABLED'
        )

        payment = Payment.objects.create(
            order=order,
            renter=profile,
            gateway='RAZORPAY',
            mode=adapter.mode,
            razorpay_order_id=rzp_order['id'],
            amount_paise=pricing['amount_paise'],
            rental_fee_paise=pricing['rental_fee_paise'],
            platform_fee_paise=pricing['platform_fee_paise'],
            security_deposit_paise=pricing['security_deposit_paise'],
            commission_paise=pricing['commission_paise'],
            currency='INR',
            status='PENDING',
            route_settlement_status=route_status,
            raw_gateway_response=sanitize_gateway_payload(rzp_order),
        )

        order.payment_status = 'PENDING'
        order.save(
            update_fields=[
                'rental_fee',
                'platform_fee',
                'security_deposit',
                'commission_rate',
                'commission_amount',
                'total_paid',
                'payment_method',
                'payment_status',
            ]
        )

        record_audit_log(
            request.user,
            'PAYMENT_ORDER_CREATED',
            'Payment',
            str(payment.id),
            {
                'order_id': order.order_id,
                'razorpay_order_id': payment.razorpay_order_id,
                'amount_paise': payment.amount_paise,
                'mode': payment.mode,
            },
            request=request,
        )

    return Response(
        {
            'success': True,
            'payment': PaymentSerializer(payment).data,
            'order': RentalOrderSerializer(order, context={'request': request}).data,
            'razorpay': {
                'keyId': adapter.key_id,
                'orderId': payment.razorpay_order_id,
                'amount': payment.amount_paise,
                'currency': payment.currency,
                'mode': payment.mode,
                'name': 'RENTOZI',
                'description': f'Rental: {order.item.title} ({order.order_id})',
                'prefill': {
                    'name': order.renter_name,
                    'email': order.renter_email,
                },
            },
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def verify_razorpay_payment(request):
    """
    Verify Razorpay Checkout signature server-side using HMAC-SHA256.
    Rejects invalid signatures and records captured state only after verification.
    """
    razorpay_order_id = (request.data.get('razorpay_order_id') or request.data.get('razorpayOrderId') or '').strip()
    razorpay_payment_id = (request.data.get('razorpay_payment_id') or request.data.get('razorpayPaymentId') or '').strip()
    razorpay_signature = (request.data.get('razorpay_signature') or request.data.get('razorpaySignature') or '').strip()

    if not razorpay_order_id or not razorpay_payment_id or not razorpay_signature:
        return Response(
            {'error': 'razorpay_order_id, razorpay_payment_id, and razorpay_signature are required.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    profile = get_student_profile(request.user)
    if not profile and not request.user.is_staff:
        return Response({'error': 'Student profile required.'}, status=status.HTTP_403_FORBIDDEN)

    with transaction.atomic():
        payment = (
            Payment.objects.select_for_update()
            .select_related('order', 'order__item', 'renter')
            .filter(razorpay_order_id=razorpay_order_id)
            .first()
        )
        if not payment:
            return Response({'error': 'Payment order not found.'}, status=status.HTTP_404_NOT_FOUND)

        if not request.user.is_staff and (not profile or payment.order.renter_id != profile.id):
            return Response(
                {'error': 'You are not authorized to verify this payment.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        if payment.status == 'CAPTURED' and payment.signature_verified:
            return Response(
                {
                    'success': True,
                    'message': 'Payment already verified and captured.',
                    'payment': PaymentSerializer(payment).data,
                    'order': RentalOrderSerializer(payment.order, context={'request': request}).data,
                },
                status=status.HTTP_200_OK,
            )

        adapter = get_razorpay_adapter()
        try:
            adapter.verify_payment_signature(razorpay_order_id, razorpay_payment_id, razorpay_signature)
        except PaymentGatewayConfigError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        except PaymentSignatureError as exc:
            payment.status = 'FAILED'
            payment.failure_reason = str(exc)
            payment.save(update_fields=['status', 'failure_reason', 'updated_at'])

            order = payment.order
            if order.payment_status != 'CAPTURED':
                order.payment_status = 'FAILED'
                order.save(update_fields=['payment_status'])

            record_audit_log(
                request.user,
                'PAYMENT_SIGNATURE_INVALID',
                'Payment',
                str(payment.id),
                {'razorpay_order_id': razorpay_order_id, 'razorpay_payment_id': razorpay_payment_id},
                request=request,
            )
            return Response({'error': str(exc), 'code': 'INVALID_SIGNATURE'}, status=status.HTTP_400_BAD_REQUEST)

        now = timezone.now()
        try:
            gw_payment = adapter.fetch_payment(razorpay_payment_id)
        except PaymentGatewayConfigError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        except PaymentGatewayError as exc:
            return Response(
                {'error': str(exc), 'code': 'PAYMENT_GATEWAY_ERROR'},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        sanitized_gw = sanitize_gateway_payload(gw_payment or {})
        gw_status = str((gw_payment or {}).get('status') or '').strip().lower()
        gw_order_id = str((gw_payment or {}).get('order_id') or '').strip()
        gw_amount = (gw_payment or {}).get('amount')

        if gw_order_id and gw_order_id != razorpay_order_id:
            payment.status = 'FAILED'
            payment.failure_reason = 'Gateway order_id mismatch.'
            payment.raw_gateway_response = sanitized_gw
            payment.save(update_fields=['status', 'failure_reason', 'raw_gateway_response', 'updated_at'])
            order = payment.order
            if order.payment_status != 'CAPTURED':
                order.payment_status = 'FAILED'
                order.save(update_fields=['payment_status'])
            return Response(
                {'error': 'Payment order mismatch reported by Razorpay.', 'code': 'PAYMENT_MISMATCH'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if gw_amount is not None and int(gw_amount) != payment.amount_paise:
            payment.status = 'FAILED'
            payment.failure_reason = 'Gateway captured amount mismatch.'
            payment.raw_gateway_response = sanitized_gw
            payment.save(update_fields=['status', 'failure_reason', 'raw_gateway_response', 'updated_at'])
            order = payment.order
            if order.payment_status != 'CAPTURED':
                order.payment_status = 'FAILED'
                order.save(update_fields=['payment_status'])
            return Response(
                {'error': 'Payment amount mismatch reported by Razorpay.', 'code': 'AMOUNT_MISMATCH'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        order = payment.order
        payment.razorpay_payment_id = razorpay_payment_id
        payment.razorpay_signature = razorpay_signature
        payment.signature_verified = True
        payment.raw_gateway_response = sanitized_gw

        if gw_status == 'authorized':
            payment.status = 'AUTHORIZED'
            payment.failure_reason = ''
            payment.save()

            if order.payment_status != 'CAPTURED':
                order.payment_status = 'AUTHORIZED'
            order.transaction_id = razorpay_payment_id
            order.payment_method = 'RAZORPAY'
            order.save(update_fields=['payment_status', 'transaction_id', 'payment_method'])

            record_audit_log(
                request.user,
                'PAYMENT_VERIFIED_AUTHORIZED',
                'Payment',
                str(payment.id),
                {
                    'order_id': order.order_id,
                    'razorpay_order_id': razorpay_order_id,
                    'razorpay_payment_id': razorpay_payment_id,
                    'amount_paise': payment.amount_paise,
                },
                request=request,
            )
            return Response(
                {
                    'success': True,
                    'captured': False,
                    'message': 'Payment authorized by Razorpay; awaiting capture confirmation.',
                    'payment': PaymentSerializer(payment).data,
                    'order': RentalOrderSerializer(order, context={'request': request}).data,
                },
                status=status.HTTP_200_OK,
            )

        if gw_status != 'captured':
            payment.status = 'FAILED'
            payment.failure_reason = f"Payment status at Razorpay is '{gw_status or 'unknown'}', expected 'captured'."
            payment.save()
            if order.payment_status != 'CAPTURED':
                order.payment_status = 'FAILED'
                order.save(update_fields=['payment_status'])
            return Response(
                {'error': payment.failure_reason, 'code': 'PAYMENT_NOT_CAPTURED'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        payment.status = 'CAPTURED'
        payment.captured_at = now
        payment.failure_reason = ''
        payment.save()

        order.payment_status = 'CAPTURED'
        order.transaction_id = razorpay_payment_id
        order.payment_method = 'RAZORPAY'
        order.payment_timestamp = now.isoformat()
        if order.status in ('AWAITING_PAYMENT', 'ACCEPTED', 'PAYMENT_DISPUTED'):
            order.status = 'READY_FOR_PICKUP'
        order.save(
            update_fields=[
                'payment_status',
                'transaction_id',
                'payment_method',
                'payment_timestamp',
                'status',
            ]
        )
        commission_record = record_commission_for_payment(payment)

        record_audit_log(
            request.user,
            'PAYMENT_VERIFIED_CAPTURED',
            'Payment',
            str(payment.id),
            {
                'order_id': order.order_id,
                'razorpay_order_id': razorpay_order_id,
                'razorpay_payment_id': razorpay_payment_id,
                'amount_paise': payment.amount_paise,
                'commission_record_id': str(commission_record.id),
            },
            request=request,
        )

    return Response(
        {
            'success': True,
            'captured': True,
            'message': 'Payment verified and captured via Razorpay.',
            'payment': PaymentSerializer(payment).data,
            'order': RentalOrderSerializer(order, context={'request': request}).data,
            'commissionRecord': CommissionRecordSerializer(commission_record).data,
        },
        status=status.HTTP_200_OK,
    )


@csrf_exempt
@api_view(['POST'])
@permission_classes([AllowAny])
def razorpay_webhook(request):
    """
    Idempotent Razorpay webhook endpoint verified with X-Razorpay-Signature.
    Supports payment.captured, payment.failed, order.paid, and refund.processed.
    """
    raw_body = request.body or b''
    signature = request.META.get('HTTP_X_RAZORPAY_SIGNATURE', '')

    adapter = get_razorpay_adapter()
    try:
        adapter.verify_webhook_signature(raw_body, signature)
    except PaymentGatewayConfigError as exc:
        return Response({'error': str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
    except PaymentSignatureError as exc:
        return Response({'error': str(exc), 'code': 'INVALID_WEBHOOK_SIGNATURE'}, status=status.HTTP_400_BAD_REQUEST)

    try:
        payload = json.loads(raw_body.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return Response({'error': 'Invalid JSON payload.'}, status=status.HTTP_400_BAD_REQUEST)

    event_type = payload.get('event', '')
    payment_entity = payload.get('payload', {}).get('payment', {}).get('entity', {}) or {}
    order_entity = payload.get('payload', {}).get('order', {}).get('entity', {}) or {}
    refund_entity = payload.get('payload', {}).get('refund', {}).get('entity', {}) or {}

    rzp_order_id = payment_entity.get('order_id') or order_entity.get('id') or ''
    rzp_payment_id = payment_entity.get('id') or refund_entity.get('payment_id') or ''
    rzp_refund_id = refund_entity.get('id') or ''

    header_event_id = (request.META.get('HTTP_X_RAZORPAY_EVENT_ID') or '').strip()
    entity_key = rzp_refund_id or rzp_payment_id or rzp_order_id or 'unknown'
    event_id = header_event_id or f"{event_type}:{entity_key}:{payload.get('created_at', '')}"

    with transaction.atomic():
        existing_evt = PaymentWebhookEvent.objects.select_for_update().filter(event_id=event_id).first()
        if existing_evt and existing_evt.processed:
            return Response({'status': 'already_processed', 'idempotent': True, 'event_id': event_id}, status=200)

        sanitized_payload = sanitize_gateway_payload(payload)
        evt = existing_evt or PaymentWebhookEvent.objects.create(
            event_id=event_id,
            event_type=event_type,
            razorpay_order_id=rzp_order_id,
            razorpay_payment_id=rzp_payment_id,
            payload=sanitized_payload,
            signature=signature,
        )

        payment = None
        if rzp_order_id:
            payment = Payment.objects.select_for_update().select_related('order').filter(razorpay_order_id=rzp_order_id).first()
        if not payment and rzp_payment_id:
            payment = Payment.objects.select_for_update().select_related('order').filter(razorpay_payment_id=rzp_payment_id).first()

        now = timezone.now()
        if payment:
            order = RentalOrder.objects.select_for_update().get(pk=payment.order_id)

            if event_type in ('payment.captured', 'order.paid'):
                if payment.status not in ('REFUNDED', 'PARTIALLY_REFUNDED', 'DISPUTED'):
                    payment.razorpay_payment_id = rzp_payment_id or payment.razorpay_payment_id
                    payment.status = 'CAPTURED'
                    payment.signature_verified = True
                    payment.captured_at = payment.captured_at or now
                    payment.failure_reason = ''
                    payment.raw_gateway_response = sanitized_payload
                    payment.save()

                    if order.payment_status not in ('REFUNDED', 'PARTIALLY_REFUNDED', 'DISPUTED'):
                        order.payment_status = 'CAPTURED'
                    if rzp_payment_id:
                        order.transaction_id = rzp_payment_id
                    order.payment_method = 'RAZORPAY'
                    order.payment_timestamp = order.payment_timestamp or now.isoformat()
                    if order.status in ('AWAITING_PAYMENT', 'ACCEPTED', 'PAYMENT_DISPUTED'):
                        order.status = 'READY_FOR_PICKUP'
                    order.save()
                    record_commission_for_payment(payment)

            elif event_type == 'payment.failed':
                if payment.status not in ('CAPTURED', 'REFUNDED', 'PARTIALLY_REFUNDED'):
                    reason = payment_entity.get('error_description') or payment_entity.get('error_reason') or 'Payment failed'
                    payment.razorpay_payment_id = rzp_payment_id or payment.razorpay_payment_id
                    payment.status = 'FAILED'
                    payment.failure_reason = reason
                    payment.raw_gateway_response = sanitized_payload
                    payment.save()

                    if order.payment_status != 'CAPTURED':
                        order.payment_status = 'FAILED'
                        order.save(update_fields=['payment_status'])

            elif event_type == 'refund.processed':
                refund_amt = int(refund_entity.get('amount') or payment.refund_amount_paise or 0)
                if refund_amt <= 0:
                    refund_amt = payment.security_deposit_paise or payment.amount_paise
                payment.razorpay_refund_id = rzp_refund_id or payment.razorpay_refund_id
                payment.refund_amount_paise = max(payment.refund_amount_paise, refund_amt)
                payment.refund_status = 'PROCESSED'
                payment.refunded_at = payment.refunded_at or now
                payment.raw_gateway_response = sanitized_payload
                if payment.refund_amount_paise >= payment.amount_paise:
                    payment.status = 'REFUNDED'
                    order.payment_status = 'REFUNDED'
                else:
                    payment.status = 'PARTIALLY_REFUNDED'
                    order.payment_status = 'PARTIALLY_REFUNDED'
                payment.save()

                if rzp_refund_id:
                    refund_obj = Refund.objects.filter(gateway_refund_id=rzp_refund_id).first()
                    if refund_obj:
                        refund_obj.status = 'PROCESSED'
                        refund_obj.processed_at = refund_obj.processed_at or now
                        refund_obj.raw_gateway_response = sanitized_payload
                        refund_obj.save(update_fields=['status', 'processed_at', 'raw_gateway_response'])
                    else:
                        Refund.objects.create(
                            payment=payment,
                            order=order,
                            initiated_by=payment.renter,
                            gateway_refund_id=rzp_refund_id,
                            amount_paise=refund_amt,
                            currency=payment.currency,
                            reason='Processed via Razorpay webhook',
                            status='PROCESSED',
                            raw_gateway_response=sanitized_payload,
                            processed_at=now,
                        )

                if payment.refund_amount_paise >= payment.security_deposit_paise:
                    order.deposit_status = 'REFUND_COMPLETED'
                    order.owner_deposit_returned = True
                    order.owner_deposit_returned_at = order.owner_deposit_returned_at or now
                    if order.status in ('RETURN_PENDING_CONFIRMATION', 'DEPOSIT_REFUND_PENDING_CONFIRMATION', 'READY_FOR_PICKUP'):
                        order.status = 'DEPOSIT_REFUND_COMPLETED'
                order.save()

            record_audit_log(
                None,
                f'WEBHOOK_{event_type.upper()}',
                'Payment',
                str(payment.id),
                {'event_id': event_id, 'order_id': order.order_id, 'payment_status': payment.status},
                request=request,
            )

        evt.processed = True
        evt.processed_at = now
        evt.save(update_fields=['processed', 'processed_at'])

    return Response({'status': 'processed', 'event_id': event_id, 'event_type': event_type}, status=200)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def list_payments(request):
    """Return payment history scoped strictly to the authenticated student (as renter or owner) or admin."""
    qs = Payment.objects.select_related('order', 'order__item', 'renter').order_by('-created_at')
    if not request.user.is_staff:
        profile = get_student_profile(request.user)
        if not profile:
            return Response([])
        qs = qs.filter(Q(order__renter=profile) | Q(order__item__owner=profile)).distinct()
    return Response(PaymentSerializer(qs, many=True).data)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_payment_detail(request, payment_id):
    payment = get_object_or_404(Payment.objects.select_related('order', 'order__item', 'renter'), pk=payment_id)
    profile = get_student_profile(request.user)
    if not request.user.is_staff:
        if not profile or (payment.order.renter_id != profile.id and payment.order.item.owner_id != profile.id):
            return Response({'error': 'You do not have permission to view this payment.'}, status=status.HTTP_403_FORBIDDEN)

    return Response(PaymentSerializer(payment).data)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def refund_razorpay_payment(request):
    """
    Initiate a Razorpay refund (typically refundable deposit after return, or full refund before pickup).
    Only the item owner or an admin can initiate a refund. Never marks deposit returned unless Razorpay returns processed.
    """
    payment_id = request.data.get('paymentId') or request.data.get('payment_id')
    order_id = request.data.get('orderId') or request.data.get('order_id')
    requested_amount_inr = request.data.get('amount')
    reason = (request.data.get('reason') or 'Security deposit / booking refund').strip()

    profile = get_student_profile(request.user)

    with transaction.atomic():
        if payment_id:
            payment = (
                Payment.objects.select_for_update()
                .select_related('order', 'order__item', 'order__item__owner')
                .filter(pk=payment_id)
                .first()
            )
        elif order_id:
            payment = (
                Payment.objects.select_for_update()
                .select_related('order', 'order__item', 'order__item__owner')
                .filter(order_id=order_id, status='CAPTURED')
                .order_by('-created_at')
                .first()
            )
        else:
            return Response({'error': 'paymentId or orderId is required.'}, status=status.HTTP_400_BAD_REQUEST)

        if not payment:
            return Response({'error': 'Captured payment record not found.'}, status=status.HTTP_404_NOT_FOUND)

        order = RentalOrder.objects.select_for_update().get(pk=payment.order_id)
        is_owner = profile is not None and order.item.owner_id == profile.id
        if not request.user.is_staff and not is_owner:
            return Response(
                {'error': 'Only the item owner or an admin can initiate a payment refund.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        if payment.status not in ('CAPTURED', 'PARTIALLY_REFUNDED') or not payment.razorpay_payment_id:
            return Response(
                {'error': f'Payment is in state {payment.status} and cannot be refunded.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Eligible lifecycle states: after return confirmation, dispute resolution, or cancellation before handover
        eligible_statuses = (
            'READY_FOR_PICKUP',
            'RETURN_PENDING_CONFIRMATION',
            'DEPOSIT_REFUND_PENDING_CONFIRMATION',
            'RETURNED',
            'DISPUTED',
            'CANCELLED',
        )
        if order.status not in eligible_statuses and not request.user.is_staff:
            return Response(
                {'error': 'Refund is only permitted after gadget return confirmation or pre-pickup cancellation.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if requested_amount_inr is not None and requested_amount_inr != '':
            try:
                refund_paise = int((Decimal(str(requested_amount_inr)) * Decimal('100')).to_integral_value())
            except Exception:
                return Response({'error': 'Invalid refund amount.'}, status=status.HTTP_400_BAD_REQUEST)
        else:
            # Default: refund security deposit once returned, or full amount if cancelled before handover
            if order.status in ('READY_FOR_PICKUP', 'CANCELLED') and not order.renter_handover_confirmed:
                refund_paise = payment.amount_paise
            else:
                refund_paise = payment.security_deposit_paise

        remaining_refundable = payment.amount_paise - payment.refund_amount_paise
        if refund_paise <= 0 or refund_paise > remaining_refundable:
            return Response(
                {'error': f'Refund amount must be between ₹1 and ₹{remaining_refundable / 100:.2f}.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        adapter = get_razorpay_adapter()
        try:
            rzp_refund = adapter.refund_payment(
                payment.razorpay_payment_id,
                refund_paise,
                notes={'order_id': order.order_id, 'reason': reason[:200]},
            )
        except PaymentGatewayConfigError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        except PaymentGatewayError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_502_BAD_GATEWAY)

        now = timezone.now()
        sanitized_refund = sanitize_gateway_payload(rzp_refund or {})
        gw_refund_status = str(sanitized_refund.get('status') or 'pending').lower()
        payment.razorpay_refund_id = sanitized_refund.get('id', '')
        payment.refund_amount_paise = payment.refund_amount_paise + refund_paise
        payment.raw_gateway_response = sanitized_refund

        if gw_refund_status == 'processed':
            payment.refund_status = 'PROCESSED'
            payment.refunded_at = now
            if payment.refund_amount_paise >= payment.amount_paise:
                payment.status = 'REFUNDED'
                order.payment_status = 'REFUNDED'
            else:
                payment.status = 'PARTIALLY_REFUNDED'
                order.payment_status = 'PARTIALLY_REFUNDED'

            if payment.refund_amount_paise >= payment.security_deposit_paise:
                order.deposit_status = 'REFUND_COMPLETED'
                order.owner_deposit_returned = True
                order.owner_deposit_returned_at = now
                if order.status in ('RETURN_PENDING_CONFIRMATION', 'DEPOSIT_REFUND_PENDING_CONFIRMATION'):
                    order.status = 'DEPOSIT_REFUND_COMPLETED'
        else:
            payment.refund_status = 'PENDING'
            payment.status = 'REFUND_PENDING'
            order.payment_status = 'REFUND_PENDING'
            if order.deposit_status != 'DISPUTED':
                order.deposit_status = 'REFUND_PENDING_CONFIRMATION'

        payment.save()
        order.save()

        Refund.objects.create(
            payment=payment,
            order=order,
            initiated_by=profile,
            gateway_refund_id=payment.razorpay_refund_id or '',
            amount_paise=refund_paise,
            currency=payment.currency,
            reason=reason[:255],
            status='PROCESSED' if gw_refund_status == 'processed' else 'PENDING',
            raw_gateway_response=sanitized_refund,
            processed_at=now if gw_refund_status == 'processed' else None,
        )

        record_audit_log(
            request.user,
            'PAYMENT_REFUND_INITIATED',
            'Payment',
            str(payment.id),
            {
                'order_id': order.order_id,
                'razorpay_refund_id': payment.razorpay_refund_id,
                'refund_paise': refund_paise,
                'gateway_status': gw_refund_status,
            },
            request=request,
        )

    return Response(
        {
            'success': True,
            'message': f"Razorpay refund {payment.refund_status.lower()}.",
            'payment': PaymentSerializer(payment).data,
            'order': RentalOrderSerializer(order, context={'request': request}).data,
        },
        status=status.HTTP_200_OK,
    )
