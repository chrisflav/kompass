"""
What a web worker would otherwise load on its first request, loaded once
before the workers are forked.

uwsgi imports ``jdav_web.wsgi`` in its master process and forks every worker
from it (the ini files leave ``lazy-apps`` off). The forked workers share the
master's memory until one of them writes to a page, so whatever is loaded
before the fork is held once instead of once per worker. Django loads the
URLconf only when the first request needs it, though, and with it the whole
API: every router and the pydantic models and validators of its schemas,
about 40 MB in each worker. Loaded here, it is shared, and a new worker (one
that ``reload-on-rss`` replaced) answers its first request without loading it.

The Celery worker forks its pool the same way and calls this first as well
(``jdav_web.celery``): its tasks render mails that link into the site.
"""

import gc
import importlib

from django.conf import settings
from django.urls import get_resolver
from django.utils import translation

#: Libraries imported only where they are used, which the workers load here.
LAZY_IMPORTS = ("openpyxl", "pypdf", "schwifty", "xlsxwriter")


def preload():
    # The URLconf, and with it every view, router and schema of the API.
    get_resolver().url_patterns
    # What the models only import where it is used, so that Celery beat and
    # the LMTP router do without it (see members/pdf.py, members/excel.py and
    # Member.iban_valid).
    for module in LAZY_IMPORTS:
        importlib.import_module(module)
    # The catalogues of the site language, which every request activates.
    with translation.override(settings.LANGUAGE_CODE):
        pass
    # Python's garbage collector writes to every object it looks at, so the
    # first full collection in a worker would copy the pages it shares with
    # the master. Frozen objects are never looked at again: they are loaded
    # for the life of the process anyway, and the collections in the workers
    # get shorter as well.
    gc.freeze()
