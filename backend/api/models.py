from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone
import uuid


class Campus(models.Model):
    id = models.CharField(max_length=50, primary_key=True)  # e.g. 'marwadi'
    name = models.CharField(max_length=200)
    short_name = models.CharField(max_length=100)
    city = models.CharField(max_length=100)
    student_count = models.CharField(max_length=50, default='10,000+')

    class Meta:
        verbose_name_plural = "Campuses"

    def __str__(self):
        return f"{self.name} ({self.short_name})"


class StudentProfile(models.Model):
    id = models.CharField(max_length=50, primary_key=True, default=uuid.uuid4)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='student_profile',
    )
    email = models.EmailField(unique=True)
    name = models.CharField(max_length=150)
    enrollment_number = models.CharField(max_length=64, unique=True, null=True, blank=True)
    gr_number = models.CharField(max_length=64, unique=True, null=True, blank=True)
    avatar = models.TextField(
        blank=True,
        default='https://images.unsplash.com/photo-1535713875002-d1d0cf377fde?auto=format&fit=crop&q=80&w=200',
    )
    campus = models.CharField(max_length=200, default='Marwadi University')
    hostel_or_dept = models.CharField(max_length=150, blank=True, default='Engineering Dept')
    rating = models.FloatField(default=5.0)
    rentals_completed = models.IntegerField(default=0)
    # Security: False until actual email/OTP verification succeeds
    verified_student = models.BooleanField(default=False)
    join_year = models.CharField(max_length=10, default='2024')
    student_id_card_url = models.TextField(blank=True, null=True)

    # Legacy optional owner UPI settings (no longer described as a payment gateway)
    upi_id = models.CharField(max_length=100, blank=True, null=True, default='')
    upi_qr_url = models.TextField(blank=True, null=True, default='')

    # Razorpay Route linked seller account support (requires provider approval)
    razorpay_account_id = models.CharField(max_length=100, blank=True, default='')
    razorpay_route_approved = models.BooleanField(default=False)

    # Verification status fields (OTPs themselves are stored hashed & expiring in EmailOTP)
    COLLEGE_ID_STATUS_CHOICES = [
        ('UNSUBMITTED', 'Unsubmitted'),
        ('PENDING_REVIEW', 'Pending Admin Review'),
        ('VERIFIED', 'Verified by Admin'),
        ('REJECTED', 'Rejected'),
    ]
    college_id_status = models.CharField(max_length=20, choices=COLLEGE_ID_STATUS_CHOICES, default='UNSUBMITTED')
    college_id_verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='verified_student_ids',
    )
    college_id_verified_at = models.DateTimeField(null=True, blank=True)
    college_id_rejection_reason = models.TextField(blank=True, default='')

    otp_code = models.CharField(max_length=6, blank=True, null=True)
    otp_created_at = models.DateTimeField(blank=True, null=True)
    is_otp_verified = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=['campus', 'verified_student'], name='idx_student_campus_verified'),
        ]

    def __str__(self):
        return f"{self.name} ({self.email})"


