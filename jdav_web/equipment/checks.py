"""System checks for the settings the material management depends on."""

from django.conf import settings
from django.core import checks


@checks.register()
def check_frontend_base_url(app_configs, **kwargs):
    """Warn when the mails of the material management cannot link to its pages.

    Those pages exist only in the SPA, whose address is
    ``[django] frontend_base_url``; see ``services.material_link``.
    """
    if settings.FRONTEND_BASE_URL:
        return []
    return [
        checks.Warning(
            "[django] frontend_base_url is empty, so the material mails link to the "
            "start page instead of the material pages.",
            hint="Set [django] frontend_base_url to the address the frontend is served from.",
            id="equipment.W001",
        )
    ]
