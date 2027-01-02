"""Who may hand out or take over which Django rights.

Shared by the logindata admin API and the classic admin, so that
``logindata.change_logindatum`` and ``logindata.change_authgroup`` are never a
way to more rights than the caller already holds: not by granting a permission,
not by adding a rights group, and not by taking over an account that holds more.

Taking over an account means deciding who can sign in as it: setting its
password, resetting its second factors, sending it a login key, linking it to
a member record, changing the address its password mails go to, or renaming
it (with ``OIDC_LINK_EXISTING_BY_USERNAME`` on, an identity provider login
under the new name links to the account). For those, rights an account holds
through its member record count as well: the member access lists, and
leading groups or excursions. Changing an account at all needs covering the
grants of its roles (:func:`account_refusal`).
"""

from functools import reduce
from operator import or_

from access import escalation
from access.policy import Grants
from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.db.models import Q
from django.utils.translation import gettext_lazy as _
from members.models import Freizeit
from members.models import Group
from members.models import Member
from members.models import PermissionGroup
from members.models import PermissionMember

from . import two_factor
from .models import AuthGroup
from .models import SIGNUP_GROUP
from .models import TwoFactorRequirement

SUPERUSER_ACCOUNT = _("Only a superuser may change a superuser account.")
STRONGER_ACCOUNT = _("You cannot change an account that has rights you do not hold yourself.")
MEMBER_RIGHTS = _(
    "Only a superuser may do this for an account or member record that has rights through "
    "the member access lists or by leading groups or excursions."
)
MISSING_PERMISSIONS = _("You cannot grant permissions you do not hold yourself: %(permissions)s")
EXEMPT_OWN_ACCOUNT = _(
    "Only a superuser may exempt your own account from two-factor authentication."
)
EXEMPT_GROUP = _(
    "You cannot exempt this permission group from two-factor authentication: it or one of its "
    "members has rights you do not hold yourself."
)

MEMBER_ROLES = _(
    "Only who may assign roles may give an account to this member: the member or one of its "
    "groups holds roles that grant rights."
)
MEMBER_ROLES_NOT_HELD = _(
    "The member or one of its groups holds roles with rights you do not hold yourself: %(rights)s"
)
MEMBER_ROLES_OUTLAST = _(
    "You hold the rights of these roles of the member for a shorter time than it holds them: "
    "%(roles)s"
)
ACCOUNT_ROLES_NOT_HELD = _(
    "The account holds roles with rights you do not hold yourself: %(rights)s"
)
ACCOUNT_ROLES_OUTLAST = _(
    "You hold the rights of these roles of the account for a shorter time than it holds them: "
    "%(roles)s"
)

SIGNUP_GROUP_RENAME = _(
    "Every new account joins the permission group “%(name)s” at sign-up. You cannot rename a "
    "group to or from that name: the group has permissions you do not hold yourself: "
    "%(permissions)s"
)
SIGNUP_GROUP_DELETION = _(
    "Every new account joins the permission group “%(name)s” at sign-up, and without it no one "
    "can register. You cannot delete it: it has permissions you do not hold yourself: "
    "%(permissions)s"
)


def _codenames(permissions):
    return {
        "{}.{}".format(p.content_type.app_label, p.codename)
        for p in permissions.select_related("content_type")
    }


def missing_permissions(actor, permissions):
    """The codenames among ``permissions`` that ``actor`` does not hold, sorted."""
    if actor.is_superuser:
        return []
    return sorted(_codenames(permissions) - actor.get_all_permissions())


def account_refusal(actor, user, held=None, cache=None):
    """Why ``actor`` may not change ``user``'s account, or ``None`` if they may.

    The account's permissions are read from the database rather than through
    ``get_all_permissions``, which reports none for an inactive account: one
    that is reactivated after its password was set would otherwise be a way in.

    For anyone else's account, the actor must also cover the grants of the
    account's roles, for as long as it holds them, as assigning those roles
    takes (:func:`access.escalation.account_assignments`): those to the
    account, to its member and to the member's groups, for an inactive account
    too. What every account holds without an assignment (the base role for
    Kompass access, the relations role) the actor holds as well.

    ``held`` (``actor``'s ``Grants`` of today) and ``cache`` let a caller
    checking several accounts or roles of the same actor (such as
    :func:`group_exemption_refusal`) compute those once and reuse them, rather
    than have every check here recompute them (:func:`_uncovered_roles`).
    """
    if actor.is_superuser:
        return None
    if user.is_superuser:
        return SUPERUSER_ACCOUNT
    if user.is_staff and not actor.is_staff:
        return STRONGER_ACCOUNT
    permissions = Permission.objects.filter(Q(user=user) | Q(group__user=user)).distinct()
    if _codenames(permissions) - actor.get_all_permissions():
        return STRONGER_ACCOUNT
    if actor.pk == user.pk:
        return None
    return _uncovered_roles(
        actor,
        escalation.account_assignments(user),
        ACCOUNT_ROLES_NOT_HELD,
        ACCOUNT_ROLES_OUTLAST,
        held=held,
        cache=cache,
    )


