.. _development_manual/anonymised_tokens:

=====================================
Anonymised access tokens (for agents)
=====================================

.. note::

   This is implemented and **switched off** by default
   (``API_ANONYMISED_ENABLED``). The
   :ref:`legal points <development_manual/anonymised_tokens/gdpr>` were signed
   off on 2026-12-21 (see *Sign-off* there). An instance switches it on once
   it has the documents listed there.

An agent (an LLM-based assistant, or a script run by one) should be able to
answer questions such as "how many people attended Klettertreffs over the past
year, and in which groups?" without ever receiving personal data. Anonymised
tokens are **read-only**: an agent may look, never change anything. Writes
were part of an earlier draft and are cut for now (see
:ref:`later <development_manual/anonymised_tokens/later>`).


.. _development_manual/anonymised_tokens/decisions:

Decisions
=========

All decisions are taken:

* **Who may create and use such tokens.** Everyone who may create a
  personal access token may create an anonymised one; each table is served
  only to owners with the global listing right for it
  (``list_global_member``, ``view_klettertreff``, ``view_global_freizeit``),
  the feedback list only to owners with ``feedback.view_feedback``.
* **Feedback: fields, masking, cut-off.** The fields listed under
  :ref:`feedback <development_manual/anonymised_tokens/feedback>`, e-mail
  and phone numbers masked, resolved notes older than 12 months left out.
* **Threshold k.** 5, configurable, never below 3.
* **Legal sign-off.** Christian signed off the
  :ref:`legal points <development_manual/anonymised_tokens/gdpr>` himself on
  2026-12-21; an instance switches the feature on once it has the documents
  listed under *Sign-off*.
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
* Every table is a **stored snapshot**: member tables are taken at the end
  of each quarter, event tables frozen once a quarter (or year) is over. The
  API serves only these stored snapshots and never computes a table live, so
  reading again, or later, gives the same numbers.
* Cells counting fewer than *k* persons are **suppressed** (*k* = 5, never
  below 3), plus as many others as needed so that an **exact audit** over
  all of a table's sums cannot place a suppressed cell between bounds less
  than *k* apart, by a deterministic algorithm. No noise, no rounding.
* Only users with the global listing right may read a table, so every reader
  gets the same tables and there is nothing to difference between readers.
* One separate route reads feedback, **minimised and masked but not
  anonymous**.


.. _development_manual/anonymised_tokens/tokens:

Tokens and enforcement
======================

``logindata.PersonalAccessToken`` gets ``anonymised = BooleanField(default=False)``,
set when the token is created and never changed. An anonymised token is
always created with ``read_only = True``.

The feature is switched on by ``API_ANONYMISED_ENABLED`` (default off,
``anonymised_enabled`` in ``[api]`` of ``settings.toml``). While it is off,
the token dialog offers no anonymised option, ``AnonymisedBearer`` refuses
every token, and no snapshots are taken.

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
instead of treating it as anonymous. A method a route does not have is
refused earlier, with 405, before any token is looked at: Django Ninja
picks the operation by method first. The routes of ``/api/anonymised/``
are ``GET`` only, so ``HEAD``, ``OPTIONS`` and ``POST`` there get 405,
which carries no data.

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
   Groups (ID and name as above), the age bands and the stored snapshots
   (table, period, revisions, when taken). No counts.
