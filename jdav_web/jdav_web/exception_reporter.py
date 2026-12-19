"""
The report Django mails the admins about an error in a request, without the
secrets of the request's links.

The public routes take a link's key in the query string (``?key=…``), and the
pages of the frontend that call them carry it in theirs, which the browser sends
along as ``Referer``. Django's report copies the query string four times: the
request URL, the ``GET`` items, ``QUERY_STRING`` and the ``Referer`` header. A
500 on such a route mailed a key that still worked to everybody in ``ADMINS``.

``RedactingExceptionReporter`` (``DEFAULT_EXCEPTION_REPORTER``) shows the values
of parameters named like a secret as ``***``, the names the audit trail redacts
in paths (:data:`audit.context.SECRET_PARAM`), as well as secret path
parameters in the request URL.
"""

from urllib.parse import parse_qsl
from urllib.parse import urlencode
from urllib.parse import urlsplit
from urllib.parse import urlunsplit

from audit.context import REDACTED
from audit.context import redacted_path
from audit.context import SECRET_PARAM
from django.views.debug import ExceptionReporter

#: ``META`` entries that hold a whole URL, and with it a query string.
URL_HEADERS = ("HTTP_REFERER", "REQUEST_URI", "RAW_URI")


def redacted_query(query):
    """``query``, a query string, with the values of secret parameters as ``***``."""
    pairs = parse_qsl(query, keep_blank_values=True)
    return urlencode(
        [(name, REDACTED if SECRET_PARAM.search(name) else value) for name, value in pairs],
        safe="*",
    )


def redacted_url(url):
    """``url`` with the values of secret parameters of its query string as ``***``."""
    parts = urlsplit(url)
    if not parts.query:
        return url
    return urlunsplit(parts._replace(query=redacted_query(parts.query)))


class RedactingExceptionReporter(ExceptionReporter):
    def get_traceback_data(self):
        data = super().get_traceback_data()
        request = self.request
        if request is None:
            return data
        query = request.META.get("QUERY_STRING", "")
        data["request_GET_items"] = [
            (name, REDACTED if SECRET_PARAM.search(name) else value)
            for name, value in request.GET.items()
        ]
        data["request_insecure_uri"] = "{}://{}{}{}".format(
            request.scheme,
            request._get_raw_host(),
            redacted_path(request),
            "?" + redacted_query(query) if query else "",
        )
        meta = dict(data["request_meta"])
        if "QUERY_STRING" in meta:
            meta["QUERY_STRING"] = redacted_query(query)
        for name in URL_HEADERS:
            if isinstance(meta.get(name), str):
                meta[name] = redacted_url(meta[name])
        data["request_meta"] = meta
        return data
