from django.db import models
from rules.contrib.models import RulesModelBase
from rules.contrib.models import RulesModelMixin


# Create your models here.
class CommonModel(models.Model, RulesModelMixin, metaclass=RulesModelBase):
    class Meta:
        abstract = True
        default_permissions = (
            "add_global",
            "change_global",
            "view_global",
            "delete_global",
            "list_global",
            "view",
        )

    #: The capability that lets a user change an object of the model; read by
    #: :meth:`filter_queryset_by_change_permissions`.
    change_capability = None

    @classmethod
    def filter_queryset_by_change_permissions(cls, user, queryset=None):
        """Keep the objects of ``queryset`` the given ``User`` may change."""
        from access.policy import q

        if queryset is None:
            queryset = cls.objects.all()
        return queryset.filter(q(user, cls.change_capability, cls))
