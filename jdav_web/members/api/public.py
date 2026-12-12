"""PUBLIC (unauthenticated) members API — the secret-key self-service flows.

Every endpoint here is the JSON counterpart of a view in the former ``members/views.py``
and is keyed by one of the secret tokens on the models (``echo_key``,
``upload_registration_form_key``, ``confirm_mail_key`` /
``confirm_alternative_mail_key``, ``wait_confirmation_key``, ``leave_key``,
the ``InvitationToGroup.key`` and the ``ExcursionInvitation.key``). They carry no OAuth
requirement (``auth=None``) because the bearer of a valid secret is the
authorization — exactly as the corresponding views operate.

The logic, validation and guards mirror the views verbatim. Invalid tokens
resolve to ``404``; state guards that the views turn into an error page
(expired key, wrong password, invalid emergency contacts) are surfaced as
django ``ValidationError`` (rendered as ``422`` by the root API handler).
"""

import audit
from contrib.api.throttling import PASSWORD_THROTTLES
from contrib.api.throttling import PUBLIC_FORM_THROTTLES
from contrib.api.throttling import SECRET_KEY_THROTTLES
from contrib.media import ensure_media_dir
from contrib.uploads import accept_upload
from contrib.uploads import store_file
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils.translation import gettext_lazy as _
from members import dav
from members.models import confirm_mail_by_key
from members.models import EmergencyContact
from members.models import ExcursionInvitation
from members.models import InvitationToGroup
from members.models import is_blank_key
from members.models import Member
from members.models import MemberWaitingList
from members.models import RegistrationPassword
from members.pdf import render_tex
from ninja import File
from ninja import Router
from ninja.files import UploadedFile

from .choices import gender_choice_options
from .public_schemas import ConfirmInvitationOut
from .public_schemas import ConfirmMailOut
from .public_schemas import ConfirmWaitingOut
from .public_schemas import DavConfirmationOut
from .public_schemas import EchoMemberFields
from .public_schemas import EchoPasswordIn
from .public_schemas import EchoPrefillOut
from .public_schemas import EchoSubmitIn
from .public_schemas import EchoSuccessOut
from .public_schemas import EchoVerifyOut
from .public_schemas import ExcursionRegistrationIn
from .public_schemas import ExcursionRegistrationOut
from .public_schemas import InvitationDetailOut
from .public_schemas import InvitedRegisterPrefillOut
from .public_schemas import InvitedRegisterSubmitIn
from .public_schemas import LeaveWaitingOut
from .public_schemas import RegisterPasswordIn
from .public_schemas import RegisterSubmitIn
from .public_schemas import RegisterVerifyOut
from .public_schemas import RegistrationSuccessOut
from .public_schemas import RejectInvitationIn
from .public_schemas import RejectInvitationOut
from .public_schemas import UploadFormSuccessOut
from .public_schemas import UploadFormVerifyOut
from .public_schemas import WaitingListRegisterIn
from .public_schemas import WaitingListRegisterOut
from .schemas import EnumChoice

router = Router()


def public(method, path, response, throttle=SECRET_KEY_THROTTLES):
    """Declare a route the bearer of a key or password may call without logging in."""
    return getattr(router, method)(path, auth=None, response=response, throttle=throttle)


ECHO_LOCKED_MESSAGE = _(
    "A wrong password was entered too often, so this link is locked. Please ask for a new one."
)

# Mirrors the ``RestrictedFileField`` constraints on ``Member.registration_form``.
REGISTRATION_FORM_CONTENT_TYPES = ["application/pdf", "image/jpeg", "image/png", "image/gif"]
REGISTRATION_FORM_MAX_UPLOAD_SIZE_MB = 5

# The fields of ``EmergencyContactForm``.
EMERGENCY_CONTACT_FIELDS = ["prename", "lastname", "email", "phone_number"]

# The fields of ``MemberRegistrationForm``.
_REGISTER_FIELDS = [
    "prename",
    "lastname",
    "street",
    "plz",
    "town",
    "address_extra",
    "phone_number",
    "birth_date",
    "gender",
    "email",
    "alternative_email",
    "photos_may_be_taken",
]

