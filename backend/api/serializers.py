from rest_framework import serializers

from .services import validate_media_url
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
    PlatformConfig,
    Refund,
    RentalItem,
    RentalOrder,
    RentalRequest,
    Review,
    ServiceRequest,
    StudentProfile,
)


class CampusSerializer(serializers.ModelSerializer):
    studentCount = serializers.CharField(source='student_count', required=False)
    shortName = serializers.CharField(source='short_name', required=False)

    class Meta:
        model = Campus
        fields = ['id', 'name', 'shortName', 'short_name', 'city', 'studentCount', 'student_count']


class PublicOwnerSerializer(serializers.ModelSerializer):
    """Public owner representation — intentionally omits private email, enrollment, GR, and payment IDs."""
    hostelOrDept = serializers.CharField(source='hostel_or_dept', read_only=True)
    rentalsCompleted = serializers.IntegerField(source='rentals_completed', read_only=True)
    verifiedStudent = serializers.BooleanField(source='verified_student', read_only=True)
    joinYear = serializers.CharField(source='join_year', read_only=True)

    class Meta:
        model = StudentProfile
        fields = [
            'id',
            'name',
            'avatar',
            'campus',
            'hostelOrDept',
            'rating',
            'rentalsCompleted',
            'verifiedStudent',
            'joinYear',
        ]


class StudentProfileSerializer(serializers.ModelSerializer):
    """Private self-profile serializer for authenticated user (/api/auth/me/)."""
    hostelOrDept = serializers.CharField(source='hostel_or_dept', required=False)
    rentalsCompleted = serializers.IntegerField(source='rentals_completed', read_only=True)
    verifiedStudent = serializers.BooleanField(source='verified_student', read_only=True)
    isOtpVerified = serializers.BooleanField(source='is_otp_verified', read_only=True)
    collegeIdStatus = serializers.CharField(source='college_id_status', read_only=True)
    collegeIdRejectionReason = serializers.CharField(source='college_id_rejection_reason', read_only=True)
    studentIdCardUrl = serializers.CharField(source='student_id_card_url', required=False, allow_blank=True, allow_null=True)
    joinYear = serializers.CharField(source='join_year', required=False)
    razorpayAccountId = serializers.CharField(source='razorpay_account_id', required=False, allow_blank=True)
    razorpayRouteApproved = serializers.BooleanField(source='razorpay_route_approved', read_only=True)
    isAdmin = serializers.SerializerMethodField()

    class Meta:
        model = StudentProfile
        fields = [
            'id',
            'email',
            'name',
            'avatar',
            'campus',
            'hostelOrDept',
            'rating',
            'rentalsCompleted',
            'verifiedStudent',
            'isOtpVerified',
            'collegeIdStatus',
            'collegeIdRejectionReason',
            'studentIdCardUrl',
            'joinYear',
            'razorpayAccountId',
            'razorpayRouteApproved',
            'isAdmin',
        ]
        read_only_fields = ['id', 'email', 'rating']

    def get_isAdmin(self, obj):
        return bool(obj.user and (obj.user.is_staff or obj.user.is_superuser))


class ReviewSerializer(serializers.ModelSerializer):
    userName = serializers.CharField(source='user_name', read_only=True)
    userAvatar = serializers.CharField(source='user_avatar', read_only=True)
    itemId = serializers.CharField(source='item_id', read_only=True)
    orderId = serializers.CharField(source='order_id', read_only=True)

    class Meta:
        model = Review
        fields = ['id', 'itemId', 'orderId', 'userName', 'userAvatar', 'rating', 'date', 'comment', 'created_at']
        read_only_fields = ['id', 'itemId', 'orderId', 'userName', 'userAvatar', 'date', 'created_at']


class MessageSerializer(serializers.ModelSerializer):
    senderId = serializers.CharField(source='sender_id', read_only=True)
    senderName = serializers.CharField(source='sender.name', read_only=True)

    class Meta:
        model = Message
        fields = ['id', 'conversation', 'senderId', 'senderName', 'body', 'created_at']
        read_only_fields = ['id', 'conversation', 'senderId', 'senderName', 'created_at']


