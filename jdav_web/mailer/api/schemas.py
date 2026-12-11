"""Read/write schemas for the mailer API.

Mirrors the members API contract: list rows use a compact ``*Brief`` schema
while detail endpoints serve the richer ``*Out`` schema. ``id`` (and any
always-present relation) is declared explicitly because ``ModelSchema`` would
otherwise mark the ``AutoField`` optional/nullable.
"""

from typing import Literal

from contrib.api.flags import request_of
from contrib.api.resolvers import attr
from contrib.api.resolvers import flags_of
from mailer.mailutils import NOT_SENT
from mailer.mailutils import PARTLY_SENT
from mailer.models import DeliveryAttempt
from mailer.models import EmailAddress
from mailer.models import MailDeliveryState
from mailer.models import MailTemplate
from mailer.models import Message
from members.api.schemas import ExcursionBrief
from members.api.schemas import GroupBrief
from members.api.schemas import MemberRef
from members.api.schemas import prefetch_excursion_leaders
from ninja import ModelSchema
from ninja import Schema

from .guards import MailTemplatePermissions
from .guards import may_see_template_name
from .guards import message_permissions
from .guards import MessagePermissions
from .guards import template_permissions


class UnsubscribeInfo(Schema):
    """Public unsubscribe context: the address that will be / was unsubscribed."""

    name: str
    email: str


class UnsubscribeIn(Schema):
    """Confirm-unsubscribe payload carrying the per-member secret key."""

    key: str


class UnsubscribeRequestIn(Schema):
    """The address to mail an unsubscribe link to."""

    email: str


class UnsubscribeRequestOut(Schema):
    """The address the link was mailed to, if it belongs to a member."""

    email: str


class EmailAddressBrief(ModelSchema):
    id: int
    email: str
    external_email: str

    class Meta:
        model = EmailAddress
        fields = ["name", "external_email", "internal_only"]


def email_address_detail():
    """Aliases with the relations :class:`EmailAddressOut` resolves loaded in bulk."""
    return EmailAddress.objects.prefetch_related("to_members", "to_groups", "allowed_senders")


class EmailAddressOut(ModelSchema):
    """Alias detail. Recipients are named via ``to_members``/``to_groups``; the
    resolved forward list (members' private addresses) is deliberately not
    served, as the admin never showed it either."""

    id: int
    email: str
    external_email: str
    to_members: list[MemberRef]
    to_groups: list[GroupBrief]
    allowed_senders: list[GroupBrief]

    class Meta:
        model = EmailAddress
        fields = ["name", "external_email", "internal_only"]


class EmailAddressIn(Schema):
    """Write payload for creating/updating a forwarding alias."""

    name: str
    external_email: str = ""
    internal_only: bool = False
    to_members: list[int] = []
    to_groups: list[int] = []
    allowed_senders: list[int] = []


class AttachmentOut(Schema):
    id: int
    message_id: int
    filename: str
    url: str | None = None

    resolve_message_id = attr("msg_id")
    resolve_url = attr("f")

    @staticmethod
    def resolve_filename(obj) -> str:
        return str(obj)


ContextKind = Literal["none", "excursion", "group", "excursion_invitation"]


class MailTemplateBrief(Schema):
    """Which template a message was made from.

    ``name`` is ``null`` for a personal template of somebody else: only its
    creator and the template managers see it (``may_see_template_name``).
    """

    id: int
    name: str | None

    @staticmethod
    def resolve_name(obj, context) -> str | None:
        request = request_of(context)
        if request is not None and may_see_template_name(request, obj):
            return obj.name
        return None


class MailTemplateOut(ModelSchema):
    id: int
    context_kind: ContextKind
    created_by: MemberRef | None = None
    permissions: MailTemplatePermissions

    class Meta:
        model = MailTemplate
        fields = ["name", "subject", "body", "shared", "archived"]

    resolve_permissions = flags_of(template_permissions, MailTemplatePermissions)


class MailTemplateIn(Schema):
    """Write payload of a template. A shared template needs ``mail_templates.manage``."""

    name: str
    subject: str
    body: str
    context_kind: ContextKind = "none"
    shared: bool = False
    archived: bool = False


class PlaceholderOut(Schema):
    name: str
    label: str


class TemplateContextOut(Schema):
    """A context kind and every placeholder a template of that kind may use."""

    context_kind: ContextKind
    label: str
    placeholders: list[PlaceholderOut]


