from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class MembersConfig(AppConfig):
    name = "members"
    verbose_name = _("member administration")

    def ready(self):
        from django.db.models.signals import post_migrate

        from . import checks  # noqa: F401
        from .schedules import ensure_beat_schedules
        from .signals import ensure_youth_leader_group

        post_migrate.connect(ensure_youth_leader_group, sender=self)
        post_migrate.connect(ensure_beat_schedules, sender=self)
