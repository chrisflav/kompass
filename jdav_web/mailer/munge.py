"""
Rewriting of forwarded messages so that they survive DMARC.

A forwarded message keeps the author's ``From:`` domain but is transmitted by
us, so the author's SPF does not cover us and their DKIM signature rarely
survives the relay. Receivers then apply the author's DMARC policy and reject.
The established fix, used by every mailing list manager, is to take authorship:
the ``From:`` becomes our own address, which our SPF and DKIM do cover, and the
original author moves to ``Reply-To:``.
"""

import logging
import re
from email import message_from_bytes
from email import policy
from email.header import decode_header
from email.utils import formataddr
from email.utils import parseaddr

logger = logging.getLogger(__name__)

#: Headers that are invalidated by rewriting ``From:`` or that must not be
#: inherited from the incoming message. Signatures covering the old ``From:``
#: would fail verification, and a stale ``Authentication-Results`` from our own
#: hostname would be indistinguishable from one the receiver added itself.
STRIPPED_HEADERS = (
    "from",
    "return-path",
    "sender",
    "dkim-signature",
    "domainkey-signature",
    "arc-seal",
    "arc-message-signature",
    "arc-authentication-results",
    "authentication-results",
    "received-spf",
)


def _one_line(value):
    """``value`` with line breaks and runs of whitespace collapsed to single spaces."""
    return " ".join(str(value).split())


def _decoded(raw):
    """A raw header value with its encoded words decoded, on one line.

    Nothing encoded may survive: setting the header would decode it again. An
    unknown charset is read as ASCII, undecodable bytes are replaced.
    """
    parts = []
    for value, charset in decode_header(_one_line(raw)):
        if isinstance(value, bytes):
            try:
                value = value.decode(charset or "ascii", errors="replace")
            except LookupError:
                value = value.decode("ascii", errors="replace")
        parts.append(value)
    return _one_line("".join(parts))


def _mailbox(message, name):
    """``(header text, display name, address)`` of the first header ``name``.

    A display name may carry an encoded CR or LF. Decoded, it is a real line
    break, which makes reading the parsed address header raise, and writing it
    back would too. Such a header is split into name and address before its
    name is decoded, so that the message is forwarded rather than deferred
    until the MTA gives up.
    """
    try:
        text = message.get(name)
    except ValueError:
        raw = next(value for key, value in message.raw_items() if key.lower() == name.lower())
        display_name, address = parseaddr(_one_line(raw))
        return _decoded(raw), _decoded(display_name), address
    if text is None:
        return "", "", ""
    display_name, address = parseaddr(str(text))
    return _one_line(text), _one_line(display_name), address


def parse(raw):
    """Parse raw message bytes into a mutable message object."""
    return message_from_bytes(raw, policy=policy.default)


#: Headers describing a mailing list (RFC 2369, RFC 2919). A message forwarded
#: to a list gets our own; one arriving from another list loses that list's.
LIST_HEADERS = (
    "list-id",
    "list-post",
    "list-help",
    "list-owner",
    "list-subscribe",
    "list-unsubscribe",
    "list-unsubscribe-post",
    "list-archive",
    "precedence",
)

#: Headers vacation responders set instead of ``Auto-Submitted: auto-replied``.
AUTO_REPLY_HEADERS = ("x-autoreply", "x-autorespond", "x-autoresponder")

#: ``Precedence`` values vacation responders set on their replies.
AUTO_REPLY_PRECEDENCE = ("auto_reply", "bulk", "junk")

#: How many of the referenced message ids are looked at, from the most recent.
MAX_REFERENCES = 20

MESSAGE_ID = re.compile(r"<[^<>\s]+>")


