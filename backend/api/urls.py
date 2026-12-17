from django.urls import include, path
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import TokenRefreshView

from .auth_views import (
    admin_verify_college_id,
    auth_me,
    forgot_password,
    health_check,
    login_student,
    logout_student,
    register_student,
    resend_registration_otp,
    reset_password,
    send_otp,
    submit_college_id,
    verify_email,
    verify_otp,
)
from .payment_views import (
    create_razorpay_order,
    get_payment_detail,
    list_payments,
    razorpay_webhook,
    refund_razorpay_payment,
    verify_razorpay_payment,
)
from .views import (
    AdminServiceViewSet,
    AuditLogViewSet,
    CampusViewSet,
    ConversationViewSet,
    NotificationViewSet,
    RentalItemViewSet,
    RentalOrderViewSet,
    RentalRequestViewSet,
    ReviewViewSet,
    ServiceRequestViewSet,
    categories_list,
    favorites_view,
)

router = DefaultRouter()
router.register(r'campuses', CampusViewSet, basename='campus')
router.register(r'listings', RentalItemViewSet, basename='listing')
router.register(r'items', RentalItemViewSet, basename='item')
router.register(r'requests', RentalRequestViewSet, basename='rental-request')
router.register(r'orders', RentalOrderViewSet, basename='order')
router.register(r'conversations', ConversationViewSet, basename='conversation')
router.register(r'reviews', ReviewViewSet, basename='review')
router.register(r'notifications', NotificationViewSet, basename='notification')
router.register(r'services', AdminServiceViewSet, basename='service')
router.register(r'service-requests', ServiceRequestViewSet, basename='service-request')
router.register(r'audit-logs', AuditLogViewSet, basename='audit-log')

urlpatterns = [
    path('health/', health_check, name='health_check'),
    path('categories/', categories_list, name='categories_list'),
    path('favorites/', favorites_view, name='favorites_view'),

    # Authentication & OTP Verification
    path('auth/register/', register_student, name='register_student'),
    path('auth/verify-email/', verify_email, name='verify_email'),
    path('auth/resend-otp/', resend_registration_otp, name='resend_otp'),
    path('auth/login/', login_student, name='login_student'),
    path('auth/refresh/', TokenRefreshView.as_view(), name='token_refresh'),
    path('auth/logout/', logout_student, name='logout_student'),
    path('auth/me/', auth_me, name='auth_me'),
    path('auth/submit-id/', submit_college_id, name='submit_college_id'),
    path('auth/admin/students/<str:student_id>/verify-id/', admin_verify_college_id, name='admin_verify_college_id'),
    path('auth/send-otp/', send_otp, name='send_otp'),
    path('auth/verify-otp/', verify_otp, name='verify_otp'),
    path('auth/forgot-password/', forgot_password, name='forgot_password'),
    path('auth/reset-password/', reset_password, name='reset_password'),

    # Razorpay Payment Gateway Endpoints
    path('payments/', list_payments, name='payment_list'),
    path('payments/create-order/', create_razorpay_order, name='payment_create_order'),
    path('payments/verify/', verify_razorpay_payment, name='payment_verify'),
    path('payments/webhook/', razorpay_webhook, name='payment_webhook'),
    path('payments/refund/', refund_razorpay_payment, name='payment_refund'),
    path('payments/<uuid:payment_id>/', get_payment_detail, name='payment_detail'),

    path('', include(router.urls)),
]