class EmailOTP(models.Model):
    PURPOSE_CHOICES = [
        ('REGISTER', 'Registration Verification'),
        ('LOGIN', 'Email Login Verification'),
        ('RESET_PASSWORD', 'Password Reset'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(db_index=True)
    purpose = models.CharField(max_length=20, choices=PURPOSE_CHOICES, default='REGISTER')
    code_hash = models.CharField(max_length=128)
    expires_at = models.DateTimeField()
    attempts = models.PositiveIntegerField(default=0)
    max_attempts = models.PositiveIntegerField(default=5)
    is_used = models.BooleanField(default=False)
    used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def is_expired(self) -> bool:
        return timezone.now() >= self.expires_at

    def __str__(self):
        return f"OTP({self.email}, {self.purpose}, used={self.is_used})"


class RentalItem(models.Model):
    CATEGORY_CHOICES = [
        ('Electronics', 'Electronics'),
        ('Study', 'Study'),
        ('Gaming', 'Gaming'),
        ('Travel', 'Travel'),
        ('Sports', 'Sports'),
        ('Photography', 'Photography'),
        ('College Essentials', 'College Essentials'),
    ]

    CONDITION_CHOICES = [
        ('Like New', 'Like New'),
        ('Excellent', 'Excellent'),
        ('Good', 'Good'),
        ('Fair', 'Fair'),
    ]

    id = models.CharField(max_length=50, primary_key=True)
    title = models.CharField(max_length=200)
    category = models.CharField(max_length=50, choices=CATEGORY_CHOICES)
    price_per_day = models.DecimalField(max_digits=10, decimal_places=2)
    security_deposit = models.DecimalField(max_digits=10, decimal_places=2)
    rating = models.FloatField(default=5.0)
    review_count = models.IntegerField(default=0)
    location = models.CharField(max_length=200)
    campus = models.CharField(max_length=200, default='Marwadi University')
    image_url = models.TextField()
    images = models.JSONField(default=list, blank=True)
    condition = models.CharField(max_length=50, choices=CONDITION_CHOICES, default='Like New')
    is_popular = models.BooleanField(default=False)
    available_now = models.BooleanField(default=True)
    featured = models.BooleanField(default=False)

    # Legacy optional owner UPI fields kept for backwards migration compatibility
    owner_upi_id = models.CharField(max_length=100, blank=True, null=True, default='')
    owner_upi_qr_url = models.TextField(blank=True, null=True, default='')

    owner = models.ForeignKey(StudentProfile, on_delete=models.CASCADE, related_name='items')
    description = models.TextField(blank=True)
    highlights = models.JSONField(default=list, blank=True)
    included_items = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=['category', 'available_now'], name='idx_item_cat_avail'),
            models.Index(fields=['campus', 'available_now'], name='idx_item_campus_avail'),
            models.Index(fields=['-created_at'], name='idx_item_created'),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(price_per_day__gt=0), name='item_positive_price_per_day'),
            models.CheckConstraint(condition=Q(security_deposit__gte=0), name='item_nonneg_security_deposit'),
        ]

    def __str__(self):
        return f"{self.title} - ₹{self.price_per_day}/day"


class Availability(models.Model):
    """Owner-managed unavailability / blackout windows or scheduled blocks for a listing."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    item = models.ForeignKey(RentalItem, on_delete=models.CASCADE, related_name='availability_blocks')
    start_date = models.DateField(db_index=True)
    end_date = models.DateField(db_index=True)
    is_available = models.BooleanField(default=False)
    reason = models.CharField(max_length=200, blank=True, default='')
    created_by = models.ForeignKey(
        StudentProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_availability_blocks',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['start_date']
        indexes = [
            models.Index(fields=['item', 'start_date', 'end_date'], name='idx_avail_item_dates'),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(end_date__gte=F('start_date')), name='availability_end_gte_start'),
        ]

    def __str__(self):
        state = 'Available' if self.is_available else 'Blocked'
        return f"{self.item.title}: {state} ({self.start_date} to {self.end_date})"


class Favorite(models.Model):
    """Persisted user-saved / favorited listings."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(StudentProfile, on_delete=models.CASCADE, related_name='favorites')
    item = models.ForeignKey(RentalItem, on_delete=models.CASCADE, related_name='favorited_by')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(fields=['user', 'item'], name='unique_user_item_favorite'),
        ]

    def __str__(self):
        return f"{self.user.email} ♥ {self.item.title}"


