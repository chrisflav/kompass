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
beyond that is attempted.


Summary
=======

* A personal access token can be created as **anonymised**. Such a token is
  refused by every existing route and accepted only by a new router,
  ``/api/anonymised/``, which offers a catalogue, a few **fixed aggregate
  tables** and one **bulk membership write**. No response contains a record
  about a single person, a person's ID or free text.
* Table cells counting fewer than *k* persons are **suppressed** (*k* = 5 by
  default, never below 3). A second cell is suppressed only where a row or
  column total would otherwise give a suppressed cell away. There is no noise,
  no rounding and no membership history.
* A write selects members by attributes the tables publish anyway (group, age
  band, gender), answers without any count, and **takes its target group out
  of the member tables for good**. Thus no published number ever depends on an
  anonymised write, and "write, then read" learns nothing.
* Every request is in the audit trail; a write records exactly which members
  it changed, for auditors only.


.. _development_manual/anonymised_tokens/gdpr:

GDPR basis
==========

**The output is anonymous data.** Under Recital 26, data is anonymous if the
person "is not or no longer identifiable", taking into account "all the means
reasonably likely to be used", such as singling out, by the recipient or by
anyone else. What the agent receives is a small set of counts over coarse
categories (group, age band, gender, quarter), each counting at least *k*
persons, with no IDs, names, dates of birth or free text. There is nothing to
single out, and nothing to link with another source except the categories
themselves. The one realistic route back to a person, a small cell that tells
someone who already knows the person something new about them, is closed by
suppression (see :ref:`below <development_manual/anonymised_tokens/suppression>`).
Whether data is anonymous is judged from the recipient's means: the CJEU
confirmed this relative view in *EDPS v SRB* (C-413/23 P, 2025). The agent and
its provider have no key, no row and no ID to link anything to.

**What is still processing of personal data**, by the section as controller:

* computing the tables on the server from member, Klettertreff and excursion
  records;
* applying a bulk write, which changes the group memberships of identified
  members;
* the audit trail entries for both.

For these:

Lawful basis
   The same as for the section's ordinary membership management: Art. 6(1)(b)
   (the membership relationship under the statutes, which includes organising
   groups) for the writes, and Art. 6(1)(f) (the section's legitimate interest
   in planning and reporting on its own youth work, e.g. for funding
   applications and the general meeting) for the statistics. Statistics that
   stay inside the association are compatible with the purpose the data was
   collected for (Art. 5(1)(b), Art. 6(4)).
Minimisation and purpose limitation (Art. 5(1)(b), (c))
   The tables are fixed and coarse, use no sensitive attribute (no health
   data, training outcomes, finance or free text) and are limited to what the
   token owner may already list. The write uses only attributes it needs to
   select members.
Minors
   Many members are children. Recital 38 asks for specific protection, and
   under Art. 6(1)(f) their interests weigh more in the balancing test. This
   design takes it into account with the threshold of 5 rather than 3, no
   sensitive attributes, and outputs that are anonymous. Art. 8 (consent of
   children to online services) does not apply: no consent is relied on.
LLM or agent provider
   It receives only anonymous aggregates, so it is not a processor of
   personal data for these outputs: no processing agreement (Art. 28) and no
   third-country transfer rules (Chapter V) apply to them. What the *owner*
   types into the agent is their responsibility, as with any other tool; the
   token cannot fetch personal data for it.
Data-subject rights
   Apply to the source records as before; the aggregates need no handling.
Record of processing (Art. 30)
   Advisable: add one entry, "anonymised statistics and bulk membership
   changes through agent tokens", referring to this page.
DPIA (Art. 35)
   Probably not required: the personal data processed is the section's
   ordinary records, on its own server, and nothing personal leaves. However,
   two of the EDPB's indicators apply (vulnerable data subjects, new
   technology), so a short, documented DPIA screening is advisable. It can
   largely reuse this page.

**Open points** for Christian or the section's data-protection contact to
confirm:

1. that the tables and *k* below are accepted as anonymous in the sense of
   Recital 26;
2. which lawful basis to name for the statistics (6(1)(f) as proposed, or
   6(1)(b) if the statutes cover reporting);