# The fields of ``MemberRegistrationWaitingListForm``.
_WAITING_LIST_FIELDS = ["prename", "lastname", "birth_date", "gender", "email", "application_text"]

# Fields the echo edit form (``MemberForm``) writes back onto a member.
_ECHO_FIELDS = [
    "prename",
    "lastname",
    "gender",
    "street",
    "plz",
    "town",
    "address_extra",
    "phone_number",
    "dav_badge_no",
    "photos_may_be_taken",
]


def _refuse_blank_key(key):
    """Answer ``404`` for an empty or whitespace key before it is looked up."""
    if is_blank_key(key):
        raise Http404("No object matches the given key.")


def _by_key(source, **lookup):
    """The object of ``source`` behind the one key in ``lookup``, or ``404``."""
    _refuse_blank_key(*lookup.values())
    return get_object_or_404(source, **lookup)


def _invitation(key):
    """The invitation behind ``key``, or ``404``."""
    _refuse_blank_key(key)
    try:
        return InvitationToGroup.objects.get(key=key)
    except InvitationToGroup.DoesNotExist:
        raise Http404("Invitation with given key does not exist.")


def _open_invitation(key):
    """The invitation behind ``key`` while it can still be answered."""
    invitation = _invitation(key)
    if invitation.rejected or invitation.is_expired():
        raise ValidationError(_("The invitation is no longer valid."))
    return invitation


def _leaving_waiter(key):
    """The applicant behind a leave key, or ``404``."""
    _refuse_blank_key(key)
    try:
        return MemberWaitingList.objects.get(leave_key=key)
    except (MemberWaitingList.DoesNotExist, MemberWaitingList.MultipleObjectsReturned):
        raise Http404("Waiter with given leave key does not exist.")


def _registration_group(password):
    """The group a registration password admits to."""
    try:
        return RegistrationPassword.objects.get(password=password).group
    except RegistrationPassword.DoesNotExist:
        raise ValidationError(_("The entered password is wrong."))


def _registered(member):
    return RegistrationSuccessOut(
        name=member.prename, upload_registration_form_key=member.upload_registration_form_key
    )


def _echo_member(key, password):
    """The member behind an echo key, once the key and the password are checked.

    The password is the birth date and easy to guess, so every wrong one is
    counted against the key, and a locked key is refused even with the right one.
    """
    member = _by_key(Member, echo_key=key)
    if not member.may_echo(key):
        audit.event("member.echo_failed", obj=member, transactional=False, reason="expired")
        raise ValidationError(_("The echo key has expired."))
    if member.echo_locked:
        audit.event("member.echo_failed", obj=member, transactional=False, reason="locked")
        raise ValidationError(ECHO_LOCKED_MESSAGE)
    if password != member.echo_password:
        member.record_echo_password_failure()
        if member.echo_locked:
            raise ValidationError(ECHO_LOCKED_MESSAGE)
        raise ValidationError(_("The entered password is wrong."))
    return member


def _valid_invitation(key):
    """The invitation behind a key, refusing one that was rejected or has expired."""
    invitation = _invitation(key)
    if invitation.is_expired() or invitation.rejected:
        raise ValidationError(_("The invitation has expired."))
    return invitation


def _require_emergency_contacts(contacts):
    """Reproduce the formset's ``min_num=1``/``validate_min`` guard.

    Each contact gets the model's own field checks, as the formset's forms
    gave it: the address format and the lengths of the columns.
    """
    if len(contacts) < 1:
        raise ValidationError(_("At least one emergency contact is required."))
    for index, contact in enumerate(contacts):
        _clean_fields(
            EmergencyContact(**contact.model_dump()),
            EMERGENCY_CONTACT_FIELDS,
            prefix="emergency_contacts.{}.".format(index),
        )


