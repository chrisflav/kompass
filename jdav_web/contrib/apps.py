from django.apps import AppConfig


class ContribConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "contrib"

    def ready(self):
        from contrib.openapi import freeze_field_titles

        freeze_field_titles()
