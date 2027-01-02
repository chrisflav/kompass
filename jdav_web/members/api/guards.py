"""The guards of the members endpoints, and the permission flags read off them.

Each ``guard_*`` raises what its endpoint answers before it changes anything
(403, 404, or 422 for the object's stage). The endpoint calls it, and the
``*_permissions`` functions ask it through :func:`contrib.api.flags.allowed`,
so the flags cannot drift from the endpoints. See :mod:`contrib.api.flags`.
"""

from functools import reduce
from operator import or_

from access import escalation
from access.models import RoleAssignment
from access.policy import can_all
from access.policy import grants_of
from access.policy import q
from contrib.api.flags import allowed
from contrib.api.flags import history_flag
from contrib.api.flags import ObjectPermissions
from contrib.api.perms import authorize
from contrib.api.perms import Forbidden
from contrib.api.perms import requires
from contrib.api.perms import requires_on
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils.translation import gettext_lazy as _
from logindata.rights import login_refusal
from members.models import Group
from members.models import PermissionGroup
from ninja import Schema

from .documents import authorize_list_members
from .documents import guard_ljp_documents
from .documents import guard_ljp_proofs


class GroupPermissions(ObjectPermissions):
    """``view``: the detail opens. The list also names the groups one leads."""

    view: bool = False


class KlettertreffPermissions(ObjectPermissions):
    pass


class NoteListPermissions(ObjectPermissions):
    """``summary``: the summary PDF, which needs every member on the list in view."""

    summary: bool = False


class NoteListRowPermissions(ObjectPermissions):
    """Without ``summary``, which would read the members of every list."""


class TrainingPermissions(ObjectPermissions):
    view: bool = False


class WaiterPermissions(ObjectPermissions):
    """``invite``: invite to a group, and ask for a wait or an e-mail confirmation.
    ``promote``: turn the entry directly into an unconfirmed registration."""

    invite: bool = False
    promote: bool = False


class InvitationPermissions(Schema):
    """``change``: edit the invitation's note."""

    change: bool = False


class ExcursionPermissions(ObjectPermissions):
    """``documents``: the crisis intervention list, the notes list and the
    seminar documents, which need every participant in view. ``ljp_documents``:
    those that also need an LJP proposal, and ``ljp_proofs`` the LJP proofs,
    which need the statement too. ``create_statement``: start the excursion's
    statement."""

    documents: bool = False
    ljp_documents: bool = False
    ljp_proofs: bool = False
    create_statement: bool = False
    view_history: bool = False


class MemberPermissions(ObjectPermissions):
    """The actions on a member or, while it is unconfirmed, a registration.

    ``change`` and ``delete`` are for the member endpoints or for the
    registration endpoints, whichever ``confirmed`` says. ``request_echo``,
    ``unconfirm``, ``invite_as_user``, ``request_password_reset`` and
    ``confirm_dav_membership`` (and taking it back; never on one's own
    membership) are for confirmed members; ``confirm`` (and ``force-confirm``) and
    ``demote_to_waiter`` for registrations. Whether the record holds what the
    action needs (a birth date for the echo, an internal e-mail address for
    an invitation) is not part of the flags; the endpoint still says so.
    """

    request_echo: bool = False
    view_history: bool = False
    unconfirm: bool = False
    invite_as_user: bool = False
    request_password_reset: bool = False
    request_registration_form: bool = False
    confirm_dav_membership: bool = False
    confirm: bool = False
    demote_to_waiter: bool = False


class MemberRowPermissions(Schema):
    """``view``: the member's detail opens; the list also names members one may only list.
    ``change``: the member may be changed, which the list's actions on a selection
    (echo, taking back the confirmation) need for each member."""

    view: bool = False
    change: bool = False


def _refuse_login(request, member):
    refusal = login_refusal(request.user, member)
    if refusal:
        raise Forbidden(refusal)


# --- groups ---------------------------------------------------------------


guard_view_group = requires("groups.view")
guard_change_group = requires("groups.manage")
guard_delete_group = requires("groups.manage")


def visible_groups(user, queryset):
    """The groups in ``queryset`` that ``user`` may see and pick.

    The scope of ``GET /groups``, which the SPA's group pickers are built
    from: ``groups.list``, every group at scope ``all``, the groups the
    caller leads at ``led_groups`` (which the base role grants).
    """
    return queryset.filter(q(user, "groups.list", Group))


