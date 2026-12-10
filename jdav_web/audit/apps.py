from django.apps import AppConfig


class AuditConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "audit"
    verbose_name = "Protokoll"

    def ready(self):
        from . import capture
        from . import reads

        capture.install()
        reads.install()
