from django.apps import AppConfig


class StartpageConfig(AppConfig):
    name = "startpage"

    def ready(self):
        from . import public_cache

        public_cache.connect()
