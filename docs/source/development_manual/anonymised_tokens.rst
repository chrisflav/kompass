.. _development_manual/anonymised_tokens:

=====================================
Anonymised access tokens (for agents)
=====================================

.. note::

   This is a design for review, not a description of what is implemented.
   Nothing here exists in the code yet. The implementation follows once the
   maintainer has agreed to the design and answered the
   :ref:`decisions <development_manual/anonymised_tokens/decisions>` at the
   end.

An agent (an LLM-based assistant, or a script run by one) should be able to
answer questions such as "how many people attended Klettertreffs over the past
year, and in which groups?", and to make bulk changes such as "put everyone in
group X aged 14–17 into group Y", without ever receiving personal data. The
bar is the GDPR: what the agent receives must be anonymous data, and what the
server does on its behalf must be lawful processing by the section. Nothing
beyond that is attempted. The one exception, the
:ref:`feedback routes <development_manual/anonymised_tokens/feedback>`,
read minimised personal data, resolve notes and answer their senders, and are
kept apart.


Summary
=======

* An **anonymised** personal access token is refused by every existing
  route and accepted only by ``/api/anonymised/``: a catalogue, a few **fixed
  aggregate tables** and one **bulk membership write**. No response contains
  a record about a person, an ID or free text, except the separate
  feedback routes.
* Cells counting fewer than *k* persons are **suppressed** (*k* = 5, never
  below 3), plus cells a total would give away. No noise, rounding or history.
* Only users with the global listing right may read a table, so every reader
  gets the same tables and there is nothing to difference.
* A write selects members by group, age band and gender, answers without a
  count, and **takes its target group out of the member tables for good**,
  so "write, then read" learns nothing. The audit trail records whom it
  changed, for auditors only.


.. _development_manual/anonymised_tokens/gdpr:

GDPR basis
==========

**The output is anonymous data.** Under Recital 26, data is anonymous if the
person is not identifiable by "all the means reasonably likely to be used",
such as singling out. The agent receives counts over coarse categories (group,
age band, gender, quarter), with no IDs, names, dates of birth or free text;
each published *person* count is at least *k* (session and excursion counts
are not about persons). The one realistic route back to a person, a small
cell telling someone who knows them something new, is closed by
:ref:`suppression <development_manual/anonymised_tokens/suppression>`.
Anonymity is judged from the recipient's means (CJEU, *EDPS v SRB*,
C-413/23 P, 2025); the agent and its provider have no key, row or ID.

**Still processing of personal data**, by the section as controller:
computing the tables, applying a write, and the audit entries for both.

Lawful basis
   Art. 6(1)(b) (the membership, which includes organising groups) for the
   writes; Art. 6(1)(f) (planning and reporting on the youth work, e.g. for
   funding applications) for the statistics.
   Because the output is anonymous, producing it is further processing for
   statistical purposes, which Art. 5(1)(b) deems compatible with the
   original purpose, with anonymisation as the safeguard Art. 89(1) asks for.
Minimisation (Art. 5(1)(c))
   Fixed, coarse tables with no sensitive attribute (health, training
   outcomes, finance, free text).
Minors
   Recital 38 asks for specific protection; hence *k* = 5 rather than 3 and
   no sensitive attributes. Art. 8 does not apply: no consent is relied on.
Automated decisions (Art. 22)
   Do not apply: putting members into a group has no legal or similarly
   significant effect on them.
LLM or agent provider
   For the tables it receives only anonymous aggregates, so it is not a
   processor: no Art. 28 agreement, no Chapter V rules (feedback differs). It
   may see the outputs of *every* owner's agent, which is why all owners get
   the same tables (see :ref:`tokens <development_manual/anonymised_tokens/tokens>`). What
   the owner types into the agent is their own responsibility.
Record of processing (Art. 30) and DPIA (Art. 35)
   Add one Art. 30 entry referring to this page. A DPIA is probably not
   required (own records, own server, nothing personal leaves), but two EDPB
   indicators apply (minors, new technology): a short screening is advisable.

