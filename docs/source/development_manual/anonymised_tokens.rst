.. _development_manual/anonymised_tokens:

=====================================
Anonymised access tokens (for agents)
=====================================

.. note::

   This is a design for review, not a description of what is implemented.
   Nothing here exists in the code yet. The implementation follows once the
   maintainer has agreed to the design and answered the open decisions.

An agent (an LLM-based assistant, or a script run by one) should be able to
answer questions such as "how many people attended Klettertreffs over the past
year, and in which groups?" without ever receiving personal data. Anonymised
tokens are **read-only**: an agent may look, never change anything. Writes
were part of an earlier draft and are cut for now (see
:ref:`later <development_manual/anonymised_tokens/later>`).


.. _development_manual/anonymised_tokens/decisions:

Decisions
=========

Open:

* **Who may create and use such tokens.** Recommended: everyone who may
  create a personal access token may create an anonymised one; each table is
  served only to owners with the global listing right for it
  (``list_global_member``, ``view_klettertreff``, ``view_global_freizeit``),
  the feedback list only to owners with ``feedback.view_feedback``.
* **Feedback: fields, masking, cut-off.** Recommended: the fields listed
  under :ref:`feedback <development_manual/anonymised_tokens/feedback>`,
  e-mail and phone numbers masked, resolved notes older than 12 months left
  out.

Answered:

* **Threshold k.** 5, configurable, never below 3.
* **Legal sign-off.** Christian signs off the
  :ref:`legal points <development_manual/anonymised_tokens/gdpr>` himself
  before the feature is switched on.
* **Writes.** None for now: anonymised tokens are read-only.

The decisions about writes are listed under
:ref:`later <development_manual/anonymised_tokens/later>`.


Summary
=======

* An **anonymised** personal access token is **read-only** and may only
  call ``GET`` or ``HEAD``; every other method is refused with a clear 403 in
  the API's authentication layer, on every authenticated route.
* It is refused by every authenticated route and accepted only by
  ``/api/anonymised/``: a catalogue and a few **fixed aggregate tables**.
  No table contains a record about a person, an ID, a pseudonym or free text.
* Cells counting fewer than *k* persons are **suppressed** (*k* = 5, never
  below 3), plus cells a total would give away. No noise, rounding or history.
* Only users with the global listing right may read a table, so every reader
  gets the same tables and there is nothing to difference.
* One separate route reads feedback, **minimised and masked but not
  anonymous**.


.. _development_manual/anonymised_tokens/tokens:

Tokens and enforcement
======================

``logindata.PersonalAccessToken`` gets ``anonymised = BooleanField(default=False)``,
set when the token is created and never changed. An anonymised token is
always created with ``read_only = True``.

Both rules are enforced in ``contrib.api.auth.user_for_token``, which every
bearer (``OAuth2Bearer``, ``optional_bearer``) goes through, so no view
checks anything itself. They concern **every authenticated route**. Routes
with ``auth=None``, such as ``/api/ping`` and the public website routes
(``/api/public/…``), never look at a token, so an anonymised one is neither
refused nor used there; they expose no personal data to anyone.

**Read-only.** For an anonymised token, any method other than ``GET`` or
``HEAD`` is refused before the route runs, with
``Forbidden(_("Anonymised access tokens may only read."), code="anonymised_read_only")``.
The check sits next to the existing ``read_only`` check and is stricter
(``OPTIONS`` is refused too). It applies to ``/api/anonymised/`` as well, and
to ``optional_bearer``, so the feedback form refuses an anonymised token
instead of treating it as anonymous.

**Only ``/api/anonymised/``.** ``user_for_token`` gets a parameter
``allow_anonymised=False`` and raises
``Forbidden(..., code="anonymised_token")`` for an anonymised token unless
the caller allows it. This refusal is **unconditional**: it comes right
after the token has been resolved and checked (validity, ``is_api_token``,
Kompass access, second factor) and **before** the ``request is not None``
branch, so it also applies when ``user_for_token`` is called without a
request; only the read-only method check needs the request. ``OAuth2Bearer``
and ``optional_bearer`` do not allow anonymised tokens, so every existing and
future authenticated route refuses them without being changed. A
subclass, ``AnonymisedBearer``, allows it and is attached only to the
``/api/anonymised/`` router. Routes opt in; they cannot forget to opt out.
Kompass access and a second factor are checked as before. Such a token cannot
sign out (``/api/logindata/logout`` is a ``POST``); personal tokens are ended
from the token list.