class TemplateRenderIn(Schema):
    """The object to fill in: an excursion for the excursion kinds, a group for ``group``."""

    excursion_id: int | None = None
    group_id: int | None = None


class TemplateRenderOut(Schema):
    """Subject and body with the object's placeholders filled in, the recipient's left in."""

    subject: str
    body: str


class MessageBrief(ModelSchema):
    id: int
    recipients: str

    class Meta:
        model = Message
        fields = ["subject", "sent", "created_at"]

    resolve_recipients = attr("get_recipients")


def message_detail():
    """Messages with the relations :class:`MessageOut` resolves loaded in bulk.

    A message sent to a selection of members can name hundreds of them.
    """
    return Message.objects.select_related("created_by", "to_freizeit", "template").prefetch_related(
        "to_freizeit__groups",
        prefetch_excursion_leaders("to_freizeit__jugendleiter"),
        "to_freizeit__membersonlist",
        "to_groups",
        "to_members",
        "reply_to",
        "reply_to_email_address",
        "attachment_set",
    )


class MessageOut(ModelSchema):
    id: int
    recipients: str
    created_by: MemberRef | None = None
    to_freizeit: ExcursionBrief | None = None
    to_groups: list[GroupBrief]
    to_members: list[MemberRef]
    reply_to: list[MemberRef]
    reply_to_email_address: list[EmailAddressBrief]
    attachments: list[AttachmentOut]
    template: MailTemplateBrief | None = None
    permissions: MessagePermissions

    class Meta:
        model = Message
        fields = ["subject", "content", "sent", "personalised"]

    resolve_recipients = attr("get_recipients")
    resolve_attachments = attr("attachment_set")
    resolve_permissions = flags_of(message_permissions, MessagePermissions)


class MessageIn(Schema):
    """Write payload for composing a message.

    Only unsent messages are editable (see ``Message.filter_queryset_by_change_permissions``).
    ``created_by`` is set server-side from the authenticated member.
    """

    subject: str
    content: str
    to_groups: list[int] = []
    to_members: list[int] = []
    to_freizeit: int | None = None
    reply_to: list[int] = []
    reply_to_email_address: list[int] = []
    #: The template the text came from, if any; only a record, the text is not re-rendered.
    #: A message from a template that names ``{prename}`` or ``{name}`` is sent
    #: personalised, one mail per recipient (``MessageOut.personalised``).
    template: int | None = None


#: ``Message.submit``'s outcome, by the name the client acts on.
SubmitResult = Literal["sent", "partly_sent", "not_sent"]

SUBMIT_RESULTS: dict[int, SubmitResult] = {NOT_SENT: "not_sent", PARTLY_SENT: "partly_sent"}


class MessageSubmitOut(MessageOut):
    """The message after ``submit``, with how the sending went.

    The admin reported the outcome as a success, warning or error message; the
    client shows the same three cases from ``result``.
    """

    result: SubmitResult

    @staticmethod
    def resolve_result(obj) -> SubmitResult:
        return SUBMIT_RESULTS.get(obj.submit_result, "sent")


class MailDeliveryStateOut(ModelSchema):
    """Delivery health of one forwarding target (the admin's change list)."""

    id: int

    class Meta:
        model = MailDeliveryState
        fields = [
            "email",
            "suspended",
            "hard_bounces",
            "soft_bounces",
            "last_bounce_at",
            "last_bounce_status",
            "last_bounce_detail",
        ]


class ReactivateIn(Schema):
    """The delivery states to put back into service."""

    ids: list[int]


class SuspendIn(Schema):
    """The address to stop forwarding to."""

    email: str


class ReactivateOut(Schema):
    """How many delivery states were reactivated."""

    count: int


class DeliveryAttemptOut(ModelSchema):
    """One forwarded copy — a row of the read-only audit trail."""

    id: int

    class Meta:
        model = DeliveryAttempt
        fields = [
            "created_at",
            "address",
            "recipient",
            "subject",
            "message_id",
            "envelope_from",
            "sent_at",
            "bounced_at",
            "bounce_status",
        ]


class DeliveryAttemptPage(Schema):
    """A page of the audit trail, newest first.

    ``total`` counts every attempt matching the search and filter; ``addresses``
    lists every local address with attempts, the choices of the address filter
    (the admin's ``list_filter``).
    """

    total: int
    items: list[DeliveryAttemptOut]
    addresses: list[str]
