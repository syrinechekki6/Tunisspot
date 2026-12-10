import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# Environnement de démonstration : données simulées dans une base séparée,
# sans aucun effet externe (ni Oracle, ni email réel, ni tunnel public).
MODE_DEMO = os.environ.get('TUNISSPOT_DEMO', '').lower() in ('true', '1', 'yes')
if MODE_DEMO:
    os.environ.update({
        'ORACLE_SYNC_ENABLED': 'False', 'DISABLE_AUTO_TUNNEL': '1', 'EMAIL_HOST_USER': '', 'USE_ORACLE': 'False',
    })

# Chargement automatique du fichier .env s'il existe (pour SMTP Gmail / SMS Twilio)
_env_path = BASE_DIR / '.env'
if _env_path.exists():
    for _line in _env_path.read_text(encoding='utf-8').splitlines():
        _line = _line.strip()
        if _line and not _line.startswith('#') and '=' in _line:
            _k, _v = _line.split('=', 1)
            os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

# Attention : changer cette clé invalide les sessions et les sceaux HMAC des billets déjà émis.
SECRET_KEY = os.environ.get('SECRET_KEY') or 'django-insecure-tunisspot-super-secret-key-wintokhrej-style-2026'

DEBUG = True

ALLOWED_HOSTS = ['*']

USE_X_FORWARDED_HOST = True

# Les tuiles OpenStreetMap exigent un en-tête Referer : la valeur par défaut de Django
# ("same-origin") le supprime et OSM répond 403 « Access blocked ».
# Avec cette politique, seule l'origine du site (sans chemin) est envoyée aux domaines externes.
SECURE_REFERRER_POLICY = 'strict-origin-when-cross-origin'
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
AUTHENTICATION_BACKENDS = ['users.backends.StatutCompteBackend']

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'users.middleware.SuiviActiviteMiddleware',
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
            'NAME': BASE_DIR / ('db_demo.sqlite3' if MODE_DEMO else 'db.sqlite3'),
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
     'OPTIONS': {'user_attributes': ('username', 'nom', 'email')}},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator', 'OPTIONS': {'min_length': 8}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'fr-fr'
TIME_ZONE = 'Africa/Tunis'
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATICFILES_DIRS = [p for p in [BASE_DIR / 'static'] if p.exists()]
STATIC_ROOT = BASE_DIR / 'staticfiles'

MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

LOGIN_URL = '/users/login/'
LOGIN_REDIRECT_URL = '/'
LOGOUT_REDIRECT_URL = '/'

# =====================================================================
# CONFIGURATION EMAIL : GMAIL SMTP (identifiants dans .env uniquement)
# EMAIL_MODE=console affiche les emails dans le terminal, sans rien envoyer.
# Sans identifiants, les emails sont enregistrés dans sent_emails/ (hors de media/, qui est public).
# =====================================================================
def _identifiant_email(nom):
    """Valeur du .env, ou chaîne vide si elle est absente ou encore égale à l'exemple fourni."""
    valeur = os.environ.get(nom, '').strip()
    return '' if any(m in valeur for m in ('YOUR_', 'votre.email', 'xxxx')) else valeur


EMAIL_HOST = 'smtp.gmail.com'
EMAIL_PORT = 587
EMAIL_USE_TLS = True
EMAIL_TIMEOUT = 15
EMAIL_HOST_USER = _identifiant_email('EMAIL_HOST_USER')
EMAIL_HOST_PASSWORD = _identifiant_email('EMAIL_HOST_PASSWORD').replace(' ', '')  # Google l'affiche avec des espaces
EMAIL_IS_REAL_SMTP = False

if os.environ.get('EMAIL_MODE', '').strip().lower() == 'console':
    EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'
elif EMAIL_HOST_USER and EMAIL_HOST_PASSWORD:
    EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
    EMAIL_IS_REAL_SMTP = True
else:
    EMAIL_BACKEND = 'django.core.mail.backends.filebased.EmailBackend'
    EMAIL_FILE_PATH = BASE_DIR / 'sent_emails'
DEFAULT_FROM_EMAIL = _identifiant_email('DEFAULT_FROM_EMAIL') or EMAIL_HOST_USER or 'noreply@tunisspot.tn'

# Durée de validité des liens envoyés par email (en secondes)
VERIFICATION_EMAIL_TIMEOUT = 24 * 3600
PASSWORD_RESET_TIMEOUT = 3600
