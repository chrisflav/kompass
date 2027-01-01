"""Roles, their grants, and who holds them when.

A :class:`Role` is a named set of :class:`Grant` rows (capability + scope). A
:class:`RoleAssignment` gives a role to an account, to every member of a
member group, or to a member (whose account, if any, then holds it), for the
days from ``valid_from`` to ``valid_to``. Nothing reads these yet (phase 1).
"""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from . import capabilities
from .scopes import Scope

#: The ``origin`` of the base role, "Kompass": ``kompass.use``, held by every
#: account with Kompass access (``is_staff``) without an assignment, as long as
#: ``is_staff`` is what gives Kompass access (D2 makes it an assignment later).
BASE_ROLE = "kompass"
#: The ``origin`` of the role with the rights that come from the relations
#: (oneself, what one created, what one leads), held by every account without
#: an assignment: the rules granted them whether the account had Kompass
#: access or not, and the notifications still ask them for either.
RELATIONS_ROLE = "relations"


class Role(models.Model):
    name = models.CharField(verbose_name=_("Name"), max_length=100, unique=True)
    description = models.TextField(verbose_name=_("Description"), blank=True, default="")
    key = models.CharField(
        verbose_name=_("Key"),
        max_length=50,
        unique=True,
        null=True,
        blank=True,
        default=None,
        help_text=_(
            "The name the finance rules read the holders of this role under, "
            "e.g. 'kassenwart'. Empty for a role the rules don't route by."
        ),
    )
    oidc_groups = models.JSONField(
        verbose_name=_("OIDC groups"),
        default=list,
        blank=True,
        help_text=_("Groups of the identity provider whose members hold this role."),
    )
    assign_on_signup = models.BooleanField(
        verbose_name=_("Assign on sign-up"),
        default=False,
        help_text=_("Every new account gets this role. At most one role has it."),
    )
    #: What the import made this role from (``auth.group:3``, ``kompass``, …);
    #: empty for a role made in Kompass. A re-run replaces its own roles only.
    origin = models.CharField(verbose_name=_("Origin"), max_length=100, blank=True, default="")
    template = models.CharField(
        verbose_name=_("Template"),
        max_length=50,
        blank=True,
        default="",
        help_text=_("The built-in template this role was created from, if any."),
    )

    class Meta:
        verbose_name = _("Role")
        verbose_name_plural = _("Roles")
        # No codenames: these models are what replaces them.
        default_permissions = ()
        ordering = ["name"]

    def __str__(self):
        return self.name

    def clean(self):
        # Not a conditional unique constraint: MySQL has none.
        others = Role.objects.filter(assign_on_signup=True).exclude(pk=self.pk)
        if self.assign_on_signup and others.exists():
            raise ValidationError(
                {"assign_on_signup": _("Another role is already assigned on sign-up.")}
            )


class Grant(models.Model):
    """One capability of a role, with its scope (empty for a capability
    without scopes) and, for ``groups``, the groups it names."""

    role = models.ForeignKey(
        Role, verbose_name=_("Role"), on_delete=models.CASCADE, related_name="grants"
    )
    capability = models.CharField(verbose_name=_("Capability"), max_length=60)
    scope = models.CharField(
        verbose_name=_("Scope"), max_length=20, choices=Scope.choices, blank=True, default=""
    )
    groups = models.ManyToManyField(
        "members.Group", verbose_name=_("Groups"), blank=True, related_name="+"
    )

    class Meta:
        verbose_name = _("Grant")
        verbose_name_plural = _("Grants")
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["role", "capability", "scope"], name="access_grant_unique"
            ),
        ]

    def __str__(self):
        return f"{self.capability}@{self.scope}" if self.scope else self.capability

    def clean(self):
        try:
            capability = capabilities.get(self.capability)
        except KeyError:
            raise ValidationError({"capability": _("Unknown capability.")}) from None
        if not capability.scoped and self.scope:
            raise ValidationError({"scope": _("This capability takes no scope.")})
        if capability.scoped and self.scope not in capability.scopes:
            raise ValidationError({"scope": _("This capability can't be granted with this scope.")})