**Open points** for the section's data-protection contact: (1) that the
tables and *k* are accepted as anonymous under Recital 26; (2) the lawful
basis for the statistics (6(1)(f), or 6(1)(b) if the statutes cover
reporting); (3) whether the privacy notice (Art. 13) needs a sentence on
internal statistics; (4) the Art. 30 entry and the DPIA screening; (5) the
feedback routes, reads and replies (their own points are listed there).


.. _development_manual/anonymised_tokens/tokens:

Tokens
======

``logindata.PersonalAccessToken`` gets ``anonymised = BooleanField(default=False)``,
set when the token is created and never changed. It is independent of
``read_only``: an anonymised read-only token gets the tables; one that is not
read-only can also write.

**One enforcement point.** ``contrib.api.auth.user_for_token`` gets a
parameter ``allow_anonymised=False`` and raises
``Forbidden(..., code="anonymised_token")`` for an anonymised token unless
the caller allows it. ``OAuth2Bearer`` and ``optional_bearer`` do not, so
every existing and future route refuses such tokens without being changed.
A subclass, ``AnonymisedBearer``, allows it and is attached only to the
``/api/anonymised/`` router. Routes opt in; they cannot forget to opt out.
Kompass access, a second factor and ``read_only`` are checked as before.
``/api/logindata/logout`` (``OAuth2Bearer``) refuses it too, harmlessly:
personal tokens are ended from the token list.

**Only global readers.** A table is served only to a user who may already
list everything it counts:

* member tables: ``members.list_global_member``;
* ``klettertreff``: ``members.view_klettertreff``, checked by
  ``guards.guard_view_klettertreff`` as in ``list_klettertreff``
  (Klettertreffs have no list scope; ``scope_queryset`` cannot scope them);
* ``excursions`` and ``excursion-participants``: ``members.view_global_freizeit``.

Others get 403 for that table. So every owner, and the provider, sees the
same numbers; with scoped tables, two owners' tables could be subtracted to
give an unsuppressed difference.


Reads
=====

``GET /api/anonymised/catalogue``
   Groups (ID, name if ``show_website`` is set, otherwise "Gruppe <ID>", as an
   internal group may be named after a person; whether the member tables
   include it; whether it may be a write target), the age bands and the
   periods on offer. No counts.
``GET /api/anonymised/tables/{name}``
   One fixed table; the event tables take ``?year=…``. The agent cannot
   choose dimensions or filters.

.. _development_manual/anonymised_tokens/tables:

The tables
----------

.. list-table::
   :widths: 24 46 30
   :header-rows: 1

   * - Table
     - Rows × columns; values
     - Period
   * - ``klettertreff``
     - event group (+ all groups) × quarter (+ year); sessions,
       attendances, distinct attendees
     - completed quarters of a year
   * - ``excursions``
     - event group (+ "no group") × quarter (+ year); excursions,
       participations, distinct participants
     - completed quarters of a year
   * - ``excursion-participants``
     - age band × gender (+ totals); distinct participants
     - a completed year
   * - ``members-group-age``
     - group × age band (+ group total); members
     - today
   * - ``members-group-gender``
     - group × gender (+ group total); members
     - today

Definitions:

* *Members* are confirmed members. Age bands are taken on the last day of
  the period, or today: under 10, 10–11, 12–13, 14–15, 16–17, 18–26, 27 and
  over (the JDAV age limits), and "unknown" for a missing birth date.
* The group of an event table is the **event's** group (``Klettertreff.group``,
  ``Freizeit.groups``), not the attendees' current groups. An excursion with
  several groups counts in each, so ``excursions`` has no "all groups" row:
  whether the group rows add up to it would show whether excursions shared
  groups, and so make the rows a sum again. An excursion counts in the
  quarter it starts in.
* *Sessions* and *excursions* count events and are always published.
  *Attendances* (attendee rows) and *distinct attendees* share one
  suppression decision, made on distinct attendees. Only attendees count:
  ``KlettertreffAttendee`` rows, and ``NewMemberOnList`` rows with
  ``content_type`` = ``Freizeit`` (the model also serves other lists). Leaders
  (``Klettertreff.jugendleiter``, ``Freizeit.jugendleiter``) are not counted,
  even if they are on the list too.
