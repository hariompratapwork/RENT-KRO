import random
import time
import uuid

from django.db import transaction
from django.db.models import Avg, Count, Q
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny, IsAdminUser, IsAuthenticated
from rest_framework.response import Response

from .models import (
    AdminService,
    AuditLog,
    Availability,
    Campus,
    CommissionRecord,
    Conversation,
    Favorite,
    Message,
    Notification,
    Payment,
    RentalItem,
    RentalOrder,
    RentalRequest,
    Review,
    ServiceRequest,
)
from .permissions import (
    IsConversationParticipantOrAdmin,
    IsItemOwnerOrReadOnly,
    IsOrderParticipantOrAdmin,
    IsRentalRequestParticipantOrAdmin,
    get_student_profile,
)
from .serializers import (
    AdminServiceSerializer,
    AuditLogSerializer,
    AvailabilitySerializer,
    CampusSerializer,
    ConversationSerializer,
    FavoriteSerializer,
    MessageSerializer,
    NotificationSerializer,
    RentalItemSerializer,
    RentalOrderSerializer,
    RentalRequestSerializer,
    ReviewSerializer,
    ServiceRequestSerializer,
)
from .services import (
    calculate_order_pricing,
    check_item_availability,
    create_notification,
    get_or_create_profile_for_user,
    parse_iso_date,
    record_audit_log,
    validate_media_url,
)


class CampusViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Campus.objects.all()
    serializer_class = CampusSerializer
    permission_classes = [AllowAny]