def munge(
    message, list_address, display_suffix, loop_token=None, is_list=False, restricted=False
):
    """Rewrite ``message`` in place so we become its author.

    ``list_address`` is the address the mail came in on, which becomes the new
    ``From:``. The original author is preserved in ``Reply-To`` unless the
    message already carries one, in which case the author's own reply path
    wins. ``loop_token`` is recorded in ``X-Loop`` so that a message coming
    back around can be recognised.

    With ``is_list`` the message is marked as list mail: ``List-Id`` and
    ``List-Post`` name the address, and ``Precedence: list`` keeps the
    recipients' out of office replies from answering every message. There is
    no ``List-Unsubscribe``, since membership of a forwarding address follows
    from group membership and cannot be ended by the recipient. A
    ``restricted`` list, which only some senders may write to, says
    ``List-Post: NO`` (RFC 2369).
    """
    original_from, display_name, author = _mailbox(message, "From")
    try:
        existing_reply_to = message.get("Reply-To")
    except ValueError:
        _text, reply_name, reply_address = _mailbox(message, "Reply-To")
        existing_reply_to = formataddr((reply_name, reply_address))

    for header in STRIPPED_HEADERS:
        del message[header]
    del message["Reply-To"]

    message["From"] = formataddr(
        ("{} {}".format(display_name or author, display_suffix).strip(), list_address)
    )
    if existing_reply_to:
        message["Reply-To"] = existing_reply_to
    elif author:
        message["Reply-To"] = formataddr((display_name, author))
    if author:
        message["X-Original-From"] = original_from
    message["X-Loop"] = loop_token or list_address
    if is_list:
        for header in LIST_HEADERS:
            del message[header]
        local_part, _at, domain = list_address.partition("@")
        message["List-Id"] = "<{}.{}>".format(local_part, domain)
        message["List-Post"] = "NO" if restricted else "<mailto:{}>".format(list_address)
        message["Precedence"] = "list"
    return message


def referenced_ids(message):
    """The message ids in ``In-Reply-To`` and ``References``, most recent first."""
    ids = []
    for header in ("In-Reply-To", "References"):
        for value in message.get_all(header, []):
            ids.extend(MESSAGE_ID.findall(str(value)))
    ids.reverse()
    return list(dict.fromkeys(ids))[:MAX_REFERENCES]


def is_auto_reply(message, answers_our_copy):
    """Detect an out of office reply or another automatic answer to a message.

    Only answers count, not every mail no person wrote: newsletters
    (``Precedence: bulk``), notifications and password resets
    (``Auto-Submitted: auto-generated``) and posts of other mailing lists are
    ordinary mail for whoever receives them. RFC 3834 asks responders not to
    answer such mail; it does not ask anyone to drop it.

    An answer is ``Auto-Submitted: auto-replied``, or a reply that a vacation
    responder marked its own way (``X-Autoreply`` and the like, or a
    ``Precedence`` of ``bulk``, ``junk`` or ``auto_reply``) to a copy we
    forwarded: ``answers_our_copy`` is called with the referenced message ids.
    A mailing list post (with a ``List-Id``) is never taken for one, since
    people on other lists answer threads we forwarded as well. Returns
    ``(automatic, reason)``.
    """
    auto_submitted = str(message.get("Auto-Submitted", "")).split(";")[0].strip().lower()
    if auto_submitted == "auto-replied":
        return True, "Auto-Submitted: auto-replied"
    if auto_submitted or message.get("List-Id") is not None:
        return False, ""

    precedence = str(message.get("Precedence", "")).strip().lower()
    if precedence in AUTO_REPLY_PRECEDENCE:
        marker = "Precedence: {}".format(precedence)
    else:
        marker = next((header for header in AUTO_REPLY_HEADERS if header in message), None)
        if marker is None:
            return False, ""
    ids = referenced_ids(message)
    if ids and answers_our_copy(ids):
        return True, "{} in reply to a forwarded copy".format(marker)
    return False, ""


def is_loop(message, loop_token, max_received=25):
    """Detect a message that is circling back to us.

    Two independent signals: our own ``X-Loop`` marker coming back, and an
    implausible number of ``Received`` headers, which catches loops through
    forwarders that drop unknown headers.
    """
    for value in message.get_all("X-Loop", []):
        if value.strip().lower() == loop_token.lower():
            return True, "X-Loop"
    if len(message.get_all("Received", [])) > max_received:
        return True, "too many Received headers"
    return False, ""


def serialize(message):
    """Render the message for transmission over SMTP."""
    return message.as_bytes(policy=policy.SMTP)
