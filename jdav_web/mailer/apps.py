from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class MailerConfig(AppConfig):
    name = "mailer"
    verbose_name = _("mailer")

    def ready(self):
        from django.utils.module_loading import autodiscover_modules

        from . import checks  # noqa: F401

        # The ``per_recipient`` functions of ``tasks.send_personalised`` are
        # registered when their module is imported. Importing every app's
        # ``per_recipient`` module here fills the registry in every process,
        # also in a Celery worker that imported nothing else yet.
        autodiscover_modules("per_recipient")