class RoleAssignmentQuerySet(models.QuerySet):
    def valid_at(self, day=None):
        """The assignments in force on ``day`` (today by default): from
        ``valid_from`` to ``valid_to``, both included."""
        day = timezone.localdate() if day is None else day
        return self.filter(valid_from__lte=day).filter(
            Q(valid_to__isnull=True) | Q(valid_to__gte=day)
        )


def cascade_subject(collector, field, sub_objs, using):
    """``CASCADE`` without setting the subject to NULL first.

    On a backend that can't defer constraint checks (MySQL, MariaDB), Django's
    ``CASCADE`` on a nullable foreign key first updates the column to NULL and
    only then deletes the rows, to break reference cycles. The intermediate
    row has no subject at all, which ``access_assignment_one_subject`` rejects,
    so deleting an account, a member group or a member that holds an
    assignment would fail. Collected as not nullable, the assignments are
    deleted before their subject instead, and the constraint can keep saying
    "exactly one subject" in the database rather than "at most one" with the
    rest left to ``clean()`` and every writer. No cycle leads back to an
    assignment, so there is nothing for the NULL to break.
    """
    collector.collect(
        sub_objs,
        source=field.remote_field.model,
        source_attr=field.name,
        nullable=False,
        fail_on_restricted=False,
    )


class RoleAssignment(models.Model):
    """A role held by exactly one subject: an account, every member of a
    member group, or a member (through their account; past members may have
    none, which keeps the history of the finance roles, D5)."""

    MANUAL, OIDC, MIGRATION = "manual", "oidc", "migration"
    SOURCES = [
        (MANUAL, _("manual")),
        (OIDC, _("OIDC")),
        (MIGRATION, _("migration")),
    ]

    role = models.ForeignKey(
        Role, verbose_name=_("Role"), on_delete=models.CASCADE, related_name="assignments"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("Account"),
        null=True,
        blank=True,
        on_delete=cascade_subject,
        related_name="access_assignments",
    )
    group = models.ForeignKey(
        "members.Group",
        verbose_name=_("Group"),
        null=True,
        blank=True,
        on_delete=cascade_subject,
        related_name="access_assignments",
    )
    member = models.ForeignKey(
        "members.Member",
        verbose_name=_("Member"),
        null=True,
        blank=True,
        on_delete=cascade_subject,
        related_name="access_assignments",
    )
    valid_from = models.DateField(verbose_name=_("Valid from"), default=timezone.localdate)
    valid_to = models.DateField(verbose_name=_("Valid to"), null=True, blank=True, default=None)
    source = models.CharField(
        verbose_name=_("Source"), max_length=20, choices=SOURCES, default=MANUAL
    )
    #: What the import made this assignment from (``auth.Group`` id, user id,
    #: ACL row), so that a re-run replaces exactly its own rows.
    origin = models.CharField(verbose_name=_("Origin"), max_length=100, blank=True, default="")
    comment = models.TextField(verbose_name=_("Comment"), blank=True, default="")

    objects = RoleAssignmentQuerySet.as_manager()

    class Meta:
        verbose_name = _("Role assignment")
        verbose_name_plural = _("Role assignments")
        default_permissions = ()
        ordering = ["role", "-valid_from"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(user__isnull=False, group__isnull=True, member__isnull=True)
                    | Q(user__isnull=True, group__isnull=False, member__isnull=True)
                    | Q(user__isnull=True, group__isnull=True, member__isnull=False)
                ),
                name="access_assignment_one_subject",
            ),
        ]

    def __str__(self):
        return f"{self.role}: {self.subject}"

    @property
    def subject(self):
        return self.user or self.group or self.member

    def clean(self):
        if self.valid_to is not None and self.valid_to < self.valid_from:
            raise ValidationError({"valid_to": _("The end must not be before the start.")})