``GET /api/anonymised/tables/{name}``
   One fixed table, read from the stored
   :ref:`snapshots <development_manual/anonymised_tokens/snapshots>`: the
   event tables take ``?year=2026`` (the year's frozen quarters so far), the
   member tables ``?quarter=2026-Q3``; both take ``?revision=…`` (default:
   the latest), which selects a whole
   :ref:`revision set <development_manual/anonymised_tokens/revisions>`, so
   the quarters and the year column of a response always come from the same
   revision and add up. A period without a snapshot is a 404; nothing is
   computed on request. The agent cannot choose dimensions or filters.
``GET /api/anonymised/feedback``
   See :ref:`feedback <development_manual/anonymised_tokens/feedback>`.

No other route accepts an anonymised token. Adding a route, a table or a
dimension is a design change that needs review.

``/api/anonymised/`` also accepts **ordinary** credentials: an ordinary
personal access token and the app's own login, with the same global
guards. A reader with the global listing right may see far more through
the ordinary routes, and every reader gets the same stored tables, so this
gives nobody anything new; it lets an owner check what an agent would see
before handing out a token. Only the refusal elsewhere is specific to
anonymised tokens.

A token a **third-party application** obtained with the ``kompass-api``
scope is refused there (403, ``code="anonymised_application"``), although
every other authenticated route accepts it: such an application is not one
of the credentials named above, and handing anonymous tables to whatever
application a user once consented to is not what that consent was for.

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
     - end of a quarter
   * - ``members-group-gender``
     - group × gender (+ group total); members
     - end of a quarter

Definitions:

* *Members* are members that are confirmed (``confirmed``), active
  (``active``) and have not left by the end of the period (no
  ``leave_date``, or one after the period's last day); people who left
  are not counted, nor those who joined after it (a ``join_date`` after
  the period's last day, as a snapshot taken a few days late would see
  them). Age bands are taken on the last day of
  the period: under 10, 10–11, 12–13, 14–15, 16–17, 18–26, 27 and
  over (the JDAV age limits), and "unknown" for a missing birth date.
* The group of an event table is the **event's** group (``Klettertreff.group``,
  ``Freizeit.groups``), not the attendees' current groups. An excursion with
  several groups counts in each, so ``excursions`` has no "all groups" row:
  whether the group rows add up to it would show whether excursions shared
  groups. An excursion counts in the quarter it starts in.
* Quarters and years are those of the **local date** in ``TIME_ZONE``:
  ``Freizeit.date`` is a date and time, and an excursion starting at
  00:30 on 1 July belongs to the third quarter wherever the server runs.
* *Sessions* and *excursions* count events and are always published.
  *Attendances* (attendee rows) and *distinct attendees* share one
  suppression decision, made on distinct attendees. Only attendees count:
  ``KlettertreffAttendee`` rows, and ``NewMemberOnList`` rows with
  ``content_type`` = ``Freizeit``. Leaders (``Klettertreff.jugendleiter``,
  ``Freizeit.jugendleiter``) are not counted.
* Only **completed quarters** are filled, and the **year column only for a
  completed year**: year minus earlier quarters would give a later quarter.
* The member tables describe the **end of a quarter**, as stored then
  (Kompass keeps no membership history, so a snapshot cannot be taken
  afterwards).
* **No table counts members across groups**: were every member in exactly
  one group, the group rows would add up to it and give back a column's one
  suppressed cell.

.. _development_manual/anonymised_tokens/snapshots:

Stored snapshots
----------------

A table computed live changes whenever the data does, so two readings a few
days apart can be subtracted, and a cell suppressed in one reading may be
derived from the other. Kompass keeps no history, so "has this cell been
published before?" could not even be answered. Therefore the API serves
**only stored snapshots**, and a snapshot never changes once taken.

**Periods.** Member tables are taken at the **end of each quarter**, not of
each month. The event tables are quarterly too, so all tables describe the
same periods; four snapshots a year instead of twelve give four differences
to compare instead of twelve, and over a quarter more changes pile up, so a
difference between two snapshots is less often the change of one person.
Planning and reporting (the yearly membership count, group sizes for the
next season) do not need monthly figures.

**When they are taken.** ``members.anonymised.take_snapshots()`` takes
every snapshot that is due and missing; it is idempotent. It runs daily as
the Celery task ``members.tasks.take_anonymised_snapshots``, whose beat
entry is added to ``members.schedules.SCHEDULES`` like the others::

   (
       "members: take anonymised snapshots",
       "members.tasks.take_anonymised_snapshots",
       "ANONYMISED_SNAPSHOTS_TIME",
   ),

``ANONYMISED_SNAPSHOTS_TIME`` is ``anonymised_snapshots`` in
``[schedules]``, default ``"00:00"``; ``""`` switches the entry off, as for
the other tasks. Whether the feature is on is checked **in the task**, not
through the time: with ``API_ANONYMISED_ENABLED`` off, the task takes no
snapshot and only applies retention (below), so switching the feature on or
off needs no change to the schedule, and old snapshots still expire while
it is off. The management command ``anonymised_snapshots`` calls the same
function, for a run by hand and for ``--revise`` and ``--delete-all``. The
task takes:

* the **member** tables of a quarter on the first run on or after the
  quarter's last day ends (normally at the configured time on the 1st of
  January, April, July or October). As there is no history, they describe
  the moment they are taken, which is stored (``taken_at``); age bands are
  taken on the quarter's last day. A run more than 14 days late takes no
  member snapshot for that quarter: a gap, rather than a mislabelled one.
