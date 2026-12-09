"""Mailer API routes.

Permission model:

* ``EmailAddress`` is a plain ``django.db.models.Model`` with the default Django
  permissions, so it is gated with the standard ``view/add/change/delete``
  codenames (no ``scope_queryset`` — there is no member/row scoping for it).
* ``Message`` and ``Attachment`` subclass ``contrib.models.CommonModel`` and use
  the custom object-level rules: list via ``scope_queryset`` (creator-scoped),
  detail/change/delete via ``get_authorized(... "mailer.<verb>_obj_message")`` and
  create via ``authorize(... "mailer.add_global_message")``.

Member recipients (``to_members``/``reply_to`` of a message, ``to_members`` of an
alias) are limited to the members the caller may list, as the admin's
``FilteredMemberFieldMixin`` limited the form choices; see
:func:`_check_member_choices`.

Attachment writes are authorized through their parent ``Message`` (matching the
admin, where attachments are edited inline in the message change view), so the
same ``change_obj_message`` predicate guards them.

``MailDeliveryState`` and ``DeliveryAttempt`` are plain models with the default
Django permissions. Their admin change lists opened with ``view`` or ``change``,
so do the lists here (:func:`authorize_any`). The admin's ``reactivate`` action
declared no ``allowed_permissions``, so it ran for anyone who could open the
list; it writes, so both now take ``change_maildeliverystate``. Deleting a delivery state needs
``delete_maildeliverystate``, as the admin's bulk delete did. Suspending an
address by hand was done in the admin's change form (``change_...``), or its add
form for an address without a record yet (``add_...`` as well). Delivery attempts
are an audit trail and stay read-only.
"""

import datetime

from contrib.api.perms import authorize
from contrib.api.perms import authorize_any
from contrib.api.perms import Forbidden
from contrib.api.perms import get_authorized
from contrib.api.perms import get_member
from contrib.permissions import scope_queryset
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from mailer.models import Attachment
from mailer.models import DeliveryAttempt
from mailer.models import EmailAddress
from mailer.models import forwarding_error
from mailer.models import MailDeliveryState
from mailer.models import Message
from members.models import Member
from ninja import File
from ninja import Router
from ninja.files import UploadedFile
from utils import file_size_validator

from .schemas import AttachmentOut
from .schemas import DeliveryAttemptPage
from .schemas import email_address_detail
from .schemas import EmailAddressBrief
from .schemas import EmailAddressIn
from .schemas import EmailAddressOut
from .schemas import MailDeliveryStateOut
from .schemas import message_detail
from .schemas import MessageBrief
from .schemas import MessageIn
from .schemas import MessageOut
from .schemas import MessageSubmitOut
from .schemas import ReactivateIn
from .schemas import ReactivateOut
from .schemas import SuspendIn

router = Router()


def _check_member_choices(request, payload, instance, fields):
    """Refuse member ids in ``fields`` that the caller may not choose.

    Reproduces the admin's ``FilteredMemberFieldMixin`` (members/admin.py): a
    member is a valid choice if the caller may list it (``scope_queryset``, so
    ``members.list_global_member`` allows everyone). Members already set on the
    saved ``instance`` stay valid, so editing a record that someone with a wider
    scope prepared does not fail on recipients the caller did not add.
    """
    errors = {}
    for field in fields:
        requested = set(getattr(payload, field))
        if instance.pk is not None:
            requested -= set(getattr(instance, field).values_list("pk", flat=True))
        if not requested:
            continue
        allowed = scope_queryset(
            request.user, Member.objects.filter(pk__in=requested), model=Member
        ).values_list("pk", flat=True)
        refused = requested - set(allowed)
        if refused:
            errors[field] = [
                _("You may not select these members: %(ids)s")
                % {"ids": ", ".join(str(pk) for pk in sorted(refused))}
            ]
    if errors:
        raise ValidationError(errors)


# --- email addresses (plain model, default Django perms) ------------------


@router.get("/email-addresses", response=list[EmailAddressBrief])
def list_email_addresses(request):
    """Forwarding aliases (plain ``mailer.view_emailaddress`` perm, no scoping)."""
    authorize(request, "mailer.view_emailaddress")
    return EmailAddress.objects.all().order_by("name")


@router.get("/email-addresses/{address_id}", response=EmailAddressOut)
def retrieve_email_address(request, address_id: int):
    """Full alias detail with the computed ``email``."""
    authorize(request, "mailer.view_emailaddress")
    return get_object_or_404(email_address_detail(), pk=address_id)


