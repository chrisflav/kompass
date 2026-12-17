.. _development_manual/mail_routing:

============
Mail routing
============

Kompass resolves incoming mail itself. The MTA receives a message, hands it to
the ``lmtp`` service over LMTP, and kompass decides who it goes to, rewrites it
and sends the copies back out. The MTA keeps no forwarding rules of its own.

Why kompass routes
==================

The forwarding targets live in kompass: :class:`~mailer.models.EmailAddress`
resolves to individual members and to whole groups, and a member's personal
address resolves to whatever external address they configured. Answering the
question inside kompass means there is no rule set to export, synchronise or
invalidate, and no second system holding a stale copy of the membership.

Personal addresses and configured addresses use the same code path. A personal
address is simply a :class:`~mailer.routing.Route` with a single target.

Besides members and groups, a configured address can forward to plain external
addresses (``to_external``), for example a mailbox the section keeps with
another provider. They are targets like any other: a member's address and an
external one that name the same mailbox (compared case insensitively) get one
copy. An external address may not be in ``settings.DOMAIN``: mail there comes
back to the router, so forwarding to one of our own addresses is what members
and groups are for, and a pair of addresses naming each other would loop. A
loop through a third party (an external mailbox forwarding back to us) is
caught by ``X-Loop`` like any other, see `Lists and automatic replies`_.
At most ``[mail] max_external_forwards`` (10) external addresses are allowed
per address, since each of them gets a copy of every message. Editing them
needs ``mailer.change_emailaddress``, the same as the address's other targets.

Some local parts belong to the operators rather than to a member: certificate
authorities validate a domain through ``admin@``, ``hostmaster@`` or
``postmaster@``, and abuse and DMARC reports go to ``abuse@`` and ``dmarc@``.
No login may take such a name as its username (``reserved_local_parts``, see
`Configuration`_), and mail to one is never forwarded to a login that got hold
of it before. The bounce local part and the local parts of the configured
section and sending addresses in ``settings.DOMAIN`` are always reserved. A
configured address may use these names; that is how an operator routes them
somewhere on purpose.

Why the message is rewritten
============================

A forwarded message keeps its author's ``From:`` domain but is transmitted by
us. The author's SPF record does not cover our server, and their DKIM signature
rarely survives the relay, so the receiver applies the author's DMARC policy and
rejects the mail. This is not a misconfiguration that can be tuned away; it is
what forwarding does.

Every forwarded message therefore takes our own address as ``From:``, with the
author moved to ``Reply-To:`` and named in the display name, exactly as a
mailing list does. ``From:`` then aligns with the SPF and DKIM records we do
control. See :mod:`mailer.munge`.

Why LMTP
========

LMTP (:rfc:`2033`) is the standard hand-off between an MTA and final delivery,
so any MTA can talk to the router and swapping MTAs is a configuration change.

It also carries real status codes, which decides what happens when something
breaks. A database that cannot be reached answers ``451`` and the MTA keeps the
message and retries. An unknown address answers ``550`` and the sender is told.
Neither case can silently swallow a message.

By the time the MTA hands a message to the router it has accepted it, so every
permanent refusal makes the MTA send a bounce to the envelope sender. In spam
that sender is forged, and the bounce hits an innocent third party
(backscatter). The router therefore keeps its refusals after acceptance few:

* Unknown recipients are refused at ``RCPT``, which the MTA can ask about
  while the sender is still connected (see `Postfix`_), so they are refused
  before the message is accepted.
* A sender refused by a list's sender restrictions is only told if our MTA
  verified the envelope sender with a passing SPF check. Otherwise the message
  is accepted and dropped, and the drop is logged.
* Loops and automatic replies to lists are always accepted and dropped (see
  `Lists and automatic replies`_).
* Messages too large for a list are refused with ``552``. The sender has to
  learn that, and a forger gains nothing: every byte of the bounce costs them
  a byte sent.

LMTP expects one reply per accepted recipient after ``DATA`` and the server
library sends exactly one, so the router accepts a single recipient per
transaction and answers ``452`` to any further one. The MTA then delivers those
separately. Setting ``lmtp_destination_recipient_limit = 1`` avoids the extra
round trip, but nothing breaks without it.

Bounces
=======

