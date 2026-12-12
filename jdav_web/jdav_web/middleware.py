from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import DisallowedHost
from django.http.request import split_domain_port
from django.utils import translation
from startpage import public_cache


class ForceLangMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.META["HTTP_ACCEPT_LANGUAGE"] = "de"
        return self.get_response(request)


class ApiLocaleMiddleware:
    """Answer ``/api/`` in the site language, whatever the client asks for.

    The API is mounted outside ``i18n_patterns``, so nothing in the URL pins a
    language and ``LocaleMiddleware`` falls back to
    ``get_language_from_request``: the ``django_language`` cookie first, the
    ``Accept-Language`` header second. ``ForceLangMiddleware`` only rewrites
    the header — the lower-priority of the two — so a browser holding
    ``django_language=en`` (the public site's language switcher sets it, and it
    is sent on same-origin API calls) got every translated string back in
    English: choice labels, ``verbose_name`` strings, validation messages. The
    SPA's own text is hardcoded German, so a page mixed German labels with
    English values, and a field read English until you clicked edit — where
    the options come from the frontend's own German constants.

    The SPA ships no other language, so pin its API to ``LANGUAGE_CODE``. This
    runs after ``LocaleMiddleware`` and overrides whatever it activated; pages
    under ``i18n_patterns`` keep negotiating normally, since their language
    comes from the URL prefix.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith("/api/"):
            translation.activate(settings.LANGUAGE_CODE)
            # Read back rather than reusing the setting: `activate` normalises
            # it, and `LocaleMiddleware` sets Content-Language from this.
            request.LANGUAGE_CODE = translation.get_language()
        return self.get_response(request)


class ApiNoCacheMiddleware:
    """Prevent the site-wide cache middleware from caching ``/api/`` responses.

    The API is bearer-authenticated and per-user; a cached response served to a
    different user would leak data. Setting ``_cache_update_cache`` to ``False``
    tells ``UpdateCacheMiddleware`` not to store the response, and the explicit
    ``Cache-Control`` header keeps intermediaries from caching it either.

    The public website's routes are the exception (``startpage.public_cache``):
    they answer everyone alike, so a successful one may be kept for as long as
    ``PublicApiCacheMiddleware`` keeps it.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.path.startswith("/api/"):
            request._cache_update_cache = False
            if public_cache.cacheable(request) and response.status_code == 200:
                seconds = settings.PUBLIC_API_CACHE_SECONDS
                response["Cache-Control"] = f"public, max-age={seconds}"
            else:
                response["Cache-Control"] = "private, no-store"
        return response


class PublicApiCacheMiddleware:
    """Answer the public website's routes from ``startpage.public_cache``.

    Last in the chain, right before the view, so every other middleware still
    runs on a cached answer: what depends on the request (CORS, the session,
    security headers) is added to it afresh, and only the view's own response
    is kept.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not public_cache.cacheable(request):
            return self.get_response(request)
        response = public_cache.get(request)
        if response is None:
            response = self.get_response(request)
            public_cache.store(request, response)
        return response


class ForwardedProtoForHostsMiddleware:
    """Honour ``X-Forwarded-Proto`` for named hosts only.

    ``SECURE_PROXY_SSL_HEADER`` is process-wide, and one process serves every
    domain this deployment answers for. Turning it on to satisfy a newly added
    domain would also flip ``request.is_secure()`` for the domain that has
    always run without it, and Django gates strict CSRF ``Referer`` checking on
    exactly that (``CsrfViewMiddleware.process_view``) — so a POST that used to
    be accepted could start being refused.

    Scoping it to the hosts in ``TRUST_FORWARDED_PROTO_HOSTS`` keeps the older
    domain byte-for-byte as it was, while the new one gets the scheme its proxy
    reports. Only hosts whose traffic cannot reach the container except through
    that proxy belong in the list: anything able to connect directly could
    otherwise choose the scheme Django believes.
    """

    def __init__(self, get_response):
        self.get_response = get_response
        self.hosts = set(settings.TRUST_FORWARDED_PROTO_HOSTS)

    def __call__(self, request):
        if self.hosts and request.META.get("HTTP_X_FORWARDED_PROTO") == "https":
            # `get_host()` raises for a host outside ALLOWED_HOSTS; that request
            # is rejected anyway, so leave the scheme alone and let it be.
            try:
                host = request.get_host()
            except DisallowedHost:
                host = None
            if host in self.hosts:
                request.META["wsgi.url_scheme"] = "https"
        return self.get_response(request)


class NoIndexOutsideFrontendMiddleware:
    """Ask search engines not to index Django's pages outside the frontend's host.

    Until 3.0 the old administration keeps a hostname of its own beside the
    frontend's main domain, and with it the old start page and public pages: a
    duplicate of the frontend's public site. ``X-Robots-Tag: noindex`` keeps it
    out of search results. Nothing changes where ``frontend_base_url`` is empty,
    i.e. while the old site still serves the main domain.
    """

    def __init__(self, get_response):
        self.get_response = get_response
        self.frontend_host = urlsplit(settings.FRONTEND_BASE_URL).hostname

    def __call__(self, request):
        response = self.get_response(request)
        if self.frontend_host:
            # `get_host()` raises for a host outside ALLOWED_HOSTS; that request
            # was refused already, and the refusal is nothing to index either.
            try:
                host = split_domain_port(request.get_host())[0]
            except DisallowedHost:
                host = None
            if host != self.frontend_host:
                response["X-Robots-Tag"] = "noindex"
        return response
