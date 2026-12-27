.. _development_manual/design_mail_notifications_registration:

###################################################################
Mail templates, notifications and excursion registration (proposal)
###################################################################

.. note::

   This is a **design proposal**. Phases S1, S2, T1–T4, R1–R5 and N1–N4 are implemented; N5 waits for the permission switch. It covers three
   open issues: mail templates (`#44
   <https://github.com/chrisflav/kompass/issues/44>`_), a generic notification
   system (`#28 <https://github.com/chrisflav/kompass/issues/28>`_) and
   registration for excursions by a personal link (`#120
   <https://github.com/chrisflav/kompass/issues/120>`_). The decisions it needs
   are collected at the end of each section and summarised in
   :ref:`design_mnr/decisions`.

   File and line references are to ``main`` at ``61ff00cf`` (2026-12-11).
   Capabilities are named as in the
   :ref:`permission redesign <development_manual/permissions_redesign>`. Until
   that is switched on (its phase 3), each new capability maps to one new Django
   codename, as given in the tables.

The short version:

* One shared layer in ``mailer``: **recipient sets** (who gets it),
  **templates with placeholders** (what it says) and a **personalised send**
  (one mail per recipient, through the existing Celery mail backend).
* **#44** is that layer plus a template editor and a "choose a template" field in the
  message composer.
* **#28** is a registry of *triggers* in code plus *notification rules* in the
  database (trigger → recipients → template). The ad hoc notifications that
  exist today (new registration; group invitation confirmed, rejected, left)
  become the first four rules.
* **#120** is an *invitation* per (excursion, member) with a random key, sent
  with a template, and a public page where the member registers with one click
  and one free-text answer. The answer goes into the existing participant
  comment.

.. contents::
   :local:
   :depth: 2


0. What exists today
====================

Mail sending
   ``mailer.mailutils.send`` (``mailer/mailutils.py:14``) builds one
   ``EmailMessage`` per recipient and hands them to ``EMAIL_BACKEND``, which is
   ``djcelery_email`` (``jdav_web/settings/components/emails.py:16``). So every
   mail is already sent by Celery, rate-limited to ``10/m`` chunks of 10
   (``CELERY_EMAIL_TASK_CONFIG``, line 20). Every mail carries a
   ``List-Unsubscribe`` header pointing to ``/abmelden``. ``send`` returns
   ``SENT`` when the mails were *queued*, not delivered.

Messages
   ``mailer.Message`` (``mailer/models.py:147``) has a subject (50 characters),
   a body, and recipients as groups, an excursion, a note list and single members.
   ``Message.submit`` (``mailer/models.py:247``) resolves them to members inline
   (lines 250–262), drops members with ``gets_newsletter=False`` (line 263) and
   sends the same text to everybody. ``POST /api/mailer/messages/{id}/submit``
   (``mailer/api/router.py:234``) calls it synchronously after
   ``guard_send_message`` (``mailer/api/guards.py:50``). There are no
   placeholders and no templates.

Fixed mail texts
   37 texts in ``jdav_web/settings/components/texts.py``, each read from the
   operator's ``texts.toml`` by ``get_text`` (``jdav_web/settings/__init__.py:86``)
   with a German default, and filled in with ``str.format`` at the call site
   (``{name}``, ``{link}``, …). Operators can change them, users can't.