class Review(models.Model):
    id = models.CharField(max_length=50, primary_key=True, default=uuid.uuid4)
    item = models.ForeignKey(RentalItem, on_delete=models.CASCADE, related_name='reviews')
    order = models.ForeignKey(
        'RentalOrder',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviews',
    )
    reviewer = models.ForeignKey(
        StudentProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='submitted_reviews',
    )
    user_name = models.CharField(max_length=150)
    user_avatar = models.TextField(blank=True)
    rating = models.FloatField(default=5.0)
    date = models.CharField(max_length=50, default='Recent')
    comment = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['order', 'reviewer'],
                condition=Q(order__isnull=False, reviewer__isnull=False),
                name='unique_review_per_order_reviewer',
            ),
            models.CheckConstraint(condition=Q(rating__gte=1.0, rating__lte=5.0), name='review_rating_range'),
        ]

    def __str__(self):
        return f"Review for {self.item.title} by {self.user_name} ({self.rating}★)"


class Conversation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    item = models.ForeignKey(RentalItem, on_delete=models.CASCADE, related_name='conversations')
    rental_request = models.OneToOneField(
        'RentalRequest',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='conversation',
    )
    order = models.OneToOneField(
        'RentalOrder',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='conversation',
    )
    renter = models.ForeignKey(StudentProfile, on_delete=models.CASCADE, related_name='renter_conversations')
    owner = models.ForeignKey(StudentProfile, on_delete=models.CASCADE, related_name='owner_conversations')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']
        constraints = [
            models.UniqueConstraint(
                fields=['item', 'renter', 'owner'],
                name='unique_item_renter_owner_conversation',
            ),
        ]

    def __str__(self):
        return f"Conversation({self.item.title}: {self.renter.email} <-> {self.owner.email})"


class Message(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name='messages')
    sender = models.ForeignKey(StudentProfile, on_delete=models.CASCADE, related_name='sent_messages')
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']

    def __str__(self):
        return f"Message({self.sender.email} in {self.conversation_id})"


class RentalRequest(models.Model):
    STATUS_CHOICES = [
        ('PENDING', 'Pending'),
        ('ACCEPTED', 'Accepted'),
        ('REJECTED', 'Rejected'),
        ('CANCELLED', 'Cancelled'),
    ]

    id = models.CharField(max_length=50, primary_key=True)
    item = models.ForeignKey(RentalItem, on_delete=models.CASCADE, related_name='rental_requests')
    renter = models.ForeignKey(StudentProfile, on_delete=models.CASCADE, related_name='rental_requests')
    duration_mode = models.CharField(max_length=20, default='DAILY')
    duration_value = models.IntegerField(default=1)
    start_date = models.DateField()
    end_date = models.DateField()
    pickup_location = models.CharField(max_length=200, blank=True)
    notes = models.TextField(blank=True)
    quoted_rental_fee = models.DecimalField(max_digits=10, decimal_places=2)
    quoted_security_deposit = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING')
    rejection_reason = models.TextField(blank=True)
    responded_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Request {self.id} - {self.item.title} ({self.status})"