def _clean_fields(instance, fields, prefix=""):
    """Run the model's own checks of ``fields``, as the model forms did.

    ``clean_fields`` checks what the columns declare: the length, the choices
    (the gender), the address format of an email field and that a field which
    may not be blank isn't. The other fields of the model are not the caller's
    to send, so they are left out. A field's errors are reported under its
    name, behind ``prefix`` for an item of a list.
    """
    exclude = [f.name for f in instance._meta.fields if f.name not in fields]
    try:
        instance.clean_fields(exclude=exclude)
    except ValidationError as error:
        raise ValidationError(
            {prefix + field: messages for field, messages in error.message_dict.items()}
        )


def _invitation_detail(invitation):
    group = invitation.group
    return {
        "groupname": group.name,
        "contact_email": str(group.contact_email) if group.contact_email else None,
        "confirmed": invitation.is_confirmed(),
        "timeinfo": group.get_time_info(),
    }


def _replace_emergency_contacts(member, contacts):
    """Replace the member's emergency contacts (mirrors the inline formset save)."""
    member.emergencycontact_set.all().delete()
    for contact in contacts:
        EmergencyContact.objects.create(
            member=member,
            prename=contact.prename,
            lastname=contact.lastname,
            email=contact.email,
            phone_number=contact.phone_number,
        )


def _create_member_from_registration(payload, group, waiter):
    """Create a member from a registration payload (mirrors ``register``'s save).

    ``form.save`` then ``formset.save`` then ``create_from_registration`` then
    ``send_upload_registration_form_link``. ``waiter`` is ``None`` for the
    password path and the invitation's applicant for the invited path.
    """
    member = Member(
        prename=payload.prename,
        lastname=payload.lastname,
        gender=payload.gender,
        email=payload.email,
        street=payload.street,
        plz=payload.plz,
        town=payload.town,
        address_extra=payload.address_extra,
        phone_number=payload.phone_number,
        birth_date=payload.birth_date,
        photos_may_be_taken=payload.photos_may_be_taken,
    )
    if payload.alternative_email is not None:
        member.alternative_email = payload.alternative_email
    _clean_fields(member, _REGISTER_FIELDS)
    member.save()
    _replace_emergency_contacts(member, payload.emergency_contacts)
    member.create_from_registration(waiter, group)
    member.send_upload_registration_form_link()
    return member


# --- echo -----------------------------------------------------------------


@public("get", "/echo/{key}", EchoVerifyOut)
def echo_verify(request, key: str):
    """Verify an echo key exists (the view's password-prompt step)."""
    _by_key(Member, echo_key=key)
    return EchoVerifyOut(valid=True)


@public("post", "/echo/{key}/prefill", EchoPrefillOut, PASSWORD_THROTTLES)
def echo_prefill(request, key: str, payload: EchoPasswordIn):
    """Return the prefilled member edit form after the echo password check."""
    member = _echo_member(key, payload.password)
    fields = {name: getattr(member, name) for name in EchoMemberFields.model_fields}
    fields["dav_badge_no"] = dav.prefilled(member.dav_badge_no)
    return {
        "member": fields,
        "emergency_contacts": member.emergencycontact_set.all(),
    }


@public("post", "/echo/{key}", EchoSuccessOut, PASSWORD_THROTTLES)
def echo_submit(request, key: str, payload: EchoSubmitIn):
    """Persist the echoed member data and emergency contacts."""
    member = _echo_member(key, payload.password)
    _require_emergency_contacts(payload.emergency_contacts)
    number = dav.clean_number(payload.dav_badge_no, member.dav_badge_no, member.dav_other_section)
    for field in _ECHO_FIELDS:
        setattr(member, field, getattr(payload, field))
    member.dav_badge_no = number
    _clean_fields(member, _ECHO_FIELDS)
    # The echo key is intentionally not invalidated (the view keeps it too), so
    # the member can echo again if desired.
    member.echoed = True
    with transaction.atomic():
        member.save()
        _replace_emergency_contacts(member, payload.emergency_contacts)
        audit.event("member.echo_answered", obj=member)
    if not member.registration_form:
        member.request_registration_form()
        return EchoSuccessOut(
            name=member.prename,
            needs_registration_form_upload=True,
            upload_registration_form_key=member.upload_registration_form_key,
        )
    return EchoSuccessOut(name=member.prename, needs_registration_form_upload=False)