class ConversationSerializer(serializers.ModelSerializer):
    itemId = serializers.CharField(source='item_id', read_only=True)
    itemTitle = serializers.CharField(source='item.title', read_only=True)
    renterName = serializers.CharField(source='renter.name', read_only=True)
    ownerName = serializers.CharField(source='owner.name', read_only=True)
    messages = MessageSerializer(many=True, read_only=True)

    class Meta:
        model = Conversation
        fields = [
            'id',
            'itemId',
            'itemTitle',
            'rental_request',
            'order',
            'renterName',
            'ownerName',
            'messages',
            'created_at',
            'updated_at',
        ]


class RentalItemSerializer(serializers.ModelSerializer):
    owner = PublicOwnerSerializer(read_only=True)
    reviews = ReviewSerializer(many=True, read_only=True)
    pricePerDay = serializers.FloatField(source='price_per_day', required=False)
    securityDeposit = serializers.FloatField(source='security_deposit', required=False)
    reviewCount = serializers.IntegerField(source='review_count', read_only=True)
    imageUrl = serializers.CharField(source='image_url', required=False)
    isPopular = serializers.BooleanField(source='is_popular', required=False)
    availableNow = serializers.BooleanField(source='available_now', required=False)
    includedItems = serializers.ListField(source='included_items', required=False)
    isOwner = serializers.SerializerMethodField()

    class Meta:
        model = RentalItem
        fields = [
            'id',
            'title',
            'category',
            'pricePerDay',
            'price_per_day',
            'securityDeposit',
            'security_deposit',
            'rating',
            'reviewCount',
            'location',
            'campus',
            'imageUrl',
            'image_url',
            'images',
            'condition',
            'isPopular',
            'is_popular',
            'availableNow',
            'available_now',
            'featured',
            'owner',
            'isOwner',
            'description',
            'highlights',
            'includedItems',
            'included_items',
            'reviews',
        ]
        read_only_fields = ['rating', 'reviewCount', 'owner', 'featured']

    def get_isOwner(self, obj):
        request = self.context.get('request')
        if not request or not getattr(request.user, 'is_authenticated', False):
            return False
        profile = getattr(request.user, 'student_profile', None)
        return profile is not None and obj.owner_id == profile.id

    def validate_price_per_day(self, value):
        if float(value) <= 0:
            raise serializers.ValidationError('Price per day must be greater than zero.')
        return value

    def validate_security_deposit(self, value):
        if float(value) < 0:
            raise serializers.ValidationError('Security deposit cannot be negative.')
        return value

    def validate_image_url(self, value):
        return validate_media_url(value, field_name='image_url')

    def validate_images(self, value):
        if not isinstance(value, list):
            raise serializers.ValidationError('images must be a list of URLs or image uploads.')
        return [validate_media_url(v, field_name='images[]') for v in value[:10]]


