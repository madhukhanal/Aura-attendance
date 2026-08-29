import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# Load environment variables from .env file
load_dotenv(os.path.join(BASE_DIR.parent, '.env'))

SECRET_KEY = os.environ.get('SECRET_KEY', 'django-insecure--#g*^t1*%x3&9=0sp0b3%(5lr8^^vmf4$jj_*&pezsbqscn07_')
DEBUG = os.environ.get('DEBUG', 'True') == 'True'

allowed_hosts_env = os.environ.get('ALLOWED_HOSTS', '')
ALLOWED_HOSTS = [
    host.strip() for host in allowed_hosts_env.split(',') if host.strip()
] or ['aura-attendance-570j.onrender.com', 'localhost', '127.0.0.1']

csrf_origins_env = os.environ.get('CSRF_TRUSTED_ORIGINS', '')
CSRF_TRUSTED_ORIGINS = [
    origin.strip() for origin in csrf_origins_env.split(',') if origin.strip()
] or ['https://aura-attendance-570j.onrender.com']


INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    
    # allauth
    'django.contrib.sites',
    'allauth',
    'allauth.account',
    'allauth.socialaccount',
    'allauth.socialaccount.providers.google',
    
    'users',
    'academics',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'allauth.account.middleware.AccountMiddleware',
    'django.middleware.locale.LocaleMiddleware',
]

ROOT_URLCONF = 'core.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                # Exposes ``google_login_configured`` so the login page can render
                # whether or not a Google SocialApp exists (never crashes /login/).
                'users.context_processors.google_login_configured',
            ],
        },
    },
]

WSGI_APPLICATION = 'core.wsgi.application'

# ---------------------------------------------------------------------------
# Database — environment-driven so the SAME code runs on SQLite locally and
# PostgreSQL in production, with NO hard-coded credentials. Resolution order:
#   1. DATABASE_URL  (e.g. postgres://user:pass@host:5432/dbname) — the standard
#      12-factor form, parsed by dj-database-url.
#   2. Discrete DB_* vars (DB_ENGINE / DB_NAME / DB_USER / DB_PASSWORD /
#      DB_HOST / DB_PORT) — convenient for a hand-managed Postgres server.
#   3. SQLite fallback at aura/db.sqlite3 — local development only.
#
# For PostgreSQL, install the driver (and the URL parser if you use option 1):
#     pip install "psycopg[binary]" dj-database-url
# USE_TZ=True (below) keeps stored datetimes timezone-aware on either backend;
# the model unique constraints, indexes and FK on_delete=PROTECT rules are
# database-agnostic and apply identically on PostgreSQL.
# ---------------------------------------------------------------------------
DATABASE_URL = os.environ.get('DATABASE_URL', '').strip()
DB_NAME = os.environ.get('DB_NAME', '').strip()

if DATABASE_URL:
    try:
        import dj_database_url
    except ImportError as exc:
        raise ImproperlyConfigured(
            "DATABASE_URL is set but dj-database-url is not installed. "
            'Run: pip install dj-database-url "psycopg[binary]"'
        ) from exc
    default_db = dj_database_url.parse(DATABASE_URL)
    # Persistent connections are a sensible Postgres default; we must overwrite
    # dj_database_url's default 0 value here.
    default_db['CONN_MAX_AGE'] = int(os.environ.get('DB_CONN_MAX_AGE', '600'))
    DATABASES = {'default': default_db}
elif DB_NAME:
    DATABASES = {
        'default': {
            'ENGINE': os.environ.get('DB_ENGINE', 'django.db.backends.postgresql'),
            'NAME': DB_NAME,
            'USER': os.environ.get('DB_USER', ''),
            'PASSWORD': os.environ.get('DB_PASSWORD', ''),
            'HOST': os.environ.get('DB_HOST', 'localhost'),
            'PORT': os.environ.get('DB_PORT', '5432'),
            'CONN_MAX_AGE': int(os.environ.get('DB_CONN_MAX_AGE', '600')),
        }
    }
else:
    # Documented local-development fallback. NOT for production.
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    { 'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator', },
    { 'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator', },
    { 'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator', },
    { 'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator', },
]

LANGUAGE_CODE = 'en-us'
# AURA is operated at Techspire College in Nepal. Store everything in UTC
# (USE_TZ=True) but render/interpret local dates and times in Nepal time
# (UTC+05:45). All date-based attendance logic must go through Django's
# timezone-aware helpers (timezone.localtime / timezone.localdate) so it
# resolves against this zone rather than the server's.
TIME_ZONE = 'Asia/Kathmandu'
USE_I18N = True
USE_TZ = True

# Static files (CSS, JavaScript, images)
# branding.css lives in the project-level `aura/static/` directory. Because
# that directory is not inside an installed app, it must be declared in
# STATICFILES_DIRS so the dev server (and collectstatic) can find and serve it.
STATIC_URL = 'static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'
STORAGES = {
    'default': {
        'BACKEND': 'django.core.files.storage.FileSystemStorage',
    },
    'staticfiles': {
        'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage',
    },
}

# Media (user uploads). Currently used by data-import files and the optional
# attachment on a student LeaveRequest. Served by the dev server only (see
# core/urls.py); behind a real web server, point it at a proper media location.
MEDIA_URL = 'media/'
MEDIA_ROOT = BASE_DIR / 'media'

import os
LOCALE_PATHS = [
    os.path.join(BASE_DIR, 'locale'),
]

AUTH_USER_MODEL = 'users.User'

LOGIN_URL = 'login'
LOGIN_REDIRECT_URL = 'dashboard'
LOGOUT_REDIRECT_URL = 'login'

AUTHENTICATION_BACKENDS = [
    'django.contrib.auth.backends.ModelBackend',
    'allauth.account.auth_backends.AuthenticationBackend',
]

ACCOUNT_LOGIN_METHODS = {'email'}
ACCOUNT_SIGNUP_FIELDS = ['email*', 'password1*', 'password2*']
ACCOUNT_EMAIL_VERIFICATION = 'none'

ACCOUNT_ADAPTER = 'users.adapters.DomainRestrictionAdapter'
SOCIALACCOUNT_ADAPTER = 'users.adapters.DomainRestrictionSocialAdapter'

SOCIALACCOUNT_PROVIDERS = {
    'google': {
        'APP': {
            'client_id': os.environ.get('GOOGLE_CLIENT_ID', ''),
            'secret': os.environ.get('GOOGLE_CLIENT_SECRET', ''),
            'key': ''
        },
        'SCOPE': ['profile', 'email'],
        'AUTH_PARAMS': {'access_type': 'online'},
    }
}

SITE_ID = 1

# Security Hardening
SECURE_COOKIES = os.environ.get('SECURE_COOKIES', 'False') == 'True'
if SECURE_COOKIES:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True

SECURE_BROWSER_XSS_FILTER = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'
