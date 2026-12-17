from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import secrets
from typing import Any, Dict, Optional, Tuple

from django.conf import settings
from django.core.mail import send_mail
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .models import (
    AuditLog,
    Availability,
    CommissionRecord,
    EmailOTP,
    Notification,
    Payment,
    PlatformConfig,
    RentalItem,
    RentalOrder,
    RentalRequest,
    StudentProfile,
)

BLOCKING_ORDER_STATUSES = [
    'ACCEPTED',
    'AWAITING_PAYMENT',
    'PAYMENT_PROOF_SUBMITTED',
    'PAYMENT_CONFIRMED_BY_OWNER',
    'READY_FOR_PICKUP',
    'PAID',
    'RENTAL_IN_PROGRESS',
    'ACTIVE_RENTAL',
    'RENTAL_OVERDUE',
    'RETURN_PENDING_CONFIRMATION',
    'DEPOSIT_REFUND_PENDING_CONFIRMATION',
    'DISPUTED',
]


def parse_iso_date(value: Any, default: Optional[date] = None) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, str) and value.strip():
        raw = value.strip()[:10]
        try:
            return date.fromisoformat(raw)
        except ValueError as exc:
            raise ValidationError(f"Invalid date format '{value}'. Expected YYYY-MM-DD.") from exc
    if default is not None:
        return default
    raise ValidationError('Date is required in YYYY-MM-DD format.')