Each copy leaves with its own envelope sender,
``bounce+<token>@<domain>``, recorded as a
:class:`~mailer.models.DeliveryAttempt`. A bounce arriving hours later carries
that token back, so it identifies exactly one target address rather than
landing in a shared mailbox.

Repeated permanent bounces suspend the address
(``hard_bounce_limit``), which stops kompass from sending to a
mailbox that no longer exists. Suspended addresses are listed in the frontend
under *Zustellstatus* (``/mailer/delivery-states``) and can be reactivated there,
or over the API with ``POST /api/mailer/delivery-states/reactivate``. An address
can also be suspended by hand there ("Adresse sperren",
``POST /api/mailer/delivery-states/suspend``).

Every forwarded copy is recorded, and the frontend lists them under
*Zustellprotokoll*. Records older than ``delivery_attempt_retention_days``
(default 90, never less than ``duplicate_window_days``) are deleted every night
by the ``mailer: prune delivery attempts`` beat task; a bounce for a deleted
copy is ignored.

Retries and duplicates
======================

The MTA queue is the only queue. When a copy cannot be delivered the router
answers ``451`` and the MTA redelivers the whole message later, including the
targets that already succeeded. Those are recognised by their
:class:`~mailer.models.DeliveryAttempt` and skipped, so a deferral never
duplicates mail. A message that arrives without a ``Message-ID`` is keyed by a
hash of its content instead, so that it too replays safely.

The same message can also arrive for two addresses that share a target, in
two transactions handled at the same time. Each copy is sent while its record
is locked, so the second transaction waits for the first and then skips the
copy rather than sending it twice.

That key is the sender's, and nothing stops one from reusing it, so the record
only suppresses a repeat for ``duplicate_window_days``. Beyond that the message
is delivered again rather than silently dropped forever.

A relay that refuses a recipient outright with a ``5xx`` is not a deferral: the
address is recorded as having hard bounced, exactly as if the report had come
back later, and the remaining targets still go out. That copy is not tried again
when the message is retried for another target.

A relay that refuses the message content with a ``5xx`` after accepting the
recipient gives up that copy: it is recorded, not tried again, and does not
count against the address, since the content is not its fault.

Every other failure is a deferral and never counts against the address: a
``4xx`` for the recipient or the content (the relay rate limiting,
greylisting, a local problem), the relay refusing our envelope sender, or not
being reachable at all. Once the relay as a whole is unavailable (a connection
failure, a refused sender, or ``421``) the remaining copies are deferred
without being tried.

All copies of a message go out over one connection to the relay. Relays often
close a connection after a number of messages, or answer ``421``; the router
then opens a new connection once per message and carries on. Should that one
fail as well, the remaining copies wait for the retry.

Lists and automatic replies
===========================

