# RENTOZI / RENT-KRO — Production Deployment Guide

This project uses a decoupled architecture across five components:
1. **Frontend**: GitHub Pages or Vercel (React 18 + Vite static bundle)
2. **Backend**: Render (or Railway/Fly) running Django + Gunicorn + WhiteNoise (`render.yaml`)
3. **Database**: PostgreSQL via `DATABASE_URL` (SQLite is restricted to local `DJANGO_DEBUG=True` development only)
4. **Object Storage**: S3-compatible bucket (AWS S3 / Cloudflare R2) for persistent user-uploaded media in production
5. **Payments**: Razorpay Checkout in `test` mode until live KYB/compliance approval

---

## 1. Frontend Deployment (GitHub Pages or Vercel)

Production builds disable `MOCK_ITEMS` fallbacks (`IS_DEV === false`), so `VITE_API_BASE_URL` must point to your live Django API base URL (including `/api`).

### Option A: GitHub Pages
1. In your GitHub repository settings (`Settings -> Secrets and variables -> Actions -> Variables`), add:
   - `VITE_API_BASE_URL=https://<your-backend-service>.onrender.com/api`
2. Build and publish `dist/`:
   ```bash
   VITE_API_BASE_URL=https://<your-backend-service>.onrender.com/api npm run build
   ```
3. Add the exact GitHub Pages origin (`https://<username>.github.io`, without trailing path or slash) to the backend's `CORS_ALLOWED_ORIGINS` and `CSRF_TRUSTED_ORIGINS`.

### Option B: Vercel
1. Import the repository root in Vercel (`vercel.json` is included).
2. Configure:
   - **Build Command**: `npm run build`
   - **Output Directory**: `dist`
   - **Environment Variable**: `VITE_API_BASE_URL=https://<your-backend-service>.onrender.com/api`
3. Add your exact Vercel URL (`https://<project>.vercel.app`) to the backend's `CORS_ALLOWED_ORIGINS` and `CSRF_TRUSTED_ORIGINS`.

---

## 2. Backend Deployment (Django on Render)

The repository includes `render.yaml` and `backend/Procfile`.

- **Root Directory**: `backend`
- **Build Command**:
  ```bash
  pip install -r requirements.txt && python manage.py collectstatic --noinput && python manage.py migrate --noinput
  ```
- **Start Command**:
  ```bash
  gunicorn rento_backend.wsgi:application --bind 0.0.0.0:$PORT --workers 2
  ```
- **Health Check Path**: `/api/health/` (`200 OK`, returns `{"status": "ok", "database": "ok"}`)

### Required Backend Environment Variables
Never commit `.env` or production keys to Git:
- `DJANGO_SECRET_KEY`: Random 50+ character production key (Django refuses startup if `DEBUG=False` without it)
- `DJANGO_DEBUG`: `False`
- `DJANGO_ALLOWED_HOSTS`: Comma-separated hostnames (e.g. `.onrender.com,api.yourdomain.com`)
- `DATABASE_URL`: PostgreSQL URL (`postgresql://...`, SSL enabled automatically when `DEBUG=False`)
- `CORS_ALLOWED_ORIGINS`: Exact frontend origin(s) (e.g. `https://hariompratapwork.github.io`)
- `CSRF_TRUSTED_ORIGINS`: Same trusted frontend origin(s)
- `FRONTEND_URL`: Full frontend URL
- `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USE_TLS`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL`
- `RAZORPAY_MODE=test`, `RAZORPAY_LIVE_APPROVED=False`, `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`

---

## 3. Database Deployment (PostgreSQL) & Migrations

Legacy MongoDB syncing is disabled (`ENABLE_LEGACY_MONGO_SYNC=False`); Django ORM + PostgreSQL is the single source of truth.

### Migration & Seeding Commands
```bash
cd backend
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py migrate --noinput
python manage.py seed_data
python manage.py createsuperuser
```

### Backup & Restore Procedure
1. **Logical Django Backup (cross-engine SQLite -> PostgreSQL migration)**:
   ```bash
   cd backend
   python manage.py dumpdata api --natural-foreign --indent 2 -o backup_$(date +%Y%m%d).json
   # Restore into target PostgreSQL database:
   DATABASE_URL="postgresql://..." python manage.py migrate --noinput
   DATABASE_URL="postgresql://..." python manage.py loaddata backup_YYYYMMDD.json
   ```
2. **PostgreSQL Native Backup (`pg_dump` / `pg_restore`)**:
   ```bash
   pg_dump "$DATABASE_URL" --format=custom --no-owner -f rentozi_$(date +%Y%m%d).dump
   pg_restore --clean --if-exists --no-owner -d "$DATABASE_URL" rentozi_YYYYMMDD.dump
   ```

---

## 4. Secure Object Storage (S3 / Cloudflare R2 Media Uploads)

Ephemeral web dyno filesystems (such as Render free/standard containers) reset on redeploy, and storing base64 images inside database text fields increases row size.

`backend/rento_backend/settings.py` now includes built-in optional S3 / Cloudflare R2 storage (`django-storages[s3]` + `boto3` in `backend/requirements.txt`):
1. Provision a bucket (AWS S3 or Cloudflare R2) with public-read only on non-sensitive listing assets if desired and **private ACL + short-lived signed URLs** on uploaded files (`default_acl='private'`, `querystring_auth=True` is already configured).
2. Set in backend environment variables:
   - `USE_S3_MEDIA=True`
   - `AWS_STORAGE_BUCKET_NAME=<your-bucket-name>`
   - `AWS_ACCESS_KEY_ID=<your-access-key>`
   - `AWS_SECRET_ACCESS_KEY=<your-secret-key>`
   - `AWS_S3_ENDPOINT_URL=https://<account-id>.r2.cloudflarestorage.com` *(required for Cloudflare R2; leave blank for AWS S3)*
   - `AWS_S3_REGION_NAME=auto` *(or e.g. `ap-south-1` for AWS S3)*
3. Keep client/server upload restrictions enabled: PNG/JPEG/WebP only (`<= 2 MB` per image, `DATA_UPLOAD_MAX_MEMORY_SIZE=5MB`).

---

## 5. Razorpay Deployment

Follow [PAYMENT_SETUP.md](./PAYMENT_SETUP.md) to configure Razorpay Test keys, webhook URL (`/api/payments/webhook/`), and compliance checks before enabling `RAZORPAY_LIVE_APPROVED=True` / `RAZORPAY_MODE=live`.
