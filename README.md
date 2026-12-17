# RENTOZI / RENT-KRO — Campus Rental Marketplace

**RENTOZI** is a peer-to-peer campus equipment rental and student services platform built with:
- **Frontend**: React 18, TypeScript, Vite, Tailwind CSS
- **Backend**: Python, Django, Django REST Framework, SimpleJWT, Razorpay Python SDK
- **Database**: SQLite (local development) / PostgreSQL (production via `DATABASE_URL`)

---

## Key Capabilities

- **Campus Catalog & Search**: Browse and filter campus listings across categories, search queries, and availability windows.
- **Verified `.ac.in` Authentication**: Student registration, 6-digit hashed email OTP verification with expiry and attempt limits, JWT login/refresh/logout, password reset, and college ID card verification workflow (`admin_verify_college_id`).
- **Listing & Booking Protection**: Owner-only listing editing/deletion, owner-managed `Availability` blackout periods, and transactional overlap detection (`409 Conflict`) preventing double bookings.
- **Rental Lifecycle & Inspections**: Rental requests (`accept`/`reject`/`cancel`), QR pickup verification, dual handover checklists, live rental timer, return confirmation, dispute reporting (`report-problem`), notifications, favorites, conversations, reviews, and audit logging.
- **Razorpay Checkout (Test Mode Default)**: Server-computed pricing in integer paise (`Rental Fee + Platform Fee + Security Deposit`), HMAC-SHA256 signature verification, authoritative Razorpay `payment.fetch` status verification, idempotent webhook processing, separate `CommissionRecord` tracking, and `Refund` workflows.

---

## Local Setup

### 1. Backend (Django REST Framework)
```bash
cd backend
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Set DJANGO_DEBUG=True for local SQLite development
python manage.py migrate
python manage.py seed_data
DJANGO_DEBUG=True python manage.py runserver 8000
```

### 2. Frontend (React + Vite)
```bash
cp .env.example .env
npm install
npm run dev
```

### 3. Build, Lint & Test Commands
```bash
# Frontend
npm run lint
npm run typecheck
npm run build

# Backend
cd backend
venv/bin/python manage.py check
venv/bin/python manage.py makemigrations --check --dry-run
venv/bin/python manage.py migrate
venv/bin/python manage.py test api --verbosity=2
```

---

## Documentation Index

- **Deployment (Frontend, Backend, PostgreSQL, Storage)**: [DEPLOYMENT.md](./DEPLOYMENT.md)
- **Security Controls & Hardening**: [SECURITY.md](./SECURITY.md)
- **Razorpay Integration & Test Mode Setup**: [PAYMENT_SETUP.md](./PAYMENT_SETUP.md)
- **Backend Environment Template**: [backend/.env.example](./backend/.env.example)
- **Frontend Environment Template**: [.env.example](./.env.example)