# --- register (public self-registration) ----------------------------------


@public("post", "/register/verify", RegisterVerifyOut, PASSWORD_THROTTLES)
def register_verify(request, payload: RegisterPasswordIn):
    """Verify a registration password and return the associated group."""
    return {"group": _registration_group(payload.password)}


@public("post", "/register", RegistrationSuccessOut, PASSWORD_THROTTLES)
def register_submit(request, payload: RegisterSubmitIn):
    """Create a member from a password-gated public self-registration."""
    group = _registration_group(payload.password)
    _require_emergency_contacts(payload.emergency_contacts)
    return _registered(_create_member_from_registration(payload, group, waiter=None))


# --- invited registration -------------------------------------------------


@public("get", "/invited-registration/{key}", InvitedRegisterPrefillOut)
def invited_registration_prefill(request, key: str):
    """Return the group and applicant-prefilled form for an invitation key."""
    invitation = _valid_invitation(key)
    waiter = invitation.waiter
    return {
        "group": invitation.group,
        "member": {
            "prename": waiter.prename,
            "lastname": waiter.lastname,
            "gender": waiter.gender,
            "email": waiter.email,
            "street": "",
            "plz": "",
            "town": "",
            "address_extra": "",
            "phone_number": "",
            "birth_date": waiter.birth_date,
            "alternative_email": None,
            "photos_may_be_taken": False,
        },
    }


@public("post", "/invited-registration/{key}", RegistrationSuccessOut)
def invited_registration_submit(request, key: str, payload: InvitedRegisterSubmitIn):
    """Register an invited applicant into the invitation's group."""
    invitation = _valid_invitation(key)
    _require_emergency_contacts(payload.emergency_contacts)
    return _registered(
        _create_member_from_registration(payload, invitation.group, waiter=invitation.waiter)
    )


# --- upload registration form ---------------------------------------------


@public("get", "/upload-registration-form/{key}", UploadFormVerifyOut)
def upload_registration_form_verify(request, key: str):
    """Verify an upload key and report whether a form is already present."""
    member = _by_key(Member.all_objects, upload_registration_form_key=key)
    return {"name": member.prename, "has_registration_form": bool(member.registration_form)}


@router.get("/registration-form/{key}", auth=None, throttle=SECRET_KEY_THROTTLES)
def download_registration_form(request, key: str):
    """Serve the applicant's pre-filled registration form as a PDF.

    The JSON counterpart of the former ``members.views.download_registration_form``: the
    person downloads this LaTeX-rendered form, signs it and uploads the scan via
    ``/upload-registration-form/{key}``. Without it there is nothing to sign.

    Returns the generated ``HttpResponse`` verbatim (no ``response`` schema), as
    the authenticated document endpoints do.
    """
    member = _by_key(Member.all_objects, upload_registration_form_key=key)
    ensure_media_dir()
    return render_tex(
        "Anmeldeformular_" + member.name,
        "members/registration_form.tex",
        {"member": member, "settings": settings},
    )


@public("post", "/upload-registration-form/{key}", UploadFormSuccessOut)
def upload_registration_form_submit(request, key: str, registration_form: UploadedFile = File(...)):
    """Attach a registration form to the member identified by the upload key."""
    member = _by_key(Member.all_objects, upload_registration_form_key=key)
    accept_upload(
        registration_form, REGISTRATION_FORM_CONTENT_TYPES, REGISTRATION_FORM_MAX_UPLOAD_SIZE_MB
    )
    store_file(member, "registration_form", registration_form)
    member.validate_registration_form()
    return {"name": member.prename}


# --- choice enums -----------------------------------------------------------


