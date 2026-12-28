from django.db import models
from django.utils.translation import gettext_lazy as _


class MaterialCategory(models.Model):
    """
    Describes one kind of material
    """

    name = models.CharField(max_length=40, verbose_name=_("Name"))

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = _("Material category")
        verbose_name_plural = _("Material categories")


class MaterialPart(models.Model):
    """
    Represents one part of material, which is owned (and stored) by different
    members of the association (Ownership)
    """

    name = models.CharField(_("name"), max_length=30)
    description = models.CharField(_("description"), default="", max_length=140)
    quantity = models.IntegerField(_("quantity"), default=0)
    buy_date = models.DateField(_("purchase date"), editable=True)
    lifetime = models.DecimalField(_("lifetime (years)"), decimal_places=0, max_digits=3)
    photo = models.ImageField(_("photo"), upload_to="images", blank=True)
    material_cat = models.ManyToManyField(
        MaterialCategory, default=None, verbose_name=_("Material category")
    )

    def __str__(self):
        """String representation"""
        return self.name

    class Meta:
        verbose_name = _("material part")
        verbose_name_plural = _("material parts")


class Ownership(models.Model):
    """Represents the connection between a MaterialPart and a Member"""

    material = models.ForeignKey(MaterialPart, on_delete=models.CASCADE)
    owner = models.ForeignKey("members.Member", verbose_name=_("owner"), on_delete=models.CASCADE)
    count = models.IntegerField(_("count"), default=1)

    def __str__(self):
        """String representation"""
        return str(self.owner)

    class Meta:
        verbose_name = _("ownership")
        verbose_name_plural = _("ownerships")