_ACL_FIELDS = (
    "list_members",
    "view_members",
    "change_members",
    "delete_members",
    "list_groups",
    "view_groups",
    "change_groups",
    "delete_groups",
)
# An access list row with at least one entry in any of its lists.
_GRANTS_SOMETHING = reduce(or_, (Q(**{"{}__isnull".format(f): False}) for f in _ACL_FIELDS))


def member_has_rights(member):
    """Whether ``member``'s record grants access to other members' data.

    That is an access list of its own, one of a group it belongs to, or leading
    a group or an excursion -- the rights the rules predicates hand its account.
    A record not saved yet has none.
    """
    if member.pk is None:
        return False
    return (
        PermissionMember.objects.filter(_GRANTS_SOMETHING, member=member).exists()
        or PermissionGroup.objects.filter(_GRANTS_SOMETHING, group__in=member.group.all()).exists()
        or member.leited_groups.exists()
        or Freizeit.objects.filter(jugendleiter=member).exists()
    )


def _members_with_rights(members):
    """The subset of ``members`` that :func:`member_has_rights` holds for, in
    four queries regardless of how many members there are.

    For :func:`group_exemption_refusal`, which otherwise runs that check once
    per member of the group.
    """
    remaining = {member.pk for member in members if member.pk is not None}
    if not remaining:
        return set()
    found = set(
        PermissionMember.objects.filter(_GRANTS_SOMETHING, member_id__in=remaining).values_list(
            "member_id", flat=True
        )
    )
    remaining -= found
    if remaining:
        granting_groups = PermissionGroup.objects.filter(_GRANTS_SOMETHING).values("group_id")
        found |= set(
            Member.group.through.objects.filter(
                member_id__in=remaining, group_id__in=granting_groups
            ).values_list("member_id", flat=True)
        )
        remaining -= found
    if remaining:
        found |= set(
            Group.leiters.through.objects.filter(member_id__in=remaining).values_list(
                "member_id", flat=True
            )
        )
        remaining -= found
    if remaining:
        found |= set(
            Freizeit.jugendleiter.through.objects.filter(member_id__in=remaining).values_list(
                "member_id", flat=True
            )
        )
    return found


def role_refusal(actor, member):
    """Why ``actor`` may not give ``member`` an account, or ``None`` if they may.

    The account gets every role assigned to the member or to one of its
    groups (:func:`access.escalation.member_assignments`), so this is checked
    as assigning those roles is (``access.api.guards``): it takes
    ``roles.manage`` and covering each of their grants, for as long as the
    member holds them. Adding a member without an account to a group, and a
    public registration, which makes one, are not checked for the roles of
    the group: this is, once an account is linked or an invitation sent.
    """
    if actor.is_superuser or member.pk is None:
        return None
    assignments = escalation.member_assignments(member)
    if not assignments.exists():
        return None
    if not Grants.for_user(actor).can_all("roles.manage"):
        return MEMBER_ROLES
    return _uncovered_roles(actor, assignments, MEMBER_ROLES_NOT_HELD, MEMBER_ROLES_OUTLAST)


def _uncovered_roles(actor, assignments, not_held, outlast, held=None, cache=None):
    """``not_held`` naming the grants of ``assignments`` that ``actor`` does
    not cover, or ``outlast`` naming those it covers for a shorter time than
    they last (as ``access.api.guards`` checks assigning a role), or ``None``.

    ``held`` and ``cache`` are as in :func:`account_refusal`."""
    held = held if held is not None else Grants.for_user(actor)
    missing = escalation.uncovered(held, escalation.grants_of_roles(assignments.values("role_id")))
    if missing:
        return not_held % {"rights": escalation.not_held_rights(missing)}
    outlasting = escalation.outlasting(
        actor,
        assignments.select_related("role").order_by("role__name", "pk"),
        held=held,
        cache=cache,
    )
    if outlasting:
        roles = sorted({_outlasting(a.role, until) for a, until in outlasting})
        return outlast % {"roles": ", ".join(roles)}
    return None