* Only **completed quarters** are filled, and the **year column only for a
  completed year**: year minus earlier quarters would give a later quarter.
* The member tables describe **today** (Kompass stores no history). Two
  readings may differ by one: someone in a cell of at least *k* joined, left
  or had a birthday, which the group knows anyway; a late edit to a completed
  quarter can likewise change a cell. Both are accepted as low risk.
* Member tables omit groups targeted by anonymised writes (see
  :ref:`writes <development_manual/anonymised_tokens/writes>`). **No table
  counts members across groups**: were every member in exactly one group, the
  group rows would add up to it and give back a column's one suppressed cell.

Adding a table or a dimension is a design change that needs review.

.. _development_manual/anonymised_tokens/suppression:

Small-cell suppression
----------------------

``API_ANONYMISED_MIN_CELL_SIZE`` (*k*) defaults to **5**; a system check
refuses values below 3. A cell whose number of distinct persons is below *k*,
**zero included**, is published as ``{"value": null, "suppressed": true}``,
together with every other value of that cell (attendances, participations).

*Why.* Official statistics use 3 as the floor; for small, closely acquainted
populations and minors, 5 is common. The risk is a cell telling someone who
knows a person something new: "1 of 1" (1 attendee, 9 attendances), or "all
*n* have X" (a group of 4 whose "12–13" cell is 4, or a cell of 0).
Suppression below *k* removes the first, and leaves the second only for
groups of at least *k*, about what those around the person know anyway.

**Complementary suppression, where totals give cells away.** These lines add
up to a published total: the age bands or genders of a group to its group
total; the quarters of a row to its year (sessions excluded); the rows and
columns of ``excursion-participants``, each with its grand total; the groups
of a ``klettertreff`` column to "all groups"; the year cells of
``excursions`` (all rows) to the grand total of ``excursion-participants``.
Distinct persons add up only if nobody is in two of the cells, which depends
on the data, so they are always treated as adding up. The rule:

   A line with suppressed cells must have **at least two**, and the values
   suppressed in it must **sum to at least k** (in distinct persons, and in
   attendances or participations where the line adds them up). A cell
   with 0 events is known to be 0 and counts as published here. If a line
   fails, its smallest cell (by distinct persons) that has events and is
   **published for the first time** is suppressed too: in a quarter row the
   year cell, never a quarter already seen. Repeat until every line passes.

A line whose total is itself suppressed needs no rule. Otherwise the agent
learns only the sum *S* ≥ *k* of the suppressed cells with events: none of
them is pinned to 0. For person counts each cell below *k* lies between 0
and *k* − 1, and all are pinned only when all are *k* − 1, which shows no
"1 of 1" and no "all *n*". Attendances have no such bound (one person can
attend nine times), so the decision is made on persons.

**No noise, no rounding.** Noise counters many overlapping queries; here the
tables are fixed, the same for every reader and unchanged by writes.


.. _development_manual/anonymised_tokens/writes:

Writes
======

``POST /api/anonymised/members/membership``, only with an anonymised token
that is not read-only:

.. code-block:: json

   {
     "operation": "add",
     "target_group": 12,
     "filter": {"group": 3, "age_bands": ["14-15", "16-17"], "genders": null}
   }

