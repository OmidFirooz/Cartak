"""تنظیمات کارت‌یار. همهٔ مقادیر حساس از فایل .env / متغیرهای محیطی خوانده می‌شود، نه از کد."""
import base64, hashlib, os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name, default=None):
    return os.environ.get(name, default)


def env_bool(name, default=False):
    return str(env(name, str(default))).strip().lower() in ('1', 'true', 'yes', 'on')


# ── بارگذاری ساده‌ی .env (بدون بستهٔ اضافه) ──
_envfile = BASE_DIR / '.env'
if _envfile.exists():
    for _line in _envfile.read_text(encoding='utf-8').splitlines():
        _line = _line.strip()
        if _line and not _line.startswith('#') and '=' in _line:
            _k, _v = _line.split('=', 1)
            os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

DEBUG = env_bool('DEBUG', False)
SECRET_KEY = env('SECRET_KEY', 'dev-only-insecure-key-change-me' if DEBUG else None)
if not SECRET_KEY:
    raise RuntimeError('SECRET_KEY در فایل .env تنظیم نشده است.')

_RENDER_HOST = env('RENDER_EXTERNAL_HOSTNAME', '').strip()
_VERCEL = env_bool('VERCEL')
_PUBLIC_HOST = _RENDER_HOST or env('VERCEL_PROJECT_PRODUCTION_URL', '') or env('VERCEL_URL', '')
_DEFAULT_HOSTS = ','.join(filter(None, [_PUBLIC_HOST, env('VERCEL_URL'), 'localhost', '127.0.0.1']))
ALLOWED_HOSTS = [h.strip() for h in env('ALLOWED_HOSTS', _DEFAULT_HOSTS).split(',') if h.strip()]
SITE_URL = env('SITE_URL', ('https://' + _PUBLIC_HOST) if _PUBLIC_HOST else 'http://localhost:8000').rstrip('/')
CSRF_TRUSTED_ORIGINS = [SITE_URL] if SITE_URL.startswith('https://') else []

# کلید رمزگذاری رمز کارت‌ها (Fernet، ۳۲ بایت base64). اگر داده نشود از SECRET_KEY ساخته می‌شود.
FIELD_KEY = env('FIELD_KEY') or base64.urlsafe_b64encode(hashlib.sha256(('fieldkey:' + SECRET_KEY).encode()).digest()).decode()

# مسیر مخفی پنل مدیریت جنگو
ADMIN_PATH = env('ADMIN_PATH', 'admin-panel').strip('/')

# درگاه حساب‌پی: mock (آزمایش بدون پول)، sandbox، live
HESAB_MODE = env('HESAB_MODE', 'mock')
HESAB_API_KEY = env('HESAB_API_KEY', '')
HESAB_MERCHANT_ACCOUNT = env('HESAB_MERCHANT_ACCOUNT', '').strip()
HESAB_BASE = env('HESAB_BASE_URL') or {'sandbox': 'https://api-sandbox.hesab.com', 'live': 'https://api.hesab.com'}.get(HESAB_MODE, '')
if HESAB_MODE not in ('mock', 'sandbox', 'live'):
    raise RuntimeError('Invalid HESAB_MODE.')
if HESAB_MODE == 'live' and (DEBUG or not SITE_URL.startswith('https://')):
    raise RuntimeError('Live checkout requires DEBUG=0 and an HTTPS SITE_URL.')
if HESAB_MODE in ('sandbox', 'live') and not HESAB_API_KEY:
    raise RuntimeError('HESAB_API_KEY برای حالت %s لازم است.' % HESAB_MODE)
if HESAB_MODE == 'mock' and not DEBUG and not env_bool('ALLOW_MOCK_IN_PRODUCTION', False):
    raise RuntimeError('حالت mock فقط برای آزمایش است. HESAB_MODE را روی sandbox یا live بگذارید.')

ORDER_TTL_MINUTES = 15          # هم‌زمان با انقضای نشست حساب‌پی
LATE_PAYMENT_GRACE_MINUTES = 5  # پرداخت دیررسیده تا این مدت بعد از انقضا هنوز پذیرفته می‌شود