def _outlasting(role, until):
    return _("“%(role)s”, yours until %(date)s") % {
        "role": role.name,
        "date": until.strftime("%d.%m.%Y"),
    }


def credential_refusal(actor, user, held=None, cache=None):
    """Why ``actor`` may not take over ``user``'s sign-in, or ``None`` if they may.

    The account's Django rights and the grants of its roles as for
    :func:`account_refusal`, and, for anyone else's account, any rights it has
    through its member record. Every change of how an account signs in comes
    here: its password, its second factors, a login key or password reset for
    its member, the addresses its member's mails go to, and its username
    (see the module docstring).

    ``held`` and ``cache`` are as in :func:`account_refusal`.
    """
    refusal = account_refusal(actor, user, held=held, cache=cache)
    if refusal or actor.is_superuser or actor.pk == user.pk:
        return refusal
    member = getattr(user, "member", None)
    if member is not None and member_has_rights(member):
        return MEMBER_RIGHTS
    return None


def login_refusal(actor, member):
    """Why ``actor`` may not decide who signs in as ``member``, or ``None``.

    That is the member's linked account or, for a member without one, the
    account an invitation would create -- which gets the member's rights,
    and the roles of the member and its groups (:func:`role_refusal`).
    """
    if member.user_id:
        return credential_refusal(actor, member.user)
    if not actor.is_superuser and member_has_rights(member):
        return MEMBER_RIGHTS
    return role_refusal(actor, member)


def login_key_member(key):
    """The member a login key is valid for, or ``None``.

    On top of :meth:`Member.for_login_key`, whoever sent the key must still be
    an active account that may decide who signs in as the member: the member may
    have gained rights since (access lists, leading groups or excursions), and
    that never touches the key.
    """
    member = Member.for_login_key(key)
    if member is None:
        return None
    issuer = User.objects.filter(pk=member.invite_as_user_key_issuer_id, is_active=True).first()
    if issuer is None or login_refusal(issuer, member):
        return None
    return member


# The addresses that member mails go to.
_EMAIL_FIELDS = ("email", "alternative_email")


def member_change_refusal(actor, member, changes):
    """Why ``actor`` may not apply ``changes`` to ``member``, or ``None`` if they may.

    ``changes`` maps field names to new values; ``user`` is a ``User`` or
    ``None``. Unlinking frees the record for an invitation, linking hands the
    account the member's rights and its login mails, and the primary ``email``
    is where those mails go. ``alternative_email`` gets the member's other
    mails, such as the echo link to the member's data.
    """
    if actor.is_superuser:
        return None
    if "user" in changes:
        user = changes["user"]
        if (user.pk if user else None) != member.user_id:
            refusal = login_refusal(actor, member)
            if refusal:
                return refusal
            if user is not None:
                refusal = credential_refusal(actor, user)
                if refusal:
                    return refusal
                # Without an account, ``login_refusal`` checked what the
                # member gives one; with one, it checked that account, which
                # may be the actor's own.
                if member.user_id:
                    if member_has_rights(member):
                        return MEMBER_RIGHTS
                    refusal = role_refusal(actor, member)
                    if refusal:
                        return refusal
    for field in _EMAIL_FIELDS:
        if field in changes and (changes[field] or None) != (getattr(member, field) or None):
            return login_refusal(actor, member)
    return None


def exemption_refusal(actor, user, held=None, cache=None):
    """Why ``actor`` may not exempt ``user`` from a second factor, or ``None`` if they may.

    Exempting an account weakens its login like resetting its factors does, so
    the same rule applies (:func:`credential_refusal`); and only a superuser
    exempts their own account. Making a second factor mandatory needs no more
    than being allowed to change the account.

    ``held`` and ``cache`` are as in :func:`account_refusal`.
    """
    if actor.is_superuser:
        return None
    if actor.pk == user.pk:
        return EXEMPT_OWN_ACCOUNT
    return credential_refusal(actor, user, held=held, cache=cache)