It selects the confirmed members in ``filter.group`` with the given age bands
and genders (``null`` means all) whom the user may change
(``members.may_change_member_group`` and ``guard_change_member`` for each),
and adds them to the target or, for ``"remove"``, removes them, through
``target.member_set.add(*members)`` / ``remove(...)`` so that ``m2m_changed``
fires the audit entries. It runs in one transaction and answers
``200 {"status": "done"}`` whether it changed a hundred members or none;
others are skipped silently. No dry run, and no global right needed.
Errors depend only on the request: 403 for a read-only token, a user without
``may_change_member_group`` or a never-writable target; 422 for an unknown group.
**Never writable** are the youth leader group (``settings.YOUTH_LEADER_GROUP``),
every group whose membership grants rights (a ``PermissionGroup``, or a role
assigned to the group in the ``access`` app), and every group named as a
scope in any permission (``list_groups``, ``view_groups``, ``change_groups``,
``delete_groups``, or a role's named-groups scope): an agent must not change
anybody's rights.

**Write, then read.** An agent could otherwise move a suppressed cell (say the
one 16-year-old in group 3) into a group with a published count and read the
difference. The rule that prevents it:

   A group that an anonymised write has targeted is left out of the member
   tables, for every user, from that moment on.

``Group.anonymised_write_at`` is set in the write's transaction and never
cleared (clearing would allow a before/after comparison). Every published
number is then independent of writes: a write changes only its target's
membership; the member tables omit the target; the event tables count the
*event's* group, which a write cannot change; no table counts members
across groups; and no table depends on anyone's scope, so a written group that
an administrator later gives rights or names as a scope changes no table
either. The costs, and keeping the target's event tables, are Decision 2.

**Audit.** The audit trail records each membership change with the member
IDs, user and token; the endpoint adds an ``anonymised.membership_changed``
event with the request, under the same request ID. Only auditors see them.


.. _development_manual/anonymised_tokens/feedback:

Feedback
========

Separate routes let the agent read feedback (e.g. to group it by topic),
resolve or reopen it and answer its sender. They are **not anonymous**.

**Reading.** ``GET /api/anonymised/feedback``, for owners with
``feedback.view_feedback``, checked by ``authorize`` as in ``list_feedback``.
Newest first, paged by ``limit``/``offset``; per note only ``id``,
``message``, ``date`` (``created`` as a date), ``status`` (``"open"`` or
``"resolved"``) and ``responses`` (``message`` and ``date`` each). Never
``submitted_by``, ``resolved_by``, ``author``, ``page_url``, ``user_agent``,
``resolved_at`` or a person's ID; the note's ID only addresses the writes.
Resolved notes older than ``API_ANONYMISED_FEEDBACK_MONTHS`` (default 12) are
left out; open ones are always included.

**Masking**, on the server, in notes and responses alike: e-mail addresses
(``\S+@\S+\.\w+``) become ``[E-Mail]``; phone numbers (an optional ``+``,
then at least six digits separated only by spaces, ``/``, ``-`` or brackets,
so dates with dots stay) become ``[Telefon]``. Names, addresses or
descriptions in free text **cannot be removed reliably** and are not
attempted.

**Writing**, with a token that is not read-only, on notes the list returns
(others 404). Each route runs the code of its counterpart in
``feedback/api/router.py``, so guard, checks, locking and mail are shared:

``POST /api/anonymised/feedback/{id}/resolve`` and ``…/reopen``
   As ``resolve_feedback`` / ``reopen_feedback``: ``guard_change``
   (``view_feedback`` and ``change_feedback``); ``resolved_by`` is the
   owner's member.
``POST /api/anonymised/feedback/{id}/respond``, ``{"message": "…", "resolve": false}``
   As ``respond_to_feedback``, same guard as answering in Kompass. The agent
   supplies only the text (plain text, at most ``MAX_MESSAGE_LENGTH`` = 5000
   characters). Kompass looks up the sender's address, sends the existing
   ``FEEDBACK_RESPONSE_TEXT`` mail, signed with the owner's name and with
   ``Reply-To`` the owner (an answer reaches a person, not the agent), and
   stores a ``FeedbackResponse`` authored by the owner.

All three answer only ``{"status": "open"|"resolved"}``; no address is ever
returned. A note failing ``can_respond`` gets the existing 422, which does not
say whether the sender had no account or no address: one bit about a note the
agent already reads, naming nobody, and the agent must learn nothing was sent.
The agent answers masked text; the server never fills a placeholder back in,
and the route description tells it not to guess masked contacts. The audit
trail records each change with actor ``token:<pk>``; the reply's text stays
on the note, as in Kompass.

**GDPR.** This is personal data, minimised and pseudonymised (Art. 4(5)): a
note may name or describe its sender or others, and the server keeps the
link. The Recital 26 argument of the tables does not apply. Reading,
resolving and answering are processing by the section as controller; the
provider sees only the masked notes and the replies it wrote.

* *Lawful basis*: Art. 6(1)(f), improving the software and answering the
  sender, what the note was sent for. Senders expect it to be read, acted on
  and answered; sender, staff and context are withheld, contacts masked, old
  notes left out, replies go only to the sender under a named person. The
  residual risk is a name in free text; the dialog asks for no sensitive
  data. Senders may object (Art. 21).
* *LLM provider*: a processor here. It needs an Art. 28 agreement (no
  training on the data) and, outside the EEA, a Chapter V basis (adequacy,
  e.g. the EU-US Data Privacy Framework, or SCCs). The token dialog names the
  providers the section approved for feedback.
* *Transparency (Art. 13)*: the feedback dialog (``FeedbackButton.tsx``)
  already tells senders before they submit that commercial AI models read and
  process feedback; no new notice is needed. Optional: link it to the
  privacy policy.
* *AI Act*: Art. 50 covers systems talking to people directly and text
  published on matters of public interest; a reply sent by a named staff
  member to one sender is neither, so the mail carries no AI note. Art. 22
  GDPR does not apply: a reply decides nothing.
* *Storage limitation*: the cut-off limits this path only; deleting old
  feedback is a separate question.

**Interaction.** Feedback is not a table, so no suppression rule applies. Its
writes touch only ``Feedback`` and ``FeedbackResponse``, never members or
groups, so no table's guarantees change.


Implementation outline
======================

``PersonalAccessToken.anonymised``, ``Group.anonymised_write_at`` and the
setting; ``allow_anonymised`` and ``AnonymisedBearer`` in
``contrib/api/auth.py``; ``members/api/anonymised.py`` with the router (errors
name parameters, never values), the catalogue, one ``Count(..., distinct=True)``
query per table behind the global guards, one ``suppress(table, k)``, the
write, the feedback list with ``mask_contacts(text)`` and its writes (the
bodies of the three feedback routes become functions both routers call);
the option in ``logindata/api/tokens_router.py`` and the token dialog.

Tests: every existing route refuses an anonymised token (``/api/logindata/logout``
included); no person field or canary name in any response; a property test
that every line passes the suppression rule; the global guards; writes answer
alike for zero and many members, fire the audit entries, refuse
never-writable targets and leave every table unchanged but for the target;
feedback needs ``view_feedback``, returns only the listed fields, masks
e-mails and phone numbers (not dates) and honours the cut-off; its writes
need ``change_feedback``, set the owner as ``resolved_by`` and author, mail
only if ``can_respond``, never return the address and are audited with
``token:<pk>``.


.. _development_manual/anonymised_tokens/decisions:

Decisions for Christian
=======================

1. **Threshold *k*.** Answered: 5, configurable, never below 3.
2. **Written groups leave the member tables for good.** Recommended: yes. The
   flag is global and cannot be cleared, so even a write that changed nobody
   removes that group's member tables for every user. Deviation from the ask
   ("leave all tables"): they keep their event tables, which count the
   event's group and cannot reveal a write.
3. **Who may use it.** Recommended: tables only for users with the global
   listing right for them (``list_global_member``, ``view_klettertreff``,
   ``view_global_freizeit``); writes for users with
   ``may_change_member_group``, within their per-member rights, skipping the
   rest silently.
4. **Never-writable groups.** Recommended: the youth leader group, groups
   that grant rights and groups named as a permission scope; mail-forward
   groups stay writable.
5. **Legal sign-off.** Recommended: the data-protection contact confirms the
   :ref:`open points <development_manual/anonymised_tokens/gdpr>`, and the
   section adds the Art. 30 entry and a DPIA screening before the feature is
   switched on, feedback routes and provider agreement included.
6. **Feedback: fields, masking, cut-off.** Recommended: the fields above
   (with the note's ID, which the writes need), e-mail and phone masking,
   resolved notes older than 12 months left out. The writes are as
   requested (Kompass's code, guard and mail; no rate limit, no AI note).


Appendix: outlook
=================

Not part of this design: a membership history (member tables for past
dates), tables with sensitive attributes (would need a homogeneity rule and
a review), scoped tables for leaders without global rights (would need
protection against differencing), and anonymised OAuth applications (would
need an OAuth scope).
