import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

# Build paths inside the project like this: BASE_DIR / 'subdir'
BASE_DIR = Path(__file__).resolve().parent.parent

# -----------------------------------------------------------------------------
# Environment helpers
# -----------------------------------------------------------------------------

def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ('1', 'true', 'yes', 'on')


def env_list(name, default=''):
    """Comma-separated env var -> list, ignoring blanks and whitespace."""
    return [item.strip() for item in os.environ.get(name, default).split(',') if item.strip()]


def env_required(name):
    value = os.environ.get(name)
    if not value:
        raise ImproperlyConfigured(f'The {name} environment variable is required.')
    return value

# -----------------------------------------------------------------------------
# Core security settings
# -----------------------------------------------------------------------------

# Defaults to False so a missing variable never turns debug on in production
DEBUG = env_bool('DJANGO_DEBUG', default=False)

# Required in production. Local development (DEBUG=True) falls back to an insecure key
SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY')
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = 'django-insecure-)_!bg6)mxs8($_+u@kg&&pt5s1-ywe3a8g%&k=fbu(*w)yxbaz'
    else:
        raise ImproperlyConfigured('DJANGO_SECRET_KEY must be set when DJANGO_DEBUG is False.')

ALLOWED_HOSTS = env_list('DJANGO_ALLOWED_HOSTS', default='localhost,127.0.0.1')
CSRF_TRUSTED_ORIGINS = env_list('DJANGO_CSRF_TRUSTED_ORIGINS')

# Azure App Service sets WEBSITE_HOSTNAME (e.g. myapp.azurewebsites.net) automatically,
# so the default hostname works without being typed into the settings.
AZURE_HOSTNAME = os.environ.get('WEBSITE_HOSTNAME')
if AZURE_HOSTNAME:
    if AZURE_HOSTNAME not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(AZURE_HOSTNAME)
    if f'https://{AZURE_HOSTNAME}' not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(f'https://{AZURE_HOSTNAME}')

SECURE_REFERRER_POLICY = 'strict-origin-when-cross-origin'

# App Service terminates HTTPS and forwards plain HTTP to the container,
# with X-Forwarded-Proto telling Django what the browser actually used
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

if not DEBUG:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_CONTENT_TYPE_NOSNIFF = True
    # Prefer turning on "HTTPS Only" in App Service; this redirect is a fallback.
    SECURE_SSL_REDIRECT = env_bool('DJANGO_SECURE_SSL_REDIRECT', default=False)
    # Start at 0 and raise it (e.g. 3600, then 31536000) once HTTPS is confirmed working.
    SECURE_HSTS_SECONDS = int(os.environ.get('DJANGO_SECURE_HSTS_SECONDS', '0'))

# -----------------------------------------------------------------------------
# Application definition
# -----------------------------------------------------------------------------

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    # Makes runserver serve static files through WhiteNoise too, matching production
    'whitenoise.runserver_nostatic',
    'django.contrib.staticfiles',
    'django.contrib.gis',
    'django.contrib.humanize',

    # Third party apps
    'rest_framework',
    'rest_framework_gis',
    'django_filters',
    'corsheaders',
    'drf_spectacular',

    # Your apps
    'incidents_api',
    'dashboard',
]

MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.security.SecurityMiddleware',
    # WhiteNoise must come straight after SecurityMiddleware
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

# REST Framework configuration
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'rest_framework.authentication.SessionAuthentication',
        'rest_framework.authentication.TokenAuthentication',
    ],
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.AllowAny',  # Open for development
    ],
    'DEFAULT_RENDERER_CLASSES': [
        'rest_framework.renderers.JSONRenderer',
        'rest_framework.renderers.BrowsableAPIRenderer',
    ],
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 20,
    'DEFAULT_FILTER_BACKENDS': [
        'django_filters.rest_framework.DjangoFilterBackend',
        'rest_framework.filters.SearchFilter',
        'rest_framework.filters.OrderingFilter',
    ],
    'DEFAULT_SCHEMA_CLASS': 'drf_spectacular.openapi.AutoSchema',
}