def group_exemption_refusal(actor, group):
    """Why ``actor`` may not exempt the members of ``group`` from a second factor, or ``None``.

    The group must hold no permission the actor lacks, and the actor must be
    allowed to exempt each of its members, which is what this checks -- the
    same as calling :func:`exemption_refusal` for every one of them, but in a
    number of queries that does not grow with the size of the group (a
    sign-up group can hold thousands of accounts): the caller's ``Grants``
    are loaded once, and what would be one query per member (its Django
    permissions, its roles, its member record's rights) is one query, or a
    handful, across all of them instead.
    """
    if actor.is_superuser:
        return None
    if missing_permissions(actor, group.permissions.all()):
        return EXEMPT_GROUP
    users = list(group.user_set.select_related("member").all())
    if any(user.pk == actor.pk for user in users):
        # exemption_refusal refuses the actor's own account outright
        # (EXEMPT_OWN_ACCOUNT), so the actor being a member refuses the group.
        return EXEMPT_GROUP
    if not users:
        return None
    if any(user.is_superuser for user in users):
        return EXEMPT_GROUP
    if not actor.is_staff and any(user.is_staff for user in users):
        return EXEMPT_GROUP
    held_permissions = _codenames(
        Permission.objects.filter(Q(user__in=users) | Q(group__user__in=users)).distinct()
    )
    if held_permissions - actor.get_all_permissions():
        return EXEMPT_GROUP
    held = Grants.for_user(actor)
    cache = {}
    assignments = escalation.account_assignments_for(users)
    missing = escalation.uncovered(held, escalation.grants_of_roles(assignments.values("role_id")))
    if missing:
        return EXEMPT_GROUP
    if escalation.outlasting(actor, assignments.select_related("role"), held=held, cache=cache):
        return EXEMPT_GROUP
    members = [user.member for user in users if getattr(user, "member", None) is not None]
    if _members_with_rights(members):
        return EXEMPT_GROUP
    return None


def requirement_change_refusal(actor, user, new=None, groups=None):
    """Why ``actor`` may not give ``user`` the own setting ``new`` and ``groups``, or ``None``.

    ``None`` for either keeps the account's current one. Only a change that may
    exempt the account is checked (:func:`exemption_refusal`): a weaker setting
    of its own, or a combination that leaves it without a requirement it has.
    """
    old = two_factor.own_requirement(user)
    new = new or old
    if groups is None:
        groups = user.groups.all()
    exempts = two_factor.mandatory_for(user) and not (
        two_factor.resolve(new, two_factor.group_requirements(groups)).mandatory
    )
    if two_factor.weakens(old, new) or exempts:
        return exemption_refusal(actor, user)
    return None


def group_requirement_change_refusal(actor, group, new):
    """Why ``actor`` may not give the permission group ``group`` the setting ``new``, or ``None``."""
    if new and two_factor.weakens(two_factor.group_requirement(group), new):
        return group_exemption_refusal(actor, group)
    return None


def is_signup_group(group):
    """Whether ``group`` is, as saved, the one :func:`initial_user_setup` finds.

    Asked of the database, which compares the name with the column's collation
    (on MariaDB regardless of case), as the lookup at sign-up does.
    """
    return AuthGroup.objects.filter(pk=group.pk, name=SIGNUP_GROUP).exists()


def _signup_group_refusal(actor, group, message):
    missing = missing_permissions(actor, group.permissions.all())
    if missing:
        return message % {"name": SIGNUP_GROUP, "permissions": ", ".join(missing)}
    return None


def signup_group_rename_refusal(actor, group):
    """Why ``actor`` may not make ``group`` the sign-up group or stop it being it, or ``None``.

    Every new account gets the sign-up group's permissions, so a rename to its
    name hands the group's permissions to everyone who registers, and a rename
    from it takes away the group registrations need. Either takes holding all
    the group's permissions. Whether a rename does either is for the caller to
    tell (:func:`is_signup_group` before and after saving).
    """
    return _signup_group_refusal(actor, group, SIGNUP_GROUP_RENAME)


def group_deletion_refusal(actor, group):
    """Why ``actor`` may not delete the permission group ``group``, or ``None``.

    Deleting a group that requires a second factor exempts its members as much
    as setting it to "inherit" does. Without the sign-up group every
    registration fails, so deleting it takes holding all its permissions.
    """
    if is_signup_group(group):
        refusal = _signup_group_refusal(actor, group, SIGNUP_GROUP_DELETION)
        if refusal:
            return refusal
    return group_requirement_change_refusal(actor, group, TwoFactorRequirement.INHERIT)
