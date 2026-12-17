"""
Django settings for rento_backend project.
Hardened for production PostgreSQL + JWT + Razorpay deployment while preserving SQLite local dev.
"""

from datetime import timedelta
from pathlib import Path
import os
import sys

import dj_database_url
from django.core.exceptions import ImproperlyConfigured
from django.core.management.utils import get_random_secret_key
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# Load local .env if present (gitignored in production; platforms inject env vars directly)
load_dotenv(BASE_DIR / '.env')


def _env_bool(name: str, default: bool = False) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in ('1', 'true', 'yes', 'on')


def _env_list(name: str, default=None):
    val = os.getenv(name)
    if not val:
        return list(default or [])
    return [item.strip() for item in val.split(',') if item.strip()]


RUNNING_TESTS = 'test' in sys.argv or 'pytest' in sys.modules

# Security: DEBUG defaults to False in production
DEBUG = _env_bool('DJANGO_DEBUG', _env_bool('DEBUG', False))

# Security: Load SECRET_KEY strictly from environment; never ship a hardcoded production secret
_env_secret = os.getenv('DJANGO_SECRET_KEY') or os.getenv('SECRET_KEY')
if not DEBUG:
    if not _env_secret or _env_secret.startswith('django-insecure-') or _env_secret.startswith('replace-with'):
        raise ImproperlyConfigured(
            'DJANGO_SECRET_KEY environment variable must be set to a strong secret when DEBUG=False.'
        )
    SECRET_KEY = _env_secret
else:
    SECRET_KEY = _env_secret or get_random_secret_key()

# Security: Restrict ALLOWED_HOSTS
ALLOWED_HOSTS = _env_list('DJANGO_ALLOWED_HOSTS') or _env_list('ALLOWED_HOSTS')
for platform_host_var in ('RENDER_EXTERNAL_HOSTNAME', 'RAILWAY_PUBLIC_DOMAIN', 'FLY_APP_NAME'):
    host_val = os.getenv(platform_host_var)
    if host_val:
        if platform_host_var == 'FLY_APP_NAME' and '.' not in host_val:
            host_val = f'{host_val}.fly.dev'
        if host_val not in ALLOWED_HOSTS:
            ALLOWED_HOSTS.append(host_val)

if not ALLOWED_HOSTS:
    if DEBUG or RUNNING_TESTS:
        ALLOWED_HOSTS = ['localhost', '127.0.0.1', 'testserver']
    else:
        raise ImproperlyConfigured(
            'DJANGO_ALLOWED_HOSTS (or ALLOWED_HOSTS) must be configured when DEBUG=False.'
        )

# Application definition
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',

    # Third-party apps
    'rest_framework',
    'rest_framework_simplejwt',
    'corsheaders',

    # Local apps
    'api',
]

MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'rento_backend.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'rento_backend.wsgi.application'

# Database — PostgreSQL in production (single source of truth); SQLite for local dev/tests only
DATABASE_URL = os.getenv('DATABASE_URL', '').strip()
if DATABASE_URL:
    DATABASES = {
        'default': dj_database_url.config(
            default=DATABASE_URL,
            conn_max_age=600,
            ssl_require=not DEBUG and not RUNNING_TESTS,
        )
    }
elif DEBUG or RUNNING_TESTS:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }
else:
    raise ImproperlyConfigured(
        'DATABASE_URL environment variable must be configured with PostgreSQL in production.'
    )

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator', 'OPTIONS': {'min_length': 8}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# Internationalization
LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'Asia/Kolkata'
USE_I18N = True
USE_TZ = True

# Static & Media files (WhiteNoise for static assets; optional S3/R2 for media uploads)
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'
DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024  # 5 MB upload size cap
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024

USE_S3_MEDIA = _env_bool('USE_S3_MEDIA', False)
if USE_S3_MEDIA:
    AWS_STORAGE_BUCKET_NAME = os.getenv('AWS_STORAGE_BUCKET_NAME', '').strip()
    AWS_ACCESS_KEY_ID = os.getenv('AWS_ACCESS_KEY_ID', '').strip()
    AWS_SECRET_ACCESS_KEY = os.getenv('AWS_SECRET_ACCESS_KEY', '').strip()
    AWS_S3_ENDPOINT_URL = os.getenv('AWS_S3_ENDPOINT_URL', '').strip() or None
    AWS_S3_REGION_NAME = os.getenv('AWS_S3_REGION_NAME', 'auto').strip()
    AWS_S3_CUSTOM_DOMAIN = os.getenv('AWS_S3_CUSTOM_DOMAIN', '').strip() or None

    if not AWS_STORAGE_BUCKET_NAME or not AWS_ACCESS_KEY_ID or not AWS_SECRET_ACCESS_KEY:
        raise ImproperlyConfigured(
            'USE_S3_MEDIA=True requires AWS_STORAGE_BUCKET_NAME, AWS_ACCESS_KEY_ID, and AWS_SECRET_ACCESS_KEY.'
        )

    _default_storage = {
        'BACKEND': 'storages.backends.s3.S3Storage',
        'OPTIONS': {
            'bucket_name': AWS_STORAGE_BUCKET_NAME,
            'access_key': AWS_ACCESS_KEY_ID,
            'secret_key': AWS_SECRET_ACCESS_KEY,
            'endpoint_url': AWS_S3_ENDPOINT_URL,
            'region_name': AWS_S3_REGION_NAME,
            'custom_domain': AWS_S3_CUSTOM_DOMAIN,
            'default_acl': 'private',
            'querystring_auth': True,
            'file_overwrite': False,
        },
    }
