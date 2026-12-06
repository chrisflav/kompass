"""The address a request comes from, as far as the rate limits are concerned."""

from django.conf import settings


def client_ip(request):
    """The client's address, behind ``settings.NUM_PROXIES`` trusted proxies.

    Every proxy appends the address it was connected from to
    ``X-Forwarded-For``, so the client is the entry that many places from the
    end. Anything before it was sent by the client itself and is not to be
    believed: picking it would give whoever sends a new one every time a fresh
    rate limit with every request. Without a proxy, or without the header, the
    connecting address is all there is.
    """
    remote_addr = request.META.get("REMOTE_ADDR", "")
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if not settings.NUM_PROXIES or not forwarded:
        return remote_addr
    addresses = [address.strip() for address in forwarded.split(",")]
    return addresses[-min(settings.NUM_PROXIES, len(addresses))]
