"""PUBLIC (unauthenticated) members API — the secret-key self-service flows.

Every endpoint here is the JSON counterpart of a view in the former ``members/views.py``
and is keyed by one of the secret tokens on the models (``echo_key``,
``upload_registration_form_key``, ``confirm_mail_key`` /
``confirm_alternative_mail_key``, ``wait_confirmation_key``, ``leave_key``
and the ``InvitationToGroup.key``). They carry no OAuth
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
from django.conf import settings
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils.translation import gettext_lazy as _
from members.models import confirm_mail_by_key
from members.models import EmergencyContact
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
from .public_schemas import EchoPasswordIn
from .public_schemas import EchoPrefillOut
from .public_schemas import EchoSubmitIn
from .public_schemas import EchoSuccessOut
from .public_schemas import EchoVerifyOut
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


def _echo_member(key, password):
    """The member behind an echo key, once the key and the password are checked.

    The password is the birth date and easy to guess, so every wrong one is
    counted against the key, and a locked key is refused even with the right one.
    """
    _refuse_blank_key(key)
    member = get_object_or_404(Member, echo_key=key)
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
    _refuse_blank_key(key)
    try:
        invitation = InvitationToGroup.objects.get(key=key)
    except InvitationToGroup.DoesNotExist:
        raise Http404("Invitation with given key does not exist.")
    if invitation.is_expired() or invitation.rejected:
        raise ValidationError(_("The invitation has expired."))
    return invitation


def _validate_registration_form(upload):
    """Enforce the ``Member.registration_form`` upload constraints."""
    accept_upload(upload, REGISTRATION_FORM_CONTENT_TYPES)
    limit = REGISTRATION_FORM_MAX_UPLOAD_SIZE_MB * 1024 * 1024
    if upload.size > limit:
        raise ValidationError(
            _("Please keep filesize under %(mb)s MiB.")
            % {"mb": REGISTRATION_FORM_MAX_UPLOAD_SIZE_MB}
        )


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


@router.get("/echo/{key}", auth=None, response=EchoVerifyOut, throttle=SECRET_KEY_THROTTLES)
def echo_verify(request, key: str):
    """Verify an echo key exists (the view's password-prompt step)."""
    _refuse_blank_key(key)
    get_object_or_404(Member, echo_key=key)
    return EchoVerifyOut(valid=True)


@router.post("/echo/{key}/prefill", auth=None, response=EchoPrefillOut, throttle=PASSWORD_THROTTLES)
def echo_prefill(request, key: str, payload: EchoPasswordIn):
    """Return the prefilled member edit form after the echo password check."""
    member = _echo_member(key, payload.password)
    return {
        "member": member,
        "emergency_contacts": member.emergencycontact_set.all(),
    }


@router.post("/echo/{key}", auth=None, response=EchoSuccessOut, throttle=PASSWORD_THROTTLES)
def echo_submit(request, key: str, payload: EchoSubmitIn):
    """Persist the echoed member data and emergency contacts."""
    member = _echo_member(key, payload.password)
    _require_emergency_contacts(payload.emergency_contacts)
    for field in _ECHO_FIELDS:
        setattr(member, field, getattr(payload, field))
    _clean_fields(member, _ECHO_FIELDS)
    # The echo key is intentionally not invalidated (the view keeps it too), so
    # the member can echo again if desired.
    member.echoed = True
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


@router.post("/register/verify", auth=None, response=RegisterVerifyOut, throttle=PASSWORD_THROTTLES)
def register_verify(request, payload: RegisterPasswordIn):
    """Verify a registration password and return the associated group."""
    try:
        pwd = RegistrationPassword.objects.get(password=payload.password)
    except RegistrationPassword.DoesNotExist:
        raise ValidationError(_("The entered password is wrong."))
    return {"group": pwd.group}


@router.post("/register", auth=None, response=RegistrationSuccessOut, throttle=PASSWORD_THROTTLES)
def register_submit(request, payload: RegisterSubmitIn):
    """Create a member from a password-gated public self-registration."""
    try:
        pwd = RegistrationPassword.objects.get(password=payload.password)
    except RegistrationPassword.DoesNotExist:
        raise ValidationError(_("The entered password is wrong."))
    _require_emergency_contacts(payload.emergency_contacts)
    member = _create_member_from_registration(payload, pwd.group, waiter=None)
    return RegistrationSuccessOut(
        name=member.prename,
        upload_registration_form_key=member.upload_registration_form_key,
    )


# --- invited registration -------------------------------------------------


@router.get(
    "/invited-registration/{key}",
    auth=None,
    response=InvitedRegisterPrefillOut,
    throttle=SECRET_KEY_THROTTLES,
)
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


@router.post(
    "/invited-registration/{key}",
    auth=None,
    response=RegistrationSuccessOut,
    throttle=SECRET_KEY_THROTTLES,
)
def invited_registration_submit(request, key: str, payload: InvitedRegisterSubmitIn):
    """Register an invited applicant into the invitation's group."""
    invitation = _valid_invitation(key)
    _require_emergency_contacts(payload.emergency_contacts)
    member = _create_member_from_registration(payload, invitation.group, waiter=invitation.waiter)
    return RegistrationSuccessOut(
        name=member.prename,
        upload_registration_form_key=member.upload_registration_form_key,
    )


# --- upload registration form ---------------------------------------------


@router.get(
    "/upload-registration-form/{key}",
    auth=None,
    response=UploadFormVerifyOut,
    throttle=SECRET_KEY_THROTTLES,
)
def upload_registration_form_verify(request, key: str):
    """Verify an upload key and report whether a form is already present."""
    _refuse_blank_key(key)
    member = get_object_or_404(Member.all_objects, upload_registration_form_key=key)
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
    _refuse_blank_key(key)
    member = get_object_or_404(Member.all_objects, upload_registration_form_key=key)
    ensure_media_dir()
    return render_tex(
        "Anmeldeformular_" + member.name,
        "members/registration_form.tex",
        {"member": member, "settings": settings},
    )


@router.post(
    "/upload-registration-form/{key}",
    auth=None,
    response=UploadFormSuccessOut,
    throttle=SECRET_KEY_THROTTLES,
)
def upload_registration_form_submit(request, key: str, registration_form: UploadedFile = File(...)):
    """Attach a registration form to the member identified by the upload key."""
    _refuse_blank_key(key)
    member = get_object_or_404(Member.all_objects, upload_registration_form_key=key)
    _validate_registration_form(registration_form)
    member.registration_form = registration_form
    member.save()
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


@router.post(
    "/waiting-list", auth=None, response=WaitingListRegisterOut, throttle=PUBLIC_FORM_THROTTLES
)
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


@router.post(
    "/confirm-waiting/{key}", auth=None, response=ConfirmWaitingOut, throttle=SECRET_KEY_THROTTLES
)
def confirm_waiting(request, key: str):
    """Confirm a waiting-list applicant's intent to keep waiting."""
    _refuse_blank_key(key)
    waiter = get_object_or_404(MemberWaitingList, wait_confirmation_key=key)
    status = waiter.confirm_waiting(key)
    if status == MemberWaitingList.WAITING_CONFIRMATION_SUCCESS:
        return ConfirmWaitingOut(prename=waiter.prename, already_confirmed=False)
    if status == MemberWaitingList.WAITING_CONFIRMED:
        return ConfirmWaitingOut(prename=waiter.prename, already_confirmed=True)
    # WAITING_CONFIRMATION_INVALID and WAITING_CONFIRMATION_EXPIRED share a value.
    raise ValidationError(_("The waiting confirmation link is invalid or has expired."))


# --- leave waiting list ---------------------------------------------------


@router.get(
    "/leave-waitinglist/{key}", auth=None, response=LeaveWaitingOut, throttle=SECRET_KEY_THROTTLES
)
def leave_waitinglist_verify(request, key: str):
    """Verify a leave key and return the applicant to be removed."""
    _refuse_blank_key(key)
    try:
        waiter = MemberWaitingList.objects.get(leave_key=key)
    except (MemberWaitingList.DoesNotExist, MemberWaitingList.MultipleObjectsReturned):
        raise Http404("Waiter with given leave key does not exist.")
    return {"name": waiter.name}


@router.post(
    "/leave-waitinglist/{key}", auth=None, response=LeaveWaitingOut, throttle=SECRET_KEY_THROTTLES
)
def leave_waitinglist_submit(request, key: str):
    """Remove the applicant identified by the leave key from the waiting list."""
    _refuse_blank_key(key)
    try:
        waiter = MemberWaitingList.objects.get(leave_key=key)
    except (MemberWaitingList.DoesNotExist, MemberWaitingList.MultipleObjectsReturned):
        raise Http404("Waiter with given leave key does not exist.")
    name = waiter.name
    waiter.unregister()
    return {"name": name}


# --- invitation reject ----------------------------------------------------


@router.get(
    "/reject-invitation/{key}",
    auth=None,
    response=InvitationDetailOut,
    throttle=SECRET_KEY_THROTTLES,
)
def reject_invitation_verify(request, key: str):
    """Verify an invitation reject key and return its details."""
    _refuse_blank_key(key)
    try:
        invitation = InvitationToGroup.objects.get(key=key)
    except InvitationToGroup.DoesNotExist:
        raise Http404("Invitation with given key does not exist.")
    if invitation.rejected or invitation.is_expired():
        raise ValidationError(_("The invitation is no longer valid."))
    group = invitation.group
    return {
        "groupname": group.name,
        "contact_email": str(group.contact_email) if group.contact_email else None,
        "confirmed": invitation.is_confirmed(),
        "timeinfo": group.get_time_info(),
    }


@router.post(
    "/reject-invitation/{key}",
    auth=None,
    response=RejectInvitationOut,
    throttle=SECRET_KEY_THROTTLES,
)
def reject_invitation_submit(request, key: str, payload: RejectInvitationIn):
    """Reject a group invitation, optionally leaving the waiting list too."""
    _refuse_blank_key(key)
    try:
        invitation = InvitationToGroup.objects.get(key=key)
    except InvitationToGroup.DoesNotExist:
        raise Http404("Invitation with given key does not exist.")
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


@router.get(
    "/confirm-invitation/{key}",
    auth=None,
    response=InvitationDetailOut,
    throttle=SECRET_KEY_THROTTLES,
)
def confirm_invitation_verify(request, key: str):
    """Verify an invitation confirm key and return its details."""
    _refuse_blank_key(key)
    try:
        invitation = InvitationToGroup.objects.get(key=key)
    except InvitationToGroup.DoesNotExist:
        raise Http404("Invitation with given key does not exist.")
    if invitation.rejected or invitation.is_expired():
        raise ValidationError(_("The invitation is no longer valid."))
    group = invitation.group
    return {
        "groupname": group.name,
        "contact_email": str(group.contact_email) if group.contact_email else None,
        "confirmed": invitation.is_confirmed(),
        "timeinfo": group.get_time_info(),
    }


@router.post(
    "/confirm-invitation/{key}",
    auth=None,
    response=ConfirmInvitationOut,
    throttle=SECRET_KEY_THROTTLES,
)
def confirm_invitation_submit(request, key: str):
    """Confirm attendance for a group invitation.

    Refuses exactly what the verify GET refuses. Confirming again is answered
    with success but sends no further mails.
    """
    _refuse_blank_key(key)
    try:
        invitation = InvitationToGroup.objects.get(key=key)
    except InvitationToGroup.DoesNotExist:
        raise Http404("Invitation with given key does not exist.")
    if invitation.rejected or invitation.is_expired():
        raise ValidationError(_("The invitation is no longer valid."))
    newly_confirmed = invitation.confirm()
    if not invitation.is_confirmed():
        # Rejected or expired between the check above and the update.
        raise ValidationError(_("The invitation is no longer valid."))
    return ConfirmInvitationOut(
        groupname=invitation.group.name, already_confirmed=not newly_confirmed
    )


# --- confirm mail ---------------------------------------------------------


@router.post(
    "/confirm-mail/{key}", auth=None, response=ConfirmMailOut, throttle=SECRET_KEY_THROTTLES
)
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
