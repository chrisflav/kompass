from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _

#: The fixed tables of ``/api/anonymised/``, member tables last.
KLETTERTREFF = "klettertreff"
EXCURSIONS = "excursions"
EXCURSION_PARTICIPANTS = "excursion-participants"
MEMBERS_GROUP_AGE = "members-group-age"
MEMBERS_GROUP_GENDER = "members-group-gender"
EVENT_TABLES = (KLETTERTREFF, EXCURSIONS, EXCURSION_PARTICIPANTS)
MEMBER_TABLES = (MEMBERS_GROUP_AGE, MEMBERS_GROUP_GENDER)
TABLES = EVENT_TABLES + MEMBER_TABLES


class AnonymisedSnapshot(models.Model):
    """One stored, small-cell-suppressed table of one period, as ``/api/anonymised/`` serves it.

    Written only by ``members.anonymised`` (the daily task and the command
    ``anonymised_snapshots``) and never changed afterwards: :meth:`save`
    refuses to update a row. ``cells`` holds the published cells only; a
    suppressed cell has its values ``null``, and no member, ID or name is
    stored. See the development manual's "Anonymised access tokens".
    """

    table = models.CharField(_("table"), max_length=30, choices=[(t, t) for t in TABLES])
    # "2026-Q3", or "2026" for a year column and ``excursion-participants``.
    period = models.CharField(_("period"), max_length=7)
    # The year of ``period``; retention deletes a year at once.
    year = models.PositiveSmallIntegerField(_("year"), db_index=True)
    revision = models.PositiveSmallIntegerField(_("revision"), default=1)
    reason = models.TextField(_("reason"), blank=True, default="")
    taken_at = models.DateTimeField(_("taken at"))
    k = models.PositiveSmallIntegerField(_("minimum cell size"))
    algorithm = models.CharField(_("algorithm"), max_length=20)
    cells = models.JSONField(_("cells"))

    def __str__(self):
        return "{} {} ({})".format(self.table, self.period, self.revision)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError(_("A stored snapshot never changes."))
        if self.revision > 1 and not self.reason.strip():
            raise ValidationError({"reason": [_("A revision needs a reason.")]})
        super().save(*args, **kwargs)

    class Meta:
        verbose_name = _("anonymised snapshot")
        verbose_name_plural = _("anonymised snapshots")
        # No form or route edits a snapshot, so there is no right to.
        default_permissions = ()
        ordering = ["table", "period", "revision"]
        constraints = [
            models.UniqueConstraint(
                fields=["table", "period", "revision"], name="members_anonymised_snapshot_unique"
            )
        ]


class AnonymisedSnapshotLock(models.Model):
    """One row per year that snapshots were stored for, locked while storing them.

    :func:`members.anonymised.store` locks it (``select_for_update``) before
    it compares what is stored and saves, so that two runs storing snapshots
    of the same year do so one after the other. Holds nothing else.
    """

    year = models.PositiveSmallIntegerField(_("year"), primary_key=True)

    def __str__(self):
        return str(self.year)

    class Meta:
        verbose_name = _("anonymised snapshot lock")
        verbose_name_plural = _("anonymised snapshot locks")
        default_permissions = ()