* the **event** tables' quarter column once
  ``API_ANONYMISED_FREEZE_DAYS`` (default 14) days have passed after the
  quarter, so that attendances entered late still count; with the fourth
  quarter also the year column and ``excursion-participants``.

Edits made after a snapshot was taken (an attendee added to a past
Klettertreff, a corrected birth date) never change it.

**Storage.** A model ``members.AnonymisedSnapshot``:

* ``table`` (one of the fixed names) and ``period`` (``"2026-Q3"``, or
  ``"2026"`` for the year column and ``excursion-participants``);
* ``revision`` (1, 2, …) and ``reason`` (required from revision 2 on, the
  kind of correction only, see below),
  unique together with ``table`` and ``period``. All snapshots of one
  :ref:`revision set <development_manual/anonymised_tokens/revisions>` carry
  the same number;
* ``taken_at``, ``k`` and ``algorithm`` (the version of the suppression
  code), so that every snapshot says how it was made;
* ``cells``: JSON with the **published cells only**, each with its row
  (group ID, ``"all"``, ``"none"`` or ``"total"``), column and values, or
  ``{"value": null, "suppressed": true}``. The value of a suppressed cell is
  never stored, nor any member, ID or name.

Snapshots are written only by the command; ``save`` refuses to change an
existing row, and there is no form or route to edit one. The event table of
a year is assembled from its stored quarter and year snapshots.

.. _development_manual/anonymised_tokens/revisions:

**Revisions.** If published snapshots are wrong (a bug, a large import made
too late), they are revised. A revision never covers a single table or
quarter: tables that share a line are suppressed as one problem (see
:ref:`lines <development_manual/anonymised_tokens/suppression>`), and
revising part of a problem could leave a shared total suppressed in one
table and published in the other, or leave a failing line with no new cell
to suppress. A revision therefore covers a **whole problem**:

* ``--revise members 2026-Q3``: both member tables of that quarter;
* ``--revise events 2026``: all event tables of that year, that is every
  frozen quarter of ``klettertreff`` and ``excursions``, their year columns
  and ``excursion-participants`` (the latter two only once the year is
  complete).

``anonymised_snapshots --revise <members|events> <period> --reason …``
recomputes the whole set as **one problem**, with every cell new and the
set it revises (its latest revision) as *previous*, and writes a **new**
snapshot for each of its tables and periods, all with the same, next
revision number. The earlier set is kept and stays readable, and responses
carry ``revision`` and ``reason``. The revision is suppressed **against the
set it revises** (see below): every cell suppressed there stays suppressed,
and so does every cell whose distinct persons, attendances or
participations differ from the published values by 1 to *k* − 1, as the
difference would show a correction of a few persons or attendances. A
cell's events are always published, so a revision shows where sessions or
excursions were added or deleted.

What a revision does show is that a cell was corrected: a cell suppressed in
the new set whose partners did not change can be estimated, from the line
sums of the two sets, **exactly**, even below *k*. Say a group's Q4 goes
from 5 attendances (published) to 4 (suppressed), and its Q2 and Q3 are
suppressed in both: the year of the set before, minus its published
quarters, gives Q2 and Q3 together, and, assuming they did not change, any
sum the new set publishes that holds the new Q4 with them gives it. A
change of 1 to *k* − 1 in such a sum is suppressed, so this needs a sum
that changed by *k* or more. Without such a sum, the old value of a
corrected cell suppressed in both sets may still be narrowed by comparing
them, again assuming its partners did not change: the bounds of the two
sets together can be closer than those of either, though not pinned to one
value. The agent cannot check the assumption from
the tables, which is why the design accepts this (see the
:ref:`legal note <development_manual/anonymised_tokens/gdpr>`); a reason
that names what was corrected would make it certain. The **reason** is
published with every snapshot of the set, so it says only what kind of
correction was made ("Anwesenheiten nachgetragen", "Import kam zu spät"):
the command refuses a reason with a digit (a date, a count, an ID) or with
the name of a member or a group (any of 3 or more letters, as a whole word).

A member quarter can only be revised while it could still be taken, that
is within 14 days after the quarter: Kompass keeps no membership history,
so a later revision would describe another date. A later quarter of the
same year is therefore never based on a revision made after it. An event
year can be revised at any time, as events and their attendees carry
dates. Quarters frozen after a revision of an incomplete year belong to the
latest revision and are suppressed with its quarters as fixed cells;
earlier revisions of that year stay as they were.

