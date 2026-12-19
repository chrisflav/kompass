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
:func:`_check_member_choices`. A message's recipient groups (``to_groups``) are
limited to the groups whose members the caller may list
(:func:`members.api.guards.listable_groups`), which ``GET /recipient-groups``
offers to the composer. Its Reply-To aliases (``reply_to_email_address``) are
limited to those ``GET /email-addresses`` offers, so all of them with
``mailer.view_emailaddress`` and none without; see
:func:`_check_reply_to_address_choices`.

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

import audit
from contrib.api.flags import allowed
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
from mailer import templating
from mailer.models import Attachment
from mailer.models import clean_external_targets
from mailer.models import DeliveryAttempt
from mailer.models import EmailAddress
from mailer.models import forwarding_error
from mailer.models import MailDeliveryState
from mailer.models import MailTemplate
from mailer.models import Message
from members.api.guards import check_group_choices
from members.api.guards import listable_groups
from members.api.schemas import GroupBrief
from members.models import Freizeit
from members.models import Group
from members.models import Member
from ninja import File
from ninja import Router
from ninja.files import UploadedFile
from utils import file_size_validator

from .guards import BEING_SENT
from .guards import guard_change_attachments
from .guards import guard_change_message
from .guards import guard_change_template
from .guards import guard_create_message
from .guards import guard_delete_message
from .guards import guard_manage_templates
from .guards import guard_send_message
from .guards import guard_use_templates
from .guards import guard_view_template
from .schemas import AttachmentOut
from .schemas import DeliveryAttemptPage
from .schemas import email_address_detail
from .schemas import EmailAddressBrief
from .schemas import EmailAddressIn
from .schemas import EmailAddressOut
from .schemas import MailDeliveryStateOut
from .schemas import MailTemplateIn
from .schemas import MailTemplateOut
from .schemas import message_detail
from .schemas import MessageBrief
from .schemas import MessageIn
from .schemas import MessageOut
from .schemas import ReactivateIn
from .schemas import ReactivateOut
from .schemas import SuspendIn
from .schemas import TemplateContextOut
from .schemas import TemplateRenderIn
from .schemas import TemplateRenderOut

router = Router()