class PaymentSerializer(serializers.ModelSerializer):
    orderId = serializers.CharField(source='order_id', read_only=True)
    razorpayOrderId = serializers.CharField(source='razorpay_order_id', read_only=True)
    razorpayPaymentId = serializers.CharField(source='razorpay_payment_id', read_only=True)
    razorpayRefundId = serializers.CharField(source='razorpay_refund_id', read_only=True)
    amountPaise = serializers.IntegerField(source='amount_paise', read_only=True)
    amountInr = serializers.SerializerMethodField()
    rentalFeeInr = serializers.SerializerMethodField()
    platformFeePaise = serializers.IntegerField(source='platform_fee_paise', read_only=True)
    platformFeeInr = serializers.SerializerMethodField()
    securityDepositInr = serializers.SerializerMethodField()
    commissionInr = serializers.SerializerMethodField()
    refundAmountInr = serializers.SerializerMethodField()
    signatureVerified = serializers.BooleanField(source='signature_verified', read_only=True)
    refundStatus = serializers.CharField(source='refund_status', read_only=True)
    failureReason = serializers.CharField(source='failure_reason', read_only=True)
    routeSettlementStatus = serializers.CharField(source='route_settlement_status', read_only=True)
    capturedAt = serializers.DateTimeField(source='captured_at', read_only=True)
    refundedAt = serializers.DateTimeField(source='refunded_at', read_only=True)
    createdAt = serializers.DateTimeField(source='created_at', read_only=True)

    class Meta:
        model = Payment
        fields = [
            'id',
            'orderId',
            'gateway',
            'mode',
            'razorpayOrderId',
            'razorpayPaymentId',
            'razorpayRefundId',
            'amountPaise',
            'amountInr',
            'rentalFeeInr',
            'platformFeePaise',
            'platformFeeInr',
            'securityDepositInr',
            'commissionInr',
            'currency',
            'status',
            'signatureVerified',
            'refundAmountInr',
            'refundStatus',
            'failureReason',
            'routeSettlementStatus',
            'capturedAt',
            'refundedAt',
            'createdAt',
        ]

    def get_amountInr(self, obj):
        return round(obj.amount_paise / 100.0, 2)

    def get_rentalFeeInr(self, obj):
        return round(obj.rental_fee_paise / 100.0, 2)

    def get_platformFeeInr(self, obj):
        return round(obj.platform_fee_paise / 100.0, 2)

    def get_securityDepositInr(self, obj):
        return round(obj.security_deposit_paise / 100.0, 2)

    def get_commissionInr(self, obj):
        return round(obj.commission_paise / 100.0, 2)

    def get_refundAmountInr(self, obj):
        return round(obj.refund_amount_paise / 100.0, 2)


class CommissionRecordSerializer(serializers.ModelSerializer):
    orderId = serializers.CharField(source='order_id', read_only=True)
    paymentId = serializers.UUIDField(source='payment_id', read_only=True)
    rentalFeeInr = serializers.SerializerMethodField()
    platformFeeInr = serializers.SerializerMethodField()
    commissionRate = serializers.FloatField(source='commission_rate', read_only=True)
    commissionInr = serializers.SerializerMethodField()
    securityDepositInr = serializers.SerializerMethodField()
    routeTransferId = serializers.CharField(source='route_transfer_id', read_only=True)
    settledAt = serializers.DateTimeField(source='settled_at', read_only=True)
    createdAt = serializers.DateTimeField(source='created_at', read_only=True)

    class Meta:
        model = CommissionRecord
        fields = [
            'id',
            'paymentId',
            'orderId',
            'rentalFeeInr',
            'platformFeeInr',
            'commissionRate',
            'commissionInr',
            'securityDepositInr',
            'currency',
            'status',
            'routeTransferId',
            'notes',
            'settledAt',
            'createdAt',
        ]

    def get_rentalFeeInr(self, obj):
        return round(obj.rental_fee_paise / 100.0, 2)

    def get_platformFeeInr(self, obj):
        return round(obj.platform_fee_paise / 100.0, 2)

    def get_commissionInr(self, obj):
        return round(obj.commission_paise / 100.0, 2)

    def get_securityDepositInr(self, obj):
        return round(obj.security_deposit_paise / 100.0, 2)


class RentalRequestSerializer(serializers.ModelSerializer):
    item = RentalItemSerializer(read_only=True)
    itemId = serializers.CharField(write_only=True, required=False)
    renterName = serializers.CharField(source='renter.name', read_only=True)
    renterEmail = serializers.EmailField(source='renter.email', read_only=True)
    durationMode = serializers.CharField(source='duration_mode', required=False)
    durationValue = serializers.IntegerField(source='duration_value', required=False)
    startDate = serializers.DateField(source='start_date', required=False)
    endDate = serializers.DateField(source='end_date', required=False)
    pickupLocation = serializers.CharField(source='pickup_location', required=False, allow_blank=True)
    quotedRentalFee = serializers.FloatField(source='quoted_rental_fee', read_only=True)
    quotedSecurityDeposit = serializers.FloatField(source='quoted_security_deposit', read_only=True)
    rejectionReason = serializers.CharField(source='rejection_reason', read_only=True)
    respondedAt = serializers.DateTimeField(source='responded_at', read_only=True)
    orderId = serializers.SerializerMethodField()

    class Meta:
        model = RentalRequest
        fields = [
            'id',
            'item',
            'itemId',
            'renterName',
            'renterEmail',
            'durationMode',
            'durationValue',
            'startDate',
            'endDate',
            'pickupLocation',
            'notes',
            'quotedRentalFee',
            'quotedSecurityDeposit',
            'status',
            'rejectionReason',
            'respondedAt',
            'orderId',
            'created_at',
        ]
        read_only_fields = ['id', 'status', 'quotedRentalFee', 'quotedSecurityDeposit', 'created_at']

    def get_orderId(self, obj):
        order = getattr(obj, 'order', None)
        return order.order_id if order else None


