"""System checks for the WebAuthn settings (see ``settings.components.two_factor``)."""

from django.conf import settings
from django.core import checks

from . import two_factor


@checks.register(checks.Tags.security)
def check_webauthn_origins(app_configs, **kwargs):
    """Warn about origins in ``WEBAUTHN_ORIGINS`` that cannot use ``WEBAUTHN_RP_ID``.

    The default origins include ``[django] frontend_base_url`` and
    ``[django] csrf_trusted_origins``, but the default relying party ID is the
    host of ``[django] host``: a login page on another domain than that is
    listed, yet every browser refuses security keys there.
    """
    if not two_factor.available():
        return []
    return [
        checks.Warning(
            "WebAuthn origin {!r} is outside the relying party ID {!r}; browsers "
            "refuse security keys on it.".format(origin, settings.WEBAUTHN_RP_ID),
            hint="Set [two_factor] webauthn_rp_id to a domain that every origin "
            "serving /accounts/ is or is a subdomain of, or drop the origin from "
            "[two_factor] webauthn_origins.",
            id="logindata.W001",
        )
        for origin in settings.WEBAUTHN_ORIGINS
        if two_factor.outside_rp_id(origin)
    ]