def listable_groups(user, queryset):
    """The groups in ``queryset`` whose members ``user`` may list.

    The groups a message may be addressed to. Holders of ``members.list`` or
    ``groups.view`` at scope ``all`` reach every group; everyone else the
    groups they may list (the ones they lead) and the groups a
    ``members.list`` grant names (``groups(…)``, from the member access
    lists), whose members :func:`contrib.permissions.scope_queryset` lists.
    """
    grants = grants_of(user)
    if grants.can_all("members.list") or grants.can_all("groups.view"):
        return queryset
    named = grants.named_groups("members.list")
    return queryset.filter(grants.q("groups.list", Group) | Q(pk__in=sorted(named)))


def check_group_choices(request, field, requested, current=(), scope=visible_groups):
    """Refuse group ids in ``field`` that the caller may not pick (422).

    A group is a valid choice if ``scope`` (:func:`visible_groups` unless
    given) reaches it. Groups in ``current``, those already set on the saved
    record, stay valid, so editing a record that someone with a wider scope
    prepared does not fail on groups the caller did not add. Unknown ids are
    refused the same way.
    """
    requested = set(requested) - set(current)
    if not requested:
        return
    reachable = scope(request.user, Group.objects.filter(pk__in=requested))
    refused = requested - set(reachable.values_list("pk", flat=True))
    if refused:
        raise ValidationError(
            {
                field: [
                    _("You may not select these groups: %(ids)s")
                    % {"ids": ", ".join(str(pk) for pk in sorted(refused))}
                ]
            }
        )


def _outlasting(assignment, until):
    end = assignment.valid_to
    return _("%(group)s: “%(role)s” %(end)s, yours until %(until)s") % {
        "group": assignment.group.name,
        "role": assignment.role.name,
        "end": _("until %(date)s") % {"date": end.strftime("%d.%m.%Y")}
        if end
        else _("without end"),
        "until": until.strftime("%d.%m.%Y"),
    }


def check_rights_groups(request, field, requested, current=()):
    """Refuse adding members to groups that roles are assigned to (422).

    The members of a group hold every role assigned to it: the roles the
    import made from the group's access list
    (:class:`members.models.PermissionGroup`), and those assigned to it in the
    role editor. So adding a member to a group holding a role with any grant,
    or whose access list names anyone, is reserved to who may assign roles
    (``roles.manage``), and only if the
    caller covers every grant of those roles
    (:func:`access.escalation.group_grants`), as assigning them takes
    (section 2.7), for as long as the group holds them: membership has no
    end, so an assignment to the group must end no later than the caller's
    cover (:func:`access.escalation.outlasting`), as a new one must. Groups in ``current``, those the member already belongs
    to, stay valid, and leaving a group needs nothing more.
    """
    requested = set(requested) - set(current)
    if not requested:
        return
    grants = grants_of(request.user)
    if grants.can_all("roles.manage"):
        missing = escalation.uncovered(grants, escalation.group_grants(requested))
        if missing:
            raise ValidationError({field: [escalation.not_held(missing)]})
        assignments = RoleAssignment.objects.filter(
            escalation.not_ended(), group__in=requested, role__grants__isnull=False
        ).distinct()
        outlasting = escalation.outlasting(
            request.user, assignments.select_related("group", "role").order_by("group__name", "pk")
        )
        if outlasting:
            raise ValidationError(
                {
                    field: [
                        _(
                            "You hold the rights of these roles for a shorter time than the "
                            "groups hold them: %(roles)s"
                        )
                        % {"roles": ", ".join(_outlasting(a, until) for a, until in outlasting)}
                    ]
                }
            )
        return
    # An access list naming single members grants no role any more (D4), but
    # is refused as well: it is what the list says it grants.
    listing = reduce(
        or_,
        (
            Q(**{"permissions__{}__isnull".format(f.name): False})
            for f in PermissionGroup._meta.many_to_many
        ),
    )
    refused = set(
        RoleAssignment.objects.filter(
            escalation.not_ended(), group__in=requested, role__grants__isnull=False
        ).values_list("group_id", flat=True)
    )
    refused |= set(Group.objects.filter(listing, pk__in=requested).values_list("pk", flat=True))
    if refused:
        raise ValidationError(
            {
                field: [
                    _(
                        "Only who may assign roles may add members to these groups, "
                        "which hold roles that grant rights: %(ids)s"
                    )
                    % {"ids": ", ".join(str(pk) for pk in sorted(set(refused)))}
                ]
            }
        )


