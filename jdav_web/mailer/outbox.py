"""One mail per recipient, with the recipient's own placeholder values.

``send`` sends the same text to every address. ``send_personalised`` renders a
template once per member first, so ``{prename}`` or a personal link can differ
between recipients. Templates (#44), notifications (#28) and excursion
invitations (#120) send through it; see
``docs/source/development_manual/design-mail-notifications-registration.rst``,
section 1.3. ``mailer.tasks.send_personalised`` runs it in a Celery task.

The ``kind`` decides who is skipped and how a recipient unsubscribes:

``newsletter``
    Skips members with ``gets_newsletter=False``, sends to ``email`` and
    ``alternative_email`` and carries the ``List-Unsubscribe`` header, as
    ``Message.submit`` does.
``notification``
    Ignores ``gets_newsletter``, sends to ``email`` only, as the notifications
    of today do, and carries no ``List-Unsubscribe`` header: unsubscribing from
    the newsletter does not end a notification, the rule's own opt-out does.

Addresses suspended after bounces (``MailDeliveryState``) are skipped for both.
"""

import logging
from dataclasses import dataclass
from email.utils import make_msgid

from django.core.mail import EmailMessage

from . import templating
from .mailutils import from_address
from .mailutils import NOT_SENT
from .mailutils import send_all
from .mailutils import unsubscribe_headers
from .models import MailDeliveryState
from .recipients import RecipientSet

logger = logging.getLogger(__name__)

NEWSLETTER, NOTIFICATION = "newsletter", "notification"
KINDS = (NEWSLETTER, NOTIFICATION)


@dataclass(frozen=True)
class Template:
    """A subject and a body with ``{placeholder}`` fields."""

    subject: str
    body: str


@dataclass
class Outcome:
    """What ``send_personalised`` did."""

    #: ``SENT`` or ``NOT_SENT``; ``NOT_SENT`` also when there was nobody to send to
    status: int = NOT_SENT
    #: mails handed to the backend, one per address
    sent: int = 0
    #: members left out because they do not get the newsletter
    skipped: int = 0
    #: addresses left out because delivery to them is suspended
    suspended: int = 0

    def as_dict(self):
        return {
            "status": self.status,
            "sent": self.sent,
            "skipped": self.skipped,
            "suspended": self.suspended,
        }


def addresses_of(member, kind):
    """The addresses a mail of ``kind`` goes to for ``member``, each once."""
    addresses = [member.email]
    if kind == NEWSLETTER:
        addresses.append(member.alternative_email)
    return list(dict.fromkeys(address for address in addresses if address))


def send_personalised(
    template,
    recipients,
    context,
    *,
    kind,
    sender,
    reply_to=(),
    per_recipient=None,
    message_id=None,
    attachments=(),
):
    """Render ``template`` once per recipient and send every mail.

    ``template`` has a ``subject`` and a ``body``. ``recipients`` is a
    ``RecipientSet`` or an iterable of members. ``context`` holds the values
    that are the same for everybody, for example from
    ``templating.values_for``. Each recipient's ``prename`` and ``name`` are
    added, and ``per_recipient(member)`` may add more, such as a personal link.

    Every text is rendered before the first mail is sent, so a missing value
    raises ``TemplateError`` and sends nothing. Returns an ``Outcome``.

    ``message_id`` is used as it is while every mail says the same. Once the
    texts differ between recipients they are different messages, and each mail
    gets its own id in the same domain.
    """
    if kind not in KINDS:
        raise ValueError(f"unknown kind {kind!r}")
    # A bare string would otherwise become one reply address per character.
    reply_to = [reply_to] if isinstance(reply_to, str) else list(reply_to)
    if isinstance(recipients, RecipientSet):
        recipients = recipients.members_for()

    outcome = Outcome()
    addressed = []
    for member in recipients:
        if kind == NEWSLETTER and not member.gets_newsletter:
            outcome.skipped += 1
            continue
        addressed.append((member, addresses_of(member, kind)))

    suspended = MailDeliveryState.suspended_addresses(
        address for _member, addresses in addressed for address in addresses
    )

    sender = from_address(sender)
    headers = unsubscribe_headers() if kind == NEWSLETTER else {}

    # Read every attachment once; all mails share its content.
    files = EmailMessage()
    for path in attachments:
        files.attach_file(path)

    rendered = []
    for member, addresses in addressed:
        to = [address for address in addresses if address not in suspended]
        outcome.suspended += len(addresses) - len(to)
        if not to:
            continue
        values = dict(context)
        values.update(templating.values_for(templating.RECIPIENT, member))
        if per_recipient is not None:
            values.update(per_recipient(member))
        # A value with a line break must not break the subject header.
        subject = " ".join(templating.render(template.subject, values).split())
        body = templating.render(template.body, values)
        rendered.append((to, subject, body))

    shared_id = len({(subject, body) for _to, subject, body in rendered}) <= 1
    mails = []
    for to, subject, body in rendered:
        for address in to:
            mail_headers = dict(headers)
            if message_id is not None:
                mail_headers["Message-ID"] = message_id if shared_id else own_id(message_id)
            mail = EmailMessage(
                subject, body, sender, [address], headers=mail_headers, reply_to=reply_to
            )
            mail.attachments = list(files.attachments)
            mails.append(mail)

    if mails:
        outcome.status = send_all(mails)
        if outcome.status != NOT_SENT:
            outcome.sent = len(mails)
    logger.info(
        "Personalised %s: %d mails, %d members skipped, %d addresses suspended.",
        kind,
        outcome.sent,
        outcome.skipped,
        outcome.suspended,
    )
    return outcome


def own_id(message_id):
    """A new Message-ID in the domain of ``message_id``."""
    domain = message_id.strip().strip("<>").rpartition("@")[2]
    return make_msgid(domain=domain or None)