Ad hoc notifications (the ones #28 means)
   * New registration ready for a group: ``Member.notify_jugendleiters_about_confirmed_mail``
     (``members/models/member.py:470``) mails every leader of the member's groups
     ``NEW_UNCONFIRMED_REGISTRATION`` with a link to ``/kompass/registrations/{id}``.
     There is no permission check and no account is needed: every leader gets
     it, at ``email`` only.
   * Group invitation confirmed, rejected or left the waiting list:
     ``InvitationToGroup.send_*_notification_to`` and ``notify_left_waitinglist``
     (``members/models/invitation.py:87–178``) mail the inviter
     (``InvitationToGroup.created_by``) and the group leaders, again without a
     permission check and at ``email`` only.
   * Operational mails that are not configurable and should stay so: crisis
     intervention list (``members/models/excursion.py:558``, ``:596``),
     statement summary, material reminders (``equipment``).

Secret-key flows
   Every self-service link (echo, unsubscribe, waiting list, group invitation,
   registration form upload, mail confirmation) uses a **random key stored on
   the row**: ``uuid.uuid4().hex`` in a ``CharField(max_length=32,
   db_index=True)``, often with an expiry (for example ``Member.generate_echo_key``,
   ``members/models/member.py:274``, and ``may_echo``, ``:321``). They are not
   ``django.core.signing`` tokens, and that is good: they can be revoked and used up. The
   public API checks them with ``is_blank_key`` (``members/models/base.py:23``),
   answers ``404`` for an unknown key and is throttled with
   ``SECRET_KEY_THROTTLES`` (``contrib/api/throttling.py:108``,
   ``members/api/public.py``). Links are built with ``flow_link``
   (``mailer/mailutils.py:119``).

Audit
   ``audit.event(name, obj, **data)`` (``audit/__init__.py:25``) records domain
   events from a code registry (``audit/events.py``). Transactional events are
   added on commit (``audit/context.py:320``). Every create and update of an audited
   model is recorded on its own (``audit/capture.py``, field names only).

Participants
   ``NewMemberOnList`` (``members/models/member_on_list.py:10``) links a member
   to an excursion (generic FK) and already has a free-text ``comments`` field
   (line 21).


.. _design_mnr/shared:

1. Shared layer: recipients, templates, personalised send
=========================================================

All three features need the same three things. They go into ``mailer``, next to
``send``, and nothing else in Kompass has to know how mails are built.

1.1 Recipient sets (``mailer/recipients.py``)
---------------------------------------------

.. code-block:: python

   @dataclass
   class RecipientSet:
       groups: list[Group] = ()          # members of these groups
       members: list[Member] = ()        # single members
       excursion: Freizeit | None = None # participants + leaders
       notelist: MemberNoteList | None = None
       dynamic: list[str] = ()           # "leaders_of_object", "creator_of_object", … (#28)

       def members_for(self, obj=None) -> QuerySet[Member]: ...

* ``Message.submit`` lines 250–262 move here unchanged, as the static part.
  ``Message`` keeps its fields and builds a ``RecipientSet`` from them. This is a
  pure refactor PR with no change in behaviour.
* The *dynamic* part resolves relative to an object and is what #28 needs:
  ``leaders_of_object`` (``Group.leiters`` of the object's groups, or
  ``Freizeit.jugendleiter``) and ``creator_of_object`` (``created_by``). Each
  trigger (3.2) says which dynamic sets make sense for it.
  ``created_by`` is **not** part of ``CommonModel`` (``contrib/models.py:7``):
  only the models that declare it have one, today ``Message``
  (``mailer/models.py:181``), ``InvitationToGroup``
  (``members/models/invitation.py:28``) and ``Statement``
  (``finance/models.py:163``). ``Freizeit``, ``NewMemberOnList`` and
  ``MemberTraining`` have none, so ``creator_of_object`` is not offered for
  their triggers. After the permission
  redesign, ``holders_of:<capability>`` ("everyone who may process this
  statement") is a third kind, resolved through ``Grants`` (3.4).
* Addresses: ``email`` plus ``alternative_email`` as ``Message.submit`` does
  today (``mailer/models.py:268–269``), minus
  ``MailDeliveryState.suspended_addresses`` (``mailer/models.py:419``), which
  today only the forwarding path skips. Today's ad hoc notifications go to
  ``email`` only (``members/models/member.py:482``,
  ``members/models/invitation.py:94``). To keep N2 a pure parity change,
  ``kind="notification"`` (1.3) uses ``email`` only. Adding
  ``alternative_email`` to notifications later is its own decision (D-N5).

1.2 Templates and placeholders (``mailer/templating.py``)
---------------------------------------------------------

A template is a subject and a body with ``{placeholder}`` fields, the same
syntax as ``texts.toml``, so operators and users learn one thing.

**Not** ``str.format`` and **not** the Django template engine. ``str.format``
follows attributes and indexes (``{member.user.password}``), and a
user-editable Django template can reach anything in its context. That is the
class of bug fixed for the start page in #454 (M8). Instead, a ``SafeFormatter``
(a ``string.Formatter`` subclass) accepts only bare names. A field with ``.``, ``[``,
a conversion or a format spec is an error. Names are looked up in a flat dict of
strings.

Placeholders are declared in code per **context kind**:

.. list-table::
   :header-rows: 1
   :widths: 20 80

   * - Context kind
     - Placeholders
   * - ``recipient`` (always)
     - ``prename``, ``name``
   * - ``excursion``
     - ``excursion``, ``place``, ``begin``, ``end``, ``excursion_link`` (Kompass page),
       ``leaders``
   * - ``excursion_invitation``
     - ``excursion`` plus ``registration_link``, ``registration_deadline``
   * - ``group``
     - ``group``, ``group_time`` (``Group.get_time_info``), ``contact_email``
   * - one per trigger (#28)
     - declared by the trigger, for example ``statement``, ``amount``, ``link``

Saving a template checks that every placeholder exists for its kind, so a typo
gives a ``422`` at save time and never reaches a recipient. Values are plain text.
Mails stay ``text/plain`` as today, so there is nothing to escape.

1.3 Personalised send (``mailer/outbox.py``)
--------------------------------------------

.. code-block:: python

   def send_personalised(template, recipients, context, *, kind, sender, reply_to=(),
                         per_recipient=None, message_id=None, attachments=()):
       """Render template once per recipient and hand every mail to ``send``."""

* ``send`` already makes one ``EmailMessage`` per address, so personalising costs
  one render per recipient and no extra SMTP traffic.
* ``per_recipient(member)`` adds per-recipient values, for example the
  ``registration_link`` of that member's invitation (#120).
* ``kind`` decides the unsubscribe behaviour, and that difference matters:

  ``newsletter``
     Messages and excursion invitations. Skips ``gets_newsletter=False`` as
     ``Message.submit`` does today. Keeps the ``List-Unsubscribe`` header.
  ``notification``
     #28. Ignores ``gets_newsletter`` (a group leader who unsubscribed from the
     newsletter still needs "new registration"), uses the rule's own opt-out
     link instead (3.6). Sends to ``email`` only, as today's notifications do
     (1.1, D-N5).

* It runs in a Celery task (``mailer.tasks.send_personalised``) whenever the
  recipient list is resolved from data, so a request never renders hundreds of
  mails. Delivery stays rate-limited by ``djcelery_email`` as today. No new rate limit
  is needed for outgoing mail. Per-feature caps are in 2.6 and 3.6.
  The task takes plain data only: the subject and body, member ids, the
  context, and ``per_recipient`` as the dotted path of a function called as
  ``function(member, *per_recipient_args)``.

1.4 Shared, not built
---------------------

* **HTML mail.** Everything stays plain text.
* **Moving the texts.toml texts into the database.** The 37 system texts stay
  operator configuration (D-S1). The shared layer can read them as templates
  later, since they already use the same ``{name}`` syntax.


.. _design_mnr/templates:

2. Mail templates (#44)
=======================

2.1 Goal and users
------------------

Youth leaders and the office write the same mails again and again
("Ausfahrt am …", "Gruppenstunde fällt aus", "Infos zur JVV"). A template is
chosen in the composer, fills in subject and body, and fills in the excursion or
group details. Users: anybody with ``messages.create``. Editors of shared
templates: the office or whoever Christian names.

2.2 Data model
--------------

``mailer.MailTemplate`` (one migration in ``mailer``):

.. list-table::
   :header-rows: 1
   :widths: 25 75

   * - Field
     - Meaning
   * - ``name`` ``CharField(80)``
     - shown in the picker
   * - ``subject`` ``CharField(50)``
     - same length as ``Message.subject`` (rendered values can overflow. The
       composer truncates and warns, 2.3)
   * - ``body`` ``TextField``
     -
   * - ``context_kind`` ``CharField(32, choices)``
     - ``none`` / ``excursion`` / ``group`` / ``excursion_invitation``
       (1.2). Which placeholders are allowed and which object the composer asks for.
   * - ``shared`` ``BooleanField``
     - visible to everyone with ``messages.create``. Otherwise only to the creator.
   * - ``created_by`` ``FK Member, SET_NULL``
     - declared on the model, as ``Message.created_by`` (``CommonModel`` has
       no such field). Scope ``own``.
   * - ``archived`` ``BooleanField``
     - hidden from the picker, kept for messages that reference it

``Message`` gains ``template = FK(MailTemplate, null, SET_NULL)`` (where the
text came from, shown in the message detail) and ``personalised =
BooleanField(default=False)``. Only a personalised message replaces
``{prename}``/``{name}`` per recipient at send time. Existing messages and
messages typed by hand are sent exactly as today, because a ``{`` in a
hand-written mail must not suddenly become an error (D-T2).

As built (T3): the API sets ``personalised`` on every save of a message, to
"has a ``template`` and its subject or text names ``{prename}`` or ``{name}``"
(``templating.personalisable``). ``Message.submit`` then sends through
``outbox.send_personalised(kind="newsletter")``. Only these two exact fields are
filled in. Every other brace, ``{excursion}`` left in by hand included, is sent
as written (``templating.recipient_template``), because a draft is no template:
a rendered value or the user may have put any brace into it. A personalised
message gives each mail its own ``Message-ID`` and skips suspended addresses, as
``send_personalised`` does. Two members who share an address get one mail
each, each with their own name. All other messages still go through ``send``
unchanged. At "Senden" the SPA warns about ``{placeholders}`` that will be sent
as written.

The template link is dropped when the user replaces the whole text in one
edit, by clearing it or typing or pasting over it (at most a tenth of the old
text kept). Editing parts of it keeps the link.

2.3 API and SPA
---------------

.. list-table::
   :header-rows: 1
   :widths: 45 55

   * - Endpoint
     - Purpose
   * - ``GET /api/mailer/templates?context_kind=``
     - picker. Shared plus own, archived only with ``?archived=1``.
   * - ``GET/POST/PUT/DELETE /api/mailer/templates[/{id}]``
     - editor. ``DELETE`` archives when messages reference it.
   * - ``GET /api/mailer/templates/placeholders``
     - the catalogue from 1.2, for the editor's help panel
   * - ``POST /api/mailer/templates/{id}/render`` ``{excursion_id | group_id}``
     - returns subject and body with the *object* placeholders filled in and
       ``{prename}``/``{name}`` left in. The composer puts that into the draft, and the
       user edits it from there. An excursion must be one the caller may view; a group
       one the caller may address (``GET /api/mailer/recipient-groups``). A group's
       placeholders are the group's own data, so listing its members is enough.

A message names a *shared* template to everyone who may view it. A
*personal* template is named only to its creator and to holders of
``mail_templates.manage``, the same people who see it in the template list.
Other viewers get ``{"id": …, "name": null}``. The id stays, so saving the
message keeps the link and the personalisation.

The render goes into a normal ``Message`` draft. The template is a starting
point, not a live link, so the existing message endpoints, guards and the
``message.sent`` audit event need no change. ``message.sent`` gains
``template=<id>`` in its data.

SPA (``frontend/src/features/mailer``):

* ``templates.tsx``: list and editor with a placeholder panel and a preview
  against a sample excursion or group.
* ``messages.tsx`` composer: a "Vorlage" select. For kind ``excursion`` or ``group`` it
  asks for the object, or takes it from the recipient field when the message
  goes to exactly one excursion or group.
* Excursion page (``features/activities/Excursions.tsx``): "Mail an
  Teilnehmende" opens the composer with ``to_freizeit`` set and the picker
  filtered to ``excursion``. This replaces the admin's ``send_mail_to`` action
  (``members/admin.py:474``) for this case.

2.4 Permissions
---------------

.. list-table::
   :header-rows: 1
   :widths: 30 15 55

   * - Capability
     - Scopes
     - Covers (interim codename)
   * - ``messages.create`` (exists)
     - —
     - use shared templates, create and edit *own* templates
   * - ``mail_templates.manage`` (new)
     - all
     - create, edit, archive *shared* templates and other people's
       (``mailer.manage_mailtemplate``)

Rendering against an excursion or group needs ``excursions.view`` /
``groups.view`` on that object (the same check as opening it). A template never
shows more than its user could already see.

2.5 Privacy and audit
---------------------

Templates hold no personal data. Placeholders are filled from objects the user
may view, and per-recipient values only at send time, in the worker. Writes to
``MailTemplate`` are recorded by ``audit.capture`` without further work. No new
event.

2.6 Mail sending
----------------

Unchanged path: ``Message.submit`` → ``send_personalised(kind="newsletter")``
→ ``send`` → ``djcelery_email``. Moving ``submit`` itself into a Celery task
(so a send to 400 members doesn't hold the request) is worth doing but is a
separate change in behaviour, because the result becomes "queued" instead of
``SENT``/``PARTLY_SENT``. It is listed as T4 with its own decision (D-T3).

As built (T4): ``Message.send_state`` is ``""`` (never sent), ``queued``,
``sending``, ``sent``, ``partly_sent`` or ``failed``, with
``send_state_changed_at``. ``POST …/submit`` and the admin's *Senden*
call ``Message.enqueue``, which moves the message to ``queued`` in one
conditional update (refused while it is ``queued`` or ``sending``) and starts
``mailer.tasks.send_message`` after the commit. The task claims the message by
moving it from ``queued`` to ``sending`` the same way, so a task delivered twice
sends nothing the second time, and then calls ``Message.submit``, which sets
``sent`` or ``failed``. A message on its way out cannot be changed, deleted or
sent again. The endpoint answers with the queued message, and the SPA polls it
until it is done and reports the outcome. A message already sent may still be
sent again on purpose, as the admin always allowed. ``personalised`` is decided
in ``Message.save``, and ``message.sent`` counts the mails actually sent.

The state changes only by conditional updates (``Message.set_send_state``):
``Message.save`` leaves ``send_state`` and ``send_state_changed_at`` out, so an
edit loaded before the message was queued cannot reset it and allow a second
send, and ``submit`` records its outcome by an update, so a message deleted
meanwhile is not written back. The admin refuses to change or delete a message
on its way out, or its attachments, as the API does.

Sending is **at most once**: a crash after the claim means the message is not
sent, never that it is sent twice, since some of its mails may already have
gone out. Every error in the task after the claim ends in ``failed`` (or in the
outcome ``submit`` already recorded); if the broker refuses the task when the
transaction commits, the message is marked ``failed`` at once. A worker killed
while sending, or a task the broker lost, leaves the message ``queued`` or
``sending``: the beat task ``mailer.tasks.fail_stale_messages`` (every ten
minutes, scheduled by migration ``mailer.0019``) marks such a message ``failed``
once its state is older than ``Message.STALE_AFTER`` (30 minutes), and it can
then be sent again by hand. The SPA polls a message being sent every second at
first and less often the longer it takes, at most every 30 seconds.

2.7 Interplay
-------------

#28 rules point at a ``MailTemplate`` (kind = the trigger). #120 invitations
use kind ``excursion_invitation``, which requires ``{registration_link}``.

2.8 Alternatives considered
---------------------------

* **Django templates in the database.** More powerful, but a user-editable
  template engine is a privilege escalation path (M8, #454). Rejected.
* **Templates as live links**, with the message re-rendered at send time. Edits to the
  template would change drafts behind the user's back. Rejected. The draft is
  a copy.
* **Personal templates only.** Simpler, but the office's
  templates are the point of #44. Shared templates with a ``manage`` capability are
  cheap.

2.9 Phases
----------

.. list-table::
   :header-rows: 1
   :widths: 6 64 12 18

   * - #
     - PR
     - Risk
     - Depends on
   * - S1
     - Shared layer part 1: ``recipients.py`` (extract from ``Message.submit``, no
       behaviour change), ``templating.SafeFormatter`` and the placeholder registry, with unit tests.
     - low
     - —
   * - T1
     - ``MailTemplate`` model, migration, API, capability codename, tests.
     - low
     - S1
   * - T2
     - SPA: template editor, composer picker, "Mail an Teilnehmende".
     - low
     - T1
   * - T3
     - ``Message.personalised`` + ``outbox.send_personalised`` for
       ``{prename}``/``{name}``.
     - medium (changes what is sent)
     - T1, D-T2
   * - T4
     - ``submit`` in a Celery task, SPA shows "wird versendet".
     - medium
     - D-T3

2.10 Decisions needed
---------------------

Decided by Christian on 2026-12-11: all recommendations.

D-T1
   Who may edit **shared** templates? *Recommendation:* a new
   ``mail_templates.manage``, given to the office role. Everyone with
   ``messages.create`` keeps personal templates.
D-T2
   Per-recipient placeholders (``{prename}``) at send time, opt-in per message?
   *Recommendation:* yes, only for messages created from a template
   (``personalised=True``). Hand-written messages stay byte-for-byte as today.
D-T3
   Send messages from a Celery task instead of in the request? *Recommendation:*
   yes, as T4, after T1–T3. Not needed for #44 itself.


.. _design_mnr/notifications:

3. Notification system (#28)
============================

3.1 Goal and users
------------------

"When X is created (or happens), mail a configured set of people." Examples
from the issue: new statement, new registration for a group (ad hoc today), new
excursion, new training. Configured by whoever administers Kompass. Received by
group leaders, the office, the treasurers.

3.2 Triggers (code) and rules (data)
------------------------------------

The issue asks for something generic "applicable to all models". Fully generic,
"any model, any field change", is easy to build and hard to make safe: the mail would
have to show an arbitrary object to recipients that may not be allowed to see it.
The proposal is generic in the **machinery**, with each event **declared** in
code in three lines:

.. code-block:: python

   # notify/triggers.py
   TRIGGERS = [
       # duty triggers: today's ad hoc mails, no view filter (see below)
       Trigger("registration.ready", Member,
               view=None, dynamic=["leaders_of_object"],
               context=lambda m: {"group": ..., "link": kompass_link(f"/registrations/{m.pk}")},
               default_text="NEW_UNCONFIRMED_REGISTRATION"),
       Trigger("invitation.confirmed", InvitationToGroup, view=None,
               dynamic=["leaders_of_object", "creator_of_object"], ...),
       Trigger("invitation.rejected", InvitationToGroup, view=None,
               dynamic=["leaders_of_object", "creator_of_object"], ...),
       Trigger("invitation.left_waitinglist", InvitationToGroup, view=None,
               dynamic=["leaders_of_object", "creator_of_object"], ...),
       # configurable triggers: recipients filtered by ``view`` (3.4)
       Trigger("statement.submitted", Statement, view="statements.view",
               dynamic=["leaders_of_object", "creator_of_object"], ...),
       Trigger("excursion.created", Freizeit, view="excursions.view",
               dynamic=[], ...),        # no created_by on Freizeit
       Trigger("training.created", MemberTraining, view="trainings.view",
               dynamic=[], ...),        # no created_by on MemberTraining
       Trigger("excursion.participant_registered", NewMemberOnList,
               view="excursions.view", dynamic=["leaders_of_object"], ...),  # #120
   ]

A trigger declared with ``view=None`` is a **duty trigger**. It reaches
exactly the people the object itself names (its dynamic sets), with or
without an account, as the ad hoc mails do today. Rules on a duty trigger may
**not** have static recipients (``to_groups``, ``to_members``): the editor and
the API refuse them. So ``view=None`` cannot be used to send a registration
link to a group that may not see it, and the view filter (3.4) still holds for
everything a rule adds.

A trigger fires from one of two sources:

* **Domain events**: ``notify.emit(name, obj)``, called next to the existing
  ``audit.event`` call (``statement.submitted``, ``invitation.accepted``, …) or
  in place of today's ad hoc mail (``notify_jugendleiters_about_confirmed_mail``).
* **Creates**: a trigger declared with ``on="create"`` gets a
  ``post_save(created=True)`` receiver, connected by ``NotifyConfig.ready`` for
  exactly the models in the registry (as ``audit.capture.install`` does for
  audited models).

Both defer to ``transaction.on_commit`` and enqueue
``notify.tasks.dispatch(trigger, model, pk)``, so a rolled-back create never
notifies, and the request never waits for mail.

New app ``notify`` with one migration:

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Model / field
     - Meaning
   * - ``NotificationRule``
     -
   * - ``trigger`` ``CharField(64, choices from registry)``
     -
   * - ``to_groups`` ``M2M members.Group``, ``to_members`` ``M2M Member``
     - static recipients (1.1)
   * - ``dynamic`` ``JSONField(list)``
     - subset of the trigger's ``dynamic`` sets
   * - ``template`` ``FK MailTemplate, null``
     - null = the trigger's default text from ``texts.toml``
   * - ``mode`` ``immediate`` / ``daily``
     - daily = one digest mail per recipient and rule
   * - ``opt_out_allowed`` ``Boolean(default=True)``
     - 3.6
   * - ``active``, ``created_by`` ``FK Member, SET_NULL``
     - ``created_by`` declared on the model (``CommonModel`` has none)
   * - ``NotificationOptOut(rule, member)``
     - unique pair. A member who opted out of a rule.
   * - ``NotificationDelivery(rule, content_type, object_id, event, member, sent_at)``
     - unique ``(rule, event, member)``, where ``event`` is one ``notify.emit``:
       idempotency for retries and the queue for ``daily``. The next event
       about the same object (a registration that is ready again) notifies
       again (N2). Pruned after 90 days, like
       ``prune_delivery_attempts`` (``mailer/tasks.py:11``).

A **data migration** seeds four rules, one per duty trigger:
``registration.ready → leaders_of_object`` and
``invitation.{confirmed,rejected,left_waitinglist} → leaders_of_object +
creator_of_object``, with ``template = null`` (the existing ``texts.toml``
texts) and ``opt_out_allowed = False``. Then the ad hoc methods in
``members/models/member.py:470`` and ``members/models/invitation.py:87–178``
turn into ``notify.emit`` calls.

Because the four triggers have ``view=None`` (no account or permission
needed) and ``kind="notification"`` sends to ``email`` only, the seeded rules
reach the same people at the same addresses with the same texts as today.
This matters: with a view filter, ``registration.ready`` would need
``registrations.view``, but the permission redesign gives plain leaders only
``registrations.list@led_groups`` (base role "Kompass",
:ref:`permission redesign <development_manual/permissions_redesign>` 3.1
step 5), and leaders or inviters without an account would get nothing. The
only differences are when the mail leaves (after commit, from Celery, instead
of inside the request) and the duty footer (3.6). The tests that check those
mails today must pass unchanged, apart from running the Celery task. They are
the parity test.

3.3 API and SPA
---------------

* ``GET /api/notify/triggers``: registry with labels, allowed dynamic sets and
  placeholders.
* ``GET/POST/PUT/DELETE /api/notify/rules[/{id}]``.
* ``GET /api/notify/me``: the rules that reach me, with opt-out state.
  ``PUT /api/notify/me/{rule_id}`` ``{opted_out}``.
* Public ``GET/POST /api/public/notify/opt-out?key=``: the link in every
  notification. It works without login and uses the same key pattern as unsubscribe
  (``mailer/api/public.py:42``).

SPA: *Verwaltung → Benachrichtigungen* (rule list and editor: trigger, recipients
with the existing group and member selects from ``features/mailer/selects.tsx``,
template, mode), and a *Benachrichtigungen* panel on the user's own profile
page. A public page ``/benachrichtigung/abbestellen``.

3.4 Permissions
---------------

.. list-table::
   :header-rows: 1
   :widths: 30 15 55

   * - Capability
     - Scopes
     - Covers (interim codename)
   * - ``notifications.manage`` (new)
     - —
     - rules CRUD (``notify.manage_notificationrule``)
   * - ``kompass.use`` (exists)
     - —
     - own opt-outs (``/api/notify/me``)

**Recipients of configurable triggers are filtered by the trigger's view
capability.** At dispatch time a recipient only gets the mail if their account
may view the object: ``Grants.for_user(account).can(trigger.view, obj)`` after
the redesign's phase 3, ``user.has_perm(<legacy codename>, obj)`` before.
Dispatch runs in a Celery task with no request, so it cannot use
``Grants.for_request(request)``, the only constructor the
:ref:`permission redesign <development_manual/permissions_redesign>` names. It
needs a constructor from an account. Phase 1 on ``main`` already has it,
``Grants.for_user(user, day=None)`` (``access/policy.py:69``, documented in
:ref:`development_manual/access`), so nothing new is needed there. Members
without an account are skipped. So a rule "statement.submitted → group
Vorstand" can never show a statement to a board member without finance
rights, and a misconfigured rule only sends too few mails. The editor shows how
many of the selected members would be skipped.

**Duty triggers** (``view=None``, 3.2) are not filtered. They only reach the
object's own dynamic sets (the group's leaders, the inviter) and allow no
static recipients, which is today's behaviour for the four seeded rules.

3.5 Privacy and audit
---------------------

* Default texts carry **a label and a link, not data**: "Neue Abrechnung von
  *Ausfahrt X* eingereicht" plus a Kompass link, never the amount, IBAN or member data.
  Placeholders per trigger are limited to what the ``view`` capability shows anyway.
* ``NotificationDelivery`` stores ids only, but for the text's values of a duty
  notification while it waits to be sent, and is pruned.
* Audit: rule writes are captured automatically. One event per dispatch,
  ``notification.sent`` (obj = the triggering object, data = ``rule``,
  ``recipients`` count, ``skipped`` count). No per-recipient rows in the audit table.
  ``notification.opted_out`` / ``notification.opted_in`` per member.

3.6 Mail sending
----------------

``dispatch`` resolves recipients, filters them (3.4) and opt-outs, inserts
``NotificationDelivery`` rows (``ignore_conflicts`` makes retries idempotent) and calls
``send_personalised(kind="notification")`` for ``immediate`` rules. A beat task
(scheduled by migration, as ``mailer/migrations/0014_schedule_prune_delivery_attempts.py``
does) sends the ``daily`` digests at 07:00. Guard against floods: a rule that
would send more than ``[notify] max_per_rule_per_hour`` (default 50) mails
switches to the digest for the rest of the hour and logs a warning. The
operational mails (crisis list, statement summary, material) stay as they are.

Opt-out: every notification mail has a footer link with a per-(member, rule)
key (``NotificationOptOut``). A rule with ``opt_out_allowed=False`` (duty
notifications such as the seeded ones) shows "Du erhältst diese Mail als
Jugendleiter*in der Gruppe X" instead.

3.7 Interplay
-------------

Uses 1.1 (static and dynamic recipients), 1.2 (trigger-kind templates) and 1.3.
#120 adds ``excursion.participant_registered`` with ``leaders_of_object``
(daily digest recommended) so leaders hear about registrations without a new
mechanism.

3.8 Alternatives considered
---------------------------

* **Hook into the audit trail** (every create is already captured,
  ``audit/capture.py``, and flushed on commit). Tempting and truly generic, but
  it couples notifications to ``AUDIT_EXCLUDED_MODELS`` and the audit flush,
  carries only field names, and turns every model into a possible trigger
  without a view check. Rejected. Calling ``notify.emit`` next to ``audit.event``
  is the same one line.
* **Per-model boolean "notify on create" + group FK** on each model. Simple, but it
  repeats itself across models and needs a migration per model. Rejected.
* **Subscriptions only** (members subscribe themselves, nobody configures).
  Does not cover "the treasurers must know". Possible later as rules with
  self-service recipients.
* **Mails sent synchronously** as today. Rejected for anything resolved from data.

3.9 Phases
----------

.. list-table::
   :header-rows: 1
   :widths: 6 64 12 18

   * - #
     - PR
     - Risk
     - Depends on
   * - S2
     - Shared layer part 2: ``outbox.send_personalised`` + Celery task,
       ``kind`` handling, suspended-address filter.
     - low
     - S1
   * - N1
     - ``notify`` app: registry, models, ``emit``, ``dispatch`` with the view
       filter, delivery table and pruning. No triggers wired.
     - low
     - S2
   * - N2
     - Four duty triggers (``view=None``), seed migration with four rules,
       switch ``registration.ready`` and the three invitation notifications to
       ``emit``. Existing mail tests unchanged (same recipients, also those
       without an account, same ``email`` address).
     - medium (replaces working code; parity relies on ``view=None``)
     - N1
   * - N3
     - API + SPA rule editor, own opt-outs, public opt-out page.
     - low
     - N1, T1
   * - N4
     - New triggers: ``statement.submitted``, ``excursion.created``,
       ``training.created``. Digest beat task.
     - low
     - N1
   * - N5
     - ``holders_of:<capability>`` dynamic set.
     - low
     - permission redesign phase 3

3.10 Decisions needed
---------------------

Decided by Christian on 2026-12-11: all recommendations.

D-N1
   Generic over *declared* triggers, or truly any model? *Recommendation:*
   declared triggers (3.2). Each new one is a small PR with its ``view``
   capability and placeholder list.
D-N2
   Filter recipients by the view capability (members without an account get
   nothing)? *Recommendation:* yes for configurable triggers. It is the only way
   a rule can't leak. Not for the four duty triggers (``view=None``), which only
   reach the object's own leaders and inviter and allow no static recipients,
   so today's recipients, with or without an account, keep their mail.
D-N3
   May members opt out of a rule? *Recommendation:* yes by default. No for the
   seeded duty rules (``opt_out_allowed=False``). Together with ``view=None``
   (D-N2) and ``email`` only (D-N5), today's behaviour stays.
D-N4
   Which triggers first? *Recommendation:* the four existing ones (N2), then
   ``statement.submitted`` and ``excursion.created`` (N4). ``training.created`` only if
   someone asks for it.
D-N5
   Should notifications also go to ``alternative_email``, as messages do?
   *Recommendation:* not in N2. Today's notifications go to ``email`` only,
   and N2 is meant to change nothing. Decide separately afterwards.


.. _design_mnr/registration:

4. Registration for excursions (#120)
=====================================

4.1 Goal and users
------------------

Leaders of an excursion (JVV, Grüfi, JuMa and Kletterfrauen activities,
activities for youth leaders) send a personal link to selected **existing
members**. A member opens the link, sees what the excursion is, answers one
optional question and registers. They are added as a participant with no manual
work and with no data entered beyond the answer. Today this is done by
hand or with Microsoft/Google Forms (issue comments). Non-members and
waiting-list applicants are out of scope (D-R3).

4.2 Fixed minimal form vs generic custom fields
-----------------------------------------------

.. list-table::
   :header-rows: 1
   :widths: 22 39 39

   * -
     - **Fixed form + free text** (recommended)
     - Generic custom fields
   * - What the member sees
     - name (from the invitation, not editable), excursion details,
       "Ich nehme teil" / "Ich nehme nicht teil", one free-text field whose
       prompt the leader sets ("Essenswünsche, Abfahrtsort?"), and an optional
       consent tick box (4.6)
     - leader-defined list: text, number, choice, yes/no, required flags
   * - Storage
     - existing ``NewMemberOnList.comments``. Christian's own suggestion in the
       issue. Visible where leaders already look and exported with the participant
       list.
     - new ``RegistrationField`` + ``answers JSONField``, plus migrations of the
       LJP/Excel/crisis-list exports to show them
   * - Data minimisation
     - one field, one prompt. Easy to say what is collected and why.
     - every excursion can ask for anything, including health data (Art. 9 GDPR).
       Needs a review per form.
   * - Effort
     - ~3 PRs
     - ~3 PRs more (form builder in the SPA, validation, rendering, exports)
   * - Covers the comments' cases
     - dietary needs, departure point, skills: yes, as text. Fine for the
       group sizes (10–60).
     - yes, typed and sortable

**Recommendation: the fixed form plus one free-text field**, with the prompt
configured per excursion. Revisit custom fields only if leaders show they need
to sort or count answers. The data model below leaves room for it (an
``answers`` JSON column can be added to the invitation later without touching
the flow).

4.3 Data model
--------------

Two models in ``members`` (one migration):

``ExcursionRegistrationSettings`` (one-to-one ``Freizeit``, created on first
use):

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Field
     - Meaning
   * - ``open`` ``Boolean``
     - links work only while open
   * - ``deadline`` ``DateTimeField(null)``
     - default: excursion begin (``Freizeit.date``)
   * - ``capacity`` ``PositiveIntegerField(null)``
     - optional. Registering beyond it is refused with a friendly message, no
       waiting list (D-R4).
   * - ``question`` ``CharField(200, blank)``
     - prompt for the free-text field. Empty = no field.
   * - ``consent_text`` ``TextField(blank)``
     - optional tick box text (4.6)

``ExcursionInvitation``:

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Field
     - Meaning
   * - ``excursion`` ``FK Freizeit, CASCADE``; ``member`` ``FK Member, CASCADE``
     - unique together
   * - ``key`` ``CharField(32, db_index)``
     - ``gen_key()`` (``members/models/base.py:19``), as all other flows. Valid
       while ``open`` and before ``deadline``. Cleared when the excursion is
       over.
   * - ``status``
     - ``pending`` / ``registered`` / ``declined``
   * - ``sent_at``, ``responded_at``
     -
   * - ``participant`` ``FK NewMemberOnList, null, SET_NULL``
     - the row the registration uses. Withdrawing deletes it only when the
       registration created it (``participant_created``), never an entry a
       leader added by hand.
   * - ``created_by`` ``FK Member, SET_NULL``
     - declared on the model (``CommonModel`` has none). The leader who sent
       the invitation.

Registering creates the ``NewMemberOnList`` (or reuses it when the leader had
added the member already) and writes the answer into ``comments``, prefixed
"Anmeldung:". When the member answers again, the prefixed part is replaced. The leader's
own notes stay.

4.4 API and SPA
---------------

Authenticated (``members/api/excursion_registration.py``, next to
``inlines_excursion.py``, and like it under ``/api/members``). Built in R2:

.. list-table::
   :header-rows: 1
   :widths: 50 50

   * - Endpoint
     - Purpose
   * - ``GET/PUT /api/members/excursions/{id}/registration``
     - settings (4.3)
   * - ``GET /api/members/excursions/{id}/invitations``
     - list with status
   * - ``POST /api/members/excursions/{id}/invitations``
       ``{recipients: {groups, members, notelist}, template_id, dry_run}``
     - creates missing invitations (idempotent per member), then queues the
       mails. Returns counts: new, already invited, skipped (no address,
       ``gets_newsletter=False``, named). ``dry_run`` only counts, for the
       client's confirmation. Without ``template_id`` the shared default
       template is used. The excursion's leaders are never invited.
   * - ``POST /api/members/excursion-invitations/{id}/resend``, ``DELETE …/{id}``
     - one member. Delete revokes the key.

Inviting needs an open registration before its deadline, since the links
would not work otherwise. Inviting and resending share a rate limit,
``[api] invitation_throttle_rate`` (default ``60/h``); delivery stays
rate-limited by ``djcelery_email``.

Public (``members/api/public.py``, ``auth=None``, ``SECRET_KEY_THROTTLES``,
``is_blank_key`` first, ``404`` for unknown keys, ``422`` when closed, past the
deadline or full). Built in R1; the key is part of the path, as in the other
public flows of ``members/api/public.py``:

* ``GET /api/members/public/excursion-registration/{key}`` → excursion name,
  place, begin/end, description, leaders' names, deadline, ``question``,
  whether it is full, the member's **prename only**, current status and answer.
  Opening the link changes nothing.
* ``POST /api/members/public/excursion-registration/{key}`` ``{attending,
  answer}`` → registers, declines or withdraws. Allowed again until the
  deadline, so changing one's mind needs no new link.

The deadline is never later than the end of the excursion: a deadline after
the end is refused, and the links stop working once the excursion is over
even when its dates move. Consent (``consent_text`` and a ``consent`` field in
the request) is not part of R1; it comes with R4 (4.6).

Withdrawing or declining removes only the list entry the registration itself
created. When a leader had added the member by hand, registering reuses that
entry, and withdrawing leaves it on the list (the answer line in its comment is
removed); the leader decides about it.

SPA: an *Anmeldung* tab on the excursion page (settings, "Einladen" with the
recipient select and template picker from #44, invitation list with status and
"erneut senden"). A public flow page ``/freizeit/anmelden?key=`` (the link the R1 management
command prints already) in
``features/public/flows`` (where ``/echo`` and ``/einladung/annehmen`` already live).

4.5 Permissions
---------------

No new capability.

.. list-table::
   :header-rows: 1
   :widths: 30 15 55

   * - Action
     - Capability
     - Notes
   * - settings, invitations, resend, revoke
     - ``excursions.edit`` (``all``, ``led_excursions``)
     - inviting is "managing the participants", which ``excursions.edit``
       covers (permission redesign 2.3). Today:
       ``members.change_obj_freizeit``, the predicate the participant inline
       already uses.
   * - choosing recipients
     - single members: ``confirmed_members``; a note list:
       ``members.view_membernotelist``
     - single members are any confirmed members, as when adding a participant
       (``confirmed_members``, #487). A note list needs the permission to view
       it (``guard_view_note_lists``, as the note list pages and their API):
       otherwise the answer, its ``skipped_members`` and the invitations would
       tell who is on a list the caller may not see. Groups need nothing more.
   * - registering
     - the key
     - as every self-service flow

The mail goes out from ``DEFAULT_SENDING_MAIL`` with the excursion leaders as
``Reply-To``. Sending it does **not** require ``messages.create`` or an internal
address of the leader, because no free-form message is sent to arbitrary
recipients from the leader's address. The text is a template with a required
link (D-R2).

4.6 Privacy, consent and audit
------------------------------

* **No new personal data** except the answer and, if configured, a tick. The
  public page shows the prename only, never address, birth date or other
  participants. A forwarded link can register or unregister *that* member and
  nothing more. No password step, unlike echo (which shows the full record).
* The key stops working at the deadline and is cleared after the excursion ends
  (daily beat task). Declined invitations keep only the status.
* Under-18s (Marius's point): a signed consent per excursion is still needed on
  paper. Phase R4 offers an optional ``consent_text`` tick box that records
  *that* the member (or parent using the child's mail) ticked it, and the
  participant list marks under-18s without an uploaded form. It does not replace the
  signature. Uploading a signed form by key, like ``/anmeldebogen``
  (``Member.request_registration_form``, ``members/models/member.py:465``),
  is a possible follow-up, not part of this proposal (D-R5).
* Audit events (``audit/events.py``): ``excursion.invitations_sent`` (count),
  ``excursion.registered``, ``excursion.registration_declined``,
  ``excursion.registration_withdrawn``, each with ``obj`` = the excursion and the
  member in ``data`` as id. Invitation rows are audited by ``capture``.

4.7 Mail sending
----------------

``send_personalised(template, kind="newsletter", per_recipient=lambda m:
{"registration_link": flow_link("/freizeit/anmelden", inv.key)})`` from a
Celery task, so 300 invitations to the JVV don't hold the request.
Members with ``gets_newsletter=False`` are skipped and counted (D-R1). A second
"Einladen" to the same people does not create new keys or send again. Use
"erneut senden" per member. No reminder mails in this proposal.

4.8 Interplay
-------------

* #44: invitation text is a ``MailTemplate`` of kind ``excursion_invitation``.
  A shared default template ships with a data migration, the text from the
  issue's examples. The editor refuses a template without ``{registration_link}``.
* #28: trigger ``excursion.participant_registered`` → ``leaders_of_object``,
  seeded as a ``daily`` rule, so leaders get one digest instead of 60 mails.
* 1.1: "Einladen" takes the same ``RecipientSet`` as the composer (groups,
  members, note list).

4.9 Alternatives considered
---------------------------

* **Generic custom fields**: see 4.2.
* **One public link per excursion** (no personal key) with a name/e-mail form.
  Easy to share, but it collects data, needs matching against members and is
  open to spam. Rejected for members. It is the shape a later "guests" feature
  would take (D-R3).
* **Signed tokens** (``django.core.signing``) instead of stored keys. No table,
  but they can't be revoked or listed with status. Rejected. Every other flow uses stored keys.
* **An external form** (Forms, nuudel) as today. Keeps the break between systems the
  issue wants to remove.

4.10 Phases
-----------

.. list-table::
   :header-rows: 1
   :widths: 6 64 12 18

   * - #
     - PR
     - Risk
     - Depends on
   * - R1
     - Models, migration, public API (GET/POST by key), audit events, tests.
       Invitations can be created from a management command for a trial run.
     - low
     - —
   * - R2
     - Authenticated API (settings, invite with ``RecipientSet`` + template,
       resend, revoke), Celery task, default template migration.
     - medium (mass mail)
     - R1, S2, T1
   * - R3
     - SPA: *Anmeldung* tab and public flow page. Key cleanup beat task.
     - low
     - R2, T2
   * - R4
     - Consent tick box and under-18 marker in the participant list.
     - low
     - R3, D-R5
   * - R5
     - ``excursion.participant_registered`` trigger.
     - low
     - R1, N1

4.11 Decisions needed
---------------------

Decided by Christian on 2026-12-11: all recommendations.

D-R1
   Should invitations respect ``gets_newsletter=False``? *Recommendation:* yes.
   The member opted out of mass mail, and the leader sees who was skipped.
D-R2
   Who may send invitations: ``excursions.edit`` alone, or also
   ``messages.create`` with an internal sender address? *Recommendation:*
   ``excursions.edit`` alone, sent from the default address with the leaders as
   ``Reply-To``.
D-R3
   Members only, or also guests and non-members? *Recommendation:* members only.
   Guests need a different, data-collecting flow.
D-R4
   Capacity: hard limit, or a waiting list? *Recommendation:* optional hard
   limit, no waiting list. Leaders handle the few edge cases by hand.
D-R5
   Under-18 consent: tick box only (R4), or upload of a signed form by key?
   *Recommendation:* tick box plus marker now. Decide on uploads after the first
   season.
D-R6
   Fixed form plus free text, or custom fields (4.2)? *Recommendation:* fixed
   form plus free text.


.. _design_mnr/order:

5. Order of work
================

The three features share S1/S2. A sensible order where every step ships something
on its own:

1. S1 → T1 → T2 (templates usable, #44 mostly done)
2. S2 → R1 → R2 → R3 (registration by link, #120)
3. N1 → N2 → N3 → N4 (notifications, #28)
4. T3, T4, R4, R5, N5 as follow-ups

Nothing here waits for the permission redesign. Each new capability is one
codename until its phase 3 and maps 1:1 afterwards. N5 is the only step that
needs ``Grants``.


.. _design_mnr/decisions:

6. Decisions needed (summary)
=============================

Decided by Christian on 2026-12-11: all recommendations.

.. list-table::
   :header-rows: 1
   :widths: 8 46 46

   * - #
     - Question
     - Recommendation
   * - D-S1
     - Move the ``texts.toml`` system texts into editable DB templates?
     - No, not now. They stay operator config. The shared layer can read them later.
   * - D-T1
     - Who edits shared templates?
     - new ``mail_templates.manage``. Own templates for everyone with ``messages.create``.
   * - D-T2
     - Per-recipient ``{prename}`` at send time?
     - opt-in, only for messages created from a template
   * - D-T3
     - Send messages from Celery instead of in the request?
     - yes, as a separate later step (T4)
   * - D-N1
     - Declared triggers or any model?
     - declared triggers
   * - D-N2
     - Filter notification recipients by the view capability?
     - yes, except the four duty triggers (``view=None``, no static recipients)
   * - D-N3
     - Opt-out per rule?
     - yes, except seeded duty rules
   * - D-N4
     - First triggers?
     - the four existing ones, then ``statement.submitted``, ``excursion.created``
   * - D-N5
     - Notifications also to ``alternative_email``?
     - not in N2 (``email`` only, as today), decide later
   * - D-R1
     - Invitations respect ``gets_newsletter``?
     - yes
   * - D-R2
     - Capability for sending invitations?
     - ``excursions.edit`` only
   * - D-R3
     - Guests and non-members?
     - members only
   * - D-R4
     - Capacity handling?
     - optional hard limit, no waiting list
   * - D-R5
     - Under-18 consent?
     - tick box and marker, upload later
   * - D-R6
     - Form shape?
     - fixed form plus one free-text field