Copies forwarded by an address with configured targets (rather than a
member's personal address) carry ``List-Id: <name.domain>``,
``List-Post: <mailto:name@domain>`` and ``Precedence: list``, replacing such
headers from any list the message came through. Mail clients can filter on
them, and out of office replies and other auto responders do not answer them.
An address only some senders may write to says ``List-Post: NO``
(:rfc:`2369`). There is no ``List-Unsubscribe``: who receives a forwarding
address follows from group membership and cannot be ended by the recipient.

Some auto responders answer anyway. Their replies to an address with more
than one target are accepted and dropped, since one member's out of office
reply would otherwise reach every other member, whose own replies would answer
it in turn. A reply counts as automatic if it says ``Auto-Submitted:
auto-replied`` (:rfc:`3834`), or if it answers (``In-Reply-To`` or
``References``) a message we forwarded copies of and is marked the way
vacation responders do it: ``Precedence`` ``bulk``, ``junk`` or
``auto_reply``, or an ``X-Autoreply`` or ``X-Autorespond`` header. A message
with a ``List-Id`` is never taken for one.

Other mail no person wrote is delivered like any other: newsletters
(``Precedence: bulk``), password resets, invoices and notifications
(``Auto-Submitted: auto-generated``), and posts of mailing lists an address is
subscribed to (``Precedence: list``). :rfc:`3834` asks responders not to
answer such mail, not lists to drop it. Addresses with a single target, such
as ``info@`` forwarding to one person, and personal addresses get every
message, auto replies included.

Loops are dropped for every address: a message carrying our own ``X-Loop``
for the address, which every forwarded copy gets, or more ``Received``
headers than ``[mail] max_received_headers`` (25).

Out of office replies to a forwarded copy are addressed to its envelope
sender, the bounce address. Only delivery status notifications
(``multipart/report`` with a ``message/delivery-status`` part) are recorded as
bounces there; everything else is accepted and ignored.

Limits
======

A message to an address with several targets goes out once per target, so
anybody who may write to an open list can make kompass send many times what they
sent. Three things keep that in check:

* An address with more than one target refuses messages larger than
  ``max_list_message_size`` (default 10 MiB) with ``552``. Personal addresses and
  single-target forwards keep ``max_message_size`` (default 50 MiB), which the
  LMTP endpoint enforces for everything.
* Forwarded copies are counted per envelope sender (``sender_copies_per_hour``,
  default 1000) and per local address (``address_copies_per_hour``, default
  2000) over a fixed hour. Only copies actually sent count: those a retry
  finds delivered already, or that are deferred again, do not. Mail that would
  pass either count is deferred with
  ``450`` at ``RCPT``, so the MTA keeps it and delivers it once the hour is
  over; nothing is lost. A message is always let through while its counts are
  at zero, so a list with more targets than the limit still works. ``0`` turns
  a limit off. The counts live in the cache (memcached); without it nothing is
  counted.
* Transactions are handled in parallel, each in a worker thread of its own, so
  one large message no longer holds up all other incoming mail.

Note that whoever floods an open list can use up its hourly count and so delay
legitimate mail to it by up to an hour. Restricting the senders of a list (see
`Sender authentication`_) is the way to rule that out.

Configuration
=============

.. code-block:: toml

   [mail]
   lmtp_host = "0.0.0.0"
   lmtp_port = 8024
   authserv_id = "mx.your-domain.example"
   bounce_local_part = "bounce"
   munge_display_suffix = "via Kompass"
   hard_bounce_limit = 3
   duplicate_window_days = 7
   max_message_size = 52428800
   max_list_message_size = 10485760
   sender_copies_per_hour = 1000
   address_copies_per_hour = 2000
   delivery_attempt_retention_days = 90
   max_external_forwards = 10
   reserved_local_parts = ["abuse", "admin", "administrator", "dmarc", "hostmaster",
                           "mailer-daemon", "noc", "no-reply", "noreply", "postmaster",
                           "root", "security", "ssladmin", "webmaster"]

``munge_display_suffix`` is what recipients see: a message forwarded through
``info@`` arrives as ``Max Mustermann via Kompass <info@…>``, so set it to
something that names the association.

``reserved_local_parts`` replaces the default list shown above; the bounce local
part and the configured section and sending addresses are reserved in any case.
Logins that already have such a username keep it, but their personal address
no longer receives mail.

``authserv_id`` is mandatory as soon as any address restricts its senders; see
`Sender authentication`_. Without it every message to such an address is
refused.

The router only accepts recipients in ``settings.DOMAIN``; anything else is
refused with ``550``, so the endpoint cannot be used as an open relay by
something else that can reach it. Keep the MTA's accepted domains in step with
that setting.

Sender authentication
=====================

An address can be limited to internal senders (``internal_only``) or to the
members of some groups (``allowed_senders``). The envelope sender
(``MAIL FROM``) such a check would compare is only what the connecting client
claims, and anybody can claim to be the chair. The forwarded copy then leaves
under our own ``From:``, signed and SPF aligned for our domain, which makes a
spoofed message to a restricted list more convincing than the original forgery.

The router therefore only lets a message through to a restricted address when
all of the following hold:

* the envelope sender is not empty. ``MAIL FROM:<>`` is refused already at
  ``RCPT`` with ``550``;
* the envelope sender passes the configured restriction;
* the message has exactly one ``From:`` address, and it is the envelope sender;
* an ``Authentication-Results`` header (:rfc:`8601`) whose authserv-id is the
  configured ``authserv_id`` reports, for the sender's domain, a ``dmarc=pass``
  (``header.from``), an ``spf=pass`` (``smtp.mailfrom``) or a ``dkim=pass``
  (``header.d``). The domains must match exactly.

Otherwise the message is not forwarded. If our MTA verified the envelope
sender with SPF, the router answers ``550 5.7.1`` after ``DATA`` and the sender
is told why. Otherwise it accepts the message and drops it, since a bounce
would go to whoever the forger named (see `Why LMTP`_). The null sender is
refused already at ``RCPT``: a bounce to it is never sent. Personal addresses
and addresses without sender restrictions are not affected.

This makes two requirements of the MTA **mandatory**:

1. It must verify SPF, DKIM and DMARC of incoming mail, for example with
   OpenDKIM, OpenDMARC and an SPF policy service, and record the results in
   ``Authentication-Results`` headers with one fixed authserv-id. Configure
   the same value as ``authserv_id`` in kompass (OpenDKIM and OpenDMARC both
   call the setting ``AuthservID``).
2. It must remove every ``Authentication-Results`` header carrying that
   authserv-id from incoming mail before adding its own. Otherwise a sender
   simply writes the verdict themselves.

Verify the second point after every change of the MTA configuration: send a
message from outside that already carries
``Authentication-Results: <authserv_id>; dmarc=pass header.from=<some domain>``
and check, with ``postcat`` or in a mailbox it reaches, that the header is
gone and only the MTA's own result remains.

Members who write from a domain without SPF, DKIM or DMARC, or through a
forwarder that rewrites the envelope sender, cannot write to restricted
addresses. That is the price of not accepting forgeries. Without SPF they are
not even told, so look for "Dropping mail from unverified sender" in the
``lmtp`` service log when a member's mail does not arrive.

Rejecting forgeries already at SMTP time, before the message is accepted,
is better still: a policy service or milter in the MTA that refuses failed
DMARC on mail to restricted addresses saves the bounce the router would
otherwise cause. It complements the router's check, it does not replace it.

Mail server setup
=================

What has to be true
-------------------

The MTA has exactly two jobs. It must accept mail for the domain and hand it
to the router over LMTP, and it must hand the bounces back the same way. It
holds no forwarding rules, no alias tables and no recipient lists.

Bounces need no separate route. They are addressed to
``bounce+<token>@<domain>``, which is the same domain as everything else, so
whatever delivers ordinary mail to the router delivers those too. The router
splits the ``+<token>`` itself and does not depend on the MTA's
``recipient_delimiter``; it only matters that the delimiter in
``bounce_local_part`` addresses is the ``+`` the router expects.

Reaching the router
-------------------

The ``lmtp`` service listens on port 8024. How the MTA reaches it depends on
where it runs.

Running in the same compose project, the service name resolves directly and
nothing else is needed. Running as its own compose project — which the
`Kompass-tailored mailserver`_ does — the router has to join that project's
network, so declare it as external and attach the service to both:

.. code-block:: yaml

   services:
       lmtp:
           <<: *kompass
           entrypoint: /app/docker/production/entrypoint-lmtp.sh
           volumes:
             - ./config:/app/config:ro
           networks:
             - main
             - backend
             - mailserver
           extra_hosts:
             - "host:10.26.42.1"

   networks:
     mailserver:
       external: true
       name: <mail server compose project>_main

Compose gives the service its own name as a network alias on each network, so
the MTA addresses it as ``lmtp``. Do not publish port 8024 on the host: the
router forwards under a ``From:`` we sign, and anything that can reach the port
can have mail sent under it. Restricting recipients to ``settings.DOMAIN``
limits the damage but is not an authentication mechanism.

With ``lmtp_host = "0.0.0.0"`` (the default) the router listens on every
network its container is on: ``main`` and ``backend``, which only the Kompass
containers join, and the mail server's. To accept connections on the mail
server's network alone, give the container a fixed address there and listen on
that:

.. code-block:: yaml

   services:
       lmtp:
           networks:
             main:
             backend:
             mailserver:
               ipv4_address: 172.30.0.24

.. code-block:: toml

   [mail]
   lmtp_host = "172.30.0.24"

The address has to lie in the subnet of the mail server's network
(``docker network inspect <mail server compose project>_main``).

Postfix
-------

Point final delivery for the virtual domain at the router:

.. code-block:: console

   virtual_transport = lmtp:inet:lmtp:8024

That single setting replaces delivery to dovecot. Two more are worth having:

.. code-block:: console

   lmtp_destination_recipient_limit = 1
   recipient_delimiter = +

The first avoids a needless round trip, because the router takes one recipient
per transaction and defers the rest with ``452``. The second is conventional
rather than required, for the reason given above.

Keep ``reject_unverified_recipient`` in ``smtpd_recipient_restrictions``, with
an ``address_verify_map`` to cache the answers. It probes the router with
``RCPT``, which answers authoritatively for every address, so mail to an
unknown address is refused while the sender is still connected. Without it
the MTA accepts such mail first and then sends a bounce to whatever sender it
claimed.

Nothing else in the MTA needs to know about kompass. In particular the sieve
rules that used to query the database, and the scripts they called, are dead
once ``virtual_transport`` points here and should be removed rather than left
to rot next to a live config.

Filtering still belongs in the MTA. The router forwards what it is given, and
a message relayed to twenty external mailboxes under a ``From:`` we sign is
exactly what a spam filter is for.

Verifying it
------------

Check that the router resolves addresses before sending anything through it.
From a shell that can reach port 8024:

.. code-block:: python

   import smtplib

   class LMTP(smtplib.SMTP):
       def lhlo(self, name=""):
           self.putcmd("lhlo", name or self.local_hostname)
           return self.getreply()

   s = LMTP("lmtp", 8024)
   s.lhlo("probe")
   s.mail("probe@example.org")
   print(s.rcpt("info@your-domain.example"))       # 250, a configured address
   print(s.rcpt("nobody@your-domain.example"))     # 550, unknown
   print(s.rcpt("info@somewhere-else.example"))    # 550, wrong domain

A ``RCPT`` probe resolves the address without delivering anything, so it is
safe against a list with real members behind it.

Then send one real message and follow it. In the MTA log the inbound delivery
should end at the router, and a second queue entry should leave with a bounce
address as its envelope sender:

.. code-block:: console

   to=<info@your-domain.example>, relay=lmtp[…]:8024, status=sent (250 2.0.0 Forwarded)
   from=<bounce+…@your-domain.example>, size=…, nrcpt=1 (queue active)

Seeing the first line without the second means the router accepted the message
and then dropped it, which it does for a loop, an automatic reply to a list, a
sender it may not forward and could not tell, or a suppressed duplicate — all
are logged by the ``lmtp`` service.

What the replies mean
---------------------

The status code the router returns is the whole operational interface, so it
is worth knowing what each one is telling you.

.. list-table::
   :header-rows: 1
   :widths: 20 80

   * - Reply
     - Meaning
   * - ``250 Forwarded``
     - Every copy was handed to the outgoing server.
   * - ``250 Bounce recorded``
     - A delivery report was matched to its target address.
   * - ``250 Accepted and dropped``
     - Deliberately not forwarded: a loop, an automatic reply to a list, a
       sender who may not write to the address and whom a bounce might not
       reach, or a message to a bounce address that is not a delivery report.
       The ``lmtp`` service log says which.
   * - ``451``
     - Something temporary: the database is unreachable, or the outgoing
       server would not take a copy. The MTA keeps the message and retries;
       copies that already went out are not repeated.
   * - ``452``
     - A second recipient in one transaction. The MTA delivers it separately.
   * - ``550``
     - The address does not exist or is not in our domain, or a restricted
       address does not accept the null sender. After ``DATA``,
       ``550 5.7.1`` means an SPF verified sender may not write to the address
       (see `Sender authentication`_). Permanent, and the sender is told.
   * - ``552``
     - The message is too large for an address with several targets.

A message that keeps coming back with ``451`` is the one case worth watching:
the MTA will retry it until its queue lifetime expires, so check the ``lmtp``
service log for the underlying error rather than waiting for the bounce.


Who gets which mail
===================

Support is regularly asked why someone, often a youth leader of a new group,
gets neither the mail to a section address nor the waiting list
notifications. The two are unrelated mechanisms: an address forwards only to
what is configured on it, the notifications follow who leads the group.

Mail to a configured address
----------------------------

A configured address (:class:`~mailer.models.EmailAddress`, *Kommunikation* >
*E-Mail-Adressen*) forwards to exactly what is configured on it, see
:func:`mailer.routing.resolve`:

- ``to_members``: each member's own ``email``,
- ``to_groups``: the ``email`` of every **member** of each group
  (``group.member_set``). A group's youth leaders (``Group.leiters``) are not
  necessarily its members, so naming a group reaches the children, and its
  leaders only if they are members too. To
  reach all youth leaders, name the group ``settings.YOUTH_LEADER_GROUP``
  (*Jugendleiter*): only its members can be picked as leaders, so a new
  group's leaders are in it,
- ``to_external``: plain external addresses.

There is no automatic mechanism: creating a group, or making someone its
leader, changes no address. ``allowed_senders`` and ``internal_only`` only
restrict who may write to the address, never who receives it. An address with
an ``external_email`` is delivered by another provider and forwards nothing.
A forwarding target that is suspended (see below) gets no copies.

Waiting list notifications
--------------------------

When a waiter answers an invitation to a group, the duty notifications
``invitation.confirmed``, ``invitation.rejected`` and
``invitation.left_waitinglist`` (:mod:`notify.triggers`, seeded by
``notify/0004_seed_duty_rules``) go to the youth leaders of the invited group
(``Group.leiters``) and to the member who sent the invitation
(``created_by``). A waiter who leaves the waiting list on their own, with the
leave link or by declining an invitation and leaving, is reported with
``invitation.left_waitinglist`` for every invitation still open (neither
declined nor expired), and for the declined one, so the leaders and inviter of
each such group learn of it. The fourth duty notification,
``registration.ready``, tells the youth leaders of a new member's groups that
a registration waits for their confirmation.

Who leads the group is read when the waiter answers, not when they were
invited, so a leader added in between is notified. The text's values and the
recipients are taken in that moment, and the mails are sent after the
transaction commits; leaving the list deletes the waiter and their
invitations, and registering through an invitation deletes the waiter, before
the mails go out, so the mails do not need them any more. The mails go to the
member's ``email`` only, they cannot be opted out of, and they need no
account.

Nobody else is notified: not the group's ``contact_email`` and not a section
address. The contact address is copied (``Cc``) on the invitation to the
waiter itself and is named in its text, so the waiter's reply goes there, and
it then forwards like any configured address. Being named as ``Reply-To`` or
in a text never makes anyone a recipient of anything.

What to check on an instance
----------------------------

#. **The address's forwarding targets**: on the address's page, whether the
   person is among *Weiterleiten an Teilnehmende*, is a member of one of the
   groups under *Weiterleiten an Gruppen* (being their leader is not enough), or
   is an external target. Whether the member's own ``email`` is the mailbox
   they read.
#. **The member's notifications**: they are a leader of the invited group
   (*Gruppen* > the group > leaders) and have an ``email``. The duty rules
   must exist and be active (*Verwaltung* > *Benachrichtigungen*). Each
   dispatch of a rule is recorded as the audit event ``notification.sent``
   with the number of recipients (``recipients``, and ``skipped`` for those
   left out), under *Verwaltung* > *Protokoll*: an entry with no recipients
   means the rule found nobody to tell. Who exactly got it is in
   ``notify.NotificationDelivery`` for 90 days, one row per rule, event and
   member, with ``sent_at`` empty while it is waiting; no page shows it, it is
   reachable from a Django shell only (``python manage.py shell``). A mail the
   outgoing server refused is logged by ``mailer.mailutils``, its rows stay
   without ``sent_at``, and the next morning's digest sends it again, one mail
   per rule and member. For a duty notification the row keeps the text's
   values taken when it happened (``context``, dropped once sent), so the
   digest sends it also when the invitation or waiter is gone by then.
#. **Suspended addresses**: *Kommunikation* > *Zustellstatus*
   (``/kompass/mailer/delivery-states``). An address suspended after repeated
   bounces gets neither forwarded copies nor notifications until it is
   reactivated there.
#. **The forwarding log**: *Kommunikation* > *Zustellprotokoll*
   (``/kompass/mailer/delivery-attempts``) lists every forwarded copy
   (:class:`~mailer.models.DeliveryAttempt`) with its target, whether it was
   sent and whether it bounced; search for the person's address, or filter by
   the local address. It covers forwarded copies only: notifications and
   other mail Kompass writes itself are not in it, and neither is a copy to a
   suspended target nor a message from a sender the address refuses, so for
   those check the ``lmtp`` service log and the outgoing server's log. A message missing from the log never reached the router: see
   `Verifying it`_ for following one through the MTA, and probe the address
   with ``RCPT`` there.

.. _Kompass-tailored mailserver: https://git.jdav-hd.merten.dev/digitales/kompass-mailserver
