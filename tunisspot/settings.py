import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# Chargement automatique du fichier .env s'il existe (pour SMTP Gmail / SMS Twilio)
_env_path = BASE_DIR / '.env'
if _env_path.exists():
    for _line in _env_path.read_text(encoding='utf-8').splitlines():
        _line = _line.strip()
        if _line and not _line.startswith('#') and '=' in _line:
            _k, _v = _line.split('=', 1)
            os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

SECRET_KEY = 'django-insecure-tunisspot-super-secret-key-wintokhrej-style-2026'

DEBUG = True

ALLOWED_HOSTS = ['*']

USE_X_FORWARDED_HOST = True
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
CSRF_TRUSTED_ORIGINS = [
    'https://*.lhr.life',
    'https://*.app.lhr.life',
    'https://*.trycloudflare.com',
    'https://*.pinggy.link',
    'https://*.a.free.pinggy.link',
    'https://*.serveo.net',
    'https://*.serveousercontent.com',
]
_public_base_url = (os.environ.get('PUBLIC_BASE_URL', '') or '').strip().rstrip('/')
if _public_base_url.startswith(('http://', 'https://')):
    CSRF_TRUSTED_ORIGINS.append(_public_base_url)

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    
    # TunisSpot Modular Apps
    'users.apps.UsersConfig',
    'spots.apps.SpotsConfig',
    'transports.apps.TransportsConfig',
    'itineraries.apps.ItinerariesConfig',
    'events.apps.EventsConfig',
]

AUTH_USER_MODEL = 'users.Utilisateur'

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'tunisspot.urls'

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
                'spots.context_processors.tunisspot_context',
            ],
        },
    },
]

WSGI_APPLICATION = 'tunisspot.wsgi.application'

# =====================================================================
# CONFIGURATION DE BASE DE DONNÉES (SQL DEVELOPER / ORACLE / SQLITE)
# =====================================================================
# Par défaut, SQLite est activé pour une exécution immédiate sans prérequis.
# Pour brancher Django DIRECTEMENT sur votre base Oracle XE (SQL Developer) :
# Définissez USE_ORACLE=True ou vos identifiants Oracle ci-dessous.
USE_ORACLE = os.environ.get('USE_ORACLE', 'False').lower() in ('true', '1', 'yes')

if USE_ORACLE:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.oracle',
            'NAME': os.environ.get('ORACLE_DSN', '127.0.0.1:1521/XE'),
            'USER': os.environ.get('ORACLE_USER', 'TUNISSPOT'),
            'PASSWORD': os.environ.get('ORACLE_PASSWORD', 'tunisspot'),
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
        'OPTIONS': {
            'min_length': 4,
        }
    },
]

LANGUAGE_CODE = 'fr-fr'
TIME_ZONE = 'Africa/Tunis'
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'

MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

LOGIN_URL = '/users/login/'
LOGIN_REDIRECT_URL = '/'
LOGOUT_REDIRECT_URL = '/'

# =====================================================================
# CONFIGURATION EMAIL (SMTP RÉEL SI CONFIGURÉ, SINON FICHIERS LOCAUX)
# =====================================================================
EMAIL_HOST_USER_ENV = os.environ.get('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD_ENV = os.environ.get('EMAIL_HOST_PASSWORD', '')

if EMAIL_HOST_USER_ENV and EMAIL_HOST_PASSWORD_ENV:
    EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
    EMAIL_HOST = os.environ.get('EMAIL_HOST', 'smtp.gmail.com')
    EMAIL_PORT = int(os.environ.get('EMAIL_PORT', 587))
    EMAIL_USE_TLS = True
    EMAIL_HOST_USER = EMAIL_HOST_USER_ENV
    EMAIL_HOST_PASSWORD = EMAIL_HOST_PASSWORD_ENV
    DEFAULT_FROM_EMAIL = os.environ.get('DEFAULT_FROM_EMAIL', EMAIL_HOST_USER_ENV)
    EMAIL_IS_REAL_SMTP = True
else:
    EMAIL_BACKEND = 'django.core.mail.backends.filebased.EmailBackend'
    EMAIL_FILE_PATH = BASE_DIR / 'media' / 'sent_emails'
    DEFAULT_FROM_EMAIL = 'billetterie@tunisspot.tn'
    EMAIL_IS_REAL_SMTP = False