def _apply_email_address(request, address, payload):
    _check_member_choices(request, payload, address, ["to_members"])
    external_email = payload.external_email.strip()
    error = forwarding_error(external_email, payload.to_groups, payload.to_members)
    if error:
        raise ValidationError({"external_email": [error]} if external_email else error)
    address.name = payload.name
    address.external_email = external_email
    address.internal_only = payload.internal_only
    address.full_clean(exclude=["id"])
    address.save()
    address.to_members.set(payload.to_members)
    address.to_groups.set(payload.to_groups)
    address.allowed_senders.set(payload.allowed_senders)
    return address


@router.post("/email-addresses", response=EmailAddressOut)
def create_email_address(request, payload: EmailAddressIn):
    """Create a forwarding alias (``mailer.add_emailaddress``)."""
    authorize(request, "mailer.add_emailaddress")
    return _apply_email_address(request, EmailAddress(), payload)


@router.put("/email-addresses/{address_id}", response=EmailAddressOut)
def update_email_address(request, address_id: int, payload: EmailAddressIn):
    """Update a forwarding alias (``mailer.change_emailaddress``)."""
    authorize(request, "mailer.change_emailaddress")
    address = get_object_or_404(EmailAddress, pk=address_id)
    return _apply_email_address(request, address, payload)


@router.delete("/email-addresses/{address_id}", response={204: None})
def delete_email_address(request, address_id: int):
    """Delete a forwarding alias (``mailer.delete_emailaddress``)."""
    authorize(request, "mailer.delete_emailaddress")
    address = get_object_or_404(EmailAddress, pk=address_id)
    address.delete()
    return 204, None


# --- messages (CommonModel, custom object perms) --------------------------


@router.get("/messages", response=list[MessageBrief])
def list_messages(request, since: datetime.date | None = None):
    """Messages the user may list, creator-scoped by the shared permission filter.

    With ``since``, only messages created on or after that day are listed, plus
    every unsent draft regardless of its age, so no open draft drops out of
    view. Without it, every message is listed.
    """
    queryset = Message.objects.select_related("to_freizeit", "to_notelist").order_by("-id")
    if since is not None:
        start = timezone.make_aware(datetime.datetime.combine(since, datetime.time.min))
        queryset = queryset.filter(Q(sent=False) | Q(created_at__gte=start))
    return Message.prefetch_recipients(scope_queryset(request.user, queryset, model=Message))


@router.get("/messages/{message_id}", response=MessageOut)
def retrieve_message(request, message_id: int):
    """Full message detail, authorized per object."""
    return get_authorized(
        request, Message, message_id, "mailer.view_obj_message", queryset=message_detail()
    )


def _apply_message(request, message, payload):
    _check_member_choices(request, payload, message, ["to_members", "reply_to"])
    if not payload.to_groups and not payload.to_members and payload.to_freizeit is None:
        raise ValidationError(
            _("Either a group, a memberlist or at least one member is required as recipient")
        )
    message.subject = payload.subject
    message.content = payload.content
    message.to_freizeit_id = payload.to_freizeit
    message.save()
    message.to_groups.set(payload.to_groups)
    message.to_members.set(payload.to_members)
    message.reply_to.set(payload.reply_to)
    message.reply_to_email_address.set(payload.reply_to_email_address)
    return message


@router.post("/messages", response=MessageOut)
def create_message(request, payload: MessageIn):
    """Compose a message; ``created_by`` is bound to the authenticated member."""
    authorize(request, "mailer.add_global_message")
    message = Message(created_by=get_member(request))
    return _apply_message(request, message, payload)


@router.put("/messages/{message_id}", response=MessageOut)
def update_message(request, message_id: int, payload: MessageIn):
    """Update an unsent message, authorized per object."""
    message = get_authorized(request, Message, message_id, "mailer.change_obj_message")
    if message.sent:
        raise Forbidden(_("A sent message can no longer be edited."))
    return _apply_message(request, message, payload)


@router.delete("/messages/{message_id}", response={204: None})
def delete_message(request, message_id: int):
    """Delete a message, authorized per object."""
    message = get_authorized(request, Message, message_id, "mailer.delete_obj_message")
    message.delete()
    return 204, None


@router.post("/messages/{message_id}/submit", response=MessageSubmitOut)
def submit_message(request, message_id: int):
    """Send the message to its recipients (reproduces admin ``submit_message``).

    Requires the caller to be a member with an internal email address, then
    delegates to ``Message.submit`` — this actually dispatches the emails and
    deletes the attachments. The email/state logic is never reimplemented here.
    Its outcome is reported as ``result``, as the admin reported it in a message.
    """
    message = get_authorized(request, Message, message_id, "mailer.change_obj_message")
    sender = get_member(request)
    if not sender.has_internal_email():
        raise Forbidden(
            _("Your email address is not an internal email address and may not send messages.")
        )
    message.submit_result = message.submit(sender)
    return message


# --- attachments (authorized through their parent message) ----------------