def _check_member_choices(request, payload, instance, fields):
    """Refuse member ids in ``fields`` that the caller may not choose.

    Reproduces the admin's ``FilteredMemberFieldMixin`` (removed in 3.0): a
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


def _check_reply_to_address_choices(request, payload, message):
    """Refuse Reply-To alias ids the caller may not choose (422).

    An alias is a valid choice if the composer offers it, that is if the caller
    may list the aliases (``mailer.view_emailaddress``, as
    :func:`list_email_addresses`). Aliases already set on the saved ``message``
    stay valid, as for :func:`_check_member_choices`. Unknown ids are refused
    the same way.
    """
    requested = set(payload.reply_to_email_address)
    if message.pk is not None:
        requested -= set(message.reply_to_email_address.values_list("pk", flat=True))
    if not requested:
        return
    if request.user.has_perm("mailer.view_emailaddress"):
        known = EmailAddress.objects.filter(pk__in=requested).values_list("pk", flat=True)
        requested -= set(known)
    if requested:
        raise ValidationError(
            {
                "reply_to_email_address": [
                    _("You may not select these email addresses: %(ids)s")
                    % {"ids": ", ".join(str(pk) for pk in sorted(requested))}
                ]
            }
        )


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
    to_external = clean_external_targets(payload.to_external)
    error = forwarding_error(external_email, payload.to_groups, payload.to_members, to_external)
    if error:
        raise ValidationError({"external_email": [error]} if external_email else error)
    address.name = payload.name
    address.external_email = external_email
    address.to_external = to_external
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


@router.get("/recipient-groups", response=list[GroupBrief])
def list_recipient_groups(request):
    """The groups a message may be addressed to, for the composer's picker.

    Those whose members the caller may list (:func:`listable_groups`), the
    same scope ``to_groups`` is checked against when a message is saved.
    """
    return listable_groups(request.user, Group.objects.order_by("name"))


@router.get("/messages/{message_id}", response=MessageOut)
def retrieve_message(request, message_id: int):
    """Full message detail, authorized per object."""
    return get_authorized(request, message_detail(), message_id, "mailer.view_obj_message")


def _apply_message(request, message, payload):
    _check_member_choices(request, payload, message, ["to_members", "reply_to"])
    _check_reply_to_address_choices(request, payload, message)
    check_group_choices(
        request,
        "to_groups",
        payload.to_groups,
        message.to_groups.values_list("pk", flat=True) if message.pk is not None else (),
        scope=listable_groups,
    )
    if not payload.to_groups and not payload.to_members and payload.to_freizeit is None:
        raise ValidationError(
            _("Either a group, a memberlist or at least one member is required as recipient")
        )
    if payload.to_freizeit is not None and payload.to_freizeit != message.to_freizeit_id:
        # Like the groups: only an excursion the caller may see, so a message can
        # neither reach nor reveal the participants of anyone else's.
        excursion = Freizeit.objects.filter(pk=payload.to_freizeit).first()
        if excursion is None or not request.user.has_perm("members.view_obj_freizeit", excursion):
            raise ValidationError({"to_freizeit": [_("You may not write to this excursion.")]})
    if payload.template is not None and payload.template != message.template_id:
        template = MailTemplate.objects.filter(pk=payload.template).first()
        if template is None or not allowed(guard_view_template, request, template):
            raise ValidationError({"template": [_("You may not use this template.")]})
    message.subject = payload.subject
    message.content = payload.content
    message.to_freizeit_id = payload.to_freizeit
    message.template_id = payload.template
    # A subject past its limit is a 422 on the field, not a database error.
    message.full_clean()
    message.save()
    message.to_groups.set(payload.to_groups)
    message.to_members.set(payload.to_members)
    message.reply_to.set(payload.reply_to)
    message.reply_to_email_address.set(payload.reply_to_email_address)
    return message


@router.post("/messages", response=MessageOut)
def create_message(request, payload: MessageIn):
    """Compose a message; ``created_by`` is bound to the authenticated member."""
    guard_create_message(request)
    message = Message(created_by=get_member(request))
    return _apply_message(request, message, payload)


@router.put("/messages/{message_id}", response=MessageOut)
def update_message(request, message_id: int, payload: MessageIn):
    """Update an unsent message, authorized per object."""
    message = get_authorized(request, Message, message_id, guard_change_message)
    return _apply_message(request, message, payload)


@router.delete("/messages/{message_id}", response={204: None})
def delete_message(request, message_id: int):
    """Delete a message, authorized per object."""
    message = get_authorized(request, Message, message_id, guard_delete_message)
    message.delete()
    return 204, None


@router.post("/messages/{message_id}/submit", response=MessageOut)
def submit_message(request, message_id: int):
    """Queue the message for sending (D-T3).

    Requires the caller to be a member with an internal email address. A
    Celery task then sends it with ``Message.submit``, which dispatches the
    emails and deletes the attachments. The answer is the queued message:
    ``send_state`` becomes ``sent`` or ``failed`` once the task is done.
    """
    message = get_object_or_404(Message, pk=message_id)
    sender = guard_send_message(request, message)
    if not message.enqueue(sender):
        # Queued by somebody else since the guard looked.
        raise Forbidden(BEING_SENT)
    return message_detail().get(pk=message.pk)


# --- templates (personal for message writers, shared ones managed) --------


@router.get("/templates", response=list[MailTemplateOut])
def list_templates(request, context_kind: str = "", archived: bool = False, others: bool = False):
    """The shared templates and the caller's own, for the composer's picker.

    ``context_kind`` keeps the templates of one kind, ``archived`` adds the
    archived ones and ``others`` the personal templates of everybody else, which
    only ``mail_templates.manage`` may ask for.
    """
    guard_use_templates(request)
    queryset = MailTemplate.objects.select_related("created_by")
    if others:
        guard_manage_templates(request)
    else:
        queryset = queryset.filter(Q(shared=True) | Q(created_by=get_member(request)))
    if context_kind:
        queryset = queryset.filter(context_kind=context_kind)
    if not archived:
        queryset = queryset.filter(archived=False)
    return queryset


@router.get("/templates/placeholders", response=list[TemplateContextOut])
def list_placeholders(request):
    """The placeholders every context kind offers, for the editor's help panel."""
    guard_use_templates(request)
    template = MailTemplate()
    kinds = []
    for context_kind, label in MailTemplate.CONTEXT_KINDS:
        template.context_kind = context_kind
        placeholders = templating.available(template.templating_kind)
        kinds.append(
            {
                "context_kind": context_kind,
                "label": str(label),
                "placeholders": [{"name": p.name, "label": str(p.label)} for p in placeholders],
            }
        )
    return kinds