class RentalOrder(models.Model):
    ORDER_STATUS_CHOICES = [
        ('AWAITING_PAYMENT', 'Awaiting Payment'),
        ('PAYMENT_PROOF_SUBMITTED', 'Payment Proof Submitted'),
        ('PAYMENT_CONFIRMED_BY_OWNER', 'Payment Confirmed by Owner'),
        ('PAYMENT_DISPUTED', 'Payment Disputed'),
        ('READY_FOR_PICKUP', 'Ready for Pickup'),
        ('RENTAL_IN_PROGRESS', 'Rental In Progress'),
        ('RENTAL_OVERDUE', 'Rental Overdue'),
        ('RETURN_PENDING_CONFIRMATION', 'Return Pending Confirmation'),
        ('DEPOSIT_REFUND_PENDING_CONFIRMATION', 'Deposit Refund Pending Confirmation'),
        ('DEPOSIT_REFUND_COMPLETED', 'Deposit Refund Completed'),
        ('CANCELLED', 'Cancelled'),
        # Legacy status compatibility:
        ('REQUESTED', 'REQUESTED'),
        ('ACCEPTED', 'ACCEPTED'),
        ('PAID', 'PAID'),
        ('ACTIVE_RENTAL', 'ACTIVE_RENTAL'),
        ('RETURNED', 'RETURNED'),
        ('COMPLETED', 'COMPLETED'),
        ('DISPUTED', 'DISPUTED'),
    ]

    PAYMENT_STATUS_CHOICES = [
        ('UNPAID', 'Unpaid'),
        ('PENDING', 'Payment Pending'),
        ('AUTHORIZED', 'Payment Authorized'),
        ('CAPTURED', 'Payment Captured'),
        ('FAILED', 'Payment Failed'),
        ('REFUND_PENDING', 'Refund Pending'),
        ('PARTIALLY_REFUNDED', 'Partially Refunded'),
        ('REFUNDED', 'Refunded'),
        ('DISPUTED', 'Disputed'),
    ]

    order_id = models.CharField(max_length=100, unique=True, primary_key=True)
    pickup_code = models.CharField(max_length=20)
    qr_payload = models.TextField()
    item = models.ForeignKey(RentalItem, on_delete=models.CASCADE, related_name='orders')
    renter = models.ForeignKey(
        StudentProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='rented_orders',
    )
    rental_request = models.OneToOneField(
        RentalRequest,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='order',
    )

    renter_name = models.CharField(max_length=150)
    renter_email = models.EmailField()
    renter_campus = models.CharField(max_length=200)
    duration_mode = models.CharField(max_length=20, default='DAILY')  # 'HOURLY' or 'DAILY'
    duration_value = models.IntegerField(default=1)
    start_date = models.CharField(max_length=50)
    end_date = models.CharField(max_length=50)
    booking_start_date = models.DateField(null=True, blank=True, db_index=True)
    booking_end_date = models.DateField(null=True, blank=True, db_index=True)
    pickup_time = models.CharField(max_length=50, blank=True)
    pickup_location = models.CharField(max_length=200, blank=True)

    # Rental lifecycle status (separate from payment_status)
    status = models.CharField(max_length=50, choices=ORDER_STATUS_CHOICES, default='AWAITING_PAYMENT')
    payment_status = models.CharField(max_length=30, choices=PAYMENT_STATUS_CHOICES, default='UNPAID')

    # Legacy Direct Owner UPI fields (kept for schema continuity)
    owner_upi_id = models.CharField(max_length=100, blank=True, default='')
    owner_upi_qr_url = models.TextField(blank=True, default='')

    # Gateway / Transaction summary fields (authoritatively computed on backend)
    payment_method = models.CharField(max_length=50, default='RAZORPAY')
    transaction_id = models.CharField(max_length=100, blank=True, default='')
    rental_fee = models.DecimalField(max_digits=10, decimal_places=2)
    platform_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0.0)
    security_deposit = models.DecimalField(max_digits=10, decimal_places=2)
    total_paid = models.DecimalField(max_digits=10, decimal_places=2)
    payment_timestamp = models.CharField(max_length=100, blank=True)

    # Legacy proof fields
    payment_proof_url = models.TextField(blank=True, null=True)
    upi_reference_no = models.CharField(max_length=100, blank=True, null=True)
    renter_paid_confirmed = models.BooleanField(default=False)
    renter_paid_at = models.DateTimeField(null=True, blank=True)
    owner_payment_confirmed = models.BooleanField(default=False)
    owner_payment_confirmed_at = models.DateTimeField(null=True, blank=True)
    owner_payment_rejected = models.BooleanField(default=False)
    owner_payment_rejected_at = models.DateTimeField(null=True, blank=True)
    payment_dispute_reason = models.TextField(blank=True, null=True)

    # Commission Management (Calculated strictly on rental_fee only, excluding refundable deposit)
    commission_rate = models.DecimalField(max_digits=5, decimal_places=2, default=5.0)
    commission_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0.0)
    commission_status = models.CharField(
        max_length=30,
        choices=[('UNPAID', 'UNPAID'), ('SETTLED', 'SETTLED')],
        default='UNPAID',
    )
    commission_settled_at = models.DateTimeField(null=True, blank=True)

    # Refundable Security Deposit Lifecycle
    DEPOSIT_STATUS_CHOICES = [
        ('DEPOSIT_NOT_CONFIRMED', 'Deposit Not Confirmed'),
        ('DEPOSIT_HELD_BY_OWNER', 'Deposit Held / Verified'),
        ('REFUND_PENDING_CONFIRMATION', 'Deposit Refund Pending Confirmation'),
        ('REFUND_COMPLETED', 'Deposit Refund Completed'),
        ('DISPUTED', 'Disputed / Problem Reported'),
    ]
    deposit_status = models.CharField(max_length=50, choices=DEPOSIT_STATUS_CHOICES, default='DEPOSIT_NOT_CONFIRMED')
    renter_handover_confirmed = models.BooleanField(default=False)
    renter_handover_at = models.DateTimeField(null=True, blank=True)
    owner_handover_confirmed = models.BooleanField(default=False)
    owner_handover_at = models.DateTimeField(null=True, blank=True)
    owner_deposit_returned = models.BooleanField(default=False)
    owner_deposit_returned_at = models.DateTimeField(null=True, blank=True)
    renter_deposit_received = models.BooleanField(default=False)
    renter_deposit_received_at = models.DateTimeField(null=True, blank=True)

    # Gadget Condition Checklists and Inspection Photos
    pickup_checklist = models.JSONField(default=dict, blank=True)
    return_checklist = models.JSONField(default=dict, blank=True)
    pickup_photos = models.JSONField(default=list, blank=True)
    return_photos = models.JSONField(default=list, blank=True)
    renter_return_confirmed = models.BooleanField(default=False)
    renter_return_at = models.DateTimeField(null=True, blank=True)
    owner_return_confirmed = models.BooleanField(default=False)
    owner_return_at = models.DateTimeField(null=True, blank=True)
    actual_return_time = models.DateTimeField(null=True, blank=True)

    # Problem / Disagreement reporting
    dispute_reason = models.TextField(blank=True, null=True)
    disputed_by = models.CharField(max_length=100, blank=True, null=True)
    disputed_at = models.DateTimeField(null=True, blank=True)
    dispute_resolution = models.TextField(blank=True, null=True)

    # Verification and Live Timer
    video_recorded = models.BooleanField(default=False)
    video_timestamp = models.CharField(max_length=100, blank=True, null=True)
    student_id_card_url = models.TextField(blank=True, null=True)
    id_card_verified = models.BooleanField(default=False)
    rental_start_time = models.BigIntegerField(null=True, blank=True)  # Unix ms
    rental_end_time = models.BigIntegerField(null=True, blank=True)    # Unix ms
    created_at = models.DateTimeField(auto_now_add=True)

    def has_verified_payment_for_handover(self) -> bool:
        if self.payment_method == 'UPI_QR':
            return bool(self.owner_payment_confirmed)
        return self.payment_status == 'CAPTURED'

    def __str__(self):
        return f"Order {self.order_id} - {self.item.title} ({self.status} / {self.payment_status})"


