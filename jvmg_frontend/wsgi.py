"""
WSGI config for jvmg_frontend project.

It exposes the WSGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/3.0/howto/deployment/wsgi/
"""

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'jvmg_frontend.settings')

application = get_wsgi_application()

# Container deployments may opt in to serving the project's small static asset
# set through Gunicorn. A reverse proxy can serve these files instead.
if os.environ.get("DJANGO_SERVE_STATIC") == "1":
    from django.contrib.staticfiles.handlers import StaticFilesHandler

    application = StaticFilesHandler(application)