@router.get("/enums", auth=None, response=dict[str, list[EnumChoice]])
def public_member_enums(request):
    """Gender choices for the public forms, mirroring the authenticated ``/enums``.

    The waiting-list, registration and echo forms are public, so the gender
    select needs this without a bearer token; it is model metadata, not data
    about anyone.
    """
    return gender_choice_options()


# --- waiting list registration --------------------------------------------


@public("post", "/waiting-list", WaitingListRegisterOut, PUBLIC_FORM_THROTTLES)
def register_waiting_list(request, payload: WaitingListRegisterIn):
    """Create a waiting-list applicant and request their mail confirmation."""
    waiter = MemberWaitingList(
        prename=payload.prename,
        lastname=payload.lastname,
        gender=payload.gender,
        email=payload.email,
        birth_date=payload.birth_date,
        application_text=payload.application_text,
    )
    _clean_fields(waiter, _WAITING_LIST_FIELDS)
    waiter.save()
    waiter.request_mail_confirmation()
    audit.event("waiter.registered", obj=waiter)
    return {"name": waiter.prename}


# --- confirm waiting ------------------------------------------------------


@public("post", "/confirm-waiting/{key}", ConfirmWaitingOut)
def confirm_waiting(request, key: str):
    """Confirm a waiting-list applicant's intent to keep waiting."""
    waiter = _by_key(MemberWaitingList, wait_confirmation_key=key)
    status = waiter.confirm_waiting(key)
    if status == MemberWaitingList.WAITING_CONFIRMATION_SUCCESS:
        return ConfirmWaitingOut(prename=waiter.prename, already_confirmed=False)
    if status == MemberWaitingList.WAITING_CONFIRMED:
        return ConfirmWaitingOut(prename=waiter.prename, already_confirmed=True)
    # WAITING_CONFIRMATION_INVALID and WAITING_CONFIRMATION_EXPIRED share a value.
    raise ValidationError(_("The waiting confirmation link is invalid or has expired."))


# --- leave waiting list ---------------------------------------------------


@public("get", "/leave-waitinglist/{key}", LeaveWaitingOut)
def leave_waitinglist_verify(request, key: str):
    """Verify a leave key and return the applicant to be removed."""
    return {"name": _leaving_waiter(key).name}


@public("post", "/leave-waitinglist/{key}", LeaveWaitingOut)
def leave_waitinglist_submit(request, key: str):
    """Remove the applicant identified by the leave key from the waiting list."""
    waiter = _leaving_waiter(key)
    name = waiter.name
    waiter.unregister()
    return {"name": name}


# --- invitation reject ----------------------------------------------------


@public("get", "/reject-invitation/{key}", InvitationDetailOut)
def reject_invitation_verify(request, key: str):
    """Verify an invitation reject key and return its details."""
    return _invitation_detail(_open_invitation(key))


@public("post", "/reject-invitation/{key}", RejectInvitationOut)
def reject_invitation_submit(request, key: str, payload: RejectInvitationIn):
    """Reject a group invitation, optionally leaving the waiting list too."""
    invitation = _invitation(key)
    groupname = invitation.group.name
    if payload.action == "reject":
        invitation.reject()
        return RejectInvitationOut(groupname=groupname, left_waitinglist=False)
    if payload.action == "leave":
        invitation.notify_left_waitinglist()
        invitation.waiter.unregister()
        return RejectInvitationOut(groupname=groupname, left_waitinglist=True)
    raise ValidationError(_("Unknown action."))


# --- invitation confirm ---------------------------------------------------


@public("get", "/confirm-invitation/{key}", InvitationDetailOut)
def confirm_invitation_verify(request, key: str):
    """Verify an invitation confirm key and return its details."""
    return _invitation_detail(_open_invitation(key))


@public("post", "/confirm-invitation/{key}", ConfirmInvitationOut)
def confirm_invitation_submit(request, key: str):
    """Confirm attendance for a group invitation.

    Refuses exactly what the verify GET refuses. Confirming again is answered
    with success but sends no further mails.
    """
    invitation = _open_invitation(key)
    newly_confirmed = invitation.confirm()
    if not invitation.is_confirmed():
        # Rejected or expired between the check above and the update.
        raise ValidationError(_("The invitation is no longer valid."))
    return ConfirmInvitationOut(
        groupname=invitation.group.name, already_confirmed=not newly_confirmed
    )