**Only global readers.** A table is served only to a user who may already
list everything it counts:

* member tables: ``members.list_global_member``;
* ``klettertreff``: ``members.view_klettertreff``, checked by
  ``guards.guard_view_klettertreff`` as in ``list_klettertreff``
  (Klettertreffs have no list scope);
* ``excursions`` and ``excursion-participants``: ``members.view_global_freizeit``.

Others get 403 for that table. So every owner, and the provider, sees the
same numbers; with scoped tables, two owners' tables could be subtracted to
give an unsuppressed difference.


What is anonymised, and how
===========================

Nothing is pseudonymised: the tables **aggregate** instead. A response never
contains a member, a member's ID or a pseudonym, so there is nothing to keep
stable per token or per agent and nothing to link across tokens. The only
identifiers handed out are group IDs (groups are not persons) and, on the
feedback route, the note's ID, so that the owner can find a note in Kompass.

Groups are named in the catalogue only if ``show_website`` is set, otherwise
"Gruppe <ID>", as an internal group may be named after a person.


Endpoints
=========

``GET /api/anonymised/catalogue``
   Groups (ID and name as above), the age bands and the periods on offer.
   No counts.
``GET /api/anonymised/tables/{name}``
   One fixed table; the event tables take ``?year=…``. The agent cannot
   choose dimensions or filters.
``GET /api/anonymised/feedback``
   See :ref:`feedback <development_manual/anonymised_tokens/feedback>`.

No other route accepts an anonymised token. Adding a route, a table or a
dimension is a design change that needs review.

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
  groups. An excursion counts in the quarter it starts in.
* *Sessions* and *excursions* count events and are always published.
  *Attendances* (attendee rows) and *distinct attendees* share one
  suppression decision, made on distinct attendees. Only attendees count:
  ``KlettertreffAttendee`` rows, and ``NewMemberOnList`` rows with
  ``content_type`` = ``Freizeit``. Leaders (``Klettertreff.jugendleiter``,
  ``Freizeit.jugendleiter``) are not counted.
* Only **completed quarters** are filled, and the **year column only for a
  completed year**: year minus earlier quarters would give a later quarter.
* The member tables describe **today** (Kompass stores no history). Two
  readings may differ by one: someone in a cell of at least *k* joined, left
  or had a birthday, which the group knows anyway. Accepted as low risk.
* **No table counts members across groups**: were every member in exactly
  one group, the group rows would add up to it and give back a column's one
  suppressed cell.

.. _development_manual/anonymised_tokens/suppression:

Small-cell suppression (k-anonymity)
------------------------------------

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
Distinct persons are always treated as adding up. The rule:

   A line with suppressed cells must have **at least two**, and the values
   suppressed in it must **sum to at least k** (in distinct persons, and in
   attendances or participations where the line adds them up). A cell
   with 0 events is known to be 0 and counts as published here. If a line
   fails, its smallest cell (by distinct persons) that has events and is
   **published for the first time** is suppressed too: in a quarter row the
   year cell, never a quarter already seen. Repeat until every line passes.

A line whose total is itself suppressed needs no rule. Otherwise the agent
learns only the sum *S* ≥ *k* of the suppressed cells with events: none of
them is pinned to 0, and all are pinned only when all are *k* − 1, which
shows no "1 of 1" and no "all *n*".

**No noise, no rounding.** Noise counters many overlapping queries; here the
tables are fixed and the same for every reader, and nothing an agent does
can change them.


.. _development_manual/anonymised_tokens/feedback:

Feedback (read only)
====================

``GET /api/anonymised/feedback`` lets the agent read feedback, e.g. to group
it by topic. It is **not anonymous**.

For owners with ``feedback.view_feedback``, checked by ``authorize`` as in
``list_feedback``. Newest first, paged by ``limit``/``offset``; per note only
``id``, ``message``, ``date`` (``created`` as a date), ``status``
(``"open"`` or ``"resolved"``) and ``responses`` (``message`` and ``date``
each). Never ``submitted_by``, ``resolved_by``, ``author``, ``page_url``,
``user_agent``, ``resolved_at`` or a person's ID. Resolved notes older than
``API_ANONYMISED_FEEDBACK_MONTHS`` (default 12) are left out; open ones are
always included.

**Masking**, on the server, in notes and responses alike: e-mail addresses
(``\S+@\S+\.\w+``) become ``[E-Mail]``; phone numbers (an optional ``+``,
then at least six digits separated only by spaces, ``/``, ``-`` or brackets,
so dates with dots stay) become ``[Telefon]``. Names, addresses or
descriptions in free text **cannot be removed reliably** and are not
attempted.

