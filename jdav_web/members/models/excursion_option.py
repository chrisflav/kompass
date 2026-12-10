from django.db import models
from django.utils.translation import gettext_lazy as _


class ExcursionOption(models.Model):
    """One entry of a selection list that describes an excursion.

    The lists follow the structure of the DAV website (Kurs, Tour,
    Veranstaltung). Each section keeps its own entries, so they live in the
    database instead of the code: people with the permission maintain them on
    the categories page. An entry that is no longer offered is deactivated
    rather than deleted, so excursions that already use it keep it.
    """

    COURSE_LEVEL = "course_level"
    TECHNIQUE = "technique"
    FITNESS = "fitness"
    SEASON = "season"
    EVENT_TYPE = "event_type"
    VENUE = "venue"
    KIND_CHOICES = [
        (COURSE_LEVEL, _("Course level")),
        (TECHNIQUE, _("Technique")),
        (FITNESS, _("Fitness")),
        (SEASON, _("Season / programme")),
        (EVENT_TYPE, _("Event type")),
        (VENUE, _("Venue")),
    ]

    kind = models.CharField(_("List"), max_length=20, choices=KIND_CHOICES)
    name = models.CharField(_("Name"), max_length=100)
    position = models.PositiveIntegerField(
        _("Position"), default=0, help_text=_("Entries are offered in this order.")
    )
    # Only for the Orte: chosen as an excursion's venue, they fill in its
    # place and postcode.
    place = models.CharField(_("Place"), max_length=50, blank=True, default="")
    postcode = models.CharField(_("Postcode"), max_length=30, blank=True, default="")
    active = models.BooleanField(
        _("Active"),
        default=True,
        help_text=_("Inactive entries are no longer offered, but stay on excursions using them."),
    )

    class Meta:
        verbose_name = _("Excursion option")
        verbose_name_plural = _("Excursion options")
        ordering = ["kind", "position", "name"]
        constraints = [
            models.UniqueConstraint(fields=["kind", "name"], name="unique_excursion_option_name"),
        ]

    def __str__(self):
        return self.name