class RentalItemViewSet(viewsets.ModelViewSet):
    queryset = RentalItem.objects.all().select_related('owner').prefetch_related('reviews')
    serializer_class = RentalItemSerializer
    permission_classes = [IsItemOwnerOrReadOnly]

    def get_queryset(self):
        qs = super().get_queryset()
        category = self.request.query_params.get('category')
        search = self.request.query_params.get('search')
        campus = self.request.query_params.get('campus')
        condition = self.request.query_params.get('condition')
        max_price = self.request.query_params.get('max_price')
        available_only = self.request.query_params.get('available_only')
        sort_by = self.request.query_params.get('sort')

        if category and category != 'All':
            qs = qs.filter(category__iexact=category)
        if campus:
            qs = qs.filter(campus__icontains=campus)
        if condition and condition != 'All':
            qs = qs.filter(condition=condition)
        if max_price:
            try:
                qs = qs.filter(price_per_day__lte=float(max_price))
            except ValueError:
                pass
        if available_only in ['true', 'True', '1']:
            qs = qs.filter(available_now=True)
        if search:
            q = search.strip()
            qs = qs.filter(
                Q(title__icontains=q)
                | Q(description__icontains=q)
                | Q(category__icontains=q)
                | Q(location__icontains=q)
            )

        if sort_by == 'price-low':
            qs = qs.order_by('price_per_day')
        elif sort_by == 'price-high':
            qs = qs.order_by('-price_per_day')
        elif sort_by == 'rating':
            qs = qs.order_by('-rating')
        elif sort_by == 'popular':
            qs = qs.order_by('-is_popular', '-rating')
        else:
            qs = qs.order_by('-created_at')
        return qs

    def create(self, request, *args, **kwargs):
        profile = get_or_create_profile_for_user(request.user)
        if not profile.verified_student and not request.user.is_staff:
            return Response(
                {'error': 'Please verify your college .ac.in email before listing items.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        data = request.data.copy()
        if not data.get('id'):
            data['id'] = f"item-{int(time.time())}-{random.randint(100, 999)}"

        serializer = self.get_serializer(data=data)
        serializer.is_valid(raise_exception=True)
        item = serializer.save(owner=profile)
        record_audit_log(
            request.user,
            'LISTING_CREATED',
            'RentalItem',
            item.id,
            {'title': item.title, 'price_per_day': float(item.price_per_day)},
            request=request,
        )
        return Response(self.get_serializer(item).data, status=status.HTTP_201_CREATED)

    def perform_update(self, serializer):
        item = serializer.save()
        record_audit_log(
            self.request.user,
            'LISTING_UPDATED',
            'RentalItem',
            item.id,
            {'title': item.title, 'price_per_day': float(item.price_per_day)},
            request=self.request,
        )

    def perform_destroy(self, instance):
        item_id = instance.id
        title = instance.title
        instance.delete()
        record_audit_log(
            self.request.user,
            'LISTING_DELETED',
            'RentalItem',
            item_id,
            {'title': title},
            request=self.request,
        )

    @action(detail=True, methods=['get', 'post'], permission_classes=[AllowAny], url_path='availability')
    def availability(self, request, pk=None):
        item = self.get_object()
        if request.method == 'POST':
            if not request.user or not request.user.is_authenticated:
                return Response({'error': 'Authentication required.'}, status=status.HTTP_401_UNAUTHORIZED)
            profile = get_student_profile(request.user)
            if not request.user.is_staff and (not profile or item.owner_id != profile.id):
                raise PermissionDenied('Only the listing owner can manage availability blocks.')
            start_d = parse_iso_date(request.data.get('startDate') or request.data.get('start_date'))
            end_d = parse_iso_date(request.data.get('endDate') or request.data.get('end_date'), default=start_d)
            if end_d < start_d:
                return Response({'error': 'endDate cannot be earlier than startDate.'}, status=status.HTTP_400_BAD_REQUEST)
            block = Availability.objects.create(
                item=item,
                start_date=start_d,
                end_date=end_d,
                is_available=bool(request.data.get('isAvailable', False)),
                reason=(request.data.get('reason') or '').strip()[:200],
                created_by=profile,
            )
            record_audit_log(request.user, 'AVAILABILITY_UPDATED', 'RentalItem', item.id, request=request)
            return Response(AvailabilitySerializer(block).data, status=status.HTTP_201_CREATED)

        start_str = request.query_params.get('start_date') or request.query_params.get('startDate')
        end_str = request.query_params.get('end_date') or request.query_params.get('endDate')
        start_d = parse_iso_date(start_str, default=timezone.localdate())
        end_d = parse_iso_date(end_str, default=start_d)
        available, reason = check_item_availability(item, start_d, end_d)
        blocks = AvailabilitySerializer(item.availability_blocks.all(), many=True).data
        return Response(
            {
                'itemId': item.id,
                'startDate': start_d.isoformat(),
                'endDate': end_d.isoformat(),
                'available': available,
                'reason': reason,
                'blocks': blocks,
            }
        )


class RentalRequestViewSet(viewsets.ModelViewSet):
    queryset = RentalRequest.objects.all().select_related('item', 'item__owner', 'renter')
    serializer_class = RentalRequestSerializer
    permission_classes = [IsAuthenticated, IsRentalRequestParticipantOrAdmin]
    http_method_names = ['get', 'post', 'head', 'options']

    def get_queryset(self):
        user = self.request.user
        qs = super().get_queryset()
        if user.is_staff or user.is_superuser:
            return qs
        profile = get_student_profile(user)
        if not profile:
            return qs.none()
        return qs.filter(Q(renter=profile) | Q(item__owner=profile))

    def create(self, request, *args, **kwargs):
        profile = get_or_create_profile_for_user(request.user)
        if not profile.verified_student and not request.user.is_staff:
            return Response(
                {'error': 'Please verify your college email before requesting a rental.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        item_id = request.data.get('itemId') or request.data.get('item_id')
        try:
            item = RentalItem.objects.select_related('owner').get(id=item_id)
        except RentalItem.DoesNotExist:
            return Response({'error': 'Rental item not found.'}, status=status.HTTP_404_NOT_FOUND)

        if item.owner_id == profile.id:
            return Response({'error': 'You cannot rent your own listed item.'}, status=status.HTTP_400_BAD_REQUEST)

        start_d = parse_iso_date(request.data.get('startDate') or request.data.get('start_date'))
        end_d = parse_iso_date(request.data.get('endDate') or request.data.get('end_date'), default=start_d)
        duration_mode = request.data.get('durationMode') or request.data.get('duration_mode') or 'DAILY'
        duration_value = request.data.get('durationValue') or request.data.get('duration_value') or 1

        available, reason = check_item_availability(item, start_d, end_d)
        if not available:
            return Response({'error': reason}, status=status.HTTP_409_CONFLICT)

        pricing = calculate_order_pricing(item, duration_mode, duration_value, start_d, end_d)

        req_id = f"REQ{timezone.now().strftime('%Y%m%d')}-{random.randint(1000, 9999)}"
        rental_req = RentalRequest.objects.create(
            id=req_id,
            item=item,
            renter=profile,
            duration_mode=pricing['duration_mode'],
            duration_value=pricing['duration_value'],
            start_date=start_d,
            end_date=end_d,
            pickup_location=request.data.get('pickupLocation') or item.location,
            notes=request.data.get('notes', ''),
            quoted_rental_fee=pricing['rental_fee'],
            quoted_security_deposit=pricing['security_deposit'],
            status='PENDING',
        )
        record_audit_log(
            request.user,
            'RENTAL_REQUEST_CREATED',
            'RentalRequest',
            rental_req.id,
            {'item_id': item.id, 'start_date': start_d.isoformat(), 'end_date': end_d.isoformat()},
            request=request,
        )
        create_notification(
            item.owner,
            f'New Rental Request for {item.title}',
            f'{profile.name} requested to rent {item.title} ({start_d.isoformat()} to {end_d.isoformat()}).',
            notification_type='RENTAL_REQUEST',
            related_object_type='RentalRequest',
            related_object_id=rental_req.id,
        )
        return Response(self.get_serializer(rental_req).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='accept')
    def accept(self, request, pk=None):
        rental_req = self.get_object()
        profile = get_student_profile(request.user)
        if not request.user.is_staff and (not profile or rental_req.item.owner_id != profile.id):
            raise PermissionDenied('Only the item owner can accept a rental request.')

        with transaction.atomic():
            locked_item = RentalItem.objects.select_for_update().select_related('owner').get(pk=rental_req.item_id)
            locked_req = RentalRequest.objects.select_for_update().get(pk=rental_req.id)

            if locked_req.status != 'PENDING':
                return Response(
                    {'error': f'Request is already {locked_req.status}.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            available, reason = check_item_availability(
                locked_item,
                locked_req.start_date,
                locked_req.end_date,
                exclude_request_id=locked_req.id,
            )
            if not available:
                return Response({'error': reason}, status=status.HTTP_409_CONFLICT)

            pricing = calculate_order_pricing(
                locked_item,
                locked_req.duration_mode,
                locked_req.duration_value,
                locked_req.start_date,
                locked_req.end_date,
            )

            locked_req.status = 'ACCEPTED'
            locked_req.responded_at = timezone.now()
            locked_req.save(update_fields=['status', 'responded_at'])

            order_id = f"CLP{timezone.now().strftime('%Y%m%d')}-{random.randint(1000, 9999)}"
            pickup_code = '#' + ''.join(random.choices('ABCDEFGHJKLMNPQRSTUVWXYZ23456789', k=4))
            order = RentalOrder.objects.create(
                order_id=order_id,
                pickup_code=pickup_code,
                qr_payload=f"RENTOZI:VERIFY:{order_id}:{pickup_code}",
                item=locked_item,
                renter=locked_req.renter,
                rental_request=locked_req,
                renter_name=locked_req.renter.name,
                renter_email=locked_req.renter.email,
                renter_campus=locked_req.renter.campus,
                duration_mode=pricing['duration_mode'],
                duration_value=pricing['duration_value'],
                start_date=locked_req.start_date.isoformat(),
                end_date=locked_req.end_date.isoformat(),
                booking_start_date=locked_req.start_date,
                booking_end_date=locked_req.end_date,
                pickup_time='10:00 AM',
                pickup_location=locked_req.pickup_location or locked_item.location,
                status='AWAITING_PAYMENT',
                payment_status='UNPAID',
                payment_method='RAZORPAY',
                rental_fee=pricing['rental_fee'],
                platform_fee=pricing['platform_fee'],
                security_deposit=pricing['security_deposit'],
                total_paid=pricing['total_amount'],
                commission_rate=pricing['commission_rate'],
                commission_amount=pricing['commission_amount'],
                commission_status='UNPAID',
                deposit_status='DEPOSIT_NOT_CONFIRMED',
            )

            record_audit_log(
                request.user,
                'RENTAL_REQUEST_ACCEPTED',
                'RentalRequest',
                locked_req.id,
                {'order_id': order.order_id, 'item_id': locked_item.id},
                request=request,
            )
            create_notification(
                locked_req.renter,
                f'Request Accepted: {locked_item.title}',
                f'Your booking request for {locked_item.title} was accepted. Order {order.order_id} created.',
                notification_type='RENTAL_REQUEST',
                related_object_type='RentalOrder',
                related_object_id=order.order_id,
            )

        return Response(
            {
                'success': True,
                'request': self.get_serializer(locked_req).data,
                'order': RentalOrderSerializer(order, context={'request': request}).data,
            }
        )

    @action(detail=True, methods=['post'], url_path='reject')
    def reject(self, request, pk=None):
        rental_req = self.get_object()
        profile = get_student_profile(request.user)
        if not request.user.is_staff and (not profile or rental_req.item.owner_id != profile.id):
            raise PermissionDenied('Only the item owner can reject a rental request.')

        if rental_req.status != 'PENDING':
            return Response({'error': f'Request is already {rental_req.status}.'}, status=status.HTTP_400_BAD_REQUEST)

        rental_req.status = 'REJECTED'
        rental_req.rejection_reason = (request.data.get('reason') or '').strip()
        rental_req.responded_at = timezone.now()
        rental_req.save(update_fields=['status', 'rejection_reason', 'responded_at'])
        record_audit_log(request.user, 'RENTAL_REQUEST_REJECTED', 'RentalRequest', rental_req.id, request=request)
        return Response({'success': True, 'request': self.get_serializer(rental_req).data})

    @action(detail=True, methods=['post'], url_path='cancel')
    def cancel(self, request, pk=None):
        rental_req = self.get_object()
        profile = get_student_profile(request.user)
        if not request.user.is_staff and (not profile or rental_req.renter_id != profile.id):
            raise PermissionDenied('Only the renter can cancel this request.')

        if rental_req.status not in ('PENDING', 'ACCEPTED'):
            return Response({'error': f'Cannot cancel request in state {rental_req.status}.'}, status=status.HTTP_400_BAD_REQUEST)

        linked_order = getattr(rental_req, 'order', None)
        if linked_order and linked_order.payment_status == 'CAPTURED':
            return Response(
                {'error': 'Cannot cancel directly after payment capture; use refund flow.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        rental_req.status = 'CANCELLED'
        rental_req.responded_at = timezone.now()
        rental_req.save(update_fields=['status', 'responded_at'])
        if linked_order and linked_order.payment_status != 'CAPTURED':
            linked_order.status = 'CANCELLED'
            linked_order.save(update_fields=['status'])

        record_audit_log(request.user, 'RENTAL_REQUEST_CANCELLED', 'RentalRequest', rental_req.id, request=request)
        return Response({'success': True, 'request': self.get_serializer(rental_req).data})


class RentalOrderViewSet(viewsets.ModelViewSet):
    queryset = RentalOrder.objects.all().select_related('item', 'item__owner', 'renter')
    serializer_class = RentalOrderSerializer
    permission_classes = [IsAuthenticated, IsOrderParticipantOrAdmin]
    http_method_names = ['get', 'post', 'head', 'options']

    def get_queryset(self):
        user = self.request.user
        qs = super().get_queryset()
        if user.is_staff or user.is_superuser:
            return qs.order_by('-created_at')
        profile = get_student_profile(user)
        if not profile:
            return qs.none()
        return qs.filter(Q(renter=profile) | Q(item__owner=profile)).order_by('-created_at')

    def _resolve_participant_role(self, order: RentalOrder, user):
        profile = get_student_profile(user)
        is_renter = profile is not None and order.renter_id == profile.id
        is_owner = profile is not None and order.item.owner_id == profile.id
        if is_renter:
            return 'RENTER'
        if is_owner:
            return 'OWNER'
        if user.is_staff:
            requested = (self.request.data.get('role') or 'ADMIN').upper()
            return requested if requested in ('RENTER', 'OWNER') else 'ADMIN'
        raise PermissionDenied('You are not a participant in this order.')

    def create(self, request, *args, **kwargs):
        profile = get_or_create_profile_for_user(request.user)
        if not profile.verified_student and not request.user.is_staff:
            return Response(
                {'error': 'Please verify your college .ac.in email before placing an order.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        data = request.data
        item_id = (
            data.get('itemId')
            or data.get('item_id')
            or (data.get('item', {}).get('id') if isinstance(data.get('item'), dict) else None)
        )
        if not item_id:
            return Response({'error': 'itemId is required.'}, status=status.HTTP_400_BAD_REQUEST)

        start_d = parse_iso_date(data.get('startDate') or data.get('start_date'), default=timezone.localdate())
        end_d = parse_iso_date(data.get('endDate') or data.get('end_date'), default=start_d)
        duration_mode = data.get('durationMode') or data.get('duration_mode') or 'DAILY'
        duration_value = data.get('durationValue') or data.get('duration_value') or 1

        with transaction.atomic():
            try:
                item = RentalItem.objects.select_for_update().select_related('owner').get(id=item_id)
            except RentalItem.DoesNotExist:
                return Response({'error': f'Item with id {item_id} not found'}, status=status.HTTP_404_NOT_FOUND)

            if item.owner_id == profile.id and not request.user.is_staff:
                return Response(
                    {'error': 'Owners cannot create rental bookings for their own item.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            available, reason = check_item_availability(item, start_d, end_d)
            if not available:
                return Response({'error': reason}, status=status.HTTP_409_CONFLICT)

            pricing = calculate_order_pricing(item, duration_mode, duration_value, start_d, end_d)

            order_id = f"CLP{timezone.now().strftime('%Y%m%d')}-{random.randint(1000, 9999)}"
            while RentalOrder.objects.filter(order_id=order_id).exists():
                order_id = f"CLP{timezone.now().strftime('%Y%m%d')}-{random.randint(1000, 9999)}"

            pickup_code = '#' + ''.join(random.choices('ABCDEFGHJKLMNPQRSTUVWXYZ23456789', k=4))
            qr_payload = f"RENTOZI:VERIFY:{order_id}:{pickup_code}"

            requested_method = (data.get('paymentMethod') or data.get('payment_method') or 'RAZORPAY').upper()
            if requested_method not in ('RAZORPAY', 'UPI_QR'):
                requested_method = 'RAZORPAY'

            order = RentalOrder.objects.create(
                order_id=order_id,
                pickup_code=pickup_code,
                qr_payload=qr_payload,
                item=item,
                renter=profile,
                renter_name=profile.name or (data.get('renterName') or 'Verified Student'),
                renter_email=profile.email,
                renter_campus=profile.campus or item.campus,
                duration_mode=pricing['duration_mode'],
                duration_value=pricing['duration_value'],
                start_date=start_d.isoformat(),
                end_date=end_d.isoformat(),
                booking_start_date=start_d,
                booking_end_date=end_d,
                pickup_time=data.get('pickupTime') or data.get('pickup_time') or '10:00 AM',
                pickup_location=data.get('pickupLocation') or data.get('pickup_location') or item.location,
                status='AWAITING_PAYMENT',
                payment_status='UNPAID',
                payment_method=requested_method,
                transaction_id='',
                rental_fee=pricing['rental_fee'],
                platform_fee=pricing['platform_fee'],
                security_deposit=pricing['security_deposit'],
                total_paid=pricing['total_amount'],
                commission_rate=pricing['commission_rate'],
                commission_amount=pricing['commission_amount'],
                commission_status='UNPAID',
                deposit_status='DEPOSIT_NOT_CONFIRMED',
                student_id_card_url=data.get('studentIdCardUrl') or data.get('student_id_card_url'),
            )

            record_audit_log(
                request.user,
                'ORDER_CREATED',
                'RentalOrder',
                order.order_id,
                {
                    'item_id': item.id,
                    'rental_fee': float(order.rental_fee),
                    'security_deposit': float(order.security_deposit),
                    'total_paid': float(order.total_paid),
                },
                request=request,
            )

        serializer = self.get_serializer(order)
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='renter-paid')
    def renter_paid(self, request, pk=None):
        """Legacy direct UPI proof submission — strictly scoped to renter on UPI_QR orders."""
        order = self.get_object()
        profile = get_student_profile(request.user)
        if not request.user.is_staff and (not profile or order.renter_id != profile.id):
            raise PermissionDenied('Only the renter of this order can submit payment proof.')
        if order.payment_method != 'UPI_QR':
            return Response({'error': 'Use /api/payments/verify/ for gateway orders.'}, status=status.HTTP_400_BAD_REQUEST)

        order.payment_proof_url = request.data.get('paymentProofUrl') or request.data.get('payment_proof_url') or order.payment_proof_url
        order.upi_reference_no = request.data.get('upiReferenceNo') or request.data.get('upi_reference_no') or order.upi_reference_no
        order.renter_paid_confirmed = True
        order.renter_paid_at = timezone.now()
        order.payment_timestamp = timezone.now().isoformat()
        order.owner_payment_rejected = False
        order.status = 'PAYMENT_PROOF_SUBMITTED'
        order.save()
        record_audit_log(request.user, 'UPI_PROOF_SUBMITTED', 'RentalOrder', order.order_id, request=request)
        return Response({'success': True, 'order': self.get_serializer(order).data})

    @action(detail=True, methods=['post'], url_path='owner-confirm-payment')
    def owner_confirm_payment(self, request, pk=None):
        """Legacy direct UPI confirmation — strictly scoped to item owner on UPI_QR orders."""
        order = self.get_object()
        profile = get_student_profile(request.user)
        if not request.user.is_staff and (not profile or order.item.owner_id != profile.id):
            raise PermissionDenied('Only the item owner can confirm direct UPI receipt.')
        if order.payment_method != 'UPI_QR':
            return Response({'error': 'Gateway orders are confirmed via signature/webhook verification.'}, status=status.HTTP_400_BAD_REQUEST)

        order.owner_payment_confirmed = True
        order.owner_payment_confirmed_at = timezone.now()
        order.owner_payment_rejected = False
        order.status = 'PAYMENT_CONFIRMED_BY_OWNER'
        order.save()
        record_audit_log(request.user, 'UPI_PAYMENT_CONFIRMED_BY_OWNER', 'RentalOrder', order.order_id, request=request)
        return Response({'success': True, 'order': self.get_serializer(order).data})

    @action(detail=True, methods=['post'], url_path='owner-reject-payment')
    def owner_reject_payment(self, request, pk=None):
        """Legacy direct UPI rejection — strictly scoped to item owner on UPI_QR orders."""
        order = self.get_object()
        profile = get_student_profile(request.user)
        if not request.user.is_staff and (not profile or order.item.owner_id != profile.id):
            raise PermissionDenied('Only the item owner can reject payment.')
        if order.payment_method != 'UPI_QR':
            return Response({'error': 'Not applicable for gateway orders.'}, status=status.HTTP_400_BAD_REQUEST)

        order.owner_payment_rejected = True
        order.owner_payment_rejected_at = timezone.now()
        order.payment_dispute_reason = request.data.get('reason', 'Owner checked bank records and did not receive payment.')
        order.status = 'PAYMENT_DISPUTED'
        order.save()
        record_audit_log(request.user, 'UPI_PAYMENT_REJECTED_BY_OWNER', 'RentalOrder', order.order_id, request=request)
        return Response({'success': True, 'order': self.get_serializer(order).data})

    @action(detail=True, methods=['post'], url_path='confirm-handover')
    def confirm_handover(self, request, pk=None):
        """Confirm physical handover & condition checklist ONLY after verified payment capture."""
        order = self.get_object()
        if not order.has_verified_payment_for_handover():
            return Response(
                {
                    'error': 'Gadget handover is blocked until Razorpay payment is captured and verified.',
                    'code': 'PAYMENT_NOT_VERIFIED',
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        role = self._resolve_participant_role(order, request.user)
        if role not in ('RENTER', 'OWNER'):
            raise PermissionDenied('Only renter or owner can confirm physical handover.')

        now = timezone.now()
        checklist = request.data.get('checklist', {})
        if isinstance(checklist, dict) and checklist:
            existing = dict(order.pickup_checklist or {})
            existing.update(checklist)
            order.pickup_checklist = existing

        photos = request.data.get('photos', [])
        if isinstance(photos, list) and photos:
            clean_photos = [validate_media_url(p, field_name='photos[]') for p in photos[:10]]
            existing_p = list(order.pickup_photos or [])
            existing_p.extend([p for p in clean_photos if p not in existing_p])
            order.pickup_photos = existing_p

        if role == 'RENTER':
            order.renter_handover_confirmed = True
            order.renter_handover_at = now
        else:
            order.owner_handover_confirmed = True
            order.owner_handover_at = now

        if order.renter_handover_confirmed and order.owner_handover_confirmed:
            order.deposit_status = 'DEPOSIT_HELD_BY_OWNER'
            order.status = 'RENTAL_IN_PROGRESS'
            if not order.rental_start_time:
                now_ms = int(time.time() * 1000)
                duration_ms = (
                    order.duration_value * 3600 * 1000
                    if order.duration_mode == 'HOURLY'
                    else order.duration_value * 24 * 3600 * 1000
                )
                order.rental_start_time = now_ms
                order.rental_end_time = now_ms + duration_ms

        order.save()
        record_audit_log(
            request.user,
            f'HANDOVER_CONFIRMED_{role}',
            'RentalOrder',
            order.order_id,
            {'status': order.status},
            request=request,
        )
        return Response(
            {
                'success': True,
                'message': f'Pickup handover confirmed by {role.lower()}.',
                'order': self.get_serializer(order).data,
            }
        )

    @action(detail=True, methods=['post'], url_path='verify-pickup')
    def verify_pickup(self, request, pk=None):
        """Owner verifies pickup code / ID card after verified payment capture."""
        order = self.get_object()
        profile = get_student_profile(request.user)
        if not request.user.is_staff and (not profile or order.item.owner_id != profile.id):
            raise PermissionDenied('Only the item owner can verify pickup handover.')

        if not order.has_verified_payment_for_handover():
            return Response(
                {'error': 'Verified Razorpay payment is required before pickup verification.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        submitted_code = (request.data.get('pickupCode') or request.data.get('pickup_code') or '').strip().upper()
        if submitted_code:
            normalized = submitted_code if submitted_code.startswith('#') else f'#{submitted_code}'
            if normalized != order.pickup_code.upper():
                return Response({'error': 'Invalid pickup code.'}, status=status.HTTP_400_BAD_REQUEST)

        now = timezone.now()
        now_ms = int(time.time() * 1000)
        duration_ms = (
            order.duration_value * 3600 * 1000
            if order.duration_mode == 'HOURLY'
            else order.duration_value * 24 * 3600 * 1000
        )

        id_card_url = request.data.get('studentIdCardUrl') or request.data.get('student_id_card_url')
        if id_card_url:
            order.student_id_card_url = validate_media_url(id_card_url, field_name='studentIdCardUrl')
            order.id_card_verified = True

        order.owner_handover_confirmed = True
        order.owner_handover_at = order.owner_handover_at or now
        order.renter_handover_confirmed = True
        order.renter_handover_at = order.renter_handover_at or now
        order.deposit_status = 'DEPOSIT_HELD_BY_OWNER'
        order.video_recorded = True
        order.video_timestamp = now.isoformat()
        order.status = 'RENTAL_IN_PROGRESS'
        order.rental_start_time = order.rental_start_time or now_ms
        order.rental_end_time = order.rental_end_time or (now_ms + duration_ms)
        order.save()

        record_audit_log(request.user, 'PICKUP_VERIFIED', 'RentalOrder', order.order_id, request=request)
        return Response(
            {
                'success': True,
                'message': 'Pickup verified! Live rental timer has started.',
                'order': self.get_serializer(order).data,
            }
        )

    @action(detail=True, methods=['post'], url_path='return-gadget')
    def return_gadget(self, request, pk=None):
        """Both renter and owner confirm physical return & return condition inspection."""
        order = self.get_object()
        if order.status not in (
            'RENTAL_IN_PROGRESS',
            'ACTIVE_RENTAL',
            'RENTAL_OVERDUE',
            'RETURN_PENDING_CONFIRMATION',
        ):
            return Response(
                {'error': f'Item cannot be marked returned in state {order.status}.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        role = self._resolve_participant_role(order, request.user)
        if role not in ('RENTER', 'OWNER'):
            raise PermissionDenied('Only renter or owner can confirm gadget return.')

        now = timezone.now()
        checklist = request.data.get('checklist', {})
        if isinstance(checklist, dict) and checklist:
            existing = dict(order.return_checklist or {})
            existing.update(checklist)
            order.return_checklist = existing

        photos = request.data.get('photos', [])
        if isinstance(photos, list) and photos:
            clean_photos = [validate_media_url(p, field_name='photos[]') for p in photos[:10]]
            existing_p = list(order.return_photos or [])
            existing_p.extend([p for p in clean_photos if p not in existing_p])
            order.return_photos = existing_p

        if role == 'RENTER':
            order.renter_return_confirmed = True
            order.renter_return_at = now
        else:
            order.owner_return_confirmed = True
            order.owner_return_at = now

        if order.renter_return_confirmed and order.owner_return_confirmed:
            order.actual_return_time = now
            order.status = 'DEPOSIT_REFUND_PENDING_CONFIRMATION'
            if order.deposit_status != 'REFUND_COMPLETED':
                order.deposit_status = 'REFUND_PENDING_CONFIRMATION'
        else:
            order.status = 'RETURN_PENDING_CONFIRMATION'

        order.save()
        record_audit_log(
            request.user,
            f'RETURN_CONFIRMED_{role}',
            'RentalOrder',
            order.order_id,
            {'status': order.status},
            request=request,
        )
        return Response(
            {
                'success': True,
                'message': f'Gadget return confirmed by {role.lower()}.',
                'order': self.get_serializer(order).data,
            }
        )

    @action(detail=True, methods=['post'], url_path='return-deposit-owner')
    def return_deposit_owner(self, request, pk=None):
        """
        Requires verified gateway refund status; blocks falsely marking Razorpay deposits returned without refund.
        """
        order = self.get_object()
        profile = get_student_profile(request.user)
        if not request.user.is_staff and (not profile or order.item.owner_id != profile.id):
            raise PermissionDenied('Only the item owner can manage deposit return.')

        if order.payment_method == 'RAZORPAY':
            processed_refund = order.payments.filter(refund_status='PROCESSED').exists()
            if not processed_refund:
                return Response(
                    {
                        'error': 'Razorpay deposit refunds must be processed through POST /api/payments/refund/ and verified before marking returned.',
                        'code': 'GATEWAY_REFUND_REQUIRED',
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

        order.owner_deposit_returned = True
        order.owner_deposit_returned_at = order.owner_deposit_returned_at or timezone.now()
        if order.payment_status in ('REFUNDED', 'PARTIALLY_REFUNDED'):
            order.deposit_status = 'REFUND_COMPLETED'
            order.status = 'DEPOSIT_REFUND_COMPLETED'
        else:
            order.deposit_status = 'REFUND_PENDING_CONFIRMATION'
            order.status = 'DEPOSIT_REFUND_PENDING_CONFIRMATION'
        order.save()
        return Response({'success': True, 'order': self.get_serializer(order).data})

    @action(detail=True, methods=['post'], url_path='confirm-deposit-renter')
    def confirm_deposit_renter(self, request, pk=None):
        order = self.get_object()
        profile = get_student_profile(request.user)
        if not request.user.is_staff and (not profile or order.renter_id != profile.id):
            raise PermissionDenied('Only the renter can confirm receipt of deposit refund.')

        if order.payment_method == 'RAZORPAY' and order.payment_status not in ('REFUNDED', 'PARTIALLY_REFUNDED'):
            return Response(
                {
                    'error': 'Cannot confirm deposit refund completed before gateway refund verification.',
                    'code': 'GATEWAY_REFUND_NOT_PROCESSED',
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        order.renter_deposit_received = True
        order.renter_deposit_received_at = timezone.now()
        if order.owner_deposit_returned or order.payment_status in ('REFUNDED', 'PARTIALLY_REFUNDED'):
            order.deposit_status = 'REFUND_COMPLETED'
            order.status = 'DEPOSIT_REFUND_COMPLETED'
        order.save()
        record_audit_log(request.user, 'DEPOSIT_RECEIPT_CONFIRMED', 'RentalOrder', order.order_id, request=request)
        return Response({'success': True, 'order': self.get_serializer(order).data})

    @action(detail=True, methods=['post'], url_path='report-problem')
    def report_problem(self, request, pk=None):
        order = self.get_object()
        role = self._resolve_participant_role(order, request.user)
        reason = (request.data.get('reason') or '').strip()
        if not reason:
            return Response({'error': 'Dispute reason is required.'}, status=status.HTTP_400_BAD_REQUEST)

        order.deposit_status = 'DISPUTED'
        order.status = 'DISPUTED'
        if order.payment_status not in ('REFUNDED', 'PARTIALLY_REFUNDED'):
            order.payment_status = 'DISPUTED'
        order.dispute_reason = reason
        order.disputed_by = f'{role} ({request.user.email})'
        order.disputed_at = timezone.now()
        order.save()
        Payment.objects.filter(
            order=order,
            status__in=['CREATED', 'PENDING', 'AUTHORIZED', 'CAPTURED'],
        ).update(status='DISPUTED')
        record_audit_log(
            request.user,
            'DISPUTE_REPORTED',
            'RentalOrder',
            order.order_id,
            {'reason': reason, 'role': role},
            request=request,
        )
        return Response(
            {
                'success': True,
                'message': 'Dispute recorded for admin review.',
                'order': self.get_serializer(order).data,
            }
        )

    @action(detail=True, methods=['post'], permission_classes=[IsAdminUser], url_path='resolve-dispute')
    def resolve_dispute(self, request, pk=None):
        order = self.get_object()
        resolution = (request.data.get('resolution') or 'Resolved by campus admin').strip()
        new_status = request.data.get('status') or 'COMPLETED'
        allowed = dict(RentalOrder.ORDER_STATUS_CHOICES)
        if new_status not in allowed:
            return Response({'error': 'Invalid target order status.'}, status=status.HTTP_400_BAD_REQUEST)

        order.dispute_resolution = resolution
        order.status = new_status
        order.save(update_fields=['dispute_resolution', 'status'])
        record_audit_log(
            request.user,
            'DISPUTE_RESOLVED',
            'RentalOrder',
            order.order_id,
            {'resolution': resolution, 'new_status': new_status},
            request=request,
        )
        return Response({'success': True, 'order': self.get_serializer(order).data})

    @action(detail=True, methods=['post'], permission_classes=[IsAdminUser], url_path='settle-commission')
    def settle_commission(self, request, pk=None):
        order = self.get_object()
        now = timezone.now()
        order.commission_status = 'SETTLED'
        order.commission_settled_at = now
        order.save(update_fields=['commission_status', 'commission_settled_at'])
        CommissionRecord.objects.filter(order=order).update(status='SETTLED', settled_at=now)
        record_audit_log(
            request.user,
            'COMMISSION_SETTLED',
            'RentalOrder',
            order.order_id,
            {'commission_amount': float(order.commission_amount)},
            request=request,
        )
        return Response(
            {
                'success': True,
                'message': 'Commission marked as settled.',
                'order': self.get_serializer(order).data,
            }
        )


class AuditLogViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = AuditLog.objects.all()
    serializer_class = AuditLogSerializer
    permission_classes = [IsAdminUser]


class AdminServiceViewSet(viewsets.ModelViewSet):
    queryset = AdminService.objects.all()
    serializer_class = AdminServiceSerializer

    def get_permissions(self):
        if self.request.method in ('GET', 'HEAD', 'OPTIONS'):
            return [AllowAny()]
        return [IsAdminUser()]


class ServiceRequestViewSet(viewsets.ModelViewSet):
    queryset = ServiceRequest.objects.all().order_by('-created_at')
    serializer_class = ServiceRequestSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        qs = super().get_queryset()
        if user.is_staff or user.is_superuser:
            return qs
        profile = get_student_profile(user)
        if profile:
            return qs.filter(Q(requester=profile) | Q(student_email__iexact=user.email))
        return qs.filter(student_email__iexact=user.email)

    def create(self, request, *args, **kwargs):
        profile = get_or_create_profile_for_user(request.user)
        data = request.data.copy()
        data['studentEmail'] = profile.email
        data['student_email'] = profile.email
        if not data.get('studentName') and not data.get('student_name'):
            data['studentName'] = profile.name

        serializer = self.get_serializer(data=data)
        serializer.is_valid(raise_exception=True)
        instance = serializer.save(requester=profile, student_email=profile.email)
        record_audit_log(
            request.user,
            'SERVICE_REQUEST_CREATED',
            'ServiceRequest',
            instance.id,
            {'service_type': instance.service_type},
            request=request,
        )
        return Response(self.get_serializer(instance).data, status=status.HTTP_201_CREATED)

    def perform_update(self, serializer):
        if not self.request.user.is_staff:
            raise PermissionDenied('Only admins can update service request status.')
        serializer.save()

    def perform_destroy(self, instance):
        if not self.request.user.is_staff:
            raise PermissionDenied('Only admins can delete service requests.')
        instance.delete()


class ConversationViewSet(viewsets.ModelViewSet):
    """Participant-only messaging threads tied to rental items/requests/orders."""

    queryset = Conversation.objects.all().select_related('item', 'renter', 'owner').prefetch_related('messages__sender')
    serializer_class = ConversationSerializer
    permission_classes = [IsAuthenticated, IsConversationParticipantOrAdmin]
    http_method_names = ['get', 'post', 'head', 'options']

    def get_queryset(self):
        user = self.request.user
        qs = super().get_queryset()
        if user.is_staff or user.is_superuser:
            return qs
        profile = get_student_profile(user)
        if not profile:
            return qs.none()
        return qs.filter(Q(renter=profile) | Q(owner=profile))

    def create(self, request, *args, **kwargs):
        profile = get_or_create_profile_for_user(request.user)
        item_id = request.data.get('itemId') or request.data.get('item_id')
        order_id = request.data.get('orderId') or request.data.get('order_id')
        request_id = request.data.get('requestId') or request.data.get('request_id')

        item = None
        order = None
        rental_req = None

        if order_id:
            order = RentalOrder.objects.select_related('item', 'item__owner', 'renter').filter(order_id=order_id).first()
            if not order:
                return Response({'error': 'Order not found.'}, status=status.HTTP_404_NOT_FOUND)
            if not request.user.is_staff and order.renter_id != profile.id and order.item.owner_id != profile.id:
                raise PermissionDenied('Only participants of this order can create its conversation.')
            item = order.item
            renter = order.renter or profile
            owner = order.item.owner
        elif request_id:
            rental_req = RentalRequest.objects.select_related('item', 'item__owner', 'renter').filter(id=request_id).first()
            if not rental_req:
                return Response({'error': 'Rental request not found.'}, status=status.HTTP_404_NOT_FOUND)
            if not request.user.is_staff and rental_req.renter_id != profile.id and rental_req.item.owner_id != profile.id:
                raise PermissionDenied('Only participants of this request can create its conversation.')
            item = rental_req.item
            renter = rental_req.renter
            owner = rental_req.item.owner
        else:
            item = RentalItem.objects.select_related('owner').filter(id=item_id).first()
            if not item:
                return Response({'error': 'Rental item not found.'}, status=status.HTTP_404_NOT_FOUND)
            if item.owner_id == profile.id:
                return Response(
                    {'error': 'Owners cannot start a renter inquiry conversation on their own item.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            renter = profile
            owner = item.owner

        conv, created = Conversation.objects.get_or_create(
            item=item,
            renter=renter,
            owner=owner,
            defaults={'order': order, 'rental_request': rental_req},
        )
        initial_body = (request.data.get('message') or request.data.get('body') or '').strip()
        if initial_body:
            Message.objects.create(conversation=conv, sender=profile, body=initial_body)
            conv.save(update_fields=['updated_at'])

        record_audit_log(
            request.user,
            'CONVERSATION_CREATED' if created else 'CONVERSATION_ACCESSED',
            'Conversation',
            str(conv.id),
            request=request,
        )
        return Response(
            self.get_serializer(conv).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    @action(detail=True, methods=['get', 'post'], url_path='messages')
    def messages(self, request, pk=None):
        conv = self.get_object()
        if request.method == 'GET':
            return Response(MessageSerializer(conv.messages.all(), many=True).data)

        body = (request.data.get('body') or request.data.get('message') or '').strip()
        if not body:
            return Response({'error': 'Message body cannot be empty.'}, status=status.HTTP_400_BAD_REQUEST)

        profile = get_or_create_profile_for_user(request.user)
        msg = Message.objects.create(conversation=conv, sender=profile, body=body)
        conv.save(update_fields=['updated_at'])
        recipient = conv.owner if profile.id == conv.renter_id else conv.renter
        create_notification(
            recipient,
            f'New message on {conv.item.title}',
            f'{profile.name}: {body[:120]}',
            notification_type='MESSAGE',
            related_object_type='Conversation',
            related_object_id=str(conv.id),
        )
        record_audit_log(request.user, 'MESSAGE_SENT', 'Conversation', str(conv.id), request=request)
        return Response(MessageSerializer(msg).data, status=status.HTTP_201_CREATED)


class ReviewViewSet(viewsets.ModelViewSet):
    """
    Reviews are publicly readable; only authenticated renters with a completed/returned
    transaction for that order can submit a review (one review per order).
    """

    queryset = Review.objects.all().select_related('item', 'order', 'reviewer').order_by('-created_at')
    serializer_class = ReviewSerializer
    http_method_names = ['get', 'post', 'delete', 'head', 'options']

    def get_permissions(self):
        if self.request.method in ('GET', 'HEAD', 'OPTIONS'):
            return [AllowAny()]
        return [IsAuthenticated()]

    def create(self, request, *args, **kwargs):
        profile = get_or_create_profile_for_user(request.user)
        order_id = (request.data.get('orderId') or request.data.get('order_id') or '').strip()
        comment = (request.data.get('comment') or '').strip()
        raw_rating = request.data.get('rating', 5.0)

        if not order_id:
            return Response(
                {'error': 'A completed transaction orderId is required to submit a review.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not comment:
            return Response({'error': 'Review comment is required.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            rating_val = float(raw_rating)
        except (TypeError, ValueError):
            return Response({'error': 'Rating must be a number between 1 and 5.'}, status=status.HTTP_400_BAD_REQUEST)
        if rating_val < 1.0 or rating_val > 5.0:
            return Response({'error': 'Rating must be between 1 and 5.'}, status=status.HTTP_400_BAD_REQUEST)

        order = RentalOrder.objects.select_related('item', 'renter').filter(order_id=order_id).first()
        if not order:
            return Response({'error': 'Transaction order not found.'}, status=status.HTTP_404_NOT_FOUND)

        if order.renter_id != profile.id:
            raise PermissionDenied('Only the renter who completed this transaction can submit a review.')

        eligible_states = (
            'RETURNED',
            'COMPLETED',
            'DEPOSIT_REFUND_PENDING_CONFIRMATION',
            'DEPOSIT_REFUND_COMPLETED',
        )
        if order.status not in eligible_states:
            return Response(
                {'error': 'Reviews can only be submitted after the rental item has been returned/completed.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        if Review.objects.filter(order=order, reviewer=profile).exists():
            return Response(
                {'error': 'You have already submitted a review for this transaction.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            review = Review.objects.create(
                id=f"rev-{uuid.uuid4().hex[:12]}",
                item=order.item,
                order=order,
                reviewer=profile,
                user_name=profile.name,
                user_avatar=profile.avatar,
                rating=rating_val,
                date=timezone.localdate().isoformat(),
                comment=comment,
            )
            agg = order.item.reviews.aggregate(avg=Avg('rating'))
            order.item.review_count = order.item.reviews.count()
            order.item.rating = round(float(agg['avg'] or rating_val), 2)
            order.item.save(update_fields=['review_count', 'rating'])

        record_audit_log(
            request.user,
            'REVIEW_SUBMITTED',
            'Review',
            review.id,
            {'order_id': order.order_id, 'item_id': order.item_id, 'rating': rating_val},
            request=request,
        )
        return Response(self.get_serializer(review).data, status=status.HTTP_201_CREATED)

    def perform_destroy(self, instance):
        profile = get_student_profile(self.request.user)
        if not self.request.user.is_staff and (not profile or instance.reviewer_id != profile.id):
            raise PermissionDenied('Only the review author or an admin can delete this review.')
        instance.delete()


CATEGORY_METADATA = {
    'Electronics': {'iconName': 'Laptop', 'description': 'Laptops, monitors, speakers & tech gear', 'imageUrl': '/laptop.png'},
    'Photography': {'iconName': 'Camera', 'description': 'Cameras, instant cams, lenses & tripods', 'imageUrl': '/instax-camera.png'},
    'Study': {'iconName': 'BookOpen', 'description': 'Scientific calculators, textbooks & study kits', 'imageUrl': '/calculator-clean.png'},
    'Gaming': {'iconName': 'Gamepad2', 'description': 'Controllers, consoles, headsets & gaming gear', 'imageUrl': '/game-controller.png'},
    'Travel': {'iconName': 'Backpack', 'description': 'Backpacks, camping gear & duffel bags', 'imageUrl': '/laptop.png'},
    'Sports': {'iconName': 'Dumbbell', 'description': 'Bicycles, rackets & sports equipment', 'imageUrl': '/laptop.png'},
    'College Essentials': {'iconName': 'Package', 'description': 'Projectors, extension boards & hostel essentials', 'imageUrl': '/speaker.png'},
}


@api_view(['GET'])
@permission_classes([AllowAny])
def categories_list(request):
    """Return rental categories with live item counts from the SQL database."""
    counts_qs = RentalItem.objects.filter(available_now=True).values('category').annotate(total=Count('id'))
    counts_map = {row['category']: row['total'] for row in counts_qs}
    payload = []
    for key, _label in RentalItem.CATEGORY_CHOICES:
        meta = CATEGORY_METADATA.get(key, {})
        payload.append(
            {
                'name': key,
                'count': counts_map.get(key, 0),
                'iconName': meta.get('iconName', 'Grid'),
                'description': meta.get('description', ''),
                'imageUrl': meta.get('imageUrl', ''),
            }
        )
    return Response(payload)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def favorites_view(request):
    """Persist and list authenticated student's saved/favorited listings."""
    profile = get_or_create_profile_for_user(request.user)

    if request.method == 'GET':
        favs = Favorite.objects.filter(user=profile).select_related('item', 'item__owner').prefetch_related('item__reviews')
        return Response(
            {
                'savedItemIds': [f.item_id for f in favs],
                'favorites': FavoriteSerializer(favs, many=True, context={'request': request}).data,
            }
        )

    item_id = (request.data.get('itemId') or request.data.get('item_id') or '').strip()
    if not item_id:
        return Response({'error': 'itemId is required.'}, status=status.HTTP_400_BAD_REQUEST)

    item = RentalItem.objects.filter(id=item_id).first()
    if not item:
        return Response({'error': 'Listing not found.'}, status=status.HTTP_404_NOT_FOUND)

    existing = Favorite.objects.filter(user=profile, item=item).first()
    action_type = request.data.get('action')
    if existing and action_type != 'add':
        existing.delete()
        saved = False
    elif not existing and action_type != 'remove':
        Favorite.objects.create(user=profile, item=item)
        saved = True
    else:
        saved = bool(existing)

    saved_ids = list(Favorite.objects.filter(user=profile).values_list('item_id', flat=True))
    record_audit_log(
        request.user,
        'FAVORITE_SAVED' if saved else 'FAVORITE_REMOVED',
        'RentalItem',
        item.id,
        request=request,
    )
    return Response({'saved': saved, 'itemId': item.id, 'savedItemIds': saved_ids})


class NotificationViewSet(viewsets.ReadOnlyModelViewSet):
    """User-scoped notifications endpoint."""

    serializer_class = NotificationSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        profile = get_student_profile(self.request.user)
        if not profile:
            return Notification.objects.none()
        return Notification.objects.filter(recipient=profile).order_by('-created_at')

    @action(detail=True, methods=['post'], url_path='read')
    def mark_read(self, request, pk=None):
        notif = self.get_object()
        if not notif.is_read:
            notif.is_read = True
            notif.read_at = timezone.now()
            notif.save(update_fields=['is_read', 'read_at'])
        return Response(self.get_serializer(notif).data)

    @action(detail=False, methods=['post'], url_path='mark-all-read')
    def mark_all_read(self, request):
        profile = get_student_profile(request.user)
        if profile:
            Notification.objects.filter(recipient=profile, is_read=False).update(
                is_read=True, read_at=timezone.now()
            )
        return Response({'success': True})
