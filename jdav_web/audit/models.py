"""The audit trail: one append-only table for every write, read and domain event.

A row is written once and never changed. The API offers no way to change or
delete one; only the nightly retention task (``audit.tasks.prune_audit_log``)
removes rows, by age.
"""

from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class AuditEntry(models.Model):
    WRITE = "write"
    READ = "read"
    EVENT = "event"
    KIND_CHOICES = [(WRITE, _("Write")), (READ, _("Read")), (EVENT, _("Event"))]

    id = models.BigAutoField(primary_key=True)
    timestamp = models.DateTimeField(_("Time"), default=timezone.now)
    kind = models.CharField(_("Kind"), max_length=5, choices=KIND_CHOICES)
    # ``create``, ``update``, ``delete``, ``read``, ``list``, ``download`` …
    # or the name of a domain event (``audit.events``).
    action = models.CharField(_("Action"), max_length=64)
    # ``app_label.model_name`` rather than a content type: it outlives the model.
    model = models.CharField(_("Model"), max_length=100, blank=True)
    object_id = models.CharField(_("Object ID"), max_length=64, blank=True)
    # Always empty: ``str(instance)`` can be a name, an address or a secret,
    # so an object is named by ``model`` and ``object_id`` only.
    object_repr = models.CharField(_("Object"), max_length=200, blank=True)
    # No constraint, so deleting an account leaves its history as it was.
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("User"),
        null=True,
        blank=True,
        on_delete=models.DO_NOTHING,
        db_constraint=False,
        # The index on (actor, timestamp) serves every lookup by actor.
        db_index=False,
        related_name="+",
    )
    # The user name at the time, or ``task:…`` / ``command:…`` / ``system``.
    actor_label = models.CharField(_("Actor"), max_length=150, blank=True)
    # How the actor came in: ``session``, ``oauth:<client id>``, ``token:<id>``.
    client = models.CharField(_("Client"), max_length=100, blank=True)
    ip = models.GenericIPAddressField(_("IP address"), null=True, blank=True)
    user_agent = models.CharField(_("User agent"), max_length=255, blank=True)
    # Groups the entries of one request (or task run, or command run).
    request_id = models.CharField(_("Request ID"), max_length=32, blank=True)
    path = models.CharField(_("Endpoint"), max_length=255, blank=True)
    data = models.JSONField(_("Details"), default=dict, blank=True, encoder=DjangoJSONEncoder)

    class Meta:
        verbose_name = _("Audit entry")
        verbose_name_plural = _("Audit log")
        # Reading is the only right there is: nobody adds, changes or deletes.
        default_permissions = ("view",)
        indexes = [
            models.Index(fields=["model", "object_id", "timestamp"], name="audit_object"),
            models.Index(fields=["actor", "timestamp"], name="audit_actor"),
            models.Index(fields=["timestamp"], name="audit_time"),
            models.Index(fields=["kind", "timestamp"], name="audit_kind"),
            models.Index(fields=["action", "timestamp"], name="audit_action"),
            models.Index(fields=["request_id"], name="audit_request"),
        ]

    def __str__(self):
        return f"{self.timestamp:%Y-%m-%d %H:%M:%S} {self.actor_label or '-'} {self.action} {self.model}#{self.object_id}"

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ValueError("Audit entries cannot be changed.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Audit entries cannot be deleted.")