def group_permissions(request, group):
    return {
        "view": allowed(guard_view_group, request),
        "change": allowed(guard_change_group, request),
        # ``Group.delete`` refuses the youth leader group (409) by the same
        # ``is_youth_leader_group``; the model refuses it, not the guard, so that
        # a queryset delete is refused too. ``test_groups`` covers both groups.
        "delete": allowed(guard_delete_group, request) and not group.is_youth_leader_group,
    }


# --- Klettertreff -----------------------------------------------------------


guard_view_klettertreff = requires("klettertreff.view")
guard_change_klettertreff = requires("klettertreff.manage")
guard_delete_klettertreff = requires("klettertreff.manage")


def klettertreff_permissions(request, klettertreff):
    return {
        "change": allowed(guard_change_klettertreff, request),
        "delete": allowed(guard_delete_klettertreff, request),
    }


# --- note lists -------------------------------------------------------------


guard_view_note_lists = requires("notelists.view")
guard_change_note_list = requires("notelists.manage")
guard_delete_note_list = requires("notelists.manage")


def note_list_permissions(request, notelist):
    return {
        "change": allowed(guard_change_note_list, request),
        "delete": allowed(guard_delete_note_list, request),
        "summary": allowed(authorize_list_members, request, notelist),
    }


def note_list_row_permissions(request, notelist):
    return {
        "change": allowed(guard_change_note_list, request),
        "delete": allowed(guard_delete_note_list, request),
    }


# --- trainings --------------------------------------------------------------
#
# ``MemberTraining``'s rules are evaluated against the owning member (the model
# was an admin inline on the member).


guard_view_training = requires_on("trainings.view", "member")
guard_change_training = requires_on("trainings.edit", "member")
guard_delete_training = requires_on("trainings.delete", "member")


def training_permissions(request, training):
    return {
        "view": allowed(guard_view_training, request, training),
        "change": allowed(guard_change_training, request, training),
        "delete": allowed(guard_delete_training, request, training),
    }


# --- waiting list -----------------------------------------------------------


guard_change_waiter = requires_on("waitinglist.manage")
guard_delete_waiter = requires_on("waitinglist.manage")
guard_invite_waiter = requires("waitinglist.manage")


def guard_promote_waiter(request, waiter):
    """Inviting, and deleting the entry, which promoting replaces by the registration."""
    guard_invite_waiter(request)
    guard_delete_waiter(request, waiter)


guard_change_invitation = requires_on("waitinglist.manage")


def invitation_permissions(request, invitation):
    return {"change": allowed(guard_change_invitation, request, invitation)}


def waiter_permissions(request, waiter):
    return {
        "change": allowed(guard_change_waiter, request, waiter),
        "delete": allowed(guard_delete_waiter, request, waiter),
        "invite": allowed(guard_invite_waiter, request),
        "promote": allowed(guard_promote_waiter, request, waiter),
    }


# --- excursions -------------------------------------------------------------


guard_change_excursion = requires_on("excursions.edit")
guard_delete_excursion = requires_on("excursions.delete")


def excursion_permissions(request, excursion):
    from finance.api.guards import guard_create_statement

    documents = allowed(authorize_list_members, request, excursion)
    return {
        "view_history": history_flag(request, "members.freizeit", excursion),
        "change": allowed(guard_change_excursion, request, excursion),
        "delete": allowed(guard_delete_excursion, request, excursion),
        "documents": documents,
        "ljp_documents": documents and allowed(guard_ljp_documents, request, excursion),
        "ljp_proofs": documents and allowed(guard_ljp_proofs, request, excursion),
        "create_statement": allowed(guard_create_statement, request, excursion),
    }


# --- members and registrations ----------------------------------------------


guard_change_member = requires_on("members.edit")


def guard_delete_member(request, member):
    authorize(request, "members.delete", member)
    # Deleting the record strips its account of the member rights that protect
    # it from a takeover, so it is a takeover check itself.
    _refuse_login(request, member)


