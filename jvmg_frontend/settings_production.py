"""Production settings selected by the deploying administrator.

Use with ``DJANGO_SETTINGS_MODULE=jvmg_frontend.settings_production``.
"""

import os

from django.core.exceptions import ImproperlyConfigured

from .settings import *


DEBUG = False

_allowed_hosts = [host.strip() for host in os.environ.get("DJANGO_ALLOWED_HOSTS", "").split(",") if host.strip()]
if not _allowed_hosts:
    raise ImproperlyConfigured("DJANGO_ALLOWED_HOSTS must be configured for production.")
ALLOWED_HOSTS = _allowed_hosts

# Enable this only when a trusted proxy overwrites X-Forwarded-Proto.
if os.environ.get("DJANGO_TRUST_X_FORWARDED_PROTO") == "1":
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# The deployer must enable HTTPS-only behavior after TLS is configured.
if os.environ.get("DJANGO_USE_HTTPS") == "1":
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = int(os.environ.get("DJANGO_HSTS_SECONDS", "3600"))