INSTALLED_APPS = [
    'django.contrib.admin', 'django.contrib.auth', 'django.contrib.contenttypes',
    'django.contrib.sessions', 'django.contrib.messages', 'django.contrib.staticfiles',
    'shop',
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
]
ROOT_URLCONF = 'config.urls'
TEMPLATES = [{
    'BACKEND': 'django.template.backends.django.DjangoTemplates', 'DIRS': [], 'APP_DIRS': True,
    'OPTIONS': {'context_processors': [
        'django.template.context_processors.request', 'django.contrib.auth.context_processors.auth',
        'django.contrib.messages.context_processors.messages', 'shop.context.site']},
}]
WSGI_APPLICATION = 'config.wsgi.application'

_TIDB_HOST = env('TIDB_HOST', '').strip()
if _TIDB_HOST:
    _tidb_options = {'charset': 'utf8mb4', 'connect_timeout': 10, 'ssl_mode': env('TIDB_SSL_MODE', 'REQUIRED')}
    _tidb_ca = env('TIDB_CA_PATH', '').strip()
    if _tidb_ca:
        _tidb_options['ssl_mode'] = 'VERIFY_IDENTITY'
        _tidb_options['ssl'] = {'ca': _tidb_ca}
    DATABASES = {'default': {
        'ENGINE': 'django_tidb',
        'NAME': env('TIDB_DB_NAME', ''),
        'USER': env('TIDB_USER', ''),
        'PASSWORD': env('TIDB_PASSWORD', ''),
        'HOST': _TIDB_HOST,
        'PORT': env('TIDB_PORT', '4000'),
        'CONN_MAX_AGE': 0,
        'CONN_HEALTH_CHECKS': True,
        'OPTIONS': _tidb_options,
    }}
    if not all(DATABASES['default'][key] for key in ('NAME', 'USER', 'PASSWORD')):
        raise RuntimeError('TIDB_DB_NAME, TIDB_USER, and TIDB_PASSWORD are required when TIDB_HOST is set.')
elif _VERCEL or _RENDER_HOST or env_bool('RENDER', False):
    raise RuntimeError('Configure the persistent TiDB connection (TIDB_HOST, TIDB_DB_NAME, TIDB_USER, TIDB_PASSWORD) before starting the hosted app.')
else:
    DATABASES = {'default': {
        'ENGINE': 'django.db.backends.sqlite3', 'NAME': env('DB_PATH', str(BASE_DIR / 'db.sqlite3')),
        'OPTIONS': {'timeout': 20, 'init_command': 'PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;'},
    }}
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator', 'OPTIONS': {'min_length': 10}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]
LOGIN_URL = '/manage/login/'
LOGIN_REDIRECT_URL = '/manage/'

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'Asia/Kabul'
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage' if not DEBUG
                    else 'django.contrib.staticfiles.storage.StaticFilesStorage'},
}
CACHES = {'default': {'BACKEND': 'django.core.cache.backends.filebased.FileBasedCache',
                      'LOCATION': str(BASE_DIR / 'cache'), 'TIMEOUT': 3600}}

if _VERCEL:
    CACHES['default'] = {'BACKEND': 'django.core.cache.backends.db.DatabaseCache', 'LOCATION': 'cartak_cache'}

# امنیت
SESSION_COOKIE_AGE = 60 * 60 * 24 * 14
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SAMESITE = 'Lax'
X_FRAME_OPTIONS = 'DENY'
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = 'same-origin'
DATA_UPLOAD_MAX_MEMORY_SIZE = 200 * 1024
if not DEBUG:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = env_bool('SSL_REDIRECT', True)
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = False

LOGGING = {'version': 1, 'disable_existing_loggers': False,
           'handlers': {'console': {'class': 'logging.StreamHandler'}},
           'loggers': {'shop': {'handlers': ['console'], 'level': 'INFO'}}}

# Native customer API: enable on isolated staging first.
CARTAK_MOBILE_ENABLED = os.environ.get('CARTAK_MOBILE_ENABLED', '0') == '1'
CARTAK_MOBILE_CHECKOUT_HOSTS = tuple(
    host.strip().lower() for host in os.environ.get('CARTAK_MOBILE_CHECKOUT_HOSTS', '').split(',') if host.strip()
)
