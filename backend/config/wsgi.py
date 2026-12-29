"""
WSGI config for config project.

It exposes the WSGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/6.1/howto/deployment/wsgi/
"""

import os

from django.conf import settings
from django.core.wsgi import get_wsgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
# People hear from the server that their choice is saved, so it waits until the disk really wrote it and doesn't only have it in its own memory. That takes
# 5 ms, too long for all that the worker writes down. It does this once at the end of each task.
settings.DATABASES['default']['OPTIONS']['init_command'] += ' PRAGMA fullfsync=ON;'

application = get_wsgi_application()