Fields, masking and cut-off are an open decision.


.. _development_manual/anonymised_tokens/gdpr:

Legal note
==========

Christian signs off the legal side himself; this section lists what he
signs off.

**The tables are anonymous data.** Under Recital 26, data is anonymous if the
person is not identifiable by "all the means reasonably likely to be used",
such as singling out. The agent receives counts over coarse categories, with
no IDs, names, dates of birth or free text; each published *person* count is
at least *k*. The one realistic route back to a person, a small cell telling
someone who knows them something new, is closed by suppression. Anonymity is
judged from the recipient's means (CJEU, *EDPS v SRB*, C-413/23 P, 2025).

**Computing them is still processing**, by the section as controller, under
Art. 6(1)(f) (planning and reporting on the youth work), as statistical
further processing that Art. 5(1)(b) deems compatible, with anonymisation as
the Art. 89(1) safeguard. The tables carry no sensitive attribute (health,
training outcomes, finance, free text); minors (Recital 38) are why *k* is 5.
The LLM provider receives only anonymous aggregates for the tables, so it is
not a processor for them.

**Feedback is personal data**, minimised and pseudonymised (Art. 4(5)): a
note may name or describe its sender or others. Lawful basis Art. 6(1)(f),
improving the software, what the note was sent for. The provider is a
processor here: it needs an Art. 28 agreement (no training on the data) and,
outside the EEA, a Chapter V basis; the token dialog names the providers
approved for feedback. The feedback dialog already tells senders that AI
models read feedback (Art. 13).

**To confirm before switching on:** that the tables and *k* count as
anonymous; the lawful bases; whether the privacy notice needs a sentence on
internal statistics; an Art. 30 entry referring to this page and a short
DPIA screening (minors and new technology are EDPB indicators); the provider
agreement for feedback.


Implementation and tests
========================

``PersonalAccessToken.anonymised`` and the settings; the read-only check,
``allow_anonymised`` and ``AnonymisedBearer`` in ``contrib/api/auth.py``;
``members/api/anonymised.py`` with the router (errors name parameters, never
values), the catalogue, one ``Count(..., distinct=True)`` query per table
behind the global guards, one ``suppress(table, k)``, and the feedback list
with ``mask_contacts(text)``; the option in ``logindata/api/tokens_router.py``
and the token dialog.

Tests to write:

* every existing authenticated route refuses an anonymised token (routes
  with ``auth=None``, such as ``/api/ping`` and ``/api/public/…``, are
  excluded: they never read a token), also when ``user_for_token`` is called
  without a request;
* every non-``GET``/``HEAD`` request with an anonymised token is refused with
  ``anonymised_read_only``, on ``/api/anonymised/`` and elsewhere (feedback
  form and logout included), and an anonymised token is always created
  read-only;
* no person field, ID or canary name in any response;
* a property test that every line passes the suppression rule, and *k* below
  3 fails the system check;
* the global guards for each table;
* feedback needs ``view_feedback``, returns only the listed fields, masks
  e-mails and phone numbers (not dates) and honours the cut-off.


.. _development_manual/anonymised_tokens/later:

Later: writes
=============

An earlier draft let anonymised tokens write. It is cut for now; reviving it
needs a design review. What it contained:

* ``POST /api/anonymised/members/membership``: add or remove the members of a
  group selected by age band and gender to or from a target group, answering
  without a count, so the agent never learns whom it changed.
* **Written groups leave the member tables for good**
  (``Group.anonymised_write_at``, never cleared), so "write, then read"
  cannot reveal a suppressed cell.
* **Never-writable groups**: the youth leader group, groups that grant rights
  and groups named as a permission scope.
* Feedback writes: resolve, reopen and answer the sender (mail signed by the
  owner).
* Audit of each write with member IDs, user and token, for auditors only.

Open questions if revived: whether written groups should leave the member
tables for every user, also when a write changed nobody;
which groups are never writable, and whether mail-forward groups are; which right a write needs (``may_change_member_group``, skipping
members the owner may not change silently); whether replies to feedback need
an AI note (AI Act Art. 50) or a rate limit; and the lawful basis for writes
(Art. 6(1)(b)).

Also not part of this design: a membership history (member tables for past
dates), tables with sensitive attributes, scoped tables for leaders without
global rights (would need protection against differencing), and anonymised
OAuth applications (would need an OAuth scope).