3. whether the privacy notice (Art. 13) already covers internal statistics,
   or needs a sentence about them;
4. whether a DPIA screening suffices, and the Art. 30 entry.


Tokens
======

``logindata.PersonalAccessToken`` gets ``anonymised = BooleanField(default=False)``,
set when the token is created and never changed afterwards. It is independent
of ``read_only``: an anonymised read-only token gets the tables; an anonymised
token that is not read-only can also write. Anyone who may create personal
access tokens may create an anonymised one, as it sees strictly less.

**One enforcement point.** ``contrib.api.auth.user_for_token`` gets a
parameter ``allow_anonymised=False`` and raises
``Forbidden(..., code="anonymised_token")`` for an anonymised token unless
the caller allows it. ``OAuth2Bearer`` and ``optional_bearer`` do not, so
every existing and future route refuses such tokens without being changed.
A subclass, ``AnonymisedBearer``, allows it and is attached only to the
``/api/anonymised/`` router. Routes therefore opt in; they cannot forget to
opt out. Kompass access, a second factor and ``read_only`` are checked as
before.

**Rights still apply.** The tables count only rows the token's user may list,
via ``contrib.permissions.scope_queryset`` (members; Klettertreffs and
excursions, with all their attendees). A write changes only members the user
may change. An anonymised token never sees more than its owner.


Reads
=====

``GET /api/anonymised/catalogue``
   Groups (ID, name if ``show_website`` is set, otherwise "Gruppe <ID>",
   since an internal group may be named after a person; whether the member
   tables include it; whether it may be a write target), the age bands, and
   the periods on offer. No counts.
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
     - event group (+ "no group", + all groups) × quarter (+ year);
       excursions, participations, distinct participants
     - completed quarters of a year
   * - ``excursion-participants``
     - age band × gender; distinct participants
     - a completed year
   * - ``members-group-age``
     - group × age band (+ group total); members
     - today
   * - ``members-group-gender``
     - group × gender (+ group total); members
     - today
   * - ``members-age-gender``
     - age band × gender (+ totals); members
     - today

Definitions:

* *Members* are confirmed members. Age bands are taken on the last day of
  the period, or today: under 10, 10–11, 12–13, 14–15, 16–17, 18–26, 27 and
  over (the JDAV age limits), and "unknown" for a missing birth date, so
  that the bands add up to the total.
* The group of an event table is the **event's** group (``Klettertreff.group``,
  ``Freizeit.groups``), not the attendees' current groups. An excursion with
  several groups counts in each, so its row cells do not add up across
  groups. An excursion counts in the quarter it starts in.
* *Sessions* and *excursions* are counts of events, not persons, and are
  always published. *Attendances* (attendee rows) and *distinct attendees*
  share one suppression decision, made on distinct attendees. Excursion
  values count participants (``NewMemberOnList``), not leaders.
* Only **completed quarters** are filled. The current quarter is never
  published, so daily readings cannot reveal who came to yesterday's
  Klettertreff. The year column covers the completed quarters. "The past
  year" is answered with this year's completed quarters plus last year's.
* The member tables describe **today**. There is no history: Kompass stores
  group membership only as it is now. Two readings on different days may
  differ by one, which says that someone in a cell joined, left or had a
  birthday, not who. Knowing that someone joined or left a group is what
  members of that group know anyway, and the cell is still about at least
  *k* people. This is accepted.
* Member tables omit groups that anonymised writes have targeted
  (see :ref:`writes <development_manual/anonymised_tokens/writes>`). There
  is no "all groups" row, as a member may be in several groups or in none.
  Totals over all members come from ``members-age-gender``.

Adding a table or a dimension is a design change that needs review.

.. _development_manual/anonymised_tokens/suppression:

Small-cell suppression
----------------------

``API_ANONYMISED_MIN_CELL_SIZE`` (*k*) defaults to **5**; a system check
refuses values below 3. A cell whose number of distinct persons is below *k*,
**zero included**, is published as ``{"value": null, "suppressed": true}``,
together with every other value of that cell (attendances, participations).
Only cells counting events (sessions, excursions) are published as they are,
since they are not about persons.

