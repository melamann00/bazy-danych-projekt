import os
from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
def env_bool(name: str, default: bool) -> bool:
    return os.environ.get(name, str(default)).lower() in {"1", "true", "yes", "on"}

SECRET_KEY = os.environ.get(
    "DJANGO_SECRET_KEY",
    "dev-only-insecure-key-change-me-in-production-0123456789abcdef",
)
DEBUG = env_bool("DJANGO_DEBUG", True)
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,0.0.0.0").split(",")
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework_simplejwt",
    "django_filters",
    "drf_spectacular",
    "drf_spectacular_sidecar",
    "budget",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "budget.middleware.RecurringCatchUpMiddleware",
]
ROOT_URLCONF = "config.urls"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.environ.get("DJANGO_DB_PATH", BASE_DIR / "db.sqlite3"),
        "OPTIONS": {
            "transaction_mode": "IMMEDIATE",
            "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;",
            "timeout": 10,
        },
    }
}

AUTH_USER_MODEL = "budget.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LANGUAGE_CODE = "pl"
TIME_ZONE = "Europe/Warsaw"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.AutoField"
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.OrderingFilter",
        "rest_framework.filters.SearchFilter",
    ],
    "DEFAULT_PAGINATION_CLASS": "budget.pagination.DefaultPagination",
    "PAGE_SIZE": 50,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "budget.exceptions.api_exception_handler",
    "DATE_INPUT_FORMATS": ["iso-8601"],
}
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=int(os.environ.get("JWT_ACCESS_MINUTES", "30"))),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=1),
    "AUTH_HEADER_TYPES": ("Bearer",),
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Budżet domowy – API",
    "DESCRIPTION": (
        "REST API aplikacji do zarządzania budżetem domowym (projekt Bazy Danych, PWr). "
        "Kwoty przekazywane są w groszach (pola *_gr, liczby całkowite). "
        "Wszystkie zasoby gospodarstwa dostępne są pod /api/households/{household_id}/… "
        "i tylko dla aktywnych członków tego gospodarstwa. "
        "Uwierzytelnienie: POST /api/auth/token/ → nagłówek `Authorization: Bearer <access>`."
    ),
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
    "SCHEMA_PATH_PREFIX": r"/api",
    "ENUM_NAME_OVERRIDES": {
        "TransactionTypeEnum": "budget.models.Transaction.Type",
        "IncomeExpenseEnum": "budget.models.Category.Type",
    },
    "SWAGGER_UI_DIST": "SIDECAR",
    "SWAGGER_UI_FAVICON_HREF": "SIDECAR",
    "REDOC_DIST": "SIDECAR",
    "SWAGGER_UI_SETTINGS": {
        "persistAuthorization": True,
        "displayRequestDuration": True,
        "deepLinking": True,
        "docExpansion": "none",
        "filter": True,
        "tryItOutEnabled": True,
        "defaultModelsExpandDepth": -1,
        "syntaxHighlight": {"theme": "nord"},
    },
    "REDOC_UI_SETTINGS": {
        "theme": {
            "colors": {"primary": {"main": "#0f766e"}},
            "typography": {
                "fontFamily": "Inter, 'Segoe UI', system-ui, -apple-system, Roboto, Arial, sans-serif",
                "headings": {"fontFamily": "Inter, 'Segoe UI', system-ui, -apple-system, Roboto, Arial, sans-serif"},
                "code": {"fontFamily": "'JetBrains Mono', Consolas, 'Liberation Mono', monospace"},
            },
            "sidebar": {"backgroundColor": "#0b1f33", "textColor": "#d5f5f0", "activeTextColor": "#5eead4"},
            "rightPanel": {"backgroundColor": "#0d2b3a"},
        },
        "expandResponses": "200,201",
        "pathInMiddlePanel": True,
        "hideHostname": True,
    },
    "TAGS": [
        {"name": "auth", "description": "Rejestracja, logowanie (JWT), profil"},
        {"name": "households", "description": "Gospodarstwa i członkostwo (T5)"},
        {"name": "accounts", "description": "Konta finansowe, kontrola sald (Q7)"},
        {"name": "categories", "description": "Słownik kategorii"},
        {"name": "tags", "description": "Tagi transakcji"},
        {"name": "transactions", "description": "Transakcje (T1–T4), eksport CSV (Q6)"},
        {"name": "limits", "description": "Limity miesięczne (T6), wykorzystanie (Q7)"},
        {"name": "recurring", "description": "Reguły cykliczne i generowanie (T7)"},
        {"name": "goals", "description": "Cele oszczędnościowe i wpłaty (T8), postęp (Q7)"},
        {"name": "reports", "description": "Raporty (Q1–Q5)"},
    ],
}

RECURRING_CATCH_UP_ON_REQUEST = env_bool("RECURRING_CATCH_UP_ON_REQUEST", True)
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {"budget": {"handlers": ["console"], "level": "INFO"}},
}