# CORS: the dashboard is served by Django itself (same origin), so production needs
# no cross-origin access unless another frontend calls the API. List those origins
# in DJANGO_CORS_ALLOWED_ORIGINS. Local development allows every origin.
CORS_ALLOW_ALL_ORIGINS = DEBUG
CORS_ALLOWED_ORIGINS = env_list('DJANGO_CORS_ALLOWED_ORIGINS')
CORS_ALLOW_CREDENTIALS = True

# API Documentation
SPECTACULAR_SETTINGS = {
    'TITLE': 'Community Hazard API',
    'DESCRIPTION': 'Crowdsourced hazard reports across Ireland: PostGIS clustering, '
                   'proximity alerts, risk zones and community severity escalation.',
    'VERSION': '1.0.0',
    'SERVE_INCLUDE_SCHEMA': False,
    # severity and reported_severity share one set of choices: give it a single name
    'ENUM_NAME_OVERRIDES': {
        'SeverityEnum': 'incidents_api.models.Incident.SEVERITY_CHOICES',
    },
}

ROOT_URLCONF = 'disaster_map.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'disaster_map.wsgi.application'


# -----------------------------------------------------------------------------
# Database
# Local: the postgis container from compose.yaml.
# Azure: Azure Database for PostgreSQL - Flexible Server, which requires SSL
#        (set DATABASE_SSLMODE=require).
# -----------------------------------------------------------------------------

DATABASES = {
    "default": {
        "ENGINE": "django.contrib.gis.db.backends.postgis",
        'NAME': env_required('DATABASE_NAME'),
        'USER': env_required('DATABASE_USER'),
        'PASSWORD': env_required('DATABASE_PASSWORD'),
        'HOST': env_required('DATABASE_HOST'),
        'PORT': os.environ.get('DATABASE_PORT', '5432'),
        # Reuse connections between requests instead of opening one per request
        'CONN_MAX_AGE': int(os.environ.get('DATABASE_CONN_MAX_AGE', '60')),
        'CONN_HEALTH_CHECKS': True,
        'OPTIONS': {
            'sslmode': os.environ.get('DATABASE_SSLMODE', 'prefer'),
        },
    }
}


# Password validation
# https://docs.djangoproject.com/en/5.2/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]


# Internationalization
# https://docs.djangoproject.com/en/5.2/topics/i18n/

LANGUAGE_CODE = 'en-us'

TIME_ZONE = 'UTC'

USE_I18N = True

USE_TZ = True


# -----------------------------------------------------------------------------
# Static files (CSS, JavaScript, Images), served by WhiteNoise
# https://whitenoise.readthedocs.io/en/stable/django.html
# -----------------------------------------------------------------------------

STATIC_URL = 'static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_DIRS = [
    BASE_DIR / 'static',
]

STORAGES = {
    'default': {
        'BACKEND': 'django.core.files.storage.FileSystemStorage',
    },
    'staticfiles': {
        # Production: compressed files with content hashes in their names, cached forever.
        # Development: plain storage, so no collectstatic is needed.
        'BACKEND': (
            'django.contrib.staticfiles.storage.StaticFilesStorage'
            if DEBUG
            else 'whitenoise.storage.CompressedManifestStaticFilesStorage'
        ),
    },
}

# If a file is missing from the collectstatic manifest, 
# fall back to its plain name instead of raising a 500 error.
WHITENOISE_MANIFEST_STRICT = False


# -----------------------------------------------------------------------------
# Logging: send everything to stdout/stderr so it appears in App Service's log stream
# -----------------------------------------------------------------------------

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {
        'console': {'class': 'logging.StreamHandler'},
    },
    'root': {
        'handlers': ['console'],
        'level': os.environ.get('DJANGO_LOG_LEVEL', 'INFO'),
    },
}

# Community upvotes needed to escalate an incident to each severity level.
# An incident's severity is the higher of its reported level and this escalation.
SEVERITY_UPVOTE_THRESHOLDS = {
    'medium': 3,
    'high': 6,
    'critical': 10,
}

# Default primary key field type
# https://docs.djangoproject.com/en/5.2/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'