A response for ``?year=…`` or ``?quarter=…`` comes from one revision set:
``?revision=latest`` (the default) means the highest revision of that year
or quarter, and a number that does not exist for it is a 404. Quarters of
one revision and the year column of another are never combined.

**Retention.** Snapshots are anonymous data, but they need not be kept
forever: the daily task deletes those whose period ended more than
``API_ANONYMISED_SNAPSHOT_YEARS`` (default 5) full years ago, all tables of
a year at once. Switching the feature off stops new snapshots; the command
can delete all of them (``--delete-all``).

**"Published before" is now well-defined:** a cell is published for the
first time in a snapshot if no earlier snapshot of the same revision set
holds it, that is, for event tables, no earlier quarter of the same year;
in a revision every cell is new. Cells of earlier snapshots of the set are
fixed and are never chosen for suppression again.


.. _development_manual/anonymised_tokens/suppression:

Small-cell suppression (k-anonymity)
------------------------------------

``API_ANONYMISED_MIN_CELL_SIZE`` (*k*) defaults to **5**; a system check
refuses values below 3. Raising *k* applies to new snapshots; older ones
keep the *k* stored with them, unless revised.

*Why.* Official statistics use 3 as the floor; for small, closely acquainted
populations and minors, 5 is common. The risk is a cell telling someone who
knows a person something new: "1 of 1" (1 attendee, 9 attendances), or "all
*n* have X" (a group of 4 whose "12–13" cell is 4, or a cell of 0).
Suppression below *k* removes the first, and leaves the second only for
groups of at least *k*, about what those around the person know anyway.

**Lines.** These add up to a published total: the age bands or genders of a
group to its group total; the quarters of a row to its year (sessions
excluded); the rows and columns of ``excursion-participants``, each to its
grand total; the groups of a ``klettertreff`` column to "all groups"; the
year cells of ``excursions`` (all rows) to the grand total of
``excursion-participants``. The line rule below treats distinct persons as
adding up. Tables sharing a line are suppressed together, as one problem: the two
member tables share their group totals (a group total is suppressed in both
or in neither), and the event tables of a year share the line above.

A cell with 0 events is known to be 0, so here it counts as published even
when suppressed. Member-table cells count members, not events, and always
count as cells with events. A line's **hidden members** are its suppressed
cells with events, **its total included**: a suppressed total whose cells
are all published is their sum, and hides nothing. A line **passes** if it
has no hidden member, or **at least two**; where its total is published,
the hidden cells' values must also **sum to at least k** (in distinct
persons, and in attendances or participations where the line adds them up).

Lines alone are not enough. ``klettertreff`` adds up in two directions (the
groups to "all groups", the quarters to the year), and so do the rows and
columns of ``excursion-participants``; one line can then give back the
suppressed total another line counted as protection, and rows and columns
together can pin cells that each line protects on its own. For example,
group A met once in Q1 with 2 attendees and group B once in each later
quarter: with A's year and the Q1 total suppressed, A's year is the year of
all groups minus B's published quarters, and the Q1 total the year minus
the later totals. Therefore an **audit** bounds every suppressed cell over
all of the problem's sums before a snapshot is stored.

**What an agent knows**, and the audit uses: every published value; that a
cell without events is 0; that each line's attendances or participations add
up to its total where the line adds them; that its persons add up to the
total in the member tables and ``excursion-participants``, and, where one
person may count in several cells (the quarters of a year, the groups of a
Klettertreff column, the excursion groups of a year), add up to at least the
total with none above it; that within a cell, persons are at most the
attendances or participations, and these at most persons times events (a
person attends an event once; used where the data keeps to that); and that
no value is negative. Fixed cells enter with their counts as they are now.
Over these linear equations and inequalities, with integrality relaxed, the
audit computes the smallest and the largest value of the persons, and of
the attendances or participations, of every suppressed cell with events.
Its **range** is the distance between the largest and the smallest whole
number in between (unbounded if there is no largest). A cell **passes the
audit** if each of its ranges is **at least k**, or, where even suppressing
every new cell would leave a range narrower, if it is as wide as that.

The bounds come from a small exact linear-programming solver in
``members/lp.py``: a two-phase simplex method on integers (rows with their
own denominator, so every bound is an exact fraction), with Bland's rule,
so that it always ends, solving each group of cells that share no line on
its own. The project has no numerical dependency; ``scipy`` (with ``numpy``)
would add tens of megabytes to the image for problems of at most a few
hundred variables.