def calculate_order_pricing(
    item: RentalItem,
    duration_mode: str,
    duration_value: int,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
) -> Dict[str, Any]:
    """
    Authoritative server-side price, deposit, and commission calculation
    using database RentalItem values only. Never trusts frontend amounts.
    """
    mode = (duration_mode or 'DAILY').strip().upper()
    if mode not in ('HOURLY', 'DAILY'):
        raise ValidationError("duration_mode must be 'HOURLY' or 'DAILY'.")

    try:
        qty = int(duration_value)
    except (TypeError, ValueError) as exc:
        raise ValidationError('duration_value must be a positive integer.') from exc
    if qty < 1 or qty > 365:
        raise ValidationError('duration_value must be between 1 and 365.')

    if start_date and end_date:
        if end_date < start_date:
            raise ValidationError('end_date cannot be earlier than start_date.')
        if mode == 'DAILY':
            date_span_days = (end_date - start_date).days
            effective_units = max(1, date_span_days) if date_span_days > 0 else qty
        else:
            effective_units = qty
    else:
        effective_units = qty

    price_per_day = Decimal(str(item.price_per_day))
    security_deposit = Decimal(str(item.security_deposit)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

    if mode == 'HOURLY':
        raw_rental = (price_per_day / Decimal('8')) * Decimal(effective_units)
    else:
        raw_rental = price_per_day * Decimal(effective_units)

    rental_fee = raw_rental.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    if rental_fee < Decimal('1.00'):
        rental_fee = Decimal('1.00')

    config = PlatformConfig.get_active()
    raw_commission_rate = (
        config.owner_commission_rate
        if config is not None
        else getattr(settings, 'RENTOZI_COMMISSION_RATE', 5.0)
    )
    raw_platform_fee_rate = (
        config.renter_platform_fee_rate
        if config is not None
        else getattr(settings, 'RENTOZI_PLATFORM_FEE_RATE', 0.0)
    )

    commission_rate = Decimal(str(raw_commission_rate)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    platform_fee_rate = Decimal(str(raw_platform_fee_rate)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

    rental_fee_paise = int((rental_fee * Decimal('100')).to_integral_value(rounding=ROUND_HALF_UP))
    security_deposit_paise = int((security_deposit * Decimal('100')).to_integral_value(rounding=ROUND_HALF_UP))
    platform_fee_paise = int(
        ((Decimal(rental_fee_paise) * platform_fee_rate) / Decimal('100')).to_integral_value(rounding=ROUND_HALF_UP)
    )
    # Commission applies strictly to rental_fee only, never security deposit
    commission_paise = int(
        ((Decimal(rental_fee_paise) * commission_rate) / Decimal('100')).to_integral_value(rounding=ROUND_HALF_UP)
    )
    amount_paise = rental_fee_paise + platform_fee_paise + security_deposit_paise

    platform_fee = (Decimal(platform_fee_paise) / Decimal('100')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    commission_amount = (Decimal(commission_paise) / Decimal('100')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    total_amount = (Decimal(amount_paise) / Decimal('100')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

    return {
        'duration_mode': mode,
        'duration_value': effective_units,
        'rental_fee': rental_fee,
        'platform_fee_rate': platform_fee_rate,
        'platform_fee': platform_fee,
        'security_deposit': security_deposit,
        'commission_rate': commission_rate,
        'commission_amount': commission_amount,
        'total_amount': total_amount,
        'amount_paise': amount_paise,
        'rental_fee_paise': rental_fee_paise,
        'platform_fee_paise': platform_fee_paise,
        'security_deposit_paise': security_deposit_paise,
        'commission_paise': commission_paise,
    }


def dates_overlap(a_start: date, a_end: date, b_start: date, b_end: date) -> bool:
    """
    Calendar range overlap supporting both multi-day [start, end) and same-day [d, d] bookings.
    Allows checkout on day X and a new pickup on day X for multi-day rentals, while blocking overlaps.
    """
    if a_start == a_end and b_start == b_end:
        return a_start == b_start
    if a_start == a_end:
        return b_start <= a_start < b_end
    if b_start == b_end:
        return a_start <= b_start < a_end
    return a_start < b_end and a_end > b_start


def check_item_availability(
    item: RentalItem,
    start_date: date,
    end_date: date,
    exclude_order_id: Optional[str] = None,
    exclude_request_id: Optional[str] = None,
) -> Tuple[bool, str]:
    if not item.available_now:
        return False, 'This item is currently marked unavailable by the owner.'

    if end_date < start_date:
        return False, 'End date cannot be earlier than start date.'

    orders_qs = RentalOrder.objects.filter(
        item=item,
        status__in=BLOCKING_ORDER_STATUSES,
    ).exclude(
        payment_status__in=['FAILED', 'REFUNDED']
    )
    if exclude_order_id:
        orders_qs = orders_qs.exclude(order_id=exclude_order_id)

    for order in orders_qs:
        o_start = order.booking_start_date
        o_end = order.booking_end_date
        if not o_start or not o_end:
            try:
                o_start = parse_iso_date(order.start_date)
                o_end = parse_iso_date(order.end_date)
            except ValidationError:
                continue
        if dates_overlap(start_date, end_date, o_start, o_end):
            return False, f'Item already has an active booking from {o_start} to {o_end}.'

    requests_qs = RentalRequest.objects.filter(item=item, status='ACCEPTED')
    if exclude_request_id:
        requests_qs = requests_qs.exclude(id=exclude_request_id)
    if exclude_order_id:
        requests_qs = requests_qs.exclude(order__order_id=exclude_order_id)

    for req in requests_qs:
        if dates_overlap(start_date, end_date, req.start_date, req.end_date):
            return False, f'Item already has an accepted booking from {req.start_date} to {req.end_date}.'

    blocked_windows = Availability.objects.filter(item=item, is_available=False)
    for block in blocked_windows:
        if dates_overlap(start_date, end_date, block.start_date, block.end_date):
            reason = f' ({block.reason})' if block.reason else ''
            return False, f'Item is unavailable from {block.start_date} to {block.end_date}{reason}.'

    return True, 'Available'


def hash_otp_code(email: str, purpose: str, code: str) -> str:
    payload = f"{settings.SECRET_KEY}:{email.strip().lower()}:{purpose}:{code.strip()}"
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


def issue_email_otp(email: str, purpose: str) -> EmailOTP:
    clean_email = email.strip().lower()
    now = timezone.now()

    cooldown_secs = getattr(settings, 'OTP_RESEND_COOLDOWN_SECONDS', 60)
    max_per_hour = getattr(settings, 'OTP_MAX_PER_HOUR', 5)
    expiry_minutes = getattr(settings, 'OTP_EXPIRY_MINUTES', 10)
    max_attempts = getattr(settings, 'OTP_MAX_ATTEMPTS', 5)

    latest = EmailOTP.objects.filter(email=clean_email, purpose=purpose).order_by('-created_at').first()
    if latest and (now - latest.created_at).total_seconds() < cooldown_secs:
        wait_secs = int(cooldown_secs - (now - latest.created_at).total_seconds()) + 1
        raise ValidationError(
            {'detail': f'Please wait {wait_secs}s before requesting another verification code.', 'code': 'OTP_RATE_LIMITED'}
        )

    hour_count = EmailOTP.objects.filter(
        email=clean_email,
        created_at__gte=now - timedelta(hours=1),
    ).count()
    if hour_count >= max_per_hour:
        raise ValidationError(
            {'detail': 'Maximum OTP requests per hour exceeded. Try again later.', 'code': 'OTP_RATE_LIMITED'}
        )

    # Invalidate prior unused OTPs for this email & purpose
    EmailOTP.objects.filter(email=clean_email, purpose=purpose, is_used=False).update(is_used=True, used_at=now)

    # Cryptographically random 6-digit OTP (no fixed or fallback codes)
    raw_code = f"{secrets.randbelow(900000) + 100000}"
    otp_record = EmailOTP.objects.create(
        email=clean_email,
        purpose=purpose,
        code_hash=hash_otp_code(clean_email, purpose, raw_code),
        expires_at=now + timedelta(minutes=expiry_minutes),
        max_attempts=max_attempts,
    )

    subject = 'RENTOZI Campus Verification Code'
    if purpose == 'RESET_PASSWORD':
        subject = 'RENTOZI Password Reset Code'
    message = (
        f"Your RENTOZI verification code is: {raw_code}\n\n"
        f"This code expires in {expiry_minutes} minutes and can only be used once.\n"
        "If you did not request this, you can safely ignore this email."
    )
    send_mail(
        subject=subject,
        message=message,
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[clean_email],
        fail_silently=False,
    )
    return otp_record


def verify_email_otp(email: str, purpose: str, code: str) -> Tuple[bool, str]:
    clean_email = email.strip().lower()
    clean_code = (code or '').strip()
    if not clean_code:
        return False, 'Verification code is required.'

    otp_record = EmailOTP.objects.filter(
        email=clean_email,
        purpose=purpose,
        is_used=False,
    ).order_by('-created_at').first()

    if not otp_record:
        return False, 'No active verification code found. Please request a new code.'

    if otp_record.is_expired():
        otp_record.is_used = True
        otp_record.save(update_fields=['is_used'])
        return False, 'Verification code has expired. Please request a new code.'

    if otp_record.attempts >= otp_record.max_attempts:
        otp_record.is_used = True
        otp_record.save(update_fields=['is_used'])
        return False, 'Too many invalid attempts. Please request a new verification code.'

    expected_hash = hash_otp_code(clean_email, purpose, clean_code)
    if not secrets.compare_digest(otp_record.code_hash, expected_hash):
        otp_record.attempts += 1
        if otp_record.attempts >= otp_record.max_attempts:
            otp_record.is_used = True
        otp_record.save(update_fields=['attempts', 'is_used'])
        return False, 'Invalid verification code.'

    now = timezone.now()
    otp_record.is_used = True
    otp_record.used_at = now
    otp_record.save(update_fields=['is_used', 'used_at'])
    return True, 'Verified'


def get_client_ip(request) -> Optional[str]:
    if not request:
        return None
    xff = request.META.get('HTTP_X_FORWARDED_FOR')
    if xff:
        return xff.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR')


def record_audit_log(
    actor,
    action: str,
    target_type: str,
    target_id: str = '',
    metadata: Optional[Dict[str, Any]] = None,
    request=None,
) -> AuditLog:
    actor_user = actor if (actor and getattr(actor, 'is_authenticated', False)) else None
    actor_email = getattr(actor_user, 'email', '') if actor_user else (metadata or {}).get('actor_email', '')
    return AuditLog.objects.create(
        actor=actor_user,
        actor_email=actor_email,
        action=action,
        target_type=target_type,
        target_id=str(target_id),
        metadata=metadata or {},
        ip_address=get_client_ip(request),
    )


def get_or_create_profile_for_user(user) -> StudentProfile:
    profile = getattr(user, 'student_profile', None)
    if profile:
        return profile
    profile = StudentProfile.objects.filter(email=user.email.lower()).first()
    if profile:
        if not profile.user_id:
            profile.user = user
            profile.save(update_fields=['user'])
        return profile
    return StudentProfile.objects.create(
        user=user,
        email=user.email.lower(),
        name=user.get_full_name() or user.username or user.email.split('@')[0],
        verified_student=False,
        is_otp_verified=False,
    )


def create_notification(
    recipient: Optional[StudentProfile],
    title: str,
    message: str,
    notification_type: str = 'SYSTEM',
    related_object_type: str = '',
    related_object_id: str = '',
) -> Optional[Notification]:
    if not recipient:
        return None
    return Notification.objects.create(
        recipient=recipient,
        title=title[:200],
        message=message,
        notification_type=notification_type,
        related_object_type=related_object_type,
        related_object_id=str(related_object_id),
    )


def record_commission_for_payment(payment: Payment, route_transfer_id: str = '') -> CommissionRecord:
    """Idempotently record marketplace commission & platform fee separately from security deposit."""
    order = payment.order
    record, created = CommissionRecord.objects.get_or_create(
        order=order,
        defaults={
            'payment': payment,
            'owner': order.item.owner if order.item_id else None,
            'rental_fee_paise': payment.rental_fee_paise,
            'platform_fee_paise': payment.platform_fee_paise,
            'commission_rate': order.commission_rate,
            'commission_paise': payment.commission_paise,
            'security_deposit_paise': payment.security_deposit_paise,
            'currency': payment.currency,
            'status': 'SETTLED' if order.commission_status == 'SETTLED' else 'RECORDED',
            'route_transfer_id': route_transfer_id or payment.route_transfer_id or '',
            'settled_at': order.commission_settled_at,
        },
    )
    if not created and route_transfer_id and not record.route_transfer_id:
        record.route_transfer_id = route_transfer_id
        record.save(update_fields=['route_transfer_id'])
    return record


ALLOWED_DATA_IMAGE_PREFIXES = (
    'data:image/png;base64,',
    'data:image/jpeg;base64,',
    'data:image/jpg;base64,',
    'data:image/webp;base64,',
)


def validate_media_url(value: Any, field_name: str = 'imageUrl', max_bytes: int = 2 * 1024 * 1024) -> str:
    """Restrict image/ID uploads to safe HTTP(S)/relative URLs or raster image data URIs within size limits."""
    raw = str(value or '').strip()
    if not raw:
        raise ValidationError(f'{field_name} is required.')
    lowered = raw.lower()
    if lowered.startswith('data:'):
        if not any(lowered.startswith(prefix) for prefix in ALLOWED_DATA_IMAGE_PREFIXES):
            raise ValidationError(
                f'{field_name} must be a PNG, JPEG, or WebP image (unsafe data URI scheme rejected).'
            )
        # Estimate base64 decoded size cleanly without trusting client header
        if len(raw) > int(max_bytes * 1.4):
            raise ValidationError(f'{field_name} exceeds the maximum allowed upload size of 2 MB.')
        return raw
    if lowered.startswith(('https://', 'http://', '/')):
        return raw
    raise ValidationError(f'{field_name} must be a valid HTTP(S) URL, site path, or raster image upload.')