@router.get("/messages/{message_id}/attachments", response=list[AttachmentOut])
def list_attachments(request, message_id: int):
    """List a message's attachments (gated on ``view_obj_message``)."""
    message = get_authorized(request, Message, message_id, "mailer.view_obj_message")
    return message.attachment_set.all()


@router.post("/messages/{message_id}/attachments", response=AttachmentOut)
def create_attachment(request, message_id: int, f: UploadedFile = File(...)):
    """Attach an uploaded file to an unsent message.

    Reproduces ``RestrictedFileField(max_upload_size=10)`` by reusing the shared
    ``file_size_validator`` (10 MiB cap).
    """
    message = get_authorized(request, Message, message_id, "mailer.change_obj_message")
    if message.sent:
        raise Forbidden(_("A sent message can no longer be edited."))
    file_size_validator(10)(f)
    return Attachment.objects.create(msg=message, f=f)


@router.delete("/attachments/{attachment_id}", response={204: None})
def delete_attachment(request, attachment_id: int):
    """Delete an attachment (authorized through its parent message)."""
    attachment = get_object_or_404(Attachment, pk=attachment_id)
    get_authorized(request, Message, attachment.msg_id, "mailer.change_obj_message")
    attachment.delete()
    return 204, None


# --- delivery health and audit trail (plain models, default Django perms) ---


@router.get("/delivery-states", response=list[MailDeliveryStateOut])
def list_delivery_states(request):
    """Forwarding targets with a delivery record, suspended ones first."""
    authorize_any(request, "mailer.view_maildeliverystate", "mailer.change_maildeliverystate")
    return MailDeliveryState.objects.order_by("-suspended", "email")


@router.post("/delivery-states/reactivate", response=ReactivateOut)
def reactivate_delivery_states(request, payload: ReactivateIn):
    """Put the selected addresses back into service (the admin's ``reactivate``).

    Clears the suspension and both bounce counters; the last bounce stays on
    record. Unknown ids are skipped, so ``count`` says how many were updated.
    It writes, so it takes ``change_maildeliverystate``, as the admin's action does.
    """
    authorize(request, "mailer.change_maildeliverystate")
    count = MailDeliveryState.objects.filter(pk__in=payload.ids).update(
        suspended=False, hard_bounces=0, soft_bounces=0
    )
    return {"count": count}


@router.post("/delivery-states/suspend", response=MailDeliveryStateOut)
def suspend_delivery_state(request, payload: SuspendIn):
    """Stop forwarding to an address by hand, as the admin's forms could.

    Suspends the address's record, creating it if there is none yet (which
    also takes ``mailer.add_maildeliverystate``). The bounce counters stay.
    """
    authorize(request, "mailer.change_maildeliverystate")
    email = payload.email.strip()
    try:
        validate_email(email)
    except ValidationError as error:
        raise ValidationError({"email": error.messages}) from None
    state = MailDeliveryState.objects.filter(email__iexact=email).first()
    if state is None:
        authorize(request, "mailer.add_maildeliverystate")
        state = MailDeliveryState(email=email)
    state.suspended = True
    state.save()
    return state


@router.delete("/delivery-states/{state_id}", response={204: None})
def delete_delivery_state(request, state_id: int):
    """Forget an address's delivery record (``mailer.delete_maildeliverystate``)."""
    authorize(request, "mailer.delete_maildeliverystate")
    get_object_or_404(MailDeliveryState, pk=state_id).delete()
    return 204, None


@router.get("/delivery-attempts", response=DeliveryAttemptPage)
def list_delivery_attempts(
    request, q: str = "", address: str = "", offset: int = 0, limit: int = 100
):
    """The audit trail of forwarded copies, newest first, a page at a time.

    ``q`` searches the fields the admin searched (recipient, subject, message id,
    envelope sender); ``address`` filters by local address. The trail grows with
    every forwarded mail, so it is paged like the admin's change list rather
    than served whole.
    """
    authorize_any(request, "mailer.view_deliveryattempt", "mailer.change_deliveryattempt")
    queryset = DeliveryAttempt.objects.order_by("-created_at", "-id")
    if address:
        queryset = queryset.filter(address=address)
    for term in q.split():
        queryset = queryset.filter(
            Q(recipient__icontains=term)
            | Q(subject__icontains=term)
            | Q(message_id__icontains=term)
            | Q(envelope_from__icontains=term)
        )
    offset = max(offset, 0)
    limit = min(max(limit, 1), 500)
    addresses = (
        DeliveryAttempt.objects.order_by("address").values_list("address", flat=True).distinct()
    )
    return {
        "total": queryset.count(),
        "items": queryset[offset : offset + limit],
        "addresses": list(addresses),
    }