else:
    _default_storage = {'BACKEND': 'django.core.files.storage.FileSystemStorage'}

if not DEBUG and not RUNNING_TESTS:
    STORAGES = {
        'default': _default_storage,
        'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage'},
    }
elif USE_S3_MEDIA:
    STORAGES = {
        'default': _default_storage,
        'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
    }

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# CORS & CSRF — explicit trusted frontend origins only (no CORS_ALLOW_ALL_ORIGINS)
CORS_ALLOW_ALL_ORIGINS = False
CORS_ALLOW_CREDENTIALS = True

_default_origins = ['https://hariompratapwork.github.io']
if DEBUG:
    _default_origins.extend(['http://localhost:5173', 'http://127.0.0.1:5173'])

CORS_ALLOWED_ORIGINS = _env_list('CORS_ALLOWED_ORIGINS', default=_default_origins)
CSRF_TRUSTED_ORIGINS = _env_list('CSRF_TRUSTED_ORIGINS', default=CORS_ALLOWED_ORIGINS)
FRONTEND_URL = os.getenv('FRONTEND_URL', 'https://hariompratapwork.github.io/RENT-KRO/')

# Production HTTPS / Cookie Security Headers
if not DEBUG and not RUNNING_TESTS:
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    SECURE_SSL_REDIRECT = _env_bool('DJANGO_SECURE_SSL_REDIRECT', True)
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_CONTENT_TYPE_NOSNIFF = True
    X_FRAME_OPTIONS = 'DENY'

# Django REST Framework & JWT Auth
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'rest_framework_simplejwt.authentication.JWTAuthentication',
        'rest_framework.authentication.SessionAuthentication',
    ],
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.IsAuthenticated',
    ],
    'DEFAULT_RENDERER_CLASSES': (
        ['rest_framework.renderers.JSONRenderer']
        if not DEBUG
        else [
            'rest_framework.renderers.JSONRenderer',
            'rest_framework.renderers.BrowsableAPIRenderer',
        ]
    ),
}

SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(minutes=int(os.getenv('JWT_ACCESS_MINUTES', '60'))),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=int(os.getenv('JWT_REFRESH_DAYS', '7'))),
    'ROTATE_REFRESH_TOKENS': True,
    'AUTH_HEADER_TYPES': ('Bearer',),
}

# Email / OTP configuration
EMAIL_HOST = os.getenv('EMAIL_HOST', '').strip()
if RUNNING_TESTS:
    EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
elif EMAIL_HOST:
    EMAIL_BACKEND = os.getenv('EMAIL_BACKEND', 'django.core.mail.backends.smtp.EmailBackend')
    EMAIL_PORT = int(os.getenv('EMAIL_PORT', '587'))
    EMAIL_USE_TLS = _env_bool('EMAIL_USE_TLS', True)
    EMAIL_HOST_USER = os.getenv('EMAIL_HOST_USER', '')
    EMAIL_HOST_PASSWORD = os.getenv('EMAIL_HOST_PASSWORD', '')
else:
    EMAIL_BACKEND = os.getenv('EMAIL_BACKEND', 'django.core.mail.backends.console.EmailBackend')

DEFAULT_FROM_EMAIL = os.getenv('DEFAULT_FROM_EMAIL', 'RENTOZI <noreply@rentozi.local>')

# OTP Controls
OTP_EXPIRY_MINUTES = int(os.getenv('OTP_EXPIRY_MINUTES', '10'))
OTP_RESEND_COOLDOWN_SECONDS = int(os.getenv('OTP_RESEND_COOLDOWN_SECONDS', '60'))
OTP_MAX_PER_HOUR = int(os.getenv('OTP_MAX_PER_HOUR', '5'))
OTP_MAX_ATTEMPTS = int(os.getenv('OTP_MAX_ATTEMPTS', '5'))

# Razorpay Payment Gateway Configuration (Test Mode is the safe default)
RAZORPAY_MODE = os.getenv('RAZORPAY_MODE', 'test').strip().lower()
RAZORPAY_LIVE_APPROVED = _env_bool('RAZORPAY_LIVE_APPROVED', False)
RAZORPAY_KEY_ID = os.getenv('RAZORPAY_KEY_ID', '').strip()
RAZORPAY_KEY_SECRET = os.getenv('RAZORPAY_KEY_SECRET', '').strip()
RAZORPAY_WEBHOOK_SECRET = os.getenv('RAZORPAY_WEBHOOK_SECRET', '').strip()
RAZORPAY_ROUTE_ENABLED = _env_bool('RAZORPAY_ROUTE_ENABLED', False)

# Commission & Platform Fee Rates (% calculated strictly on rental fee, excluding refundable security deposit)
RENTOZI_COMMISSION_RATE = float(os.getenv('RENTOZI_COMMISSION_RATE', '5.0'))
RENTOZI_PLATFORM_FEE_RATE = float(os.getenv('RENTOZI_PLATFORM_FEE_RATE', '0.0'))