*Why these numbers.* The minimum frequency rule of official statistics uses 3
as its floor: in a cell of 2, each contributor can work out the other's
value. For tables about people in small, closely acquainted populations, and
for health or school data, 5 or more is common. A youth group is exactly such
a population: everyone in it knows everyone else, and many are minors. Hence
5 by default, configurable down to 3.

*Why suppress a "3" at all*, when "there are exactly 3 female 13-year-olds"
does not identify anybody? It doesn't, and the count alone is not the
problem. The problem is a cell that tells someone who **already knows** a
person something about them that they did not know:

* **1 of 1.** "Gruppe 7, distinct attendees in Q3: 1, attendances: 9".
  Anyone who knows that Lena is the only one in Gruppe 7 who still comes to
  Klettertreffs learns how often she came.
* **All *n* have X.** If a group's total is 4 and its "12–13" cell is 4
  too, anyone who knows one member of the group learns their age; if a
  cell is 0, everyone in the line lacks that attribute.

Suppressing everything below *k*, zero included, removes "1 of 1" and leaves
"all *n* have X" only for groups of at least *k*. Because the tables contain
no sensitive attribute, what such a group-level statement can reveal is
participation or group membership, which the people around the person know
anyway. A table with a sensitive attribute (health, training outcomes,
finance) would need a stricter rule; this design has none.

**Complementary suppression, only where totals give a cell away.** Some
lines of a table add up to a published total: the age bands or genders of a
group to its group total; the quarters of a row to its year (attendances,
participations); the rows and columns of ``members-age-gender``; the attendances of
the groups in a ``klettertreff`` column (each Klettertreff has exactly one
group). If such a
line has **exactly one** suppressed cell, the total minus the others gives
it, so the line's smallest other cell is suppressed too; this is repeated
until no line has exactly one suppressed cell. Nothing else is done.
Distinct persons across quarters or across event groups do not add up (one
person can be in several), so those lines need no rule.

With two or more suppressed cells in a line, the agent learns their sum *S*,
and each lies between 0 and *k* − 1. A cell is pinned only if all *m* of them
are exactly *k* − 1 (*S* = *m*\ (*k* − 1)): a value that says no more than a
published *k* − 1 would. No value below *k* − 1 can be derived.

**No noise, no rounding.** Noise is needed only against attackers who
combine many overlapping queries. The agent cannot form such queries: the
tables and periods are fixed, and writes cannot change what the tables count
(see below). Exact counts are also what the use case needs.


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

The write selects the confirmed members who are in ``filter.group`` today,
are in one of the age bands (today) and of the genders (``null`` means all),
and whom the user may change (``members.may_change_member_group``, and
``guard_change_member`` for each, as on the member page). It adds them to
the target group, or, for ``"remove"``, removes them from it. It runs in one
transaction and answers ``200 {"status": "done"}``, the same whether it
changed a hundred members or none (for the few hundred rows of a section, the
response time says nothing useful either). Members the user may not change
are skipped silently; this is unobservable, as the target leaves the tables
(below). There is no dry run.

