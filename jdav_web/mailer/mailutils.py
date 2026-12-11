import logging
from email.utils import formataddr

from django.conf import settings
from django.core import mail
from django.core.mail import EmailMessage

logger = logging.getLogger(__name__)


NOT_SENT, SENT, PARTLY_SENT = 0, 1, 2


def send(
    subject, content, sender, recipients, message_id=None, reply_to=None, attachments=None, cc=None
):
    if type(recipients) is not list:
        recipients = [recipients]
    if not cc:
        cc = []
    elif type(cc) is not list:
        cc = [cc]
    if reply_to is not None:
        kwargs = {"reply_to": reply_to}
    else:
        kwargs = {}
    sender = from_address(sender)
    headers = unsubscribe_headers()
    if message_id is not None:
        headers["Message-ID"] = message_id

    # construct mails
    mails = []
    for recipient in set(recipients):
        email = EmailMessage(
            subject, content, sender, [recipient], cc=cc, headers=headers, **kwargs
        )
        if attachments is not None:
            for attach in attachments:
                email.attach_file(attach)
        mails.append(email)
    return send_all(mails)


def from_address(sender):
    """``sender``, with the configured name if it is the default sending address."""
    if sender == settings.DEFAULT_SENDING_MAIL:
        return addr_with_name(settings.DEFAULT_SENDING_MAIL, settings.DEFAULT_SENDING_NAME)
    return sender


def unsubscribe_headers():
    """The ``List-Unsubscribe`` header of every newsletter mail."""
    # The unsubscribe page asks for the address and mails a link to it.
    url = frontend_url("/abmelden")
    return {"List-Unsubscribe": "<{unsubscribe_url}>".format(unsubscribe_url=url)}


def send_all(mails):
    """Hand ``mails`` to the mail backend over one connection: ``SENT`` or ``NOT_SENT``."""
    try:
        # connect to smtp server
        connection = mail.get_connection()
        # send all mails with one connection
        connection.send_messages(mails)
    except Exception as e:
        logger.error(f"Caught exception while sending email: {e}")
        return NOT_SENT
    return SENT


def get_content(content, registration_complete=True):
    prepend = settings.PREPEND_INCOMPLETE_REGISTRATION_TEXT
    text = "{prepend}{content}".format(
        prepend="" if registration_complete else prepend, content=content
    )
    return text


def get_unsubscribe_link(member):
    key = member.generate_key()
    return flow_link("/abmelden", key)


def get_echo_link(member):
    key = member.generate_echo_key()
    return flow_link("/echo", key)


def get_registration_link(key):
    return flow_link("/anmeldung", key)


def get_invitation_reject_link(key):
    return flow_link("/einladung/ablehnen", key)


def get_invitation_confirm_link(key):
    return flow_link("/einladung/annehmen", key)


def get_wait_confirmation_link(waiter):
    key = waiter.generate_wait_confirmation_key()
    return flow_link("/warteliste/bestaetigen", key)


def get_leave_waitinglist_link(key):
    return flow_link("/warteliste/verlassen", key)


def get_mail_confirmation_link(key):
    return flow_link("/mail/bestaetigen", key)


def get_invite_as_user_key(key):
    return flow_link("/passwort", key)


def frontend_url(path=""):
    """An absolute link to ``path`` in the frontend (``[django] frontend_base_url``).

    Every page a mail links to is the frontend's: the public pages and the
    self-service flows as well as the administration. The setting is
    mandatory; ``mailer.E001`` reports a deployment without it.
    """
    return "{base}{path}".format(base=settings.FRONTEND_BASE_URL.rstrip("/"), path=path)


def flow_link(spa_path, key):
    """An absolute link to the secret-key self-service flow at ``spa_path``."""
    return "{url}?key={key}".format(url=frontend_url(spa_path), key=key)


def kompass_link(spa_path):
    """An absolute link to a page of the administration, ``/kompass{spa_path}``."""
    return frontend_url("/kompass{path}".format(path=spa_path))


def addr_with_name(addr, name):
    """``name <addr>`` as a header value, with the name quoted or encoded as needed.

    A comma, quote or angle bracket in a member's name would otherwise split the
    header into several addresses or none.
    """
    return formataddr((" ".join(str(name or "").split()), addr), charset="utf-8")
