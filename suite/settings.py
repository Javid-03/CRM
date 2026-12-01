import os
from pathlib import Path

from .company import DEFAULT_DIR, load_company
from .links import DOMAINS, LINKS, key_name

ROOT = Path(__file__).resolve().parent.parent
COMPANY = load_company(os.getenv("COMPANY_DIR") or DEFAULT_DIR)
SERVICE = os.getenv("SERVICE", "gateway")
if SERVICE not in ("gateway", *DOMAINS):
    raise ValueError("Unknown service")

LOCAL = os.getenv("LOCAL_DEV") == "1"
STATE = Path(os.getenv("STATE_DIR", ROOT / ".state"))
SECRET_KEY = os.environ["SECRET_KEY"]
SERVICE_KEYS = {pair: os.environ[key_name(*pair)] for pair in LINKS if SERVICE in pair}
if any(len(v) < 40 for v in [SECRET_KEY, *SERVICE_KEYS.values()]):
    raise ValueError("Supply service credentials of at least 40 characters")
DEBUG = False
ALLOWED_HOSTS = os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1," + SERVICE).split(",")
SERVICE_URLS = {
    name: os.getenv(f"{name.upper()}_URL", f"http://127.0.0.1:{8101 + n}") for n, name in enumerate(DOMAINS)
}
SERVICE_URLS["gateway"] = os.getenv("GATEWAY_URL", "http://127.0.0.1:8100")
if LOCAL:
    STATE.mkdir(parents=True, exist_ok=True)
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": STATE / f"{SERVICE}.sqlite3",
            "OPTIONS": {"transaction_mode": "IMMEDIATE", "timeout": 15},
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "HOST": os.environ["DB_HOST"],
            "NAME": SERVICE,
            "USER": SERVICE,
            "PASSWORD": os.environ["DB_PASSWORD"],
            "CONN_MAX_AGE": 60,
            "CONN_HEALTH_CHECKS": True,
        }
    }
INSTALLED_APPS = ["suite"]
MIDDLEWARE = ["django.middleware.security.SecurityMiddleware"]
if SERVICE == "gateway":
    INSTALLED_APPS += [
        "services.identity",
        "django.contrib.admin",
        "django.contrib.auth",
        "django.contrib.contenttypes",
        "django.contrib.sessions",
        "django.contrib.messages",
        "django.contrib.staticfiles",
    ]
    MIDDLEWARE += ["whitenoise.middleware.WhiteNoiseMiddleware"] if not LOCAL else []
    MIDDLEWARE += [
        "services.identity.policy.AdminCookies",
        "django.contrib.sessions.middleware.SessionMiddleware",
        "django.middleware.common.CommonMiddleware",
        "django.middleware.csrf.CsrfViewMiddleware",
        "django.contrib.auth.middleware.AuthenticationMiddleware",
        "services.identity.policy.WorkspaceAccess",
        "django.contrib.messages.middleware.MessageMiddleware",
        "django.middleware.clickjacking.XFrameOptionsMiddleware",
    ]
else:
    INSTALLED_APPS += [f"services.{SERVICE}"]
    MIDDLEWARE += ["suite.transport.InternalAccess"]
ROOT_URLCONF = "suite.urls"
WSGI_APPLICATION = "suite.wsgi.application"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [ROOT / "web/templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "suite.company.context",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]
STATIC_URL = "/static/"
STATICFILES_DIRS = [ROOT / "web/static"]
STATIC_ROOT = ROOT / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
TIME_ZONE = "Asia/Kolkata"
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = not LOCAL and os.getenv("LOCAL_HTTP") != "1"
SESSION_COOKIE_AGE = 28800
if instance := os.getenv("WORKSPACE_INSTANCE"):
    SESSION_COOKIE_NAME = f"sessionid_{instance}"
    CSRF_COOKIE_NAME = f"csrftoken_{instance}"
SESSION_COOKIE_HTTPONLY = True
SECURE_CONTENT_TYPE_NOSNIFF = True
if os.getenv("TRUST_TLS_PROXY") == "1":
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = SERVICE == "gateway"
    SECURE_REDIRECT_EXEMPT = [r"^healthz$", r"^internal/campaign-policy$"]
    SECURE_HSTS_SECONDS = 31536000
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation." + v}
    for v in (
        "UserAttributeSimilarityValidator",
        "MinimumLengthValidator",
        "CommonPasswordValidator",
        "NumericPasswordValidator",
    )
]
DATA_UPLOAD_MAX_MEMORY_SIZE = 512_000
LOGIN_URL = "/login/"
LOGIN_REDIRECT_URL = "/"
EMAIL_HOST = os.getenv("MARKETING_SMTP_HOST", "")
EMAIL_PORT = int(os.getenv("MARKETING_SMTP_PORT", "587"))
EMAIL_HOST_USER = os.getenv("MARKETING_SMTP_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("MARKETING_SMTP_PASSWORD", "")
EMAIL_USE_TLS = os.getenv("MARKETING_SMTP_TLS", "1") == "1"
EMAIL_TIMEOUT = 15
DEFAULT_FROM_EMAIL = os.getenv("MARKETING_FROM", "")
MARKETING_ORIGIN = os.getenv("MARKETING_ORIGIN", "").rstrip("/")
LOGOUT_REDIRECT_URL = "/login/"