class Payment(models.Model):
    STATUS_CHOICES = [
        ('CREATED', 'Created'),
        ('PENDING', 'Pending'),
        ('AUTHORIZED', 'Authorized'),
        ('CAPTURED', 'Captured'),
        ('FAILED', 'Failed'),
        ('REFUND_PENDING', 'Refund Pending'),
        ('PARTIALLY_REFUNDED', 'Partially Refunded'),
        ('REFUNDED', 'Refunded'),
        ('DISPUTED', 'Disputed'),
    ]

    MODE_CHOICES = [
        ('test', 'Test Mode'),
        ('live', 'Live Mode'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(RentalOrder, on_delete=models.CASCADE, related_name='payments')
    renter = models.ForeignKey(
        StudentProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='payments',
    )
    gateway = models.CharField(max_length=30, default='RAZORPAY')
    mode = models.CharField(max_length=10, choices=MODE_CHOICES, default='test')
    razorpay_order_id = models.CharField(max_length=100, unique=True, db_index=True)
    razorpay_payment_id = models.CharField(max_length=100, blank=True, null=True, db_index=True)
    razorpay_signature = models.CharField(max_length=255, blank=True, null=True)
    razorpay_refund_id = models.CharField(max_length=100, blank=True, null=True)

    amount_paise = models.PositiveIntegerField()
    rental_fee_paise = models.PositiveIntegerField()
    platform_fee_paise = models.PositiveIntegerField(default=0)
    security_deposit_paise = models.PositiveIntegerField()
    commission_paise = models.PositiveIntegerField(default=0)
    currency = models.CharField(max_length=10, default='INR')

    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default='CREATED')
    signature_verified = models.BooleanField(default=False)

    refund_amount_paise = models.PositiveIntegerField(default=0)
    refund_status = models.CharField(max_length=30, blank=True, default='')
    failure_reason = models.TextField(blank=True, default='')

    # Razorpay Route seller settlement metadata (inactive unless approved & enabled)
    route_transfer_id = models.CharField(max_length=100, blank=True, default='')
    route_settlement_status = models.CharField(max_length=30, blank=True, default='NOT_ENABLED')

    raw_gateway_response = models.JSONField(default=dict, blank=True)
    captured_at = models.DateTimeField(null=True, blank=True)
    refunded_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['order', 'status'], name='idx_payment_order_status'),
        ]

    def __str__(self):
        return f"Payment {self.id} ({self.razorpay_order_id}) - {self.status}"