The audit bounds each suppressed value once: suppressing one more cell
only widens what is allowed, so a value found wide enough stays so; and it
looks for the largest value only until it is *k* above the smallest. On a
dense synthetic year, every group active in every quarter, a whole event
year (the fourth quarter, or a revision) takes about 0.3 s with 10 groups,
2 s with 25 and 9 s with 40, growing about with the cube of the number of
active groups; a member quarter is smaller. There is no size limit: the
counts are read in one transaction and the snapshots stored in another,
and none is open while they are suppressed, so a longer audit only delays
the daily task. If a concurrent run stored a snapshot of the same tables
and year in between, nothing is stored: the daily task then takes what is
still due once more, and a revision fails and is made again. The storing
transaction first locks a row of the year (``AnonymisedSnapshotLock``,
``select_for_update``) and only then compares what is stored with what
the snapshots were computed from, so two runs storing different snapshots
of the same year, such as a quarter frozen into one revision set and a
revision of that set, store one after the other, and the second finds the
first's. SQLite takes no row locks, but runs one writing transaction at a
time and refuses one that read before another wrote ("database is
locked"), so there overlapping runs fail instead of both storing.
Dropping a margin instead, such as the "all groups" quarters, would remove one
direction of ``klettertreff`` but not of ``excursion-participants``, and
change the tables; the audit needs neither.

**Algorithm.** A snapshot is computed from the raw counts of the cells it
publishes for the first time (the *new* cells), the cells already fixed in
earlier snapshots of the same revision set, and the *previous* snapshot:
for member tables the latest earlier member snapshot of the same year (the
previous quarter's, or an earlier one if a quarter was skipped, so that a
gap does not end carry-over), for a revision the whole set it revises,
otherwise none.

1. **Primary.** Suppress every new cell with fewer than *k* distinct
   persons, zero included, together with its other values (attendances,
   participations).
2. **Carry-over.** Suppress every new cell whose counterpart in the previous
   snapshot is suppressed, primary or complementary. For a revision, also
   every cell whose distinct persons, attendances or participations differ
   from the published values by 1 to *k* − 1.
3. **Complementary.** Go through the lines in a fixed order (by table name,
   then rows by group ID with "all", "none" and "total" last, then columns
   in column order). At the first line that does not pass, suppress one
   *candidate* of it, its total included: a new cell that is not yet
   suppressed and has events: the one with the fewest distinct persons; on
   a tie, the lower group ID, then the earlier column (age bands and genders
   in their fixed order, then quarters, the year, the total last). Then
   start again at the first line. A line without a candidate (its other
   members are fixed) is left to the audit.
4. **Audit.** When every line with a candidate passes, audit every
   suppressed cell with events, in the fixed order. At the first that does
   not pass, suppress one candidate sharing a line with it, chosen as in
   step 3, or, if it shares a line with none, one of the whole problem,
   chosen the same way; then go back to step 3.
5. Stop when the audit passes. Each round suppresses one more new cell, and
   once every candidate is suppressed, every range is what suppressing
   every new cell gives (a cell that is no candidate hides nothing, see
   below), so every cell passes the audit by its definition, and the loop
   ends.

A new cell without events, or one that stays pinned to one value even with
every new cell suppressed, is never a candidate: suppressing it would hide
nothing (a year cell whose only quarter with events was published earlier
is that quarter).

Rows are sorted explicitly and nothing is random, so the same data and the
same previous snapshot give the same snapshot, byte for byte.

**What the agent can learn**, then, of a suppressed cell with events, from
everything published in its revision set: for its persons and for its
attendances or participations, only that each lies between two whole
numbers **at least k apart**.
So no suppressed cell is pinned to a value, 0 included, and a cell below
*k* may as well be *k* or more: it shows no "1 of 1", no "all *n*", and no
cell of 0. A range is narrower only where suppressing every new cell would
not widen it: where the published events give the cell away anyway (a year
without excursions has no participants), for a cell of at least *k* that
cells published in an earlier quarter already give, or after late edits to
a frozen quarter (see below). Within a set, that is; compared with the set a
revision revises, a corrected cell can be estimated (see
:ref:`revisions <development_manual/anonymised_tokens/revisions>`). The ranges are those of the linear relaxation,
as is usual for audits of suppressed tables; an agent solving for whole
numbers could, in rare cases, narrow one a little further.

**Over time.** Readings within a period are identical, and fixed cells never
change, so repeated reading reveals nothing. The frozen quarters and the year
of an event revision set share lines, and are audited together: a quarter
frozen later is audited with the earlier ones as fixed cells. Between other
snapshots no sum holds, as the data changed in between; there carry-over
applies, and what remains is comparing **consecutive member snapshots**:

* A suppressed cell published again in the next quarter would let the agent
  estimate its old value from the old line sum, assuming the other cells
  stayed the same. Carry-over prevents this within a year: once suppressed,
  a cell stays suppressed, with its complementary partners, until the end of
  the year. The first snapshot of a year (the first quarter) starts afresh,
  as otherwise suppression would only ever grow.
* The other direction is not prevented: a cell published in one quarter
  (at least *k*) and suppressed in the next, because it dropped below *k*,
  can be estimated from the new quarter's line sum, assuming its
  complementary partners stayed as they were last quarter. This can happen
  in every quarter, not only at the start of a year. Carrying publication
  forward is not possible, as it would publish a cell below *k*;
  suppressing more partners does not help either, as the estimate needs
  only the line sum and the assumption. The estimate is only as good as the
  assumption, which the agent cannot check, as the partners change from
  quarter to quarter too. It shows at most that a group and age band (or
  gender) shrank by a few persons, which the group knows anyway, not who
  left. The design accepts this.
* Published cells may differ by one between two quarters: one person in
  that group and age band (or gender) joined, left, changed groups or moved
  up a band. This is not suppressed, as it would suppress nearly every cell
  that changed; the cell is at least *k* in both snapshots, and the group
  knows its own comings and goings anyway.
* Late edits do not change frozen quarters, but they count in the year
  column taken later, so year minus the quarters may show how many
  attendances of a row were entered late in that year, not by whom.
* A revision and the set it revises: a published value never changes by 1
  to *k* − 1, but a corrected cell suppressed in the revision can be
  estimated exactly from the two sets' line sums, assuming its partners
  did not change (see
  :ref:`revisions <development_manual/anonymised_tokens/revisions>`).

These residual risks are listed in the
:ref:`legal note <development_manual/anonymised_tokens/gdpr>`.

**No noise, no rounding.** Noise counters many overlapping queries; here the
tables are fixed, stored and the same for every reader, and nothing an agent
does can change them.


.. _development_manual/anonymised_tokens/feedback:

Feedback (read only)
====================

``GET /api/anonymised/feedback`` lets the agent read feedback, e.g. to group
it by topic. It is **not anonymous**.

For owners with ``feedback.view_feedback``, checked by ``authorize`` as in
``list_feedback``. Newest first, paged by ``limit``/``offset`` (like a
table's ``revision``, one to nine ASCII digits, else 422); per note only
``id``, ``message``, ``date`` (``created`` as a date), ``status``
(``"open"`` or ``"resolved"``) and ``responses`` (``message`` and ``date``
each). Never ``submitted_by``, ``resolved_by``, ``author``, ``page_url``,
``user_agent``, ``resolved_at`` or a person's ID. Resolved notes older than
``API_ANONYMISED_FEEDBACK_MONTHS`` (default 12) are left out; open ones are
always included.

**Masking**, on the server, in notes and responses alike: e-mail addresses
(``\S+@\S+\.\w+``) become ``[E-Mail]``; phone numbers (an optional ``+``,
then at least six digits separated only by spaces, ``/``, ``-`` or brackets,
so dates with dots stay) become ``[Telefon]``. The phone pattern also
masks other runs of digits, such as "2024 2025" or an order number; this
over-masking is accepted, as it hides nothing about a person. Names,
addresses or
descriptions in free text **cannot be removed reliably** and are not
attempted.

Fields, masking and cut-off are decided as described here.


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
someone who knows them something new, is closed by suppression, applied to
stored snapshots that do not change between readings. Before a snapshot is
stored, an exact audit over every sum of the table (and of the frozen
quarters it shares lines with) ensures that each suppressed cell can only be
placed between whole numbers at least *k* apart: none is pinned to a value,
0 included, and none can be shown to be below *k*, except where the
published numbers of events alone give it away (a year without excursions
has no participants), for a cell of at least *k* that cells published in an
earlier quarter already give (such as a year's participations, the sum of
its published quarters), or, after late edits to a frozen quarter, as far
as the earlier quarters allow. Anonymity is judged
from the recipient's means (CJEU, *EDPS v SRB*, C-413/23 P, 2025).

**Residual risk over time**, accepted by this design and to be signed off:
comparing two consecutive quarterly member snapshots shows net changes per
cell, so a change of one says that one person of that group and age band (or
gender) joined, left, changed groups or moved up a band in that quarter.
Someone who knows who joined or left a group learns that person's age band
or gender, which the group knows anyway. At the start of each year, when
suppression starts afresh, a cell suppressed in the last quarter may be
estimated from that quarter's line sum, assuming the other cells did not
change. In every quarter, a cell that was published (at least *k*) and is
suppressed in the next quarter because it dropped below *k* may likewise
be estimated from the new line sum, assuming its partners did not change;
this shows a cell below *k* shrinking by a few persons, not who left. The
year column may show how many attendances were entered late. A
**revision** may likewise show that a cell was corrected, and no published
value changes by 1 to *k* − 1 (in persons, attendances or participations);
but a corrected cell suppressed in the revision may likewise be estimated
from the line sums of both revisions, assuming its partners did not
change, and then its new value is exact, even below *k*; the old value of
a corrected cell suppressed in both revisions may likewise be narrowed,
though not pinned. A published reason
that named the corrected record would make that assumption certain, so a
reason says only what kind of correction was made: the command refuses
one with a digit or with the name of a member or a group. Such an estimate
shows a corrected count of a group and quarter, not whom it concerns.
The audit's ranges are those of the linear relaxation: an agent solving
for whole numbers could, in rare cases, narrow a range a little further.
None of these names a person or reveals more than coarse attributes;
quarterly instead of monthly snapshots reduce how often they occur.

**Computing them is still processing**, by the section as controller, under
Art. 6(1)(f) (planning and reporting on the youth work), as statistical
further processing that Art. 5(1)(b) deems compatible, with anonymisation as
the Art. 89(1) safeguard. The tables carry no sensitive attribute (health,
training outcomes, finance, free text); minors (Recital 38) are why *k* is 5.
The LLM provider receives only anonymous aggregates for the tables, so it is
not a processor for them.

**Feedback is personal data**, **minimised and masked**, not pseudonymised
in the sense of Art. 4(5): free text cannot be separated from what
identifies its sender, and a note may name or describe its sender or
others. It may also contain **special-category data** (Art. 9, e.g. health:
"my son can't come because of his asthma") and **data about minors**. Lawful
basis Art. 6(1)(f), improving the software, what the note was sent for. For
Art. 9 data an exception under Art. 9(2) is also needed; writing it into a
note does not make it "manifestly made public" (Art. 9(2)(e)). Masking does
not remove it, so the sign-off had to decide whether that is acceptable or
how such notes are kept out (see *Sign-off* below), and the provider terms
must assume it occurs. The
provider is a processor here: the **Art. 28 agreement** (no training on the
data, deletion) and, outside the EEA, a Chapter V basis must explicitly
cover special-category data and data about minors in free text; the token
dialog names the providers approved for feedback. The feedback dialog
already tells senders that AI models read feedback (Art. 13).

**To confirm before switching on:** that the tables and *k* count as
anonymous; the lawful bases; whether the privacy notice needs a sentence on
internal statistics; the residual risk over time above; an Art. 30 entry
referring to this page; a short DPIA screening (minors, new technology and,
for feedback, possible special-category data are EDPB indicators) covering
both the snapshots and the feedback route; the provider agreement for
feedback, covering Art. 9 data and data about minors.

**Sign-off.** Christian signed off the points above on 2026-12-21. On the
free-text question he decided, as the controller's accepted risk, to keep
free-text feedback in the anonymised route, with the existing notice in the
feedback dialog (Art. 13), rather than excluding it or asking for a separate
consent. The notice informs senders; it is not itself an Art. 9(2) basis, and
the missing basis is part of the accepted risk. Before an instance switches the feature
on, it still needs: the provider agreement (Art. 28, and a Chapter V basis
outside the EEA) covering special-category data and data about minors in free
text; the Art. 30 entry; the DPIA screening; and, if needed, the sentence in
the privacy notice.


Settings
========

All in ``[api]`` of ``settings.toml``, besides the time of the daily task:

.. code-block:: toml

   [api]
   anonymised_enabled = false          # API_ANONYMISED_ENABLED, off by default
   anonymised_min_cell_size = 5        # k, never below 3 (system check members.E005)
   anonymised_freeze_days = 14         # API_ANONYMISED_FREEZE_DAYS
   anonymised_snapshot_years = 5       # API_ANONYMISED_SNAPSHOT_YEARS
   anonymised_feedback_months = 12     # API_ANONYMISED_FEEDBACK_MONTHS
   anonymised_feedback_providers = []  # the providers named in the token dialog

   [schedules]
   anonymised_snapshots = "00:00"      # ANONYMISED_SNAPSHOTS_TIME, "" switches the task off

The token dialog learns whether to offer an anonymised token, and which
providers to name, from ``GET /api/logindata/tokens/options``.

Implementation and tests
========================

``PersonalAccessToken.anonymised`` and the settings; the read-only check,
``allow_anonymised`` and ``AnonymisedBearer`` in ``contrib/api/auth.py``;
``members.AnonymisedSnapshot`` and its migration; ``members/anonymised.py``
with one ``Count(..., distinct=True)`` query per table and one
``suppress(new_cells, fixed_cells, previous, k)`` (with the audit's
``relations``) and ``take_snapshots()``; the solver ``members/lp.py``;
the task ``members.tasks.take_anonymised_snapshots`` and its beat entry and
``ANONYMISED_SNAPSHOTS_TIME`` in ``members/schedules.py``; the management
command ``anonymised_snapshots``;
``members/api/anonymised.py`` with the router (errors name parameters, never
values), the catalogue, the tables read from snapshots behind the global
guards, and the feedback list with ``mask_contacts(text)``; the option in
``logindata/api/tokens_router.py`` and the token dialog.

Tests to write:

* every existing authenticated route refuses an anonymised token (routes
  with ``auth=None``, such as ``/api/ping`` and ``/api/public/…``, are
  excluded: they never read a token), also when ``user_for_token`` is called
  without a request;
* every non-``GET``/``HEAD`` request with an anonymised token is refused with
  ``anonymised_read_only``, on ``/api/anonymised/`` and elsewhere (feedback
  form and logout included), and an anonymised token is always created
  read-only; ``HEAD``, ``OPTIONS`` and ``POST`` on ``/api/anonymised/`` get
  405 with no data, as its routes are ``GET`` only;
* no person field, ID or canary name in any response;
* the solver of ``members/lp.py`` against the vertices of random small
  problems (bounds, unbounded and infeasible problems, redundant equations);
* a property test with an **attacker written apart from the audit**: on
  seeded random member tables, event years taken quarter by quarter and as
  one revision, and ``excursion-participants``, no suppressed cell's range
  is narrower than promised above; the reviewed cases as fixed tests (group
  A's single Q1 session, also end to end through the stored snapshots, and
  the ``excursion-participants`` table whose rows and columns pinned three
  cells to 0); ``suppress`` gives identical output for the same input in
  any row order, no cell suppressed in the previous snapshot of the year is
  published, and a revision suppresses changes of 1 to *k* − 1; *k* below 3
  fails the system check;
* revisions: ``--revise`` writes every table and period of the problem with
  one revision number, a shared group total is suppressed in both member
  tables or in neither, no cell of a revised event year can be narrowed,
  ``?revision=latest`` never mixes revisions, and a member quarter cannot be
  revised more than 14 days after it;
* snapshots: the task is idempotent and takes each snapshot once, at the
  right time (and none for a member quarter more than 14 days late), takes
  none but still deletes expired ones while ``API_ANONYMISED_ENABLED`` is
  off, and the beat entry follows ``ANONYMISED_SNAPSHOTS_TIME``; members
  who are unconfirmed, inactive or left by the quarter's end are not
  counted; editing
  data after a snapshot does not change any response; a period without a
  snapshot is a 404; ``save`` refuses to change a snapshot; no snapshot
  stores the value of a suppressed cell; retention deletes old years; a
  run that loses the race against a concurrent one, or whose stored basis
  changed while it suppressed, stores nothing and takes what that one
  left, a concurrent revision stores nothing; no transaction is open while
  a snapshot is suppressed; a revision refuses a reason with a digit or a
  member's or group's name, and suppresses a total whose attendances
  changed by 1 to *k* − 1;
* the global guards for each table, for anonymised and ordinary tokens
  alike; an ordinary token and an anonymised one of the same owner get the
  same response for every ``/api/anonymised/`` route;
* feedback needs ``view_feedback``, returns only the listed fields, masks
  e-mails and phone numbers (not dates such as "24.12.2026") and honours the
  cut-off; a test pins down the accepted over-masking ("2024 2025" becomes
  ``[Telefon]``), so that a change to the pattern is noticed.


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

Also not part of this design: a membership history (member tables for dates
before the first snapshot, or between snapshots), tables with sensitive attributes, scoped tables for leaders without
global rights (would need protection against differencing), and anonymised
OAuth applications (would need an OAuth scope).
