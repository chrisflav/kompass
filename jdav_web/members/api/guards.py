"""The guards of the members endpoints, and the permission flags read off them.

Each ``guard_*`` raises what its endpoint answers before it changes anything
(403, 404, or 422 for the object's stage). The endpoint calls it, and the
``*_permissions`` functions ask it through :func:`contrib.api.flags.allowed`,
so the flags cannot drift from the endpoints. See :mod:`contrib.api.flags`.
"""

from contrib.api.flags import allowed
from contrib.api.flags import history_flag
from contrib.api.flags import ObjectPermissions
from contrib.api.perms import authorize
from contrib.api.perms import Forbidden
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _
from logindata.rights import login_refusal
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
    ``unconfirm``, ``invite_as_user`` and ``request_password_reset`` are for
    confirmed members; ``confirm`` (and ``force-confirm``) and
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
    confirm: bool = False
    demote_to_waiter: bool = False


class MemberRowPermissions(Schema):
    """``view``: the member's detail opens; the list also names members one may only list."""

    view: bool = False


def _refuse_login(request, member):
    refusal = login_refusal(request.user, member)
    if refusal:
        raise Forbidden(refusal)


# --- groups ---------------------------------------------------------------


def guard_view_group(request):
    authorize(request, "members.view_group")


def guard_change_group(request):
    authorize(request, "members.change_group")


def guard_delete_group(request):
    authorize(request, "members.delete_group")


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


def guard_view_klettertreff(request):
    authorize(request, "members.view_klettertreff")


def guard_change_klettertreff(request):
    authorize(request, "members.change_klettertreff")


def guard_delete_klettertreff(request):
    authorize(request, "members.delete_klettertreff")


def klettertreff_permissions(request, klettertreff):
    return {
        "change": allowed(guard_change_klettertreff, request),
        "delete": allowed(guard_delete_klettertreff, request),
    }


# --- note lists -------------------------------------------------------------


def guard_view_note_lists(request):
    authorize(request, "members.view_membernotelist")


def guard_change_note_list(request):
    authorize(request, "members.change_membernotelist")


def guard_delete_note_list(request):
    authorize(request, "members.delete_membernotelist")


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


def guard_view_training(request, training):
    authorize(request, "members.view_obj_membertraining", training.member)


def guard_change_training(request, training):
    authorize(request, "members.change_obj_membertraining", training.member)


def guard_delete_training(request, training):
    authorize(request, "members.delete_obj_membertraining", training.member)


def training_permissions(request, training):
    return {
        "view": allowed(guard_view_training, request, training),
        "change": allowed(guard_change_training, request, training),
        "delete": allowed(guard_delete_training, request, training),
    }


# --- waiting list -----------------------------------------------------------


def guard_change_waiter(request, waiter):
    authorize(request, "members.change_obj_memberwaitinglist", waiter)


def guard_delete_waiter(request, waiter):
    authorize(request, "members.delete_obj_memberwaitinglist", waiter)


def guard_invite_waiter(request):
    authorize(request, "members.change_global_memberwaitinglist")


def guard_promote_waiter(request, waiter):
    """Inviting, and deleting the entry, which promoting replaces by the registration."""
    guard_invite_waiter(request)
    guard_delete_waiter(request, waiter)


def waiter_permissions(request, waiter):
    return {
        "change": allowed(guard_change_waiter, request, waiter),
        "delete": allowed(guard_delete_waiter, request, waiter),
        "invite": allowed(guard_invite_waiter, request),
        "promote": allowed(guard_promote_waiter, request, waiter),
    }


# --- excursions -------------------------------------------------------------


def guard_change_excursion(request, excursion):
    authorize(request, "members.change_obj_freizeit", excursion)


def guard_delete_excursion(request, excursion):
    authorize(request, "members.delete_obj_freizeit", excursion)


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


def guard_change_member(request, member):
    authorize(request, "members.change_obj_member", member)


def guard_delete_member(request, member):
    authorize(request, "members.delete_obj_member", member)
    # Deleting the record strips its account of the member rights that protect
    # it from a takeover, so it is a takeover check itself.
    _refuse_login(request, member)


def guard_invite_as_user(request, member):
    """The global permission, viewing the member, and the takeover check.

    The admin offered the action only on members the caller can open. A
    member who already has an account gets a password reset instead.
    """
    authorize(request, "members.may_invite_as_user")
    authorize(request, "members.view_obj_member", member)
    _refuse_login(request, member)
    if member.user_id:
        raise ValidationError(_("Member has no internal email address or is already registered."))


def guard_request_password_reset(request, member):
    """Like :func:`guard_invite_as_user`, for a member who has an account.

    The mail goes to the account's owner, but whoever controls the member's
    addresses could have redirected it, so this is a takeover check.
    """
    authorize(request, "members.may_invite_as_user")
    authorize(request, "members.view_obj_member", member)
    if not member.user_id:
        raise ValidationError(_("Member has no linked account or no internal email address."))
    _refuse_login(request, member)


def guard_change_registration(request, registration):
    authorize(request, "members.change_obj_memberunconfirmedproxy", registration)


def guard_delete_registration(request, registration):
    """Deleting a registration is a takeover check, like :func:`guard_delete_member`.

    An unconfirmed record can still carry a linked account and member rights
    (a confirmed member can be unconfirmed).
    """
    authorize(request, "members.delete_obj_memberunconfirmedproxy", registration)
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
        "view": getattr(member, "_viewable", True)
        or request.user.has_perm("members.view_global_member")
    }


# --- capabilities -----------------------------------------------------------
#
# The guards of the create and list endpoints that are gated globally, for
# ``GET /members/me``'s ``capabilities``.


def guard_create_member(request):
    authorize(request, "members.add_global_member")


def guard_create_group(request):
    authorize(request, "members.add_group")


def guard_create_excursion(request):
    authorize(request, "members.add_global_freizeit")


def guard_create_training(request):
    authorize(request, "members.add_global_membertraining")


def guard_create_klettertreff(request):
    authorize(request, "members.add_klettertreff")


def guard_create_note_list(request):
    authorize(request, "members.add_membernotelist")


def guard_view_activity_categories(request):
    authorize(request, "members.view_activitycategory")


def guard_view_training_categories(request):
    authorize(request, "members.view_trainingcategory")
