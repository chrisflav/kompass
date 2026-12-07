from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import ProtectedError
from django.urls import NoReverseMatch
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from mailer.mailutils import prepend_base_url

from .constants import WEEKDAYS


class YouthLeaderGroupProtected(ProtectedError):
    """Raised when something tries to delete the youth leader group.

    The group named by ``settings.YOUTH_LEADER_GROUP`` decides who may lead
    groups and excursions and who gets the forwarded mail, so it must not go
    away. Raised by ``Group.delete()`` and ``GroupQuerySet.delete()`` before
    anything is deleted, so an enclosing transaction stays usable.
    """

    def __init__(self, group):
        super().__init__(
            _("The youth leader group %(name)s cannot be deleted.") % {"name": group.name},
            [group],
        )


class GroupQuerySet(models.QuerySet):
    def delete(self):
        protected = self.filter(name=settings.YOUTH_LEADER_GROUP).first()
        if protected is not None:
            raise YouthLeaderGroupProtected(protected)
        return super().delete()


class Group(models.Model):
    """
    Represents one group of the association
    e.g: J1, J2, Jugendleiter, etc.
    """

    name = models.CharField(max_length=50, verbose_name=_("name"))  # e.g: J1
    description = models.TextField(verbose_name=_("description"), default="", blank=True)
    show_website = models.BooleanField(verbose_name=_("show on website"), default=False)
    year_from = models.IntegerField(verbose_name=_("lowest year"), default=2010)
    year_to = models.IntegerField(verbose_name=_("highest year"), default=2011)
    leiters = models.ManyToManyField(
        "members.Member", verbose_name=_("youth leaders"), related_name="leited_groups", blank=True
    )
    weekday = models.IntegerField(
        verbose_name=_("week day"), choices=WEEKDAYS, null=True, blank=True
    )
    start_time = models.TimeField(verbose_name=_("Starting time"), null=True, blank=True)
    end_time = models.TimeField(verbose_name=_("Ending time"), null=True, blank=True)
    contact_email = models.ForeignKey(
        "mailer.EmailAddress",
        verbose_name=_("Contact email"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    show_website_year = models.BooleanField(
        verbose_name=_("show year range on website"), default=False
    )
    show_website_weekday = models.BooleanField(
        verbose_name=_("show weekday on website"), default=False
    )
    show_website_time = models.BooleanField(verbose_name=_("show time on website"), default=False)
    show_website_contact_email = models.BooleanField(
        verbose_name=_("show contact email on website"), default=False
    )
    show_website_registration = models.BooleanField(
        verbose_name=_("show registration link on website"), default=False
    )

    objects = GroupQuerySet.as_manager()

    def __str__(self):
        """String representation"""
        return self.name

    def delete(self, *args, **kwargs):
        if self.is_youth_leader_group:
            raise YouthLeaderGroupProtected(self)
        return super().delete(*args, **kwargs)

    class Meta:
        verbose_name = _("group")
        verbose_name_plural = _("groups")

    @property
    def is_youth_leader_group(self):
        """Whether this is the group named by ``settings.YOUTH_LEADER_GROUP``."""
        return self.name == settings.YOUTH_LEADER_GROUP

    def clean(self):
        super().clean()
        # Renaming the youth leader group would silently empty every leader
        # picker and drop its protection, so its name is fixed. Use the
        # ``youth_leader_group`` setting to pick a different group instead.
        stored = None
        if self.pk is not None:
            stored = Group.objects.filter(pk=self.pk).values_list("name", flat=True).first()
        if stored == settings.YOUTH_LEADER_GROUP and self.name != stored:
            raise ValidationError(
                {"name": _("The youth leader group %(name)s cannot be renamed.") % {"name": stored}}
            )
        # ``Group.name`` isn't unique, so nothing else stops a second group
        # from taking the protected name and becoming youth leaders too.
        if (
            self.name == settings.YOUTH_LEADER_GROUP
            and stored != self.name
            and Group.objects.filter(name=self.name).exclude(pk=self.pk).exists()
        ):
            raise ValidationError(
                {
                    "name": _("The name %(name)s is reserved for the youth leader group.")
                    % {"name": self.name}
                }
            )

    @property
    def sorted_members(self):
        """Returns the members of this group sorted by their last name."""
        return self.member_set.all().order_by("lastname")

    def has_time_info(self):
        # return if the group has all relevant time slot information filled
        return self.weekday and self.start_time and self.end_time

    def get_time_info(self):
        if self.has_time_info():
            return settings.GROUP_TIME_AVAILABLE_TEXT.format(
                weekday=WEEKDAYS[self.weekday][1],
                start_time=self.start_time.strftime("%H:%M"),
                end_time=self.end_time.strftime("%H:%M"),
            )
        else:
            return ""

    def get_weekday_display_info(self):
        if self.weekday is not None:
            # str() forces the gettext_lazy proxy to a real string; pydantic
            # (used by the public API schema) rejects the bare proxy → HTTP 500.
            return str(WEEKDAYS[self.weekday][1])
        return ""

    def get_time_slot_info(self):
        if self.start_time and self.end_time:
            return "{} – {}".format(
                self.start_time.strftime("%H:%M"),
                self.end_time.strftime("%H:%M"),
            )
        return ""

    def has_age_info(self):
        return self.year_from and self.year_to

    def has_registration_password(self):
        # Through the reverse manager, so a prefetched list answers from cache.
        return self.registrationpassword_set.exists()

    def get_age_info(self):
        if self.has_age_info():
            return _("years %(from)s to %(to)s") % {"from": self.year_from, "to": self.year_to}
        return ""

    def get_invitation_text_template(self):
        """The text template used to invite waiters to this group. This contains
        placeholders for the name of the waiter and personalized links."""
        group_link = ""
        if self.show_website:
            # With [startpage] redirect_url set, the public group pages aren't
            # routed at all; the invitation then simply goes without the link.
            try:
                url = reverse("startpage:gruppe_detail", args=[self.name])
            except NoReverseMatch:
                pass
            else:
                group_link = "({url}) ".format(url=prepend_base_url(url))
        if self.has_time_info():
            group_time = self.get_time_info()
        else:
            group_time = settings.GROUP_TIME_UNAVAILABLE_TEXT.format(
                contact_email=self.contact_email or ""
            )
        if self.has_age_info():
            group_age = self.get_age_info()
        else:
            group_age = _("no information available")

        return settings.INVITE_TEXT.format(
            group_time=group_time,
            group_name=self.name,
            group_age=group_age,
            group_link=group_link,
            contact_email=self.contact_email or "",
        )
