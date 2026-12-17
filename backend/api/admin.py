from django.contrib import admin
from django.utils import timezone

from .models import (
    AdminService,
    AuditLog,
    Availability,
    Campus,
    CommissionRecord,
    Conversation,
    EmailOTP,
    Favorite,
    Message,
    Notification,
    Payment,
    PaymentWebhookEvent,
    PlatformConfig,
    Refund,
    RentalItem,
    RentalOrder,
    RentalRequest,
    Review,
    ServiceRequest,
    StudentProfile,
)


@admin.register(Campus)
class CampusAdmin(admin.ModelAdmin):
    list_display = ('id', 'name', 'short_name', 'city', 'student_count')
    search_fields = ('name', 'short_name', 'city')


@admin.register(StudentProfile)
class StudentProfileAdmin(admin.ModelAdmin):
    list_display = (
        'name',
        'email',
        'campus',
        'verified_student',
        'is_otp_verified',
        'college_id_status',
        'rating',
        'rentals_completed',
    )
    search_fields = ('name', 'email', 'campus')
    list_filter = ('verified_student', 'is_otp_verified', 'college_id_status', 'campus')
    actions = ['approve_college_ids', 'reject_college_ids']

    @admin.action(description='Verify selected student college ID cards')
    def approve_college_ids(self, request, queryset):
        queryset.exclude(student_id_card_url__isnull=True).exclude(student_id_card_url='').update(
            college_id_status='VERIFIED',
            college_id_verified_by=request.user,
            college_id_verified_at=timezone.now(),
            college_id_rejection_reason='',
        )

    @admin.action(description='Reject selected student college ID cards')
    def reject_college_ids(self, request, queryset):
        queryset.update(
            college_id_status='REJECTED',
            college_id_verified_by=request.user,
            college_id_verified_at=timezone.now(),
        )


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ('id', 'item', 'renter', 'owner', 'created_at', 'updated_at')
    search_fields = ('item__title', 'renter__email', 'owner__email')


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = ('id', 'conversation', 'sender', 'created_at')
    search_fields = ('sender__email', 'body')


@admin.register(EmailOTP)
class EmailOTPAdmin(admin.ModelAdmin):
    list_display = ('email', 'purpose', 'is_used', 'attempts', 'expires_at', 'created_at')
    list_filter = ('purpose', 'is_used')
    search_fields = ('email',)


@admin.register(RentalItem)
class RentalItemAdmin(admin.ModelAdmin):
    list_display = ('id', 'title', 'category', 'price_per_day', 'security_deposit', 'campus', 'available_now', 'rating')
    list_filter = ('category', 'campus', 'available_now', 'condition')
    search_fields = ('title', 'description', 'location')


@admin.register(RentalRequest)
class RentalRequestAdmin(admin.ModelAdmin):
    list_display = ('id', 'item', 'renter', 'start_date', 'end_date', 'status', 'quoted_rental_fee', 'created_at')
    list_filter = ('status', 'duration_mode')
    search_fields = ('id', 'item__title', 'renter__email')


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ('user_name', 'item', 'rating', 'created_at')
    list_filter = ('rating',)
    search_fields = ('user_name', 'comment')


@admin.register(RentalOrder)
class RentalOrderAdmin(admin.ModelAdmin):
    list_display = (
        'order_id',
        'pickup_code',
        'item',
        'renter_name',
        'status',
        'payment_status',
        'rental_fee',
        'security_deposit',
        'total_paid',
        'commission_amount',
        'commission_status',
        'deposit_status',
        'created_at',
    )
    list_filter = ('status', 'payment_status', 'commission_status', 'deposit_status', 'duration_mode')
    search_fields = ('order_id', 'pickup_code', 'renter_name', 'renter_email', 'transaction_id')
    actions = ['mark_commission_settled']

    @admin.action(description='Mark selected commission records as SETTLED')
    def mark_commission_settled(self, request, queryset):
        queryset.update(commission_status='SETTLED', commission_settled_at=timezone.now())


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'order',
        'gateway',
        'mode',
        'razorpay_order_id',
        'razorpay_payment_id',
        'amount_paise',
        'status',
        'signature_verified',
        'refund_status',
        'created_at',
    )
    list_filter = ('gateway', 'mode', 'status', 'signature_verified', 'refund_status')
    search_fields = ('razorpay_order_id', 'razorpay_payment_id', 'razorpay_refund_id', 'order__order_id')


@admin.register(PaymentWebhookEvent)
class PaymentWebhookEventAdmin(admin.ModelAdmin):
    list_display = ('event_id', 'event_type', 'razorpay_order_id', 'razorpay_payment_id', 'processed', 'created_at')
    list_filter = ('event_type', 'processed')
    search_fields = ('event_id', 'razorpay_order_id', 'razorpay_payment_id')


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'actor_email', 'action', 'target_type', 'target_id', 'ip_address')
    list_filter = ('action', 'target_type')
    search_fields = ('actor_email', 'action', 'target_id')


@admin.register(AdminService)
class AdminServiceAdmin(admin.ModelAdmin):
    list_display = ('id', 'title', 'starting_price', 'icon_name')
    search_fields = ('title', 'subtitle')


@admin.register(ServiceRequest)
class ServiceRequestAdmin(admin.ModelAdmin):
    list_display = ('id', 'service_type', 'student_name', 'student_email', 'campus', 'status', 'created_at')
    list_filter = ('service_type', 'status', 'campus')
    search_fields = ('student_name', 'student_email', 'details')


@admin.register(Availability)
class AvailabilityAdmin(admin.ModelAdmin):
    list_display = ('item', 'start_date', 'end_date', 'is_available', 'reason', 'created_at')
    list_filter = ('is_available',)
    search_fields = ('item__title', 'reason')


@admin.register(Favorite)
class FavoriteAdmin(admin.ModelAdmin):
    list_display = ('user', 'item', 'created_at')
    search_fields = ('user__email', 'item__title')


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ('recipient', 'title', 'notification_type', 'is_read', 'created_at')
    list_filter = ('notification_type', 'is_read')
    search_fields = ('recipient__email', 'title', 'message')


@admin.register(Refund)
class RefundAdmin(admin.ModelAdmin):
    list_display = ('id', 'order', 'gateway_refund_id', 'amount_paise', 'status', 'processed_at', 'created_at')
    list_filter = ('status',)
    search_fields = ('order__order_id', 'gateway_refund_id')


@admin.register(PlatformConfig)
class PlatformConfigAdmin(admin.ModelAdmin):
    list_display = ('key', 'owner_commission_rate', 'renter_platform_fee_rate', 'razorpay_route_enabled', 'updated_at')


@admin.register(CommissionRecord)
class CommissionRecordAdmin(admin.ModelAdmin):
    list_display = ('order', 'owner', 'rental_fee_paise', 'platform_fee_paise', 'commission_paise', 'security_deposit_paise', 'status', 'created_at')
    list_filter = ('status',)
    search_fields = ('order__order_id', 'owner__email')
