"""
Authentication of the sender of an incoming message.

The envelope sender (``MAIL FROM``) is whatever the connecting client claims,
so on its own it proves nothing. Sender restrictions on a list therefore only
trust it once the MTA has vouched for it in an ``Authentication-Results``
header (:rfc:`8601`) carrying our own authserv-id, and once the ``From:`` the
recipients will see names the same address.

This is only sound if the MTA strips every ``Authentication-Results`` header
with our authserv-id from incoming mail before adding its own; otherwise the
sender writes the verdict themselves. See the mail routing documentation.
"""

import logging
import re
from dataclasses import dataclass
from dataclasses import field

from django.conf import settings

logger = logging.getLogger(__name__)

_METHOD = re.compile(r"\s*([A-Za-z0-9_-]+)(?:\s*/\s*\d+)?\s*=\s*([A-Za-z0-9_-]+)")
_PROPERTY = re.compile(
    r'([A-Za-z0-9_-]+)\s*\.\s*([A-Za-z0-9_.-]+)\s*=\s*((?:"(?:[^"\\]|\\.)*"|[^\s"])+)'
)


@dataclass(frozen=True)
class Result:
    """One ``method=result`` statement of an ``Authentication-Results`` header."""

    method: str
    result: str
    properties: dict = field(default_factory=dict)


def _split(value):
    """Drop comments and split ``value`` on the semicolons between statements.

    Comments may nest and contain anything, quoted strings may contain
    semicolons and parentheses; neither must cut a statement in two.
    """
    parts = [""]
    depth = 0
    quoted = False
    escaped = False
    for char in value:
        if escaped:
            escaped = False
            if depth == 0:
                parts[-1] += char
            continue
        if char == "\\" and (quoted or depth):
            escaped = True
            if depth == 0:
                parts[-1] += char
            continue
        if quoted:
            if char == '"':
                quoted = False
            parts[-1] += char
        elif char == "(":
            depth += 1
        elif depth:
            if char == ")":
                depth -= 1
        elif char == '"':
            quoted = True
            parts[-1] += char
        elif char == ";":
            parts.append("")
        else:
            parts[-1] += char
    return [part.strip() for part in parts]


def _unquote(value):
    if len(value) > 1 and value[0] == value[-1] == '"':
        return value[1:-1]
    return value


def parse(value):
    """Parse an ``Authentication-Results`` value into ``(authserv_id, results)``."""
    head, *statements = _split(str(value))
    authserv_id = head.split()[0].lower() if head else ""
    results = []
    for statement in statements:
        match = _METHOD.match(statement)
        if match is None:
            continue
        properties = {
            "{}.{}".format(ptype.lower(), prop.lower()): _unquote(pvalue)
            for ptype, prop, pvalue in _PROPERTY.findall(statement, match.end())
        }
        results.append(Result(match.group(1).lower(), match.group(2).lower(), properties))
    return authserv_id, results


def trusted_results(message, authserv_id):
    """All results our own MTA recorded on ``message``."""
    results = []
    for header in message.get_all("Authentication-Results", []):
        server, header_results = parse(header)
        if server == authserv_id.lower():
            results.extend(header_results)
    return results


def header_from(message):
    """The single author address in ``From:``, or ``None`` if there is not exactly one."""
    try:
        headers = message.get_all("From", [])
        if len(headers) != 1:
            return None
        addresses = headers[0].addresses
    except Exception:
        return None
    if len(addresses) != 1:
        return None
    return addresses[0].addr_spec


def _domain(value):
    """The domain of an address, or ``value`` itself when it is a bare domain.

    Split at the last ``@``, since a quoted local part may contain one.
    """
    return (value or "").strip().rpartition("@")[2].lower()


def _aligned(result, envelope_domain):
    if result.result != "pass":
        return False
    if result.method == "dmarc":
        return _domain(result.properties.get("header.from")) == envelope_domain
    if result.method == "spf":
        return _domain(result.properties.get("smtp.mailfrom")) == envelope_domain
    if result.method == "dkim":
        return _domain(result.properties.get("header.d")) == envelope_domain
    return False


def verify_sender(message, envelope_from):
    """Check that ``envelope_from`` really sent ``message``.

    Requires the ``From:`` to be exactly the envelope sender, and a passing
    DMARC, SPF or DKIM result from our MTA for that address' domain. Returns
    ``(verified, reason)``.
    """
    authserv_id = settings.MAIL_AUTHSERV_ID
    if not authserv_id:
        logger.warning("MAIL_AUTHSERV_ID is not configured, restricted senders cannot be verified.")
        return False, "sender could not be authenticated"

    author = header_from(message)
    if author is None or author.lower() != (envelope_from or "").lower():
        return False, "header From does not match the envelope sender"

    envelope_domain = _domain(envelope_from)
    if not envelope_domain:
        return False, "sender could not be authenticated"
    if not any(_aligned(r, envelope_domain) for r in trusted_results(message, authserv_id)):
        return False, "sender could not be authenticated"
    return True, ""


def envelope_verified(message, envelope_from):
    """Whether our MTA verified ``envelope_from`` itself with a passing SPF check.

    Only then does a bounce to it reach whoever really sent the message rather
    than somebody whose address was forged into the envelope.
    """
    authserv_id = settings.MAIL_AUTHSERV_ID
    envelope_domain = _domain(envelope_from)
    if not authserv_id or not envelope_domain:
        return False
    return any(
        result.method == "spf" and _aligned(result, envelope_domain)
        for result in trusted_results(message, authserv_id)
    )
