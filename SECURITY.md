# RENTOZI / RENT-KRO — Security Architecture & Checklist

## 1. Secret Management & Production Runtime
- `DJANGO_DEBUG` defaults to `False` in `backend/rento_backend/settings.py`.
- When `DEBUG=False`, startup fails (`ImproperlyConfigured`) unless:
  - `DJANGO_SECRET_KEY` is set to a strong non-placeholder value.
  - `DJANGO_ALLOWED_HOSTS` is explicitly configured.
  - `DATABASE_URL` points to PostgreSQL.
- `.env` is excluded via `.gitignore`. Only non-sensitive template placeholders belong in `.env.example` and `backend/.env.example`.
- Razorpay `RAZORPAY_KEY_SECRET` and `RAZORPAY_WEBHOOK_SECRET` stay strictly on the Django backend and are never serialized to frontend JavaScript.

## 2. CORS, CSRF, and HTTP Security Headers
- `CORS_ALLOW_ALL_ORIGINS = False`; only explicit domains in `CORS_ALLOWED_ORIGINS` (e.g., `https://hariompratapwork.github.io`) receive `Access-Control-Allow-Origin` headers.
- `CSRF_TRUSTED_ORIGINS` restricts cross-origin state-changing requests.
- When `DEBUG=False`: `SECURE_SSL_REDIRECT=True`, `SESSION_COOKIE_SECURE=True`, `CSRF_COOKIE_SECURE=True`, `SECURE_HSTS_SECONDS=31536000`, `SECURE_CONTENT_TYPE_NOSNIFF=True`, and `X_FRAME_OPTIONS='DENY'`.

## 3. Authentication & Student Verification
- Passwords hashed with Django's PBKDF2/configured hashers and validated against `AUTH_PASSWORD_VALIDATORS` (minimum length 8, complexity/common-password checks).
- JWT authentication (`rest_framework_simplejwt`) with rotating refresh tokens (`60m` access, `7d` refresh).
- Registration accepts only `.ac.in` university emails; users remain `is_active=False` and `verified_student=False` until OTP verification succeeds.
- OTPs are 6-digit cryptographically random values (`secrets.randbelow`), SHA-256 salted-hashed before persistence (`EmailOTP`), never returned in HTTP responses, expire in 10 minutes, enforce single-use invalidation, rate-limit resends (`60s` cooldown / max `5/hr`), and lock after 5 failed attempts.

## 4. Authorization & Data Exposure Rules
- Global DRF default permission is `IsAuthenticated`.
- **Listings**: Read public catalog, **create requires auth**, **modify/delete restricted to owner (`IsItemOwnerOrReadOnly`)**. Private owner fields (`owner_upi_id`, `owner_upi_qr_url`, personal email/enrollment/GR numbers) are omitted from public `PublicOwnerSerializer`.
- **Orders & Requests**: Access scoped via `IsOrderParticipantOrAdmin` / `IsRentalRequestParticipantOrAdmin` (renter, item owner, or admin only). Overlapping dates or blocked `Availability` ranges fail cleanly with `409 Conflict`.
- **Conversations & Reviews**: `IsConversationParticipantOrAdmin` enforces participant-only read/write; `ReviewViewSet` permits one review only after order completion by the order's verified renter.
- **Payments & Refunds**:
  - `GET /api/payments/` and `GET /api/payments/{id}/` are scoped strictly to the order's renter, item owner, or staff (`403` for unrelated users, `401` for anonymous callers).
  - `POST /api/payments/create-order/` ignores/rejects client-submitted price tampering (`AMOUNT_MISMATCH`) and revalidates item availability.
  - `POST /api/payments/verify/` verifies HMAC-SHA256 signatures and queries Razorpay `payment.fetch` before marking capture.
  - `POST /api/payments/webhook/` validates `X-Razorpay-Signature` with constant-time `hmac.compare_digest` and deduplicates events via `PaymentWebhookEvent`.
  - Card/token attributes (`card`, `card_id`, `token_id`, `cvv`, etc.) are stripped by `sanitize_gateway_payload` before persistence.
- **Admin Endpoints**: College ID verification (`admin_verify_college_id`), `resolve-dispute`, `settle-commission`, `AdminService` writes, and `AuditLogViewSet` require `IsAdminUser`.

## 5. Upload & Input Validation
- Backend memory upload limits set (`DATA_UPLOAD_MAX_MEMORY_SIZE = 5MB`, `FILE_UPLOAD_MAX_MEMORY_SIZE = 5MB`).
- `validate_media_url` rejects dangerous schemes (`javascript:`, `vbscript:`, `data:text/html`, `data:image/svg+xml`) and enforces a 2 MB limit on PNG/JPEG/WebP data URI uploads for college IDs, listing images, and inspection photos.