class RentalOrderSerializer(serializers.ModelSerializer):
    item = RentalItemSerializer(read_only=True)
    itemId = serializers.CharField(write_only=True, required=False)

    orderId = serializers.CharField(source='order_id', read_only=True)
    pickupCode = serializers.CharField(source='pickup_code', read_only=True)
    qrPayload = serializers.CharField(source='qr_payload', read_only=True)
    renterName = serializers.CharField(source='renter_name', read_only=True)
    renterEmail = serializers.EmailField(source='renter_email', read_only=True)
    renterCampus = serializers.CharField(source='renter_campus', read_only=True)
    durationMode = serializers.CharField(source='duration_mode', read_only=True)
    durationValue = serializers.IntegerField(source='duration_value', read_only=True)
    startDate = serializers.CharField(source='start_date', read_only=True)
    endDate = serializers.CharField(source='end_date', read_only=True)
    bookingStartDate = serializers.DateField(source='booking_start_date', read_only=True)
    bookingEndDate = serializers.DateField(source='booking_end_date', read_only=True)
    pickupTime = serializers.CharField(source='pickup_time', read_only=True)
    pickupLocation = serializers.CharField(source='pickup_location', read_only=True)
    paymentStatus = serializers.CharField(source='payment_status', read_only=True)
    paymentMethod = serializers.CharField(source='payment_method', read_only=True)
    transactionId = serializers.CharField(source='transaction_id', read_only=True)
    rentalFee = serializers.FloatField(source='rental_fee', read_only=True)
    platformFee = serializers.FloatField(source='platform_fee', read_only=True)
    securityDeposit = serializers.FloatField(source='security_deposit', read_only=True)
    totalPaid = serializers.FloatField(source='total_paid', read_only=True)
    videoRecorded = serializers.BooleanField(source='video_recorded', read_only=True)
    videoTimestamp = serializers.CharField(source='video_timestamp', read_only=True)
    studentIdCardUrl = serializers.CharField(source='student_id_card_url', read_only=True)
    idCardVerified = serializers.BooleanField(source='id_card_verified', read_only=True)
    rentalStartTime = serializers.IntegerField(source='rental_start_time', read_only=True)
    rentalEndTime = serializers.IntegerField(source='rental_end_time', read_only=True)

    commissionRate = serializers.FloatField(source='commission_rate', read_only=True)
    commissionAmount = serializers.FloatField(source='commission_amount', read_only=True)
    commissionStatus = serializers.CharField(source='commission_status', read_only=True)
    commissionSettledAt = serializers.DateTimeField(source='commission_settled_at', read_only=True)

    depositStatus = serializers.CharField(source='deposit_status', read_only=True)
    renterHandoverConfirmed = serializers.BooleanField(source='renter_handover_confirmed', read_only=True)
    renterHandoverAt = serializers.DateTimeField(source='renter_handover_at', read_only=True)
    ownerHandoverConfirmed = serializers.BooleanField(source='owner_handover_confirmed', read_only=True)
    ownerHandoverAt = serializers.DateTimeField(source='owner_handover_at', read_only=True)
    ownerDepositReturned = serializers.BooleanField(source='owner_deposit_returned', read_only=True)
    ownerDepositReturnedAt = serializers.DateTimeField(source='owner_deposit_returned_at', read_only=True)
    renterDepositReceived = serializers.BooleanField(source='renter_deposit_received', read_only=True)
    renterDepositReceivedAt = serializers.DateTimeField(source='renter_deposit_received_at', read_only=True)

    pickupChecklist = serializers.JSONField(source='pickup_checklist', read_only=True)
    returnChecklist = serializers.JSONField(source='return_checklist', read_only=True)
    pickupPhotos = serializers.JSONField(source='pickup_photos', read_only=True)
    returnPhotos = serializers.JSONField(source='return_photos', read_only=True)
    renterReturnConfirmed = serializers.BooleanField(source='renter_return_confirmed', read_only=True)
    renterReturnAt = serializers.DateTimeField(source='renter_return_at', read_only=True)
    ownerReturnConfirmed = serializers.BooleanField(source='owner_return_confirmed', read_only=True)
    ownerReturnAt = serializers.DateTimeField(source='owner_return_at', read_only=True)
    actualReturnTime = serializers.DateTimeField(source='actual_return_time', read_only=True)

    disputeReason = serializers.CharField(source='dispute_reason', read_only=True)
    disputedBy = serializers.CharField(source='disputed_by', read_only=True)
    disputedAt = serializers.DateTimeField(source='disputed_at', read_only=True)
    disputeResolution = serializers.CharField(source='dispute_resolution', read_only=True)

    latestPayment = serializers.SerializerMethodField()
    viewerRole = serializers.SerializerMethodField()

    class Meta:
        model = RentalOrder
        fields = [
            'orderId',
            'order_id',
            'pickupCode',
            'pickup_code',
            'qrPayload',
            'item',
            'itemId',
            'renterName',
            'renterEmail',
            'renterCampus',
            'durationMode',
            'durationValue',
            'startDate',
            'endDate',
            'bookingStartDate',
            'bookingEndDate',
            'pickupTime',
            'pickupLocation',
            'status',
            'paymentStatus',
            'payment_status',
            'paymentMethod',
            'transactionId',
            'rentalFee',
            'platformFee',
            'securityDeposit',
            'totalPaid',
            'commissionRate',
            'commissionAmount',
            'commissionStatus',
            'commissionSettledAt',
            'depositStatus',
            'renterHandoverConfirmed',
            'renterHandoverAt',
            'ownerHandoverConfirmed',
            'ownerHandoverAt',
            'ownerDepositReturned',
            'ownerDepositReturnedAt',
            'renterDepositReceived',
            'renterDepositReceivedAt',
            'pickupChecklist',
            'returnChecklist',
            'pickupPhotos',
            'returnPhotos',
            'renterReturnConfirmed',
            'renterReturnAt',
            'ownerReturnConfirmed',
            'ownerReturnAt',
            'actualReturnTime',
            'disputeReason',
            'disputedBy',
            'disputedAt',
            'disputeResolution',
            'videoRecorded',
            'videoTimestamp',
            'studentIdCardUrl',
            'idCardVerified',
            'rentalStartTime',
            'rentalEndTime',
            'latestPayment',
            'viewerRole',
            'created_at',
        ]

    def get_latestPayment(self, obj):
        payment = obj.payments.order_by('-created_at').first()
        if not payment:
            return None
        return PaymentSerializer(payment).data

    def get_viewerRole(self, obj):
        request = self.context.get('request')
        if not request or not getattr(request.user, 'is_authenticated', False):
            return None
        profile = getattr(request.user, 'student_profile', None)
        if profile:
            if obj.renter_id == profile.id:
                return 'RENTER'
            if obj.item.owner_id == profile.id:
                return 'OWNER'
        if request.user.is_staff:
            return 'ADMIN'
        return None

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        ret['payment'] = {
            'method': instance.payment_method,
            'status': instance.payment_status,
            'transactionId': instance.transaction_id,
            'timestamp': instance.payment_timestamp or str(instance.created_at),
            'rentalFee': float(instance.rental_fee),
            'platformFee': float(instance.platform_fee),
            'securityDeposit': float(instance.security_deposit),
            'totalPaid': float(instance.total_paid),
            'commissionRate': float(instance.commission_rate),
            'commissionAmount': float(instance.commission_amount),
            'commissionStatus': instance.commission_status,
            'depositStatus': instance.deposit_status,
        }
        return ret


class AuditLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = AuditLog
        fields = ['id', 'actor_email', 'action', 'target_type', 'target_id', 'metadata', 'ip_address', 'created_at']


class AvailabilitySerializer(serializers.ModelSerializer):
    itemId = serializers.CharField(source='item_id', read_only=True)
    startDate = serializers.DateField(source='start_date')
    endDate = serializers.DateField(source='end_date')
    isAvailable = serializers.BooleanField(source='is_available', default=False)

    class Meta:
        model = Availability
        fields = ['id', 'itemId', 'startDate', 'endDate', 'isAvailable', 'reason', 'created_at']
        read_only_fields = ['id', 'itemId', 'created_at']


class NotificationSerializer(serializers.ModelSerializer):
    notificationType = serializers.CharField(source='notification_type', read_only=True)
    relatedObjectType = serializers.CharField(source='related_object_type', read_only=True)
    relatedObjectId = serializers.CharField(source='related_object_id', read_only=True)
    isRead = serializers.BooleanField(source='is_read', read_only=True)
    readAt = serializers.DateTimeField(source='read_at', read_only=True)
    createdAt = serializers.DateTimeField(source='created_at', read_only=True)

    class Meta:
        model = Notification
        fields = [
            'id',
            'title',
            'message',
            'notificationType',
            'relatedObjectType',
            'relatedObjectId',
            'isRead',
            'readAt',
            'createdAt',
        ]