@router.get("/templates/{template_id}", response=MailTemplateOut)
def retrieve_template(request, template_id: int):
    """A template the caller may see."""
    return get_authorized(request, MailTemplate, template_id, guard_view_template)


def _apply_template(request, template, payload):
    if payload.shared:
        guard_manage_templates(request)
    for field in ("name", "subject", "body", "context_kind", "shared", "archived"):
        setattr(template, field, getattr(payload, field))
    template.full_clean()
    template.save()
    return template


@router.post("/templates", response=MailTemplateOut)
def create_template(request, payload: MailTemplateIn):
    """Create a template; a shared one needs ``mail_templates.manage``."""
    guard_use_templates(request)
    return _apply_template(request, MailTemplate(created_by=get_member(request)), payload)


@router.put("/templates/{template_id}", response=MailTemplateOut)
def update_template(request, template_id: int, payload: MailTemplateIn):
    """Change a template: the own personal ones, or any with ``mail_templates.manage``."""
    template = get_authorized(request, MailTemplate, template_id, guard_change_template)
    return _apply_template(request, template, payload)


@router.delete("/templates/{template_id}", response={204: None})
def delete_template(request, template_id: int):
    """Delete a template, or archive it if a message was made from it."""
    template = get_authorized(request, MailTemplate, template_id, guard_change_template)
    if template.messages.exists():
        template.archived = True
        template.save()
    else:
        template.delete()
    return 204, None


@router.post("/templates/{template_id}/render", response=TemplateRenderOut)
def render_template(request, template_id: int, payload: TemplateRenderIn):
    """Fill in the placeholders of the excursion or group, leave the recipient's in.

    The caller must be allowed to open the excursion, or to address the group
    (:func:`listable_groups`, as for a message's ``to_groups``). A group's
    placeholders are the group's own data (name, meeting time, contact email);
    member data such as ``{prename}`` stays a placeholder, filled per recipient
    when the message is sent. The result is meant for a message draft, which the
    caller edits from there.
    """
    template = get_authorized(request, MailTemplate, template_id, guard_view_template)
    kind = template.templating_kind
    values = {p.name: "{%s}" % p.name for p in templating.available(kind)}
    if template.context_kind == MailTemplate.GROUP:
        if payload.group_id is None:
            raise ValidationError({"group_id": [_("This template needs a group.")]})
        group = get_object_or_404(Group, pk=payload.group_id)
        if not listable_groups(request.user, Group.objects.filter(pk=group.pk)).exists():
            raise Forbidden(_("You may not address this group."))
        values.update(templating.values_for(kind, group))
    elif template.context_kind != MailTemplate.NONE:
        if payload.excursion_id is None:
            raise ValidationError({"excursion_id": [_("This template needs an excursion.")]})
        excursion = get_authorized(
            request, Freizeit, payload.excursion_id, "members.view_obj_freizeit"
        )
        values.update(templating.values_for(kind, excursion))
    try:
        return {
            "subject": templating.render(template.subject, values),
            "body": templating.render(template.body, values),
        }
    except templating.TemplateError as e:
        raise ValidationError(str(e)) from None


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
    message = get_authorized(request, Message, message_id, guard_change_message)
    file_size_validator(10)(f)
    return Attachment.objects.create(msg=message, f=f)


@router.delete("/attachments/{attachment_id}", response={204: None})
def delete_attachment(request, attachment_id: int):
    """Delete an attachment (authorized through its parent message)."""
    attachment = get_object_or_404(Attachment, pk=attachment_id)
    get_authorized(request, Message, attachment.msg_id, guard_change_attachments)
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
    audit.event("delivery.reactivated", ids=sorted(payload.ids), count=count)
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
    audit.event("delivery.suspended", obj=state, reason="manual")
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
