"""The address a request comes from, as far as the rate limits are concerned."""

import ipaddress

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


def rate_key(request):
    """What the rate limits count by: ``client_ip``, with IPv6 cut to its /64.

    An IPv6 host is handed at least a /64 and may send from any address in it,
    so counting single addresses would give it 2^64 counts of its own. Anything
    that is not an address at all is counted as it is.
    """
    address = client_ip(request)
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address
    if ip.version == 4:
        return str(ip)
    if ip.ipv4_mapped is not None:
        return str(ip.ipv4_mapped)
    return str(ipaddress.ip_network(f"{ip}/64", strict=False))
