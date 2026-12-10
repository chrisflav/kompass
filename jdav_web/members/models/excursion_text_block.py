from django.db import models
from django.utils.translation import gettext_lazy as _


class ExcursionTextBlock(models.Model):
    """A ready-made text for one of an excursion's long text fields.

    Leaders insert it with a click and may then change it. A required block has
    to stand in the field unchanged before the excursion can be offered, e.g.
    the section's prices or what everyone has to bring. Like the selection
    lists, the blocks are maintained on the categories page and are switched
    off rather than deleted.
    """

    PREREQUISITES = "prerequisites"
    EQUIPMENT = "equipment"
    PRICES = "prices"
    TRAVEL_NOTES = "travel_notes"
    FIELD_CHOICES = [
        (PREREQUISITES, _("Prerequisites")),
        (EQUIPMENT, _("Equipment")),
        (PRICES, _("Prices")),
        (TRAVEL_NOTES, _("Travel notes")),
    ]

    field = models.CharField(_("Field"), max_length=20, choices=FIELD_CHOICES)
    title = models.CharField(_("Title"), max_length=100)
    text = models.TextField(_("Text"))
    required = models.BooleanField(
        _("Required"),
        default=False,
        help_text=_("Has to stand in the field, unchanged, before the excursion is offered."),
    )
    position = models.PositiveIntegerField(
        _("Position"), default=0, help_text=_("Blocks are offered in this order.")
    )
    active = models.BooleanField(
        _("Active"), default=True, help_text=_("Inactive blocks are no longer offered.")
    )

    class Meta:
        verbose_name = _("Text block")
        verbose_name_plural = _("Text blocks")
        ordering = ["field", "position", "title"]
        constraints = [
            models.UniqueConstraint(
                fields=["field", "title"], name="unique_excursion_text_block_title"
            ),
        ]

    def __str__(self):
        return self.title