class Refund(models.Model):
    STATUS_CHOICES = [
        ('PENDING', 'Pending'),
        ('PROCESSED', 'Processed'),
        ('FAILED', 'Failed'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    payment = models.ForeignKey(Payment, on_delete=models.CASCADE, related_name='refunds')
    order = models.ForeignKey(RentalOrder, on_delete=models.CASCADE, related_name='refunds')
    initiated_by = models.ForeignKey(
        StudentProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='initiated_refunds',
    )
    gateway_refund_id = models.CharField(max_length=100, blank=True, default='', db_index=True)
    amount_paise = models.PositiveIntegerField()
    currency = models.CharField(max_length=10, default='INR')
    reason = models.CharField(max_length=255, blank=True, default='')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING')
    raw_gateway_response = models.JSONField(default=dict, blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.CheckConstraint(condition=Q(amount_paise__gt=0), name='refund_positive_amount'),
        ]

    def __str__(self):
        return f"Refund {self.id} ({self.order_id}) - {self.status}"


class Notification(models.Model):
    TYPE_CHOICES = [
        ('RENTAL_REQUEST', 'Rental Request'),
        ('ORDER_UPDATE', 'Order Update'),
        ('MESSAGE', 'New Message'),
        ('VERIFICATION', 'Verification Update'),
        ('SYSTEM', 'System'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    recipient = models.ForeignKey(StudentProfile, on_delete=models.CASCADE, related_name='notifications')
    title = models.CharField(max_length=200)
    message = models.TextField()
    notification_type = models.CharField(max_length=30, choices=TYPE_CHOICES, default='SYSTEM')
    related_object_type = models.CharField(max_length=50, blank=True, default='')
    related_object_id = models.CharField(max_length=100, blank=True, default='')
    is_read = models.BooleanField(default=False, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['recipient', 'is_read', '-created_at'], name='idx_notif_recip_read'),
        ]

    def __str__(self):
        return f"Notification({self.recipient.email}: {self.title})"


class PlatformConfig(models.Model):
    """Database-backed marketplace pricing & gateway feature configuration."""
    key = models.CharField(max_length=50, unique=True, default='default')
    owner_commission_rate = models.DecimalField(max_digits=5, decimal_places=2, default=5.00)
    renter_platform_fee_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0.00)
    razorpay_route_enabled = models.BooleanField(default=False)
    deposit_policy_summary = models.TextField(
        default='Security deposits are tracked separately from rental fees and refunded via Razorpay after mutual return inspection.'
    )
    updated_at = models.DateTimeField(auto_now=True)

    @classmethod
    def get_active(cls):
        try:
            obj = cls.objects.filter(key='default').first()
            if obj:
                return obj
        except Exception:
            pass
        return None

    def __str__(self):
        return f"PlatformConfig({self.key}: commission={self.owner_commission_rate}%, platform_fee={self.renter_platform_fee_rate}%)"


class CommissionRecord(models.Model):
    """Separate financial record tracking marketplace commission & platform fee per captured order."""
    STATUS_CHOICES = [
        ('RECORDED', 'Recorded'),
        ('SETTLED', 'Settled'),
        ('WAIVED', 'Waived'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    payment = models.OneToOneField(Payment, on_delete=models.CASCADE, related_name='commission_record')
    order = models.OneToOneField(RentalOrder, on_delete=models.CASCADE, related_name='commission_record')
    owner = models.ForeignKey(
        StudentProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='commission_records',
    )
    rental_fee_paise = models.PositiveIntegerField()
    platform_fee_paise = models.PositiveIntegerField(default=0)
    commission_rate = models.DecimalField(max_digits=5, decimal_places=2)
    commission_paise = models.PositiveIntegerField(default=0)
    security_deposit_paise = models.PositiveIntegerField(default=0)
    currency = models.CharField(max_length=10, default='INR')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='RECORDED')
    route_transfer_id = models.CharField(max_length=100, blank=True, default='')
    notes = models.CharField(max_length=255, blank=True, default='')
    settled_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['owner', 'status'], name='idx_comm_owner_status'),
        ]

    def __str__(self):
        return f"CommissionRecord({self.order_id}: {self.commission_paise} paise, {self.status})"


class PaymentWebhookEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    event_id = models.CharField(max_length=150, unique=True, db_index=True)
    event_type = models.CharField(max_length=100)
    razorpay_order_id = models.CharField(max_length=100, blank=True, default='')
    razorpay_payment_id = models.CharField(max_length=100, blank=True, default='')
    payload = models.JSONField(default=dict)
    signature = models.CharField(max_length=255, blank=True, default='')
    processed = models.BooleanField(default=False)
    processed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Webhook({self.event_type}, {self.event_id}, processed={self.processed})"


WebhookEvent = PaymentWebhookEvent


class AuditLog(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='audit_logs',
    )
    actor_email = models.EmailField(blank=True, default='')
    action = models.CharField(max_length=100, db_index=True)
    target_type = models.CharField(max_length=50)
    target_id = models.CharField(max_length=100, blank=True, default='')
    metadata = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"[{self.created_at}] {self.actor_email or 'system'} -> {self.action} ({self.target_type}:{self.target_id})"


class AdminService(models.Model):
    id = models.CharField(max_length=50, primary_key=True)
    title = models.CharField(max_length=100)
    subtitle = models.CharField(max_length=200)
    description = models.TextField()
    starting_price = models.CharField(max_length=100)
    icon_name = models.CharField(max_length=50)
    image_url = models.TextField()
    deliverables = models.JSONField(default=list)

    def __str__(self):
        return f"{self.title} ({self.starting_price})"


class ServiceRequest(models.Model):
    STATUS_CHOICES = [
        ('PENDING', 'PENDING'),
        ('ACCEPTED', 'ACCEPTED'),
        ('IN_PROGRESS', 'IN_PROGRESS'),
        ('COMPLETED', 'COMPLETED'),
    ]

    id = models.CharField(max_length=50, primary_key=True, default=uuid.uuid4)
    requester = models.ForeignKey(
        StudentProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='service_requests',
    )
    service_type = models.CharField(max_length=100)
    student_name = models.CharField(max_length=150)
    student_email = models.EmailField()
    campus = models.CharField(max_length=200)
    details = models.TextField()
    deadline = models.CharField(max_length=100)
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default='PENDING')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.service_type} for {self.student_name} ({self.status})"
