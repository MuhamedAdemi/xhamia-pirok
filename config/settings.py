from pathlib import Path
import os

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = 'django-insecure-xhamia-pirok-2026-ndryshoje-ne-production'

DEBUG = True

ALLOWED_HOSTS = ['*']

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'crispy_forms',
    'crispy_bootstrap5',
    'widget_tweaks',
    'xhamia',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.middleware.gzip.GZipMiddleware',   # faqet e mëdha (lista e Antarësisë) udhëtojnë ~10× më të vogla
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'xhamia.middleware.PortaliShtepiMiddleware',
    'xhamia.middleware.MonitoruesMiddleware',   # imami, kryetari, stafi pa kompetenca: vetëm shikim
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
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

WSGI_APPLICATION = 'config.wsgi.application'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'sq'
TIME_ZONE = 'Europe/Tirane'
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'
# CSS/JS me ?v=<koha e ndryshimit> → pas çdo ngritjeje shfletuesi merr stilin e ri (jo atë të vjetër nga memoria)
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'xhamia.statike.StatikMeVersion'},
}

MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

AUTH_USER_MODEL = 'auth.User'
LOGIN_URL = '/login/'
LOGIN_REDIRECT_URL = '/dashboard/'
LOGOUT_REDIRECT_URL = '/login/'
PASSWORD_RESET_TIMEOUT = 60 * 60 * 24  # 24 orë

CRISPY_ALLOWED_TEMPLATE_PACKS = 'bootstrap5'
CRISPY_TEMPLATE_PACK = 'bootstrap5'

# Email me Gmail SMTP
EMAIL_BACKEND = 'xhamia.email_backend.GmailBackend'
EMAIL_HOST = 'smtp.gmail.com'
EMAIL_PORT = 587
EMAIL_USE_TLS = True
# Pa kufi kohe, një Gmail i ngadaltë e mban faqen pezull pa fund; pas 10 s pagesa ruhet dhe del paralajmërimi.
EMAIL_TIMEOUT = 10
EMAIL_HOST_USER = 'xhamijapirok@gmail.com'
EMAIL_HOST_PASSWORD = os.environ.get('GMAIL_APP_PASSWORD', '')
DEFAULT_FROM_EMAIL = 'Xhamia Pirok <xhamijapirok@gmail.com>'

# Arkivi zyrtar i faturave — çdo faturë (anëtarësi ose fond) shkon gjithmonë
# këtu, e pavarur nga cilido staf, si regjistër kundër manipulimit/falsifikimit.
EMAILET_ZYRTARE = [
    'xhamijapirok@gmail.com',
    'kryetarikshillit@gmail.com',
    'imami.xhamispirok@gmail.com',
]

# SMS nga telefoni Android i xhamisë (aplikacioni "SMS Gateway for Android").
# Përdoruesi/fjalëkalimi shfaqen në aplikacion te "Cloud Server" — vendosen te local_settings.py.
SMS_GATEWAY_URL = 'https://api.sms-gate.app/3rdparty/v1/messages'
SMS_GATEWAY_USER = os.environ.get('SMS_GATEWAY_USER', '')
SMS_GATEWAY_PASSWORD = os.environ.get('SMS_GATEWAY_PASSWORD', '')

# Adresa publike e aplikacionit (në SMS/email për portalin e shtëpive)
SITE_URL = os.environ.get('SITE_URL', 'https://xhamiapirok.pythonanywhere.com')

# Local settings override (gitignored - contains passwords)
# Nëse skedari mungon ose ka gabim, faqja vazhdon të punojë — fjalëkalimet
# mund të vendosen edhe nga faqja "SMS & Email" brenda aplikacionit.
try:
    from .local_settings import *
except Exception as e:
    if not isinstance(e, ImportError):
        import sys
        print(f'KUJDES: config/local_settings.py ka gabim dhe u injorua: {e!r}', file=sys.stderr)