def guard_invite_as_user(request, member):
    """The global permission, viewing the member, and the takeover check.

    The admin offered the action only on members the caller can open. A
    member who already has an account gets a password reset instead.
    """
    authorize(request, "members.manage_logins")
    authorize(request, "members.view", member)
    _refuse_login(request, member)
    if member.user_id:
        raise ValidationError(_("Member has no internal email address or is already registered."))


def guard_request_password_reset(request, member):
    """Like :func:`guard_invite_as_user`, for a member who has an account.

    The mail goes to the account's owner, but whoever controls the member's
    addresses could have redirected it, so this is a takeover check.
    """
    authorize(request, "members.manage_logins")
    authorize(request, "members.view", member)
    if not member.user_id:
        raise ValidationError(_("Member has no linked account or no internal email address."))
    _refuse_login(request, member)


def guard_confirm_dav_membership(request, member=None):
    """Confirming a member's DAV membership number, and taking it back.

    The global ``members.confirm_dav_membership`` and viewing the member; not
    whoever may edit the member, as that includes the member themself. The
    **four-eyes rule**: nobody confirms (or unconfirms) their own membership,
    even with the permission, unless they are a superuser. Without ``member``
    (the capability of ``GET /members/me``), the permission alone.
    """
    authorize(request, "members.confirm_dav")
    if member is None:
        return
    authorize(request, "members.view", member)
    if is_own_dav_membership(request.user, member):
        raise Forbidden(_("Nobody may confirm their own DAV membership."))


def is_own_dav_membership(user, member):
    """The four-eyes rule of :func:`guard_confirm_dav_membership`; superusers are exempt."""
    return not user.is_superuser and member.user_id is not None and member.user_id == user.pk


guard_change_registration = requires_on("registrations.manage")


def guard_delete_registration(request, registration):
    """Deleting a registration is a takeover check, like :func:`guard_delete_member`.

    An unconfirmed record can still carry a linked account and member rights
    (a confirmed member can be unconfirmed).
    """
    authorize(request, "registrations.delete", registration)
    _refuse_login(request, registration)


def guard_demote_to_waiter(request, registration):
    """Demoting deletes the record, so it is the takeover check of a deletion."""
    guard_change_registration(request, registration)
    _refuse_login(request, registration)


def member_permissions(request, member):
    if member.confirmed:
        change = allowed(guard_change_member, request, member)
        return {
            "view_history": history_flag(request, "members.member", member),
            "change": change,
            "delete": allowed(guard_delete_member, request, member),
            "request_echo": change,
            "unconfirm": change,
            "request_registration_form": change,
            "confirm_dav_membership": allowed(guard_confirm_dav_membership, request, member),
            "invite_as_user": allowed(guard_invite_as_user, request, member),
            "request_password_reset": allowed(guard_request_password_reset, request, member),
        }
    change = allowed(guard_change_registration, request, member)
    return {
        "view_history": history_flag(request, "members.member", member),
        "change": change,
        "delete": allowed(guard_delete_registration, request, member),
        "confirm": change,
        "request_registration_form": change,
        "demote_to_waiter": allowed(guard_demote_to_waiter, request, member),
    }


def member_row_permissions(request, member):
    """Read off the list's ``_viewable``, the scope's answer to ``view_obj_member``.

    :func:`contrib.permissions.scope_queryset` leaves it out when the caller
    may view every member. Not ``allowed(authorize, ..., "view_obj_member")``: that is
    one permission query per row, and the scope already answered it in the
    list's own query. ``test_member_rows`` holds it against ``GET /members/{id}``.
    """
    return {
        "view": getattr(member, "_viewable", True) or can_all(request.user, "members.view"),
        # In memory: the list prefetches the groups ``members.edit`` is scoped by.
        "change": allowed(guard_change_member, request, member),
    }


# --- capabilities -----------------------------------------------------------
#
# The guards of the create and list endpoints that are gated globally, for
# ``GET /members/me``'s ``capabilities``.


guard_create_member = requires("members.create")
guard_create_group = requires("groups.manage")
guard_create_excursion = requires("excursions.create")
guard_create_training = requires("trainings.edit")
guard_create_klettertreff = requires("klettertreff.manage")
guard_create_note_list = requires("notelists.manage")
guard_view_activity_categories = requires("activity_categories.view")


def guard_view_training_categories(request):
    authorize(request, "training_categories.view")