class RefundSerializer(serializers.ModelSerializer):
    orderId = serializers.CharField(source='order_id', read_only=True)
    paymentId = serializers.UUIDField(source='payment_id', read_only=True)
    gatewayRefundId = serializers.CharField(source='gateway_refund_id', read_only=True)
    amountInr = serializers.SerializerMethodField()
    processedAt = serializers.DateTimeField(source='processed_at', read_only=True)
    createdAt = serializers.DateTimeField(source='created_at', read_only=True)

    class Meta:
        model = Refund
        fields = [
            'id',
            'paymentId',
            'orderId',
            'gatewayRefundId',
            'amountInr',
            'currency',
            'reason',
            'status',
            'processedAt',
            'createdAt',
        ]

    def get_amountInr(self, obj):
        return round(obj.amount_paise / 100.0, 2)


class FavoriteSerializer(serializers.ModelSerializer):
    itemId = serializers.CharField(source='item_id', read_only=True)
    item = RentalItemSerializer(read_only=True)

    class Meta:
        model = Favorite
        fields = ['id', 'itemId', 'item', 'created_at']


class AdminServiceSerializer(serializers.ModelSerializer):
    startingPrice = serializers.CharField(source='starting_price', required=False)
    iconName = serializers.CharField(source='icon_name', required=False)
    imageUrl = serializers.CharField(source='image_url', required=False)

    class Meta:
        model = AdminService
        fields = [
            'id',
            'title',
            'subtitle',
            'description',
            'startingPrice',
            'starting_price',
            'iconName',
            'icon_name',
            'imageUrl',
            'image_url',
            'deliverables',
        ]


class ServiceRequestSerializer(serializers.ModelSerializer):
    serviceType = serializers.CharField(source='service_type', required=False)
    studentName = serializers.CharField(source='student_name', required=False)
    studentEmail = serializers.EmailField(source='student_email', required=False)

    class Meta:
        model = ServiceRequest
        fields = [
            'id',
            'serviceType',
            'service_type',
            'studentName',
            'student_name',
            'studentEmail',
            'student_email',
            'campus',
            'details',
            'deadline',
            'status',
            'created_at',
        ]
        read_only_fields = ['id', 'status', 'created_at']

    def to_internal_value(self, data):
        mapped_data = data.copy()
        if 'serviceType' in data and 'service_type' not in mapped_data:
            mapped_data['service_type'] = data['serviceType']
        if 'studentName' in data and 'student_name' not in mapped_data:
            mapped_data['student_name'] = data['studentName']
        if 'studentEmail' in data and 'student_email' not in mapped_data:
            mapped_data['student_email'] = data['studentEmail']
        return super().to_internal_value(mapped_data)

    def validate_student_email(self, value):
        if not value.strip().lower().endswith('.ac.in'):
            raise serializers.ValidationError('Student email must end with .ac.in (university domain).')
        return value.strip().lower()
