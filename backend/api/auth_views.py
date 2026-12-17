from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import connection, transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, IsAdminUser, IsAuthenticated
from rest_framework.response import Response
from rest_framework_simplejwt.tokens import RefreshToken

from .models import StudentProfile
from .serializers import StudentProfileSerializer
from .services import get_or_create_profile_for_user, issue_email_otp, record_audit_log, validate_media_url, verify_email_otp

User = get_user_model()


def _jwt_for_user(user):
    refresh = RefreshToken.for_user(user)
    return {
        'access': str(refresh.access_token),
        'refresh': str(refresh),
    }


def _clean_ac_in(raw_email: str):
    email = (raw_email or '').strip().lower()
    if not email:
        return None, 'Email is required.'
    if '@' not in email or not email.endswith('.ac.in'):
        return None, 'Only official university emails ending with .ac.in are allowed.'
    return email, None


@api_view(['GET'])
@permission_classes([AllowAny])
def health_check(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
        db_status = 'ok'
    except Exception:
        db_status = 'error'
    return Response({'status': 'ok', 'database': db_status}, status=status.HTTP_200_OK)


@api_view(['POST'])
@permission_classes([AllowAny])
def register_student(request):
    full_name = (request.data.get('full_name') or request.data.get('fullName') or '').strip()
    email, email_err = _clean_ac_in(request.data.get('email', ''))
    enrollment_number = (
        request.data.get('enrollment_number') or request.data.get('enrollmentNumber') or ''
    ).strip()
    gr_number = (
        request.data.get('gr_number')
        or request.data.get('grNumber')
        or request.data.get('gia_number')
        or request.data.get('giaNumber')
        or ''
    ).strip()
    password = request.data.get('password') or ''
    campus = (request.data.get('campus') or 'Marwadi University').strip()

    errors = {}
    if len(full_name) < 2:
        errors['full_name'] = ['Enter your full name (at least 2 characters).']
    if email_err:
        errors['email'] = [email_err]
    if len(enrollment_number) < 4:
        errors['enrollment_number'] = ['Enter a valid enrollment number (min 4 characters).']
    if len(gr_number) < 3:
        errors['gr_number'] = ['Enter a valid GR number (min 3 characters).']
    if not password:
        errors['password'] = ['Password is required.']
    else:
        try:
            validate_password(password)
        except DjangoValidationError as exc:
            errors['password'] = list(exc.messages)

    if errors:
        return Response(errors, status=status.HTTP_400_BAD_REQUEST)

    if User.objects.filter(email__iexact=email).exists() or StudentProfile.objects.filter(email__iexact=email).exists():
        return Response(
            {'email': ['An account with this college email is already registered.']},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if StudentProfile.objects.filter(enrollment_number__iexact=enrollment_number).exists():
        return Response(
            {'enrollment_number': ['This enrollment number is already registered.']},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if StudentProfile.objects.filter(gr_number__iexact=gr_number).exists():
        return Response(
            {'gr_number': ['This GR number is already registered.']},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        with transaction.atomic():
            name_parts = full_name.split(' ', 1)
            user = User.objects.create_user(
                username=email,
                email=email,
                password=password,
                first_name=name_parts[0][:150],
                last_name=name_parts[1][:150] if len(name_parts) > 1 else '',
                is_active=False,
            )
            profile = StudentProfile.objects.create(
                user=user,
                email=email,
                name=full_name,
                enrollment_number=enrollment_number,
                gr_number=gr_number,
                campus=campus,
                verified_student=False,
                is_otp_verified=False,
            )
            issue_email_otp(email, 'REGISTER')
            record_audit_log(
                user,
                'USER_REGISTERED',
                'StudentProfile',
                profile.id,
                {'email': email, 'campus': campus},
                request=request,
            )
    except ValidationError as exc:
        detail = exc.detail if isinstance(exc.detail, dict) else {'error': str(exc.detail)}
        code = status.HTTP_429_TOO_MANY_REQUESTS if detail.get('code') == 'OTP_RATE_LIMITED' else status.HTTP_400_BAD_REQUEST
        return Response(detail, status=code)

    return Response(
        {
            'success': True,
            'message': f'Verification code sent to {email}. Verify your email to activate your account.',
            'email': email,
            'verified': False,
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(['POST'])
@permission_classes([AllowAny])
def verify_email(request):
    email, email_err = _clean_ac_in(request.data.get('email', ''))
    otp = (request.data.get('otp') or '').strip()

    if email_err:
        return Response({'error': email_err}, status=status.HTTP_400_BAD_REQUEST)
    if not otp:
        return Response({'error': 'Verification code is required.'}, status=status.HTTP_400_BAD_REQUEST)

    profile = StudentProfile.objects.select_related('user').filter(email__iexact=email).first()
    if not profile:
        return Response({'error': 'Account not found.'}, status=status.HTTP_404_NOT_FOUND)

    ok, msg = verify_email_otp(email, 'REGISTER', otp)
    if not ok:
        record_audit_log(
            profile.user,
            'EMAIL_OTP_FAILED',
            'StudentProfile',
            profile.id,
            {'email': email, 'reason': msg},
            request=request,
        )
        return Response({'error': msg}, status=status.HTTP_400_BAD_REQUEST)

    with transaction.atomic():
        if profile.user:
            profile.user.is_active = True
            profile.user.save(update_fields=['is_active'])
        profile.verified_student = True
        profile.is_otp_verified = True
        profile.save(update_fields=['verified_student', 'is_otp_verified'])
        record_audit_log(
            profile.user,
            'EMAIL_VERIFIED',
            'StudentProfile',
            profile.id,
            {'email': email},
            request=request,
        )

    tokens = _jwt_for_user(profile.user)
    return Response(
        {
            'success': True,
            'message': 'College email verified successfully.',
            **tokens,
            'user': StudentProfileSerializer(profile).data,
        },
        status=status.HTTP_200_OK,
    )


@api_view(['POST'])
@permission_classes([AllowAny])
def resend_registration_otp(request):
    email, email_err = _clean_ac_in(request.data.get('email', ''))
    if email_err:
        return Response({'error': email_err}, status=status.HTTP_400_BAD_REQUEST)

    profile = StudentProfile.objects.filter(email__iexact=email).first()
    if not profile:
        return Response({'error': 'Account not found.'}, status=status.HTTP_404_NOT_FOUND)

    try:
        issue_email_otp(email, 'REGISTER')
    except ValidationError as exc:
        detail = exc.detail if isinstance(exc.detail, dict) else {'error': str(exc.detail)}
        code = status.HTTP_429_TOO_MANY_REQUESTS if detail.get('code') == 'OTP_RATE_LIMITED' else status.HTTP_400_BAD_REQUEST
        return Response(detail, status=code)

    return Response({'success': True, 'message': f'A new verification code has been sent to {email}.'})


@api_view(['POST'])
@permission_classes([AllowAny])
def login_student(request):
    email, email_err = _clean_ac_in(request.data.get('email', ''))
    password = request.data.get('password') or ''

    if email_err:
        return Response({'error': email_err}, status=status.HTTP_400_BAD_REQUEST)
    if not password:
        return Response({'error': 'Password is required.'}, status=status.HTTP_400_BAD_REQUEST)

    user = User.objects.filter(email__iexact=email).first()
    if not user or not user.check_password(password):
        record_audit_log(
            None,
            'LOGIN_FAILED',
            'User',
            email,
            {'actor_email': email},
            request=request,
        )
        return Response({'error': 'Invalid college email or password.'}, status=status.HTTP_401_UNAUTHORIZED)

    profile = get_or_create_profile_for_user(user)
    if not user.is_active or not profile.verified_student or not profile.is_otp_verified:
        return Response(
            {
                'error': 'Your college email has not been verified yet. Please verify your OTP first.',
                'code': 'EMAIL_NOT_VERIFIED',
            },
            status=status.HTTP_403_FORBIDDEN,
        )

    tokens = _jwt_for_user(user)
    record_audit_log(user, 'USER_LOGIN', 'StudentProfile', profile.id, {'email': email}, request=request)
    return Response(
        {
            'success': True,
            **tokens,
            'user': StudentProfileSerializer(profile).data,
        },
        status=status.HTTP_200_OK,
    )


@api_view(['POST'])
@permission_classes([AllowAny])
def send_otp(request):
    email, email_err = _clean_ac_in(request.data.get('email', ''))
    if email_err:
        return Response({'error': email_err}, status=status.HTTP_400_BAD_REQUEST)

    with transaction.atomic():
        user = User.objects.filter(email__iexact=email).first()
        if not user:
            user = User.objects.create_user(
                username=email,
                email=email,
                password=None,
                first_name=email.split('@')[0].replace('.', ' ').title()[:150],
                is_active=False,
            )
            user.set_unusable_password()
            user.save()

        StudentProfile.objects.get_or_create(
            email=email,
            defaults={
                'user': user,
                'name': email.split('@')[0].replace('.', ' ').title(),
                'campus': 'Marwadi University',
                'verified_student': False,
                'is_otp_verified': False,
            },
        )

    try:
        issue_email_otp(email, 'LOGIN')
    except ValidationError as exc:
        detail = exc.detail if isinstance(exc.detail, dict) else {'error': str(exc.detail)}
        code = status.HTTP_429_TOO_MANY_REQUESTS if detail.get('code') == 'OTP_RATE_LIMITED' else status.HTTP_400_BAD_REQUEST
        return Response(detail, status=code)

    record_audit_log(user, 'OTP_SENT', 'StudentProfile', email, {'purpose': 'LOGIN'}, request=request)
    return Response(
        {
            'success': True,
            'message': f'Verification code sent to {email}. Check your inbox.',
        },
        status=status.HTTP_200_OK,
    )


@api_view(['POST'])
@permission_classes([AllowAny])
def verify_otp(request):
    email, email_err = _clean_ac_in(request.data.get('email', ''))
    otp = (request.data.get('otp') or '').strip()

    if email_err:
        return Response({'error': email_err}, status=status.HTTP_400_BAD_REQUEST)
    if not otp:
        return Response({'error': 'Email and OTP are required.'}, status=status.HTTP_400_BAD_REQUEST)

    student = StudentProfile.objects.select_related('user').filter(email__iexact=email).first()
    if not student:
        return Response({'error': 'Student not found. Request an OTP first.'}, status=status.HTTP_404_NOT_FOUND)

    ok, msg = verify_email_otp(email, 'LOGIN', otp)
    if not ok:
        record_audit_log(
            student.user,
            'LOGIN_OTP_FAILED',
            'StudentProfile',
            student.id,
            {'email': email, 'reason': msg},
            request=request,
        )
        return Response({'error': msg}, status=status.HTTP_400_BAD_REQUEST)

    with transaction.atomic():
        if not student.user:
            user = User.objects.filter(email__iexact=email).first()
            if not user:
                user = User.objects.create_user(username=email, email=email, is_active=True)
                user.set_unusable_password()
                user.save()
            student.user = user
        else:
            student.user.is_active = True
            student.user.save(update_fields=['is_active'])

        student.verified_student = True
        student.is_otp_verified = True
        student.save(update_fields=['user', 'verified_student', 'is_otp_verified'])

    tokens = _jwt_for_user(student.user)
    record_audit_log(student.user, 'OTP_VERIFIED', 'StudentProfile', student.id, {'email': email}, request=request)
    return Response(
        {
            'success': True,
            'message': 'University email verified successfully!',
            **tokens,
            'user': StudentProfileSerializer(student).data,
        },
        status=status.HTTP_200_OK,
    )


@api_view(['GET', 'PATCH'])
@permission_classes([IsAuthenticated])
def auth_me(request):
    profile = get_or_create_profile_for_user(request.user)
    if request.method == 'GET':
        return Response(StudentProfileSerializer(profile).data)

    serializer = StudentProfileSerializer(profile, data=request.data, partial=True)
    serializer.is_valid(raise_exception=True)
    serializer.save()
    record_audit_log(request.user, 'PROFILE_UPDATED', 'StudentProfile', profile.id, request=request)
    return Response(serializer.data)


@api_view(['POST'])
@permission_classes([AllowAny])
def forgot_password(request):
    email, email_err = _clean_ac_in(request.data.get('email', ''))
    if email_err:
        return Response({'error': email_err}, status=status.HTTP_400_BAD_REQUEST)

    user = User.objects.filter(email__iexact=email).first()
    if user:
        try:
            issue_email_otp(email, 'RESET_PASSWORD')
            record_audit_log(user, 'PASSWORD_RESET_REQUESTED', 'User', email, request=request)
        except ValidationError as exc:
            detail = exc.detail if isinstance(exc.detail, dict) else {'error': str(exc.detail)}
            if detail.get('code') == 'OTP_RATE_LIMITED':
                return Response(detail, status=status.HTTP_429_TOO_MANY_REQUESTS)

    return Response(
        {'success': True, 'message': 'If that college email is registered, a password reset code has been sent.'},
        status=status.HTTP_200_OK,
    )


@api_view(['POST'])
@permission_classes([AllowAny])
def reset_password(request):
    email, email_err = _clean_ac_in(request.data.get('email', ''))
    otp = (request.data.get('otp') or '').strip()
    new_password = request.data.get('password') or ''

    if email_err:
        return Response({'error': email_err}, status=status.HTTP_400_BAD_REQUEST)
    if not otp or not new_password:
        return Response({'error': 'Email, OTP, and new password are required.'}, status=status.HTTP_400_BAD_REQUEST)

    try:
        validate_password(new_password)
    except DjangoValidationError as exc:
        return Response({'password': list(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)

    user = User.objects.filter(email__iexact=email).first()
    if not user:
        return Response({'error': 'Invalid verification code or email.'}, status=status.HTTP_400_BAD_REQUEST)

    ok, msg = verify_email_otp(email, 'RESET_PASSWORD', otp)
    if not ok:
        return Response({'error': msg}, status=status.HTTP_400_BAD_REQUEST)

    user.set_password(new_password)
    user.is_active = True
    user.save(update_fields=['password', 'is_active'])
    record_audit_log(user, 'PASSWORD_RESET_COMPLETED', 'User', email, request=request)
    return Response({'success': True, 'message': 'Password reset successful. You can now sign in.'})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def logout_student(request):
    record_audit_log(request.user, 'USER_LOGOUT', 'User', request.user.email, request=request)
    return Response({'success': True, 'message': 'Signed out.'})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def submit_college_id(request):
    """Allow authenticated student to submit college ID card for admin verification."""
    raw_url = (request.data.get('studentIdCardUrl') or request.data.get('student_id_card_url') or '').strip()
    if not raw_url:
        return Response({'error': 'studentIdCardUrl is required.'}, status=status.HTTP_400_BAD_REQUEST)
    try:
        id_card_url = validate_media_url(raw_url, field_name='studentIdCardUrl')
    except ValidationError as exc:
        msg = exc.detail[0] if isinstance(exc.detail, list) else exc.detail
        return Response({'error': str(msg)}, status=status.HTTP_400_BAD_REQUEST)

    profile = get_or_create_profile_for_user(request.user)
    profile.student_id_card_url = id_card_url
    profile.college_id_status = 'PENDING_REVIEW'
    profile.college_id_rejection_reason = ''
    profile.save(update_fields=['student_id_card_url', 'college_id_status', 'college_id_rejection_reason'])
    record_audit_log(request.user, 'COLLEGE_ID_SUBMITTED', 'StudentProfile', profile.id, request=request)
    return Response({'success': True, 'user': StudentProfileSerializer(profile).data})


@api_view(['POST'])
@permission_classes([IsAdminUser])
def admin_verify_college_id(request, student_id):
    """Admin-only endpoint to verify or reject a student's submitted college ID card."""
    profile = StudentProfile.objects.filter(pk=student_id).first()
    if not profile:
        return Response({'error': 'Student profile not found.'}, status=status.HTTP_404_NOT_FOUND)

    decision = (request.data.get('decision') or 'approve').strip().lower()
    if decision not in ('approve', 'reject'):
        return Response({'error': "decision must be 'approve' or 'reject'."}, status=status.HTTP_400_BAD_REQUEST)

    now = timezone.now()
    if decision == 'approve':
        if not profile.student_id_card_url:
            return Response(
                {'error': 'Student has not submitted a college ID card yet.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        profile.college_id_status = 'VERIFIED'
        profile.college_id_verified_by = request.user
        profile.college_id_verified_at = now
        profile.college_id_rejection_reason = ''
    else:
        reason = (request.data.get('reason') or 'ID card could not be verified.').strip()
        profile.college_id_status = 'REJECTED'
        profile.college_id_verified_by = request.user
        profile.college_id_verified_at = now
        profile.college_id_rejection_reason = reason

    profile.save(
        update_fields=[
            'college_id_status',
            'college_id_verified_by',
            'college_id_verified_at',
            'college_id_rejection_reason',
        ]
    )
    record_audit_log(
        request.user,
        f'ADMIN_COLLEGE_ID_{decision.upper()}D',
        'StudentProfile',
        profile.id,
        {'student_email': profile.email, 'status': profile.college_id_status},
        request=request,
    )
    return Response({'success': True, 'user': StudentProfileSerializer(profile).data})