Errors depend only on the request and on configuration, never on members:
403 for a read-only token or a user without ``may_change_member_group``; 422
for a group not in the catalogue; 403 for a target that is never writable.
**Never writable** are the youth leader group (``settings.YOUTH_LEADER_GROUP``),
every group whose membership grants rights (a ``PermissionGroup``, or, once
the ``access`` app is in use, a role assigned to the group), and every group
named as a scope in any permission (``list_groups``, ``view_groups``,
``change_groups``, ``delete_groups``, or a role's named-groups scope).
Membership in them does more than group people: it changes who may see or
change a member, and so which members *someone's* tables count, which would
let a write show up in tables other than the target's. Groups that are mail-forward targets may be
written: what the members receive is the owner's decision, as in the
frontend.

**Write, then read.** Without care, an agent could put a suppressed cell
(say the one 16-year-old in group 3) into a group with a published count and
read the difference. The rule that prevents it:

   A group that an anonymised write has targeted is left out of the member
   tables, for every user, from that moment on.

``Group.anonymised_write_at`` is set in the write's transaction and never
cleared. This is sound because it makes every published number independent of
anonymised writes: a write changes only its target's membership; the member
tables omit the target; the event tables count the *event's* group, which a
write cannot change; ``members-age-gender`` counts all members, whatever their
groups; no user's scope depends on the target's membership (scope groups are
never writable); and no table has an "in any group" total that a removal could change.
The source group of an ``add`` is unchanged. Nothing to subtract, so nothing
to isolate.

The cost: a target group has no member tables any more (its Klettertreff and
excursion tables remain). The typical targets, a group for an event or a new
season, lose little. Clearing the flag later would let a reading after the
write be compared with one before, so it is not offered.

**Who may write**: the owner of an anonymised, read-write token, within their
own rights as above. The token dialog offers "read and write" only to users
with ``may_change_member_group``.

**Audit.** The existing audit trail already records every membership change
with the member IDs added or removed, the acting user and the token
(``token:<id>``). The endpoint adds one event, ``anonymised.membership_changed``,
with the request (operation, target, filter), sharing the request ID with
those changes. So an auditor (superusers and ``audit.view_auditentry``) can see
exactly whom each write affected and undo it; the agent cannot, since the trail
is not on the anonymised router. Reads are recorded like any figure: a
``read`` of the route with its parameters, without IDs.


Implementation outline
======================

Models
   ``PersonalAccessToken.anonymised`` (bool); ``Group.anonymised_write_at``
   (datetime, null). No other model, no history, no stored releases.
Settings
   ``API_ANONYMISED_MIN_CELL_SIZE`` (5; system check ≥ 3).
Code
   ``contrib/api/auth.py``: ``allow_anonymised`` in ``user_for_token``,
   ``AnonymisedBearer``. A new module ``members/api/anonymised.py``: the router
   with its own exception handlers (errors name parameters, never values),
   the catalogue, one function per table (a few ``values().annotate(Count(...,
   distinct=True))`` queries over ``scope_queryset``), one ``suppress(table,
   k)`` function for both rules, and the write. Token creation in
   ``logindata/api/tokens_router.py`` and the SPA's token dialog get the
   option.
Tests
   * every existing route refuses an anonymised token (403
     ``anonymised_token``), walked over the URL resolver, including
     ``optional_bearer``; the anonymised router refuses nothing else;
   * the anonymised schemas contain no person field (a walk over the
     OpenAPI schema against an allowlist of property names), and seeded
     canary names, emails and comments appear in no response;
   * suppression: unit tests for the two rules, and a property test over
     random small tables that no line with a published total has exactly one
     suppressed cell;
   * tables respect ``scope_queryset``, and count the event's group;
   * writes: same answer for zero and many affected members; skipped
     members; refusals for read-only tokens and never-writable groups; the
     target vanishes from the member tables; audit entries record the IDs;
   * a test that every table function's output is unchanged by any
     anonymised write except for its target's absence.


.. _development_manual/anonymised_tokens/decisions:

Decisions for Christian
=======================

1. **Threshold *k*.** Recommended: 5, configurable, never below 3.
2. **Write targets leave the member tables for good.** Recommended: yes, as
   above. The alternative is no group-level member tables at all.
3. **Who may write.** Recommended: any user with
   ``may_change_member_group``, within their per-member rights, skipping the
   rest silently. Stricter: only holders of ``change_global_member``.
4. **Never-writable groups.** Recommended: the youth leader group, groups
   that grant rights and groups named as a permission scope; mail-forward
   groups stay writable. (A youth leader can still fill a new group from
   their own group.)
5. **Legal sign-off.** Recommended: the data-protection contact confirms the
   :ref:`open points <development_manual/anonymised_tokens/gdpr>`, and the
   section adds the Art. 30 entry and a short DPIA screening before the
   feature is switched on.


Appendix: outlook
=================

Not part of this design, listed so they are not rediscovered as new ideas:

* **Membership history** (``GroupMembershipPeriod``) would allow member
  tables for past dates. It is only worth building if past group figures are
  actually needed.
* **Tables with sensitive attributes** (training outcomes, costs per
  excursion) would need a homogeneity rule ("all failed") and a review.
* **Anonymised tokens for OAuth applications** would need an OAuth scope; for
  now only personal tokens can be anonymised.
