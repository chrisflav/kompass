"""Read/write schemas for the mailer API.

Mirrors the members API contract: list rows use a compact ``*Brief`` schema
while detail endpoints serve the richer ``*Out`` schema. ``id`` (and any
always-present relation) is declared explicitly because ``ModelSchema`` would
otherwise mark the ``AutoField`` optional/nullable.
"""

from typing import Literal

from contrib.api.flags import flags
from mailer.mailutils import NOT_SENT
from mailer.mailutils import PARTLY_SENT
from mailer.models import DeliveryAttempt
from mailer.models import EmailAddress
from mailer.models import MailDeliveryState
from mailer.models import Message
from members.api.schemas import ExcursionBrief
from members.api.schemas import GroupBrief
from members.api.schemas import MemberRef
from members.api.schemas import prefetch_excursion_leaders
from ninja import ModelSchema
from ninja import Schema

from .guards import message_permissions
from .guards import MessagePermissions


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

    @staticmethod
    def resolve_email(obj) -> str:
        return obj.email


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

    @staticmethod
    def resolve_email(obj) -> str:
        return obj.email

    @staticmethod
    def resolve_to_members(obj):
        return obj.to_members.all()

    @staticmethod
    def resolve_to_groups(obj):
        return obj.to_groups.all()

    @staticmethod
    def resolve_allowed_senders(obj):
        return obj.allowed_senders.all()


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

    @staticmethod
    def resolve_message_id(obj) -> int:
        return obj.msg_id

    @staticmethod
    def resolve_filename(obj) -> str:
        return str(obj)

    @staticmethod
    def resolve_url(obj) -> str | None:
        return obj.f.url if obj.f and obj.f.name else None


class MessageBrief(ModelSchema):
    id: int
    recipients: str

    class Meta:
        model = Message
        fields = ["subject", "sent", "created_at"]

    @staticmethod
    def resolve_recipients(obj) -> str:
        return obj.get_recipients()


def message_detail():
    """Messages with the relations :class:`MessageOut` resolves loaded in bulk.

    A message sent to a selection of members can name hundreds of them.
    """
    return Message.objects.select_related("created_by", "to_freizeit").prefetch_related(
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
    permissions: MessagePermissions

    class Meta:
        model = Message
        fields = ["subject", "content", "sent"]

    @staticmethod
    def resolve_recipients(obj) -> str:
        return obj.get_recipients()

    @staticmethod
    def resolve_to_groups(obj):
        return obj.to_groups.all()

    @staticmethod
    def resolve_to_members(obj):
        return obj.to_members.all()

    @staticmethod
    def resolve_reply_to(obj):
        return obj.reply_to.all()

    @staticmethod
    def resolve_reply_to_email_address(obj):
        return obj.reply_to_email_address.all()

    @staticmethod
    def resolve_attachments(obj):
        return obj.attachment_set.all()

    @staticmethod
    def resolve_permissions(obj, context) -> MessagePermissions:
        return flags(context, message_permissions, obj, MessagePermissions)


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
