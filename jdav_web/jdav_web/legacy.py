"""The addresses of the pages Django rendered before the frontend took them over.

Mails sent over the years link them -- ``/de/members/echo?key=…``,
``/de/newsletter/unsubscribe``, ``/de/gruppen/<name>``, ``/LBAlpin/Programm``,
the old administration's ``/de/kompass/members/freizeit/1/change/`` -- and so
do bookmarks and other sites. Where the frontend serves the domain, its
router forwards each to its new page. This is for the domain that still reaches
Django: it sends the visitor to the same address on the frontend
(``[django] frontend_base_url``), language prefix dropped and query kept, and
the frontend's router does the rest.
"""

from urllib.parse import urlsplit

from django.conf import settings
from django.http import Http404
from django.shortcuts import redirect
from django.urls import re_path
from django.utils.translation import get_language_from_path
from mailer.mailutils import frontend_url


def to_frontend(request, **kwargs):
    """Redirect to this address on the frontend.

    Not where the frontend is this very host: it would come straight back here.
    """
    if urlsplit(settings.FRONTEND_BASE_URL).netloc == request.get_host():
        raise Http404
    path = request.path
    language = get_language_from_path(path)
    if language:
        path = path[len(language) + 1 :]
    url = frontend_url(path)
    query = request.META.get("QUERY_STRING", "")
    return redirect("{}?{}".format(url, query) if query else url)


# Everything below a prefix the old member, newsletter and login pages and the
# old administration (``/kompass``, ``/admin``, ``/jet``) had.
prefix_patterns = [re_path(r"^.*$", to_frontend)]

# The old website's addresses: the start page, a page (``/aktuelles``,
# ``/impressum``, a section) and a page below one (``/gruppen/<name>``, a
# post), as ``startpage.urls`` matched them -- except below the prefixes
# Django answers itself, where the website had no page either.
_name = "{}+".format(settings.STARTPAGE_URL_NAME_PATTERN)
_own = "api|o|accounts|oidc|media|static"
website_patterns = [
    re_path(
        r"^(?!(?:{own})(?:/|$))(?:{name}(?:/{name})?/?)?$".format(own=_own, name=_name),
        to_frontend,
    )
]
