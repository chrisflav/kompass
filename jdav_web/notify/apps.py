from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class NotifyConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "notify"
    verbose_name = _("Notifications")

    def ready(self):
        # Registers the triggers declared in code, and the receivers of those
        # that fire on a create. Here rather than on import: a declaration is
        # checked against the models, which must be loaded.
        from . import triggers

        for trigger in triggers.TRIGGERS:
            triggers.register(trigger)
