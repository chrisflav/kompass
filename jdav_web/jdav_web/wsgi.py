"""
WSGI config for jdav_web project.

It exposes the WSGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/1.10/howto/deployment/wsgi/
"""

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "jdav_web.settings")

application = get_wsgi_application()

# Before uwsgi forks the workers from this process: see jdav_web/preload.py.
from jdav_web.preload import preload  # noqa: E402

preload()