# --- confirm mail ---------------------------------------------------------


@public("post", "/confirm-mail/{key}", ConfirmMailOut)
def confirm_mail(request, key: str):
    """Confirm an email address via its confirmation key.

    Reuses ``confirm_mail_by_key``, which resolves the key against unconfirmed
    registrations, waiting-list applicants and emergency contacts.
    """
    res = confirm_mail_by_key(key)
    if not res:
        raise Http404("No pending confirmation matches the given key.")
    person, email = res
    return ConfirmMailOut(name=person.prename, email=email)


# --- confirm a DAV membership number --------------------------------------


def _dav_confirmation(member, already_confirmed):
    return DavConfirmationOut(
        name=member.name, dav_badge_no=member.dav_badge_no, already_confirmed=already_confirmed
    )


@public("get", "/dav-confirmation/{key}", DavConfirmationOut)
def dav_confirmation_verify(request, key: str):
    """The member and number the section's office is asked to confirm.

    The key is the random one in the link of the daily digest mailed to the
    section's office (``[section] dav_confirmation_mail``, see ``members.dav``); opening it
    changes nothing, so a mail scanner that follows links confirms nothing.
    """
    member = dav.confirmation_member(key)
    return _dav_confirmation(member, member.dav_badge_confirmed_date is not None)


@public("post", "/dav-confirmation/{key}", DavConfirmationOut)
def dav_confirmation_submit(request, key: str):
    """Confirm that the member's DAV membership number is one of the section's."""
    member = dav.confirmation_member(key)
    return _dav_confirmation(member, not dav.confirm(member))


# --- register for an excursion --------------------------------------------


def _excursion_invitation(key):
    """The invitation behind ``key`` while the excursion takes registrations.

    ``404`` for an unknown key, ``422`` when registration is closed or past
    its deadline: the key then works no more, whatever was answered before.
    """
    invitation = _by_key(
        ExcursionInvitation.objects.select_related(
            "member", "excursion", "excursion__registration_settings", "participant"
        ),
        key=key,
    )
    registration = getattr(invitation.excursion, "registration_settings", None)
    if registration is None or not registration.accepts_answers():
        raise ValidationError(_("Registration for this excursion is closed."))
    return invitation


def _excursion_registration(invitation):
    excursion = invitation.excursion
    registration = excursion.registration_settings
    return ExcursionRegistrationOut(
        prename=invitation.member.prename,
        excursion=excursion.name,
        place=excursion.place,
        begin=excursion.date,
        end=excursion.end,
        description=excursion.description,
        leaders=sorted(leader.name for leader in excursion.jugendleiter.all()),
        deadline=registration.effective_deadline(),
        question=registration.question,
        consent_text=registration.consent_text,
        full=registration.is_full(),
        status=invitation.status,
        answer=invitation.answer(),
        consent=invitation.consent_at is not None,
    )


@public("get", "/excursion-registration/{key}", ExcursionRegistrationOut)
def excursion_registration_verify(request, key: str):
    """The excursion a member is invited to, and what they answered so far.

    Opening the link changes nothing, so a mail scanner registers nobody.
    """
    return _excursion_registration(_excursion_invitation(key))


@public("post", "/excursion-registration/{key}", ExcursionRegistrationOut)
def excursion_registration_submit(request, key: str, payload: ExcursionRegistrationIn):
    """Register for the excursion, decline, or withdraw a registration.

    May be answered again until the deadline. Registering when the excursion
    is fully booked is refused with ``422``, and so is registering without
    ``consent`` when the excursion asks for it.
    """
    invitation = _excursion_invitation(key)
    invitation.respond(payload.attending, payload.answer, payload.consent)
    return _excursion_registration(invitation)
