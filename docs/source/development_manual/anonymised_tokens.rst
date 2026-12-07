.. _development_manual/anonymised_tokens:

=====================================
Anonymised access tokens (for agents)
=====================================

.. note::

   This is a design for review, not a description of what is implemented.
   Nothing here exists in the code yet. The implementation follows once the
   maintainer has agreed to the design and answered the
   :ref:`decisions <development_manual/anonymised_tokens/open_questions>`
   listed at the end.

Kompass should support personal access tokens that an agent (an LLM-based
assistant, a script run by one, or a hosted service) can use without seeing
personal data. Such a token may run aggregate operations, such as statistics
on participation at events over time or "add everyone who matches this filter
to group X". Names and other sensitive data must never reach it. It must be
*guaranteed* that what such a token gets is not identifying.

This document covers the threat model, the token model, where the rules are
enforced, which operations are allowed, the anonymisation rules for each kind
of data, statistical disclosure control, auditing, migration, and the tests
that keep the guarantee true as the API grows.

The maintainer has decided that the agent must be able to make changes
(bulk membership changes by filter), so a read-only design is not enough.
This document is therefore the design for v1, writes included. A much
smaller read-only design, considered in an earlier revision, is kept as a
short :ref:`appendix <development_manual/anonymised_tokens/simple>` for
reference.


Summary
=======

* A personal access token gets a new property, **anonymised**. An anonymised
  token is refused (403, code ``anonymised_token``) by *every* existing route.
  This is enforced in one place, ``contrib.api.auth.user_for_token``, which
  every bearer-token path already goes through. Routes have to opt in; they
  do not opt out.
* The only routes that accept such a token live under a new prefix,
  ``/api/anonymised/``. They are built for this purpose: a catalogue of
  non-personal entities, statistics tables with fixed dimensions, and bulk
  membership changes by filter. **No response contains a record about a single
  person.** That includes pseudonymous records, so person IDs, pseudonymous or
  not, are never returned. The prefix says "anonymised" in full, because in
  this codebase "anon" already means *unauthenticated*
  (``API_ANON_THROTTLE_RATE``, ``AnonRateThrottle``).
* Statistics come from a **fixed, small set of tables** with fixed dimensions,
  computed for a **fixed, coarse set of reference dates**. Every published
  count is protected by a minimum cell size *k* (5 by default, never below
  3; true zeros are published as "fewer than *k*" too), by cell-key
  perturbation, which is on by default and cannot be switched off, and by a
  **feasibility audit** that suppresses any value which, together with the
  hard bounds of everything else published, would pin a count to a single
  value below *k*. Cells that would disclose an outcome for a whole group
  (for example "all participants failed") are suppressed.
* Group membership and ``active`` are read from a **membership history**
  as of each reference date, not from today's state. Each table is computed
  and audited **once** per user and reference date and then **frozen**: the
  published values and the suppression pattern are stored and served
  unchanged from then on. Nothing done later, by the agent or by anyone
  correcting or deleting data, changes a table that has been published.
* Bulk writes by filter report **no counts at all**, and their answer
  depends only on the request, on the owner's configured rights and on
  tables the agent can already read, never on today's members. A filter is
  a union of cells that are published with at least *k* in the latest
  ``members`` table, rights are checked per group rather than per member,
  and a valid request is always ``accepted``. Groups that carry mail
  forwards or rights (including the youth leader group), that are named in
  any permission, or that any message is addressed to, are never targets.
  As a consequence, in this design only holders of
  ``members.change_global_member`` can write; whether to narrow the
  exclusions so that other users can write too is a
  :ref:`decision <development_manual/anonymised_tokens/open_questions>`.
* Every field of every model is classified (direct identifier,
  quasi-identifier, sensitive, or safe) in a registry. Tests fail if a model
  field is not classified, if an anonymised route exposes a schema property
  without a classification, or if seeded "canary" values show up in any
  response an anonymised token can get.
* Every request made with an anonymised token is written to an audit log.
  The log includes the exact affected rows of a write, so the write can be
  undone, but these rows are never sent back to the agent.


Threat model
============

What is protected
-----------------

The personal data of members, waiting-list applicants, emergency contacts,
youth leaders and account holders, as stored in ``members``, ``finance``,
``mailer``, ``equipment``, ``logindata``, ``feedback`` and
``ludwigsburgalpin``. Much of it concerns minors, and some of it is special
category data under Art. 9 GDPR (allergies, medication, tetanus vaccination).

Who the adversary is
--------------------

1. **The agent's operator and model provider.** Everything an anonymised token
   receives should be assumed to leave the section's control. It may be sent
   to a third-party model, logged, cached, or used for training. A response
   counts as *published*.
2. **A manipulated agent.** Prompt injection, for example through text the
   agent reads elsewhere, can make the agent try to extract as much as the
   token allows. It can send many queries, combine their results, and use
   writes to create new partitions of the data. The design assumes the agent
   uses its token adversarially, within the limits of its rights.
3. **Whoever gets hold of a leaked token.** Same capabilities as (2).

Out of scope
------------

* The account that owns the token. That person already sees what their
  rights allow through the frontend. An anonymised token only *narrows* what
  the owner can see; it never grants anything the owner lacks.
* Database or server compromise, and anyone holding a full (non-anonymised)
  token.
* Facts that are public anyway, such as the names and training times of the
  groups shown on the section's website and public posts there. Only groups
  with ``show_website`` are public, and only the details whose
  ``show_website_…`` flag is set. Internal groups (a board, a parents'
  committee, a group named after its leader) are **not** public, and their
  names are treated as identifying (see the catalogue below).

What "not identifying" means here
---------------------------------

There are two levels. They are kept apart on purpose, because only the first
can be guaranteed absolutely.

**Hard guarantee (enforced by construction and by tests).** No response to an
anonymised token contains a direct identifier: a name, contact data, an
address, a birth date, an IBAN, a membership or ticket number, a photo or any
other file, free text written about or by a person, or a database key of a
person or account. No response contains a row about a single person, so
attributes cannot be linked into a quasi-identifier.

**Guarantee for aggregates (enforced by construction and by tests).** No
sequence of calls, however long and however combined, lets the agent compute
an *exact* number of persons between 1 and *k* − 1. This is what the
differencing attacks in the literature need ("matched(A) − matched(B) = 1,
so exactly one person is in A but not B"), and it is what this design rules
out:

* every published count of persons is either suppressed ("fewer than *k*",
  which includes 0) or a perturbed value ≥ *k* whose deviation from the
  truth the agent cannot know (see
  :ref:`development_manual/anonymised_tokens/sdc`);
* the perturbation is a deterministic function of *which* persons are in a
  cell, so asking the same question again gives the same answer and cannot be
  averaged away;
* perturbation alone is not enough, because every published value carries
  hard bounds (a suppressed cell is below *k*, a published value *v* is at
  least *k* and within *D* of the truth). A feasibility audit propagates
  these bounds through every identity between published values, across
  tables, reference dates and the agent's own writes, and suppresses
  whatever would let them pin a count, or a sum of counts, to a single
  value between 1 and *k* − 1 (see
  :ref:`development_manual/anonymised_tokens/audit`);
* past tables are computed from a history of group membership and of
  ``active``, and every table is frozen once it has been published, so
  nothing done later, by the agent or anyone else, changes what the agent
  has already seen. A correction or deletion cannot turn a published cell
  into a suppressed one (which would say "it was *k* and lost one");
* the answer to a write is a function of the request, the owner's
  configured rights and the published tables alone, so writes cannot be used
  as an oracle of any kind, counting or threshold.

What this guarantee does **not** give is a formal bound on what an agent can
learn *probabilistically*: from many perturbed tables it may still conclude
that a combination is "probably small". This, and how it is bounded, is set
out in :ref:`development_manual/anonymised_tokens/residual`. Only
differential privacy gives a formal bound there. It is presented as an
alternative, not as the recommendation for v1.


Token and scope model
=====================

Data model
----------

``logindata.PersonalAccessToken`` gets one new field:

.. code-block:: python

   anonymised = models.BooleanField(_("anonymised"), default=False)

This field is the source of truth. The access token's ``scope`` string also
gets ``anonymised`` (``"anonymised read"`` or ``"anonymised read write"``), so
the property is visible wherever the toolkit shows scopes. But the check reads
the personal token row, which ``user_for_token`` already loads with
``select_related``. Tokens issued to OAuth applications have no such row and
are never anonymised. They keep working as they do now. ``anonymised`` is
**not** added to ``OAUTH2_PROVIDER["SCOPES"]``, so no OAuth client can request
it through ``/o/authorize/``. Whether third-party applications should get
anonymised tokens through OAuth later is one of the decisions at the end.

``anonymised`` is independent of ``read_only``:

.. list-table::
   :widths: 35 65

   * - ``anonymised``, ``read_only``
     - statistics and the catalogue only
   * - ``anonymised``, not ``read_only``
     - also the bulk membership writes

The property is fixed when the token is created and cannot be changed
afterwards. Turning an anonymised token into a full one would give the agent
everything at once. Turning a full token into an anonymised one would leave
the agent with whatever it has already seen.

Who may create one
------------------

Anyone who may create personal access tokens
(``logindata.create_personalaccesstoken``). An anonymised token sees strictly
less than a full token of the same account, so it needs no permission of its
own. Creating one still requires a session in the web interface
(``require_session`` in ``logindata/api/tokens_router.py``), just like every
other token. Superusers can create anonymised tokens for a bot account. That
account's rights then set the upper bound of the aggregates, as described
below.

Rights still apply
------------------

An anonymised token acts as its user, with that user's rights. Statistics
only count the rows the user could *list*, using the same
``contrib.permissions.scope_queryset`` that the listings use. A bulk write
needs ``members.may_change_member_group`` and the right to change *every*
member of each group involved. This is checked per group, from the user's
configured permissions (global change rights, or ``change_groups`` in the
user's own permissions or in those of a group the user belongs to), and
never by looking at the members a write would affect. A per-member check
would make the answer depend on who is in a cell today, which is exactly
the oracle the write design rules out (see
:ref:`development_manual/anonymised_tokens/writes`). A write that would
touch a member the user may not change is therefore impossible by
construction, not refused after the fact. Together with the groups that are
never write targets, this means that in practice only users with
``members.change_global_member`` can write (see
:ref:`who can write <development_manual/anonymised_tokens/writers>`).

Statistics computed over the user's rights are a different population for
different users. Two users' agents could difference their answers, but that
needs two accounts acting together, which is out of scope like the owner
themselves. One user's tokens all see the same population, and the
perturbation keys do not depend on the token, so creating a second token
gains nothing. When a user's rights change, the tables already published to
them stay frozen; later reference dates are computed over the new
population, and the audit links the two through a correction term (see
:ref:`development_manual/anonymised_tokens/audit`).


Central enforcement point
=========================

The rule must not depend on each route remembering to check it. That is
exactly the per-route discipline the maintainer ruled out. So enforcement
happens in authentication, where all bearer tokens already pass through.

1. ``contrib.api.auth.user_for_token`` gets a parameter
   ``allow_anonymised=False``. When the token's personal row is
   ``anonymised`` and the caller did not pass ``allow_anonymised=True``, it
   raises ``Forbidden(..., code="anonymised_token")``. This also covers
   ``optional_bearer``, which calls the same function. The feedback form
   therefore refuses an anonymised token instead of quietly treating it as
   anonymous.
2. ``OAuth2Bearer`` (the API-wide default ``auth``) passes
   ``allow_anonymised=False``. As a result, every one of the roughly 300
   existing operations refuses anonymised tokens with no changes to the
   routes themselves. So will every route added in future, unless it opts in
   explicitly.
3. A new auth class, ``AnonymisedBearer`` (a subclass of ``OAuth2Bearer``),
   passes ``allow_anonymised=True`` and sets ``request.anonymised``. It is
   attached **only** to the new router mounted at ``/api/anonymised/``. It
   accepts both anonymised and full tokens, so the frontend can show the same
   statistics. The anonymisation rules apply to every caller of these routes,
   whatever kind of token they use.
4. Kompass access (``is_staff``), a mandatory second factor and ``read_only``
   are checked as they are now, before the anonymised check.

Other places that take an access token:

* ``/o/userinfo/`` returns name and email, but only for tokens with the
  ``openid`` scope. Personal tokens never get that scope. A test makes sure
  an anonymised token gets nothing from it.
* ``/o/introspect/`` requires the ``introspection`` scope on the *caller's*
  token. An anonymised token can introspect nothing.
* ``/media/`` (``contrib.media.media_access``) is authenticated by session
  only and ignores bearer tokens.
* The Django admin and the template views also use sessions only.

Why not anonymise the existing routes?
--------------------------------------

The alternative would be a response filter on the existing routes that
strips or masks personal fields for anonymised tokens. This is rejected for
three reasons:

* It **fails open**. The masks are a denylist over about 300 operations and
  their schemas. A field added to ``MemberOut`` next year would leak until
  someone remembered to mask it.
* The existing routes return **records about single persons** (``MemberBrief``,
  participants, bills). A masked record is still a record. Linking its
  remaining attributes (group, age, gender, join date, trainings) across
  routes would re-identify most people in a section of a few hundred
  members.
* The aggregates the maintainer asked for do not exist yet. They have to be
  written anyway, and writing them for this purpose lets their schemas be
  closed and fully classified.

The new routes **fail closed**. A route is unreachable until it is added to
the ``/api/anonymised/`` router, and its response schema has to pass the
classification test before it can be added.


The allowlist
=============

Allowed: the ``/api/anonymised/`` router
----------------------------------------

.. list-table::
   :widths: 35 65
   :header-rows: 1

   * - Operation
     - Justification
   * - ``GET /api/anonymised/whoami``
     - The token's name, *k*, whether it may write, the tables on offer and
       their reference dates. It does **not** include the username or the
       member.
   * - ``GET /api/anonymised/catalogue``
     - Non-personal entities the user may list, with their real IDs: groups,
       activity categories, training categories, and excursions (ID, start
       month, duration in days, groups, tour type, approach, difficulty,
       activities), plus the static choice vocabularies. A group's name is
       included only if ``show_website`` is set, and its year range, weekday
       and times only if the matching ``show_website_…`` flag is set. Every
       other group is listed as "Gruppe <ID>". Each group carries a
       ``writable`` flag, computed from the user's configured rights and the
       structural exclusions of the write endpoint (what the flag itself
       reveals is described
       :ref:`with the writes <development_manual/anonymised_tokens/writable_leak>`).
       The catalogue contains no
       counts (counts come only from the tables, with their protection), and
       never leaders' names, contact email addresses, registration
       passwords, excursion names, places or descriptions.
   * - ``GET /api/anonymised/tables/{name}?reference=…``
     - One of the fixed statistics tables (see
       :ref:`development_manual/anonymised_tokens/tables`) for one of its
       fixed reference dates or periods. The agent chooses the table and the
       date from the lists in ``whoami``. It cannot choose dimensions or
       filters.
   * - ``POST /api/anonymised/members/membership``
     - A bulk add or remove of group membership by filter (see
       :ref:`below <development_manual/anonymised_tokens/writes>`). Only
       with a token that is not read-only.

The static choice vocabularies (``GET /api/members/enums``,
``/api/members/activities/enums``) contain no personal data. They are not
opened on their original paths. Instead, ``/api/anonymised/catalogue`` includes
them, so the exception lives in one router.

Denied: everything else
-----------------------

The following is listed so the reasoning can be reviewed. The mechanism does
not need it, because whatever is not on the ``/api/anonymised/`` router is
refused.

* **Detail and list views of persons**: ``/api/members/…``,
  registrations, waiters, participants, emergency contacts, trainings,
  ``/members/me``, ``/members/auth-users``, the logindata user management,
  and token management. These are records about single persons.
* **Documents and files**: all of ``/members/documents``,
  ``/finance/documents``, ``/ludwigsburgalpin/documents``, uploaded photos,
  registration forms, certificates and bill proofs. Generated PDFs and DOCX
  files contain names by design, and uploaded files cannot be checked.
* **Exports**: CSV/Excel exports and crisis intervention lists. They are
  whole tables of personal data.
* **Mail**: all of ``/api/mailer``. Message bodies and attachments are free
  text, and recipients are persons. Sending mail would also let the agent
  reach members directly.
* **Finance**: statements, bills and transactions refer to persons (who
  paid, IBAN, refunds). Aggregate costs per excursion might come later (see
  the decisions at the end).
* **Equipment**: loans, reservations and deficits refer to persons. Inventory
  counts might come later.
* **Free text of any kind**: comments, approval comments, descriptions,
  application texts, LJP texts, feedback, and posts. These cannot be
  classified automatically and often name people.
* **Writes other than membership**: anything that creates groups, edits
  fields, sends invitations or mail, or changes rights.


Anonymisation rules per data type
=================================

Each model field gets one of four classes in the registry
(:ref:`development_manual/anonymised_tokens/registry`):

``direct``
  Identifies a person on its own. It is never output, not even as an
  aggregation dimension.
``quasi``
  Identifies a person in combination with other attributes. It is only
  output as a *coarsened* aggregation dimension, and never at record level.
``sensitive``
  Special category data or data of comparable sensitivity. It is never
  output, not even aggregated (v1).
``safe``
  Not about a person, or public anyway. It may be output as is.

.. list-table::
   :widths: 40 12 48
   :header-rows: 1

   * - Data
     - Class
     - Rule
   * - first and last names, username, ``legal_guardians``
     - direct
     - dropped
   * - email, alternative email, phone number
     - direct
     - dropped
   * - emergency contacts (all fields)
     - direct
     - dropped
   * - street, postcode, town, country, address extra
     - direct
     - dropped (no regional coarsening in v1)
   * - IBAN, DAV badge number, ticket number
     - direct
     - dropped
   * - keys (echo, unsubscribe, invitation, registration)
     - direct
     - dropped
   * - photo, registration form, documents, certificates
     - direct
     - dropped, and the file endpoints are denied
   * - primary keys of ``Member``, ``MemberWaitingList``, ``User``,
       ``EmergencyContact``, ``NewMemberOnList``
     - direct
     - never output, neither plain nor pseudonymised
   * - birth date
     - quasi
     - age band on the table's reference date: under 10, 10–11, 12–13,
       14–15, 16–17, 18–26, 27 and over (the bands follow the JDAV age
       limits; see the decisions at the end)
   * - gender
     - quasi
     - dimension. Small categories are protected by *k* (see the decision
       on merging "diverse")
   * - join date, leave date, created, application date
     - quasi
     - year, or quarter for time series
   * - group membership, youth leader role
     - quasi
     - dimension (group ID from the catalogue), as of the reference date
       from the membership history
   * - ``GroupMembershipPeriod``, ``ActivePeriod`` (member, group,
       ``valid_from``, ``valid_to``)
     - quasi
     - only used to compute the group and status dimensions; never output
   * - participation in an excursion or Klettertreff
     - quasi
     - only counted per period and dimension cell
   * - training category, participated, passed, date
     - quasi
     - category, year, and outcome as dimensions
   * - ``active``, ``confirmed``, ``echoed``
     - quasi
     - dimensions (``active``, status)
   * - allergies, medication, tetanus vaccination
     - sensitive
     - dropped, and not aggregated
   * - swimming badge, climbing badge, alpine experience
     - sensitive
     - dropped (free text or rare; see the decisions at the end)
   * - ``photos_may_be_taken``, ``has_key``, free gym ticket, good conduct
       certificate date
     - sensitive
     - dropped
   * - comments of any kind, application text, approval comments, LJP
       texts, intervention activities
     - direct
     - dropped (free text is treated as identifying)
   * - excursion name, place, destination, description, postcode
     - direct
     - dropped (free text may name people or private addresses)
   * - excursion date and end
     - quasi
     - start month, duration in whole days
   * - excursion tour type, approach, difficulty, activities, groups,
       kilometres
     - safe
     - as is
   * - group name, year range, weekday, times
     - direct, or safe if public
     - output only if the group's ``show_website`` flag (and, for year range,
       weekday and times, the matching ``show_website_…`` flag) is set.
       Otherwise the group appears as "Gruppe <ID>". The registry records
       this as a conditional class, and the canary test seeds an internal
       group whose name is a canary.
   * - ``show_website…`` flags, group ID
     - safe
     - as is
   * - group contact email, registration password
     - direct
     - dropped
   * - activity and training category names
     - safe
     - as is

Rules that apply across the board:

* **No pseudonymous IDs.** A stable pseudonym, for example
  ``HMAC(token secret, member pk)``, would let the agent follow a person
  across queries and over time. Combined with any attribute, that turns a
  sequence of harmless queries into a profile. Under GDPR, pseudonymised data
  is still personal data (Recital 26), so pseudonyms would not achieve the
  goal. Without per-person rows there is nothing for a pseudonym to label
  anyway.
* **Reference dates are fixed, coarse and bounded.** The agent cannot pass an
  arbitrary date. Stock tables exist only for the fixed reference dates
  listed in :ref:`development_manual/anonymised_tokens/tables`, and time
  series only for whole quarters or years within the same bounds. Otherwise
  counts on two consecutive days would reveal who joined, left or had a
  birthday on a given day.
* **Error messages must not echo data.** The ``/api/anonymised/`` router gets its
  own exception handlers. A 404 or 422 names the parameter, never a value
  from the database.


.. _development_manual/anonymised_tokens/sdc:

Statistical disclosure control
==============================

This section commits v1 to one design. The alternatives considered, and why
this one is recommended, follow in
:ref:`development_manual/anonymised_tokens/options`.

.. _development_manual/anonymised_tokens/tables:

A fixed set of tables
---------------------

The agent does not compose queries. It picks one of a few tables, each with
fixed dimensions, and one of that table's fixed reference dates or periods.
This keeps the number of published numbers small and known in advance, so
the combinations an agent can form can be listed and tested.

.. list-table::
   :widths: 22 43 35
   :header-rows: 1

   * - Table
     - Dimensions (all margins and the grand total included)
     - Reference
   * - ``members``
     - group × age band; counts of members
     - stock on a reference date
   * - ``members-gender``
     - age band × gender; counts of members
     - stock on a reference date
   * - ``member-status``
     - status (active / inactive) × age band; counts of members
     - stock on a reference date
   * - ``member-flows``
     - flow (joined / left) × age band; counts of persons
     - per completed year
   * - ``participation``
     - event group (including "no group") × role (participant / youth
       leader); participations, distinct participants, participant-days
     - per completed quarter
   * - ``participation-activities``
     - activity (including "no activity") × age band; distinct participants
       (role participant only; youth leaders are not counted)
     - per completed year
   * - ``klettertreff``
     - event group; attendances, distinct attendees
     - per completed quarter
   * - ``trainings``
     - training category × outcome (passed / not passed); distinct persons
     - per completed year
   * - ``waiting-list``
     - year of application × waiting time band (still waiting, under 1 year,
       1–2 years, over 2 years)
     - stock on a reference date

.. _development_manual/anonymised_tokens/cells:

**What the cells count.** The feasibility audit below relies on knowing,
for every dimension, whether one person can be in more than one of its
cells. This is fixed here, table by table:

* **Members** are confirmed members (``confirmed``). Unconfirmed
  registrations are counted nowhere and cannot be selected by a write.
* **Age band** is taken on the reference date for stock tables, and on the
  last day of the period (the year's or quarter's last day) for
  ``member-flows`` and ``participation-activities``, also for persons who
  left during the period. Every person therefore has exactly one age band
  in every table.
* **Group in** ``members``: a member in two groups is in two group cells.
  The age-band margin ("all groups") counts every member of the band,
  including members who are in **no group**. Those are not a published
  cell; the audit carries their number as a variable of its own (see
  below).
* **Event group in** ``participation`` **and** ``klettertreff``: the
  values are the event's groups plus one value **"no group"**. An excursion
  may have no group at all: ``Freizeit.groups`` may be empty (the API
  accepts ``group_ids: []``, its default), and deleting a group deletes its
  rows of the relation, so an excursion of a deleted group can be left with
  none. Its participants are counted in the "no group" cell, which is a
  cell like any other (published, suppressed, audited). A person who took
  part in excursions of G and H is in both cells. ``Klettertreff.group`` is
  a required foreign key (deleting the group deletes the Klettertreff), so
  there "no group" is always empty and is not published.
* **Activity in** ``participation-activities``: the values are the
  activity categories plus one value **"no activity"**, for the same
  reason (``Freizeit.activity`` may be empty, ``activity_ids`` defaults to
  ``[]``, and deleting a category deletes its rows of the relation). A
  person is in the cell of every activity of every excursion they took part
  in, and in "no activity" if one of those excursions has none.
* **Margins of a non-exclusive dimension** count exactly the persons who
  are in at least one of its cells: the "all groups" margin and grand total
  of ``participation`` and ``klettertreff``, the "all activities" margin of
  ``participation-activities``, the "all categories" margins of
  ``trainings``. With the "no group" and "no activity" values, that is
  every person who took part. No such margin counts a person who is in none
  of its cells. The one margin that does is the age-band margin of
  ``members``, because it is shared with ``members-gender`` and
  ``member-status``, which count all members; there the members in no group
  get a protected variable of their own (*g*\ ₐ, below).
* **Flow**: a person who joined and left in the same year is in both the
  ``joined`` and the ``left`` cell, and once in the row total.
* **Role**: per person, event group and quarter. A person who took part in
  one excursion of G and led another excursion of G in the same quarter is
  in both role cells of G, and once in G's row total.
* **Which training records count**: a ``MemberTraining`` record counts in
  the year of its ``date`` if ``date`` is set, ``participated`` is true and
  ``passed`` is set (true or false). Records without a date, with
  ``participated`` false or empty, or with ``passed`` empty (not yet
  assessed) are counted nowhere, in no cell and no margin, so they cannot
  break an identity. A person without any counting record in a category and
  year is not in that category's row.
* **Training outcome**: per person, category and year, "passed" if at least
  one counting record of the person in that category and year has
  ``passed`` true, otherwise "not passed". Within a category the outcome is
  therefore a partition of the category's row total. The
  **training category** is not: a person may do several categories, so a
  person who passed A and failed B is in both outcome margins over all
  categories.

**Exclusive** dimensions, where every person is in exactly one cell, are
age band, gender, status, waiting time band, year of application, and
training outcome within one category. **Every other dimension** (group,
activity, training category, flow, role, and training outcome across
categories) can hold one person in several cells, and the audit treats each
of its margins as such. A test checks this classification against the
table definitions (see
:ref:`the property tests <development_manual/anonymised_tokens/registry>`).

No table has more than two dimensions. Gender appears in one table only,
and it is not crossed with group: an earlier draft had group × age band ×
gender, where a group's age-band margin and its gender cells pinned the
number of girls in a small group (see
:ref:`development_manual/anonymised_tokens/audit`). With two-dimensional
tables that share only the age-band margin, the audit stays small.
``participation-activities`` counts participants only, so it has no role
dimension and needs no homogeneity rule. Some choices keep the bulk writes
from opening routes between tables:

* The ``members``, ``members-gender`` and ``member-status`` tables count
  members only, and the same members. A row total of ``member-status`` or
  ``members-gender`` (one age band) is the same quantity as an age-band
  margin of ``members``, so the status breakdown cannot be recovered by
  subtracting one table from the other. Waiting-list
  applicants appear only in ``waiting-list``. (An earlier draft had them as
  a third status. Then "members aged 10–11" subtracted from "all aged
  10–11" gave the waiting list of that age, which defeats the homogeneity
  rule below.)
* The group in ``participation`` and ``klettertreff`` is the group of the
  *event* (``Freizeit.groups``, ``Klettertreff.group``), not the current
  groups of the persons. Moving members into a group with a write therefore
  changes only the ``members`` table, only its group dimension, and only
  at reference dates after the write (see the membership history below).

Adding a table, or a dimension to a table, is a design change that needs the
maintainer's review, and the property test below has to pass for the extended
set.

**Reference dates are fixed and bounded.** Stock tables exist for 31 December
of each of the last ``API_ANONYMISED_HISTORY_YEARS`` years (default 10) and for
the end of the last completed quarter. Flow and time-series tables exist for
completed years and quarters in the same range. There is no "year to date"
and no free date. Data from the current, unfinished quarter is never
published. Together with the membership history below, this means that the
effect of a write cannot be seen in any table before the quarter has ended,
and then only in the table for that quarter's end.

The tables are computed over the persons the user may list, so a user's
rights still bound them.

.. _development_manual/anonymised_tokens/freezing:

**Published tables are frozen.** A table for one user and one reference
date is computed and audited once and stored in a new model,
``AnonymisedRelease`` (user, table, reference date, the published cells
with their values or the suppressed flag, and, server side only, the true
counts the audit used). Every later request for that table is served from
the stored release, byte for byte.

The release of the ``members`` table also stores, **server side only**, the
memberships it counted: for every age band *a*, the IDs of the members of
band *a* at *t* (the persons in the age-band margin), and for every group
G, the IDs of the members in the cell (G, *a*). The members of band *a* in
no group at *t* are the first set minus the union of the others. These
sets are what "the memberships frozen at *t*" means in the write
identities (see :ref:`the audit <development_manual/anonymised_tokens/audit>`):
every write term is computed from them, never from today's group
memberships, ``GroupMembershipPeriod`` rows or birth dates, so that a
correction between *t* and the next release cannot change a term that has
already been defined. They are plain integers, not foreign keys: deleting
a member or a group after *t* leaves the sets as they were, and the
computation needs no row behind an ID. They are never output, not even to
the owner or a superuser in the frontend, and they are kept only while
they are needed: once the release for *t* + 1 has been computed and
audited, the true values of the write terms of that quarter are stored
with it (server side, like the true counts) and the ID sets of *t* are
deleted. If the quarterly task is halted, they are kept until it has run. A periodic Celery task computes the
release of every table for the quarter (or year) that has just ended, for
every user who holds an anonymised token, in the nights after the quarter
end. A user who creates their first anonymised token later gets their
releases computed after that, past reference dates included (from the
membership history), and frozen in the same way.

**Releases are served from fixed times.** How long the computation takes
depends on the data (the audit's solver runs longer on some systems than on
others), so the moment a release appears must not. The releases of a
quarter end are served to *all* users at once, at a fixed time,
``API_ANONYMISED_RELEASE_TIME`` after the quarter end (default: 06:00 on
the third day). Quarter ends, reference dates and release times are in the
server's ``TIME_ZONE`` (``Europe/Berlin``): the quarter ends at local
midnight, and 06:00 is local time, in summer and in winter. Until then ``whoami`` lists the previous releases and says
when the next ones are due. If the computation for any user is not finished
by then, or the task is halted (see
:ref:`the audit <development_manual/anonymised_tokens/audit>`), no user's
new releases are served, and the next attempt is at the same time on the
following day. A new user's releases are likewise served from the first
06:00 that follows the creation of the token by at least one full day; until
then the table routes answer 503 with a ``Retry-After`` that points at that
time, computed from the creation time alone; if they are not ready by
then, the next attempt is a day later, like a late quarterly run. The
timing of every answer is therefore a function of the calendar and, in the
case of a delay, of one bit (a computation was late or halted), never of a
count. The audit has a deterministic work budget per user (see
:ref:`the audit <development_manual/anonymised_tokens/audit>`, "How long it
takes"), about an hour by default, and the users' releases are computed in
parallel, so the computation has more than a day for at most a few hours
of work. A delay is an operational fault that is logged and notified like
a halt, not something the data can cause in normal operation.

Without freezing, a member being deleted, a birth date, gender, join or
leave date being corrected, or an event's groups being edited would change
a past table after the agent had read it. The new version has fresh noise,
so a difference of perturbed values is not exact, but the threshold is:
a cell published as *k* or *k* + 1 that turns into "suppressed" after the
deletion of one member tells the agent that this cell held exactly *k*
and now holds *k* − 1, and the audit could not prevent it, because it
would have had to know the old version. With frozen releases this cannot
happen. The price is that a release keeps the errors of the data at the
time it was computed and still counts a member who has since been deleted.
Releases contain aggregates only, which are anonymous, so keeping them does
not conflict with erasure.

What a correction still affects is how a newer table relates to a frozen
older one: the identities between them (the flow identity, the write
identities) no longer hold exactly. The audit carries this difference as a
correction term (see :ref:`development_manual/anonymised_tokens/audit`).

.. _development_manual/anonymised_tokens/history:

Membership history
------------------

Kompass stores group membership only as it is today (the M2M field
``Member.group``), and ``active`` only as a current flag. Neither has a
history: ``auditlog`` is not registered for ``Member``, and nothing listens
to ``m2m_changed``. A table "as of" a past date that reads today's
``Member.group`` would therefore change at *every* past reference date
whenever someone joins or leaves a group today. With writes, an agent could
produce some 20 new compositions a day and read each of them at all eleven
stock dates, which is far more readings than the design allows for.

So the tables never read today's state for a past date. Two new models
record the history:

* ``members.GroupMembershipPeriod``: member, group, ``valid_from`` (date),
  ``valid_to`` (date, null while open). A member is in a group on day *d*
  if a period with ``valid_from`` ≤ *d* < ``valid_to`` exists.
* ``members.ActivePeriod``: member, ``valid_from``, ``valid_to``, the
  periods in which ``active`` was true.

They are filled from every change, whatever its source:

* an ``m2m_changed`` receiver on ``Member.group.through`` (``post_add``,
  ``post_remove``, ``post_clear``, from either side of the relation)
  opens and closes periods with today's date. This covers the admin, the
  API, the SPA, ``group.member_set.add`` and the Celery task that applies
  anonymised writes;
* a ``post_save`` receiver on ``Member`` does the same for ``active``;
* paths that bypass signals (``bulk_create`` on the through model, raw
  deletes, ``QuerySet.update(active=...)``) must not be used on these
  fields. A test greps the code base for them, and a nightly Celery task
  compares the open periods with the current state and repairs any
  difference with that day's date, logging a warning;
* periods are not editable anywhere, not even in the admin. A backdated
  correction would change past tables, which is what the history is there
  to prevent.

**Where the history starts.** The migration opens one period for every
current membership and every active member, with ``valid_from`` set to the
day of the migration. Earlier membership is unknown, and filling it from
today's state would bring back the problem. The ``members`` and
``member-status`` tables are therefore offered only for reference dates on
or after the start of the history. Right after deployment this is just the
end of the next quarter, and the ten years of group history build up over
time. The tables without a group or status dimension (``members-gender``,
``member-flows``, ``waiting-list``) and those whose group is the event's
group are available for the full range from the start.

The event side (``Freizeit.groups``, ``Klettertreff.group``) has no
history either, but it cannot be changed by an anonymised token, and an
event's groups are rarely changed after it took place. Such a change is
treated like any other correction.

The alternative to a history is to publish the group and status dimensions
only for the latest completed quarter. That needs no new model but loses
every past group figure. It is listed among the decisions.

Minimum cell size
-----------------

* ``API_ANONYMISED_MIN_CELL_SIZE`` (*k*) defaults to 5. Values below 3 are
  refused at startup by a system check (as in ``logindata.checks``).
* A cell that counts between 0 and *k* − 1 *persons* is published as
  ``{"count": null, "suppressed": true}``. True zeros are not published as
  0: an exact 0 is a hard bound that the audit would otherwise have to
  carry, and in the earlier draft a 0 next to a suppressed cell completed
  the pinning of that cell. The threshold applies to distinct
  persons, not events. A cell of "participations per quarter" is suppressed if
  fewer than *k* distinct persons contribute, even if it has more
  participations.
* Sums and averages (participations, participant-days, waiting time) are only
  published for cells with at least *k* distinct persons, and are perturbed as
  described below. Averages are computed from perturbed values and rounded.
  No minimum or maximum is ever published. An extreme value belongs to a
  single person.

Cell-key perturbation (on by default, cannot be switched off)
-------------------------------------------------------------

This is the method of the Australian Bureau of Statistics' TableBuilder and
of the 2021 census in England and Wales.

* Every ``Member`` and ``MemberWaitingList`` row gets a ``disclosure_key``: a
  random integer drawn once when the row is created, never changed, never
  output (class ``direct`` in the registry).
* The *cell key* of a cell is computed from the sum *s* of the disclosure
  keys of the distinct persons in it, modulo 2³², as
  HMAC-SHA256(``API_ANONYMISED_CELL_KEY_SECRET``, measure ‖ *s*), read as
  an integer. It depends on *which* persons are in the cell, not on who
  asks, when, or with which token. The keyed hash matters: without it, the
  key of A ∪ B would be the key of A plus the key of B, so the noise of a
  margin would be a known function of the noise of its cells. The secret
  is a setting of its own (not derived from ``SECRET_KEY``, which may be
  rotated), checked at startup to be set and at least 32 bytes long. It
  must never be rotated: a new secret gives every cell a fresh draw, which
  doubles the readings of every published value. The measure (count of
  persons, participations, participant-days, waiting time) is part of the
  input, so the noise of a sum is independent of the noise of its count.
* A cell with *n* ≥ *k* persons is published as *n* + *e*, where *e* is an
  integer between −*D* and +*D*, looked up from the cell key in a fixed
  perturbation table (below). *n* + *e* never drops below *k*. *D* is
  ``API_ANONYMISED_PERTURBATION`` (default 2). A system check refuses
  *D* < 1, so it cannot be switched off.
* Cells of 0 to *k* − 1 are suppressed, as above.
* Sums are perturbed by a relative amount looked up from the same cell key
  (default up to ±10 %) and rounded.
* Margins and totals are perturbed on their own, from their own cell keys.
  They do **not** add up exactly to the published cells. ``whoami`` and the
  API documentation say so. A table whose margins add up exactly would let
  the agent solve for the hidden values.

**The perturbation table.** The cell key, taken modulo 100, picks *e* from
a distribution that depends on how far *n* is above *k*. For *D* = 2 (the
percentages are the share of the 100 key values):

.. list-table::
   :widths: 22 13 13 13 13 13 13
   :header-rows: 1

   * - true *n*
     - *e* = −2
     - −1
     - 0
     - +1
     - +2
     - mean
   * - *k*
     - –
     - –
     - 40 %
     - 40 %
     - 20 %
     - +0.8
   * - *k* + 1
     - –
     - 25 %
     - 35 %
     - 25 %
     - 15 %
     - +0.3
   * - *k* + 2 and more
     - 10 %
     - 20 %
     - 40 %
     - 20 %
     - 10 %
     - 0

An earlier draft asked for mean 0 *and* *n* + *e* ≥ *k*. At *n* = *k*
that forces *e* = 0, so a published *k* would always be exact. The table
above gives up mean 0 just above the threshold instead: small cells are
biased upwards by less than one person, larger cells are unbiased. What it
guarantees, and what a system check verifies for whatever table is
configured for the configured *D*:

* for every true *n* ≥ *k*, *e* takes at least two values, and
  *P*(*e* = 0) ≤ 50 %;
* every value *v* ≥ *k* that can be published can come from at least two
  true values, each with probability at least 10 %, and under a uniform
  prior no single true value has a posterior above 2/3. For the table
  above, *v* = *k* comes from *n* = *k*, *k* + 1 or *k* + 2 (40 : 25 : 10,
  so at most 53 %), and every larger *v* from at least four values of *n*.

For *D* = 1 the corresponding table is 50/50 over {0, +1} at *n* = *k* and
25/50/25 over {−1, 0, +1} above, which just meets the 2/3 bound.

What the perturbation contributes to the guarantee (the audit below adds
the rest):

* Asking the same question twice gives the same answer, because the same
  persons give the same cell key. Repeating a query and averaging gains
  nothing.
* Two cells that differ by one person have unrelated cell keys, so their
  noise is independent. Their difference is the true difference plus the
  difference of two unknown values in [−*D*, *D*]. With *D* = 2, a true
  difference of 1 is indistinguishable from any value between −3 and 5. The
  classic tracker attack ("matched(A) − matched(B) = 1") yields no exact
  count, whether A and B come from two tables, two margins, two reference
  dates or before and after a write.
* Writes add no observations of their own: their answers depend only on the
  request, the owner's configured rights and the published tables (see
  :ref:`development_manual/anonymised_tokens/writes`). What a write changes
  shows up only in the table for the end of the quarter, perturbed.

An earlier draft claimed that, for the same reason, no secondary suppression
was needed. That is wrong, because the noise is bounded and the threshold is
hard. The next section deals with it.

.. _development_manual/anonymised_tokens/audit:

Feasibility audit
-----------------

Every published value tells the agent hard bounds on a true count:

* a suppressed cell holds 0 to *k* − 1 persons;
* a published value *v* comes from a true count between
  max(*k*, *v* − *D*) and *v* + *D*.

Bounds add up along identities. Take *k* = 5, *D* = 2 and the table of the
earlier draft (group × age band × gender, zeros published as 0). The margin
"group G, 14–15" has 7 members and is published as 5 (which happens 10 % of
the time), so it holds at most 7. Its "male" cell is published, so it holds
at least 5. "Female" and "diverse" are suppressed, so each holds at least
1, and "unknown" is published as 0, which is exact. Hence there are exactly
one girl and one diverse person in G aged 14–15. With writes, an agent can
make many such draws for an accumulator group, one per composition it
reads.

Perturbation cannot rule this out by itself, and unbounded noise would not
help either: the threshold alone makes "published ⇒ at least *k*" a hard
bound. So the tables are audited before they are published.

**What is audited.** For one user (one population), all tables at all
reference dates, together with every identity that links their values:

* a margin over an **exclusive** dimension (see
  :ref:`what the cells count <development_manual/anonymised_tokens/cells>`)
  is the sum of its cells, and a grand total the sum of such a margin;
* a margin over a **non-exclusive** dimension (group, activity, training
  category, flow, role, and outcome across categories) counts the distinct
  persons in at least one of its cells (see
  :ref:`what the cells count <development_manual/anonymised_tokens/cells>`;
  the "no group" and "no activity" cells are among them), so it is *at
  most* the sum of its cells. The audit writes this
  as an equality with an overlap variable, sum of the *n* cells = margin +
  *o*, and adds every bound that holds whatever the data, because the agent
  knows them too:

  * *o* ≥ 0;
  * each cell ≤ the margin (a cell's persons are all in the margin), which
    is the same as *o* ≤ sum − largest cell;
  * *o* ≤ (*n* − 1) × margin (nobody is in more than all *n* cells).

  Without the overlap variable, a published margin and published cells
  would let the agent pin a suppressed cell ("climbing 30, hiking 20, ski
  touring suppressed, all activities 54": ski touring holds at least 4) or
  read the number of persons in two categories. Without the bounds, the
  audit would know less than the agent and could pass a pinned value;
* in ``members``, the group cells of one age band and its margin are linked
  through a second variable, *g*\ ₐ, the number of members of band *a* in
  **no group**: sum of the group cells of *a* = margin(*a*) − *g*\ ₐ +
  *o*\ ₐ, with 0 ≤ *g*\ ₐ ≤ margin(*a*). Here the persons in at least one
  cell number margin(*a*) − *g*\ ₐ, so the overlap bounds above apply to
  that number, not to the margin: each group cell of *a* ≤ margin(*a*) −
  *g*\ ₐ, and *o*\ ₐ ≤ (*n* − 1) × (margin(*a*) − *g*\ ₐ). Without
  *g*\ ₐ the identity would claim that every member is in some group,
  which is false in ordinary data and becomes false after a ``remove``
  that takes members out of their only group;
* ``members``, ``members-gender`` and ``member-status`` share their
  age-band margins (the same persons);
* the grand total at the end of a year equals the total at the end of the
  previous year plus ``joined`` minus ``left`` of ``member-flows``, plus a
  correction term *c*: members whose join or leave date is empty
  (``join_date`` and ``leave_date`` are nullable), and records deleted,
  backdated or otherwise corrected after the earlier table was frozen;
* every write made with an anonymised token of this user (from the audit
  log) adds the identity the agent would assume, with what it cannot see as
  variables. Each concerns a target group Y, an age band *a*, the
  reference date *t* of the cells the write named (the latest release),
  and the next reference date, *t* + 1. **Every term is computed from the
  memberships frozen at** *t*, that is, from the ID sets stored with the
  release for *t* (see :ref:`frozen releases
  <development_manual/anonymised_tokens/freezing>`), never from the data
  on the day the write is applied or the day the audit runs. The agent
  knows only the table at *t*, and between *t* and the write the frontend
  may add members to Y or to a selected group, remove or delete them,
  delete groups or correct birth dates; all of that goes into the
  correction pairs.

  **The intended memberships.** The audit replays the quarter's writes, of
  all target groups and in the order they were accepted, on the frozen
  sets: it starts from the stored memberships at *t* and applies each
  write as a set operation, as the write task would if nothing else
  happened. Write *i* selects, among the persons of band *a* at *t*,
  those who are in a selected group in the intended memberships before
  write *i* (for a selected margin: all persons of band *a* at *t*); an
  ``add`` puts them into Y, a ``remove`` takes them out of Y. Persons are
  identified by their stored IDs, so a member deleted since *t* is still
  replayed, and a person's band is the stored band at *t*, whatever their
  birth date says today. A group deleted since *t* is still a group in the
  replay. Every term below is a count on this replay, so its bounds are
  facts about finite sets and hold by definition, whatever happened to the
  data since *t*. For write *i* with target Y and band *a*:

  * *S*\ ₐ is the number of **distinct** persons write *i* selects. A
    selection of one cell (G, *a*) has *S*\ ₐ = *I*\ :sub:`G`, the
    intended cell of G before write *i* (G(*a*, *t*) if no earlier write
    of the quarter targeted G). A selection of several groups' cells of
    band *a* has *S*\ ₐ = sum of their intended cells − *s*\ ₐ, where
    *s*\ ₐ counts the persons who were in more than one selected group,
    with the same bounds as an overlap *o* (0 ≤ *s*\ ₐ, each selected
    intended cell ≤ *S*\ ₐ, *s*\ ₐ ≤ (*m* − 1) × *S*\ ₐ for *m* selected
    cells). A selection that contains the age-band margin of *a* (no
    group named), alone or together with group cells of *a*, has
    *S*\ ₐ = margin(*a*, *t*), members in no group included: the margin
    contains everyone of band *a*, so there is no *s*\ ₐ. Writes do not
    change the margin, only who is in which group;
  * *x* is the number of selected persons who are in Y before write *i*,
    so 0 ≤ *x* ≤ min(*S*\ ₐ, *I*\ :sub:`Y`) by definition, where
    *I*\ :sub:`Y` is Y's intended cell before write *i* (Y(*a*, *t*) for
    the first write to Y). After the write, Y's intended cell is
    *I*\ :sub:`Y` + *S*\ ₐ − *x* for ``add`` and *I*\ :sub:`Y` − *x* for
    ``remove``;
  * after the last write of the quarter, Y(*a*, *t* + 1) = *I*\ :sub:`Y` +
    *c*\ ⁺ − *c*\ ⁻, with one pair *c*\ ⁺, *c*\ ⁻ ≥ 0 per target group and
    band: the positive and negative part of the difference between the
    true cell at *t* + 1 and the intended one. It holds everything the
    replay does not: changes to Y or to a selected group in the frontend
    before or after a write (so that the write moved other persons than
    the replay), birthdays after *t*, deletions, birth-date corrections and
    deleted groups.

  For example, removing Y's own cell (Y, *a*) from Y has *S*\ ₐ = *x* =
  Y(*a*, *t*) and an intended cell of 0, so Y(*a*, *t* + 1) = *c*\ ⁺ with
  *c*\ ⁻ = 0: the cell at *t* + 1 holds only persons whom the write did not
  remove, because they came into Y after the write or entered band *a*
  after *t*. (A revision before the previous one counted *x* on the day
  the write was applied, "everyone still there". If the frontend added
  members of band *a* to Y between *t* and the write, that *x* was larger
  than Y(*a*, *t*), the bound failed on the true values, and the releases
  halted, at a moment an agent could provoke by timing its write. The
  previous revision defined the terms "at *t*" but recomputed them later
  from the history and today's birth dates: a birth-date correction that
  moved a member of a selected group and of Y into band *a* at *t* made
  *x* = 6 with min(*S*\ ₐ, Y(*a*, *t*)) = 5 as published. The stored ID
  sets close this.)

  **Deleted groups.** If Y is deleted before *t* + 1, the release for
  *t* + 1 has no cell of Y, and Y's identities are left out of the audit
  (there is nothing at *t* + 1 they could link to), together with Y's
  quiet scenario below; Y's writes still take part in the replay, because
  they change who is in no group. If a selected group is deleted after
  *t*, the replay still selects its frozen members, and what the write
  task actually did (nothing, if the group was gone by then) goes into Y's
  correction pair. The catalogue shows the deletion to the agent, so none
  of this depends on anything it cannot see.

  A ``remove`` also changes the members in no group, and an ``add`` of a
  selection that contains a margin may take members out of it. The audit
  adds the same kind of identity per band for *g*\ ₐ, composed over
  **all** writes of the quarter in the order of the replay, whatever their
  target. Let *N*\ :sub:`i` be the number of persons of band *a* in no
  group in the replay before write *i*: *N*\ :sub:`1` = *g*\ ₐ(*t*) and
  *N*\ :sub:`i+1` = *N*\ :sub:`i` + *r*\ :sub:`i` − *q*\ :sub:`i`, where

  * *r*\ :sub:`i` counts the persons a ``remove`` takes out of Y who are
    in no group other than Y before write *i*, so 0 ≤ *r*\ :sub:`i` ≤
    *x*\ :sub:`i` (0 for an ``add``);
  * *q*\ :sub:`i` counts the persons an ``add`` puts into Y who are in no
    group before write *i*, so 0 ≤ *q*\ :sub:`i` ≤ min(*N*\ :sub:`i`,
    *S*\ ₐ − *x*\ :sub:`i`), that is, *q*\ :sub:`i` ≤ *g*\ ₐ(*t*) +
    Σ\ :sub:`j<i` (*r*\ :sub:`j` − *q*\ :sub:`j`). It is 0 for a
    ``remove`` and for a selection without a margin, because everyone such
    a selection picks is in a selected group in the replay.

  Then *g*\ ₐ(*t* + 1) = *N*\ :sub:`last` + *c*\ ⁺\ :sub:`g` −
  *c*\ ⁻\ :sub:`g`, the correction pair again being the residual. The
  bound on *q*\ :sub:`i` must use *N*\ :sub:`i`, not *g*\ ₐ(*t*): after
  "remove (Y, *a*) from Y", which leaves *r*\ :sub:`1` > 0 of Y's members
  in no group, "add the margin of *a* to Z" puts them into Z too, so
  *q*\ :sub:`2` can exceed *g*\ ₐ(*t*). With the bound *q* ≤ *g*\ ₐ(*t*)
  of the previous revision, the true values broke it exactly when
  *r*\ :sub:`1` > 0, and the halt would have told the agent that someone
  in Y had no other group. All of these terms are protected like the
  others, so "exactly one of the removed members had no other group"
  cannot be derived. (An earlier revision had no *g*\ ₐ: there, such a
  ``remove`` made the system infeasible, with the same leak.)

  The server knows which writes the agent made, so it can add exactly the
  routes the agent has. Every auxiliary term of a write identity
  (*s*\ ₐ, *x*, *r*, *q*, *N* and the correction pairs) is *defined* from
  the stored sets: the overlaps as the counts they describe on the replay,
  the correction pairs as the positive and negative part of whatever the
  identity leaves over. The identity therefore holds for every population,
  every sequence of writes, and every change made in the frontend before
  or after a write, and its bounds hold by these definitions, because they
  compare sets that are fixed once the release for *t* is stored.

**The quiet scenarios.** An agent that made writes to Y may simply
*assume* that nothing else changed Y's cells before the quarter ended, and
in a small group that is often true. With Y's *c*\ ⁺ = *c*\ ⁻ = 0, Y's
write identities are exact, and they can pin what the general system
leaves open (for example, after an ``add`` of a published cell to a group
whose cell was suppressed, Y(*a*, *t* + 1) − *S*\ ₐ + *x* = Y(*a*, *t*)).
The audit therefore solves the system again under each such assumption:
once **per target group** Y, with only Y's correction pairs (all bands) set
to 0 and every other correction free; once with the correction pairs of the
*g*\ ₐ identities set to 0; once with the flow corrections *c* set to 0;
and once with all of them set to 0 together. A value is published only if,
for every candidate value, none of these systems pins anything; a quiet
system counts only where it is feasible for that candidate. A quiet system
is not required to be feasible: when it is not, the agent's assumption is
visibly wrong and gives it nothing. Solving per target group matters: with
one all-quiet system only, a busy group whose quiet assumption is visibly
wrong made the whole quiet system infeasible, and the assumption for a
quiet group next to it was never checked. Assumptions about some but not
all groups at once (two of five, say) are not enumerated by the audit,
because their number grows exponentially. They are enumerated by the
property test instead: on every generated case with up to four target
groups, it solves the per-person model under **every** subset of the
quiet assumptions (each target group, the *g*\ ₐ pairs and the flow
corrections, so up to 2⁶ = 64 systems) and fails if one of them pins a
value the audit published (see :ref:`the tests
<development_manual/anonymised_tokens/registry>`). So the partial
assumptions are not covered by a proof but by this test, which is a
known limit of the design; if it ever fails, the audit gets the failing
combination as a further scenario.

**The variables.** The audit's variables are the true counts of every
published or suppressed cell, margin and total, and the auxiliary terms
introduced above: the overlaps *o* of non-exclusive margins, the members in no
group *g*\ ₐ, the overlaps *s*\ ₐ of multi-group selections, the write
overlaps *x*, *r* and *q*, and the correction terms *c* and the correction
pairs *c*\ ⁺, *c*\ ⁻ (a net change is always split into two non-negative
variables, one for persons who came in and one for persons who went). Every
one of them counts persons (or, for *o*, memberships of persons) and is
protected like a cell: none of them, and no union of suppressed cells within
one margin, may be pinned to a single value between 1 and *k* − 1. A pinned
*x* would say "exactly two of the moved 14–15-year-olds were in Y already", a
pinned *c* "exactly one member was deleted or corrected", a pinned *o*
"exactly three participants went climbing and hiking".

**Bounds.** Each variable gets the bounds the agent knows: the hard bounds
of published and suppressed values above, ≥ 0 for every auxiliary
term, and the bounds stated with each identity. A value the audit itself
withheld (below) carries only ≥ 0, not "below *k*": its true count may be
*k* or more, and an agent that replays the audit can tell such a value
from one suppressed for being small. For every variable, and for
every union of suppressed cells within one margin, the audit computes the
smallest and largest feasible integer value. It fails if any of them is
pinned to a single value between 1 and *k* − 1. A union of population
cells pinned to 0 only says that a combination is empty, which is allowed.
A union of outcome cells pinned to 0 fails the audit as well (see the
homogeneity rule below).

**What happens when it fails.** The audit decides each value of a new
release in a fixed order: within a table the cells, then the margins, then
the grand total, and the tables in a fixed order. Earlier releases are
frozen and enter the audit as constants (their published values and
suppression pattern). A value is published only if *no* value it could
take, given what has been decided before it, would make the audit fail;
otherwise it is suppressed. The decision therefore depends only on values
that are published anyway and on the public rules, never on the true count
behind the value being decided. An agent that knows the algorithm learns
nothing from the suppression itself beyond what the published values
already imply (this is what the literature calls a *simulatable* audit).
Frozen releases are never revisited, so it is always the new release that
loses a value.

**Why the system is always feasible.** Every identity carries a variable
for what it does not see (overlaps, members in no group, selection
overlaps, write overlaps, corrections, empty dates), each such variable is
defined from the data as the quantity it names or as the residual of its
identity, and each bound on it follows from that definition for *every*
population. Every margin counts exactly the persons in at least one of its
cells, or carries a variable for those in none (*g*\ ₐ), so no margin can
exceed the sum of its cells, whatever the data: excursions without a group
or an activity are in the "no group" and "no activity" cells, and training
records that fit no cell are counted nowhere. Every write term is
computed by replaying the quarter's writes, in order, on the ID sets
stored with the release for *t*, so no change made in the frontend
between *t* and the write, no deletion and no correction of a birth date
can break its bounds, and no sequence of writes can either (the bound on
*q* follows the members in no group through the replay). The true values therefore
satisfy the whole system, whatever the data, whatever writes the agent
chose and whenever it made them. Infeasibility cannot be a
property of the data; it can only be a bug in the code that builds the
system.

This matters because an infeasible system must not become a signal. In the
previous revision the non-exclusive dimensions (flow, role, outcome across
categories) were treated as partitions and members without a group were
forgotten, so ordinary data made the system infeasible, and the
fail-closed answer (503) told the agent one bit about persons. A ``remove``
chosen by the agent could even decide which bit. The revision after that
still had two such gaps: participants of an excursion without a group or
an activity were in the "all groups" or "all activities" margin but in no
cell, and the write overlap *x* was counted on the day the write was
applied, so a member added to Y in the frontend before the write broke its
bound. Both would have halted the releases of every user, depending on the
data. The revision after that bounded *q* by *g*\ ₐ(*t*) although an
earlier ``remove`` in the same quarter can add to the members in no
group, and recomputed the write terms from the history and today's birth
dates instead of storing the sets of *t*; both broke a bound on true
values after ordinary sequences of writes and corrections. Three measures
keep this
from happening again:

* the audit builds the system from the true values first and checks every
  identity and bound on them, before it looks at a single published value.
  A failure there is the bug; the solver never sees a system the true
  values do not satisfy;
* candidate values (in the simulatable rule above) that make the system
  infeasible cannot be the true value, so they are skipped, not treated
  as failures; whether a value is published still does not depend on its
  true count;
* the property tests build the same system independently from a
  per-person model, which includes every constraint automatically, and
  check it on random populations *and random write sequences of the
  agent* (see :ref:`the tests <development_manual/anonymised_tokens/registry>`).

If the check on the true values fails nevertheless, the audit fails closed,
but not for the one release: the quarterly task publishes **no** new
release for **any** user until a superuser has looked at it (``whoami``
keeps listing the frozen releases, exactly as on the night before the task
has run), the error is logged and superusers are notified. Nothing is
published from an unverified system, and nothing is dropped from it to make
it solvable. A halt that affects every user and every table at once is
still one bit, but it is the bit "the code has a bug", which the tests
exist to rule out, and not a bit about the cells of this user's tables.

**How it is computed.** Per user and reference date, the system has a few
hundred integer variables. Integer bounds are found with a mixed-integer
solver, HiGHS, through its own Python bindings ``highspy`` (a new
dependency; ``scipy.optimize.milp`` uses the same solver but does not
expose the options below). Plain linear programming is not enough: its
bounds can be wider than the integer ones, so it could pass a table whose
cell is pinned.

**How long it takes, and a cap.** The work per release is (values decided)
× (candidate values per value) × (scenarios) × (solves per check). For the
tables above a quarterly release has about 400 new values; the scenarios
are the general system, one per target group with writes in the quarter
and three more (*g*\ ₐ, flow, all quiet), so at most about 25 with 20
writes a day to few groups and typically under 10; a check is one
feasibility solve and then bound solves only for the variables and unions
that it cannot settle otherwise. Most are settled without a solve of their
own: the audit keeps the integer solutions it has found as witnesses, and
a variable is not pinned to a value between 1 and *k* − 1 as soon as two
witnesses differ on it or one of them has it at 0 or at *k* or more. With
a few dedicated solves per check and 1 to 10 ms per solve for systems of
this size (estimated; step 3 of the rollout measures it on a copy of the
production data before a default is fixed), a release takes between a few
minutes and about two hours per user. The releases of different users
are computed in parallel by the Celery workers.

The running time must not depend on the data in a way that delays the
release, and it must be bounded. So every solve counts its
branch-and-bound nodes against a **work budget** per user and release,
``API_ANONYMISED_AUDIT_NODE_BUDGET`` (default 2 000 000 nodes, about an
hour at the measured node rate; a node of a system this size is one small
LP). HiGHS runs single-threaded with a fixed random seed and
``mip_rel_gap`` 0, so the same system takes the same nodes on every run.
A solve that reaches the remaining budget is inconclusive, and the audit
treats an inconclusive check like a failing one: the value being decided
**and every value after it** in the fixed order are withheld (published
as suppressed, carrying only ≥ 0 in later audits, like any value the
audit withheld). Withholding never makes a later system infeasible or
narrower, because a withheld value adds no bound. The systems the budget
is spent on are built from published values and candidates only, so
whether and where the budget runs out is, like every other decision of
the audit, a function of what is published, not of the true counts, and
an agent that replays the audit gets the same result. A release that
exhausts the budget is logged, so that the default can be raised; it is
not a halt. The audit runs
when a release is computed (see :ref:`frozen releases
<development_manual/anonymised_tokens/freezing>`). Writes are applied during a
quarter, and their identities concern the release at its end, so that release
is audited with all writes of the quarter. Unions are enumerated only up to
ten suppressed cells per margin. A margin with more than ten suppressed cells
is suppressed itself.

Homogeneous cells
-----------------

Some dimensions describe an *outcome* rather than a population: training
outcome, status, and role. If all persons in a row (one combination of the
other dimensions) fall into one outcome, the table discloses that outcome
for every one of them. "Training X in 2025: passed 0, not passed 6" tells
anyone who knows a participant that this person failed.

So for outcome dimensions: a row is broken down by outcome only if at least
two outcome categories have *k* or more persons each. Otherwise only the
row's total is published, and its outcome cells are marked suppressed.

The outcome margins (the totals of one outcome over all rows, such as
"passed, all categories") would undo this. If category A is suppressed
because everyone failed, "passed, all categories" minus the "passed" cells
of the other categories is an estimate of A's passes, and with the hard
bounds of the published values it can be an exact 0. So **whenever any row
of a table is homogeneity-suppressed, all of that table's outcome margins
are suppressed too.** The row totals and the grand
total stay. The same holds for every other published value that sums an
outcome over several rows, in whichever table it appears. With the tables
above there is none, because ``member-status`` row totals equal ``members``
age margins (see above) and no outcome dimension appears in more than
one table. The audit treats a union of outcome cells pinned to 0 like a
homogeneous row: it suppresses the value that pins it.

Role and flow are not exclusive (see
:ref:`what the cells count <development_manual/anonymised_tokens/cells>`),
and outcome is not exclusive across training categories. The rule is the
same for them: a row is broken down only if two of its cells reach *k*,
and the audit links the cells to the row total through an overlap
variable, as for groups.

**The price.** Every outcome dimension has two cells, so a row is broken down
only if *both* reach *k*. A training category with fewer than 2 *k* persons in
a year, or with fewer than *k* failures, shows its total only. In
``participation``, hardly any group has *k* youth leaders on its excursions in
one quarter, so almost every role row is suppressed, and with it the role
margins: in practice the table gives the persons per group, participants and
leaders together, not the two separately. Whether to keep the role dimension,
or to replace it by a count of participants only plus a separate yearly count
of youth leaders over all groups, is one of the decisions.

Zero cells are suppressed like any other cell below *k*. For population
dimensions (group, age band, gender, period) an exact 0 would say little
("no 14–15-year-olds in J1"), but it is a hard bound that helps pin the
neighbouring cells, so it is not published.

.. _development_manual/anonymised_tokens/throttle:

Rate limits
-----------

The ``/api/anonymised/`` router gets its own, stricter throttle,
``API_ANONYMISED_THROTTLE_RATE`` (default ``120/hour``), and writes a
separate one, ``API_ANONYMISED_WRITE_RATE`` (default ``20/day``). Both are
keyed on the **user**, not on the token, with a throttle class of our own
whose cache key is the user's ID. All anonymised tokens of one user share
one budget, so creating more tokens does not buy more queries. Every write
request counts against the write budget, whether it is accepted or answered
with 4xx.

The throttle applies only to requests made with an anonymised token. The
owner looking at the same tables in the SPA (session or full token) is
subject to the normal API throttles and does not use up the agent's budget,
nor does the agent use up the owner's.

Rate limits are a backstop, not part of the guarantee. The guarantee comes
from the perturbation and holds however many queries are made.

.. _development_manual/anonymised_tokens/residual:

Residual risk
-------------

Stated plainly, what remains with this design:

1. **Probabilistic inference.** The guarantee is that no count below *k* can
   be determined *exactly*. An agent can still form estimates. If the same
   quantity can be computed along several routes (for example the members
   of an age band from the ``members`` table summed over groups, from
   ``members-gender`` summed over genders, and from ``member-status``),
   each route has independent noise, and averaging them narrows the
   estimate. The fixed set of tables limits the number of routes to a
   handful per quantity.

   Writes add routes over time. An agent can move published cells into an
   accumulator group Y and read Y's cells in the ``members`` table for the
   end of the quarter. If Y already held a known (perturbed) number of
   14–15-year-olds, Y's new cell minus that number is another noisy
   reading of how many 14–15-year-olds the moved cells contain. A reading
   needs a *different* set of persons in Y (the same set gives the same
   cell key and the same noise). Because the tables read group membership
   from the history (see :ref:`development_manual/anonymised_tokens/history`)
   and only quarter ends are published, only the composition on the last
   day of a quarter is ever read, and only at that one reference date.
   Compositions in between are invisible, and no write changes an earlier
   table. So the agent gets at most one new reading per writable group and
   quarter, however many writes it makes. (Without the history, every write
   would have changed the group dimension at all eleven stock dates, and
   some 20 compositions a day would each have been a fresh reading.) Each
   such composition also carries the threshold bit of each of Y's cells
   (suppressed or not) into the next table; the audit includes these bounds
   through the write identities.

   **How the test measures it.** The test builds the linear system that
   relates the published values to the true counts: each published value is
   a sum of true cell counts plus its own noise, whose distribution is known
   from the perturbation table. Every identity counts as a route: a margin
   and its cells, the shared age-band margins of ``members``,
   ``members-gender`` and ``member-status``, the yearly flow identity, the
   same table at two reference dates for persons who did not change, and,
   for writes, one simulated attacker strategy that moves cells between all
   writable groups of the test population before every quarter end of
   ``API_ANONYMISED_HISTORY_YEARS`` years (the maximum number of distinct
   compositions, so the most readings). The test then does two things for
   every true count below *k* and every union of suppressed cells:

   * **bound propagation**: it computes, with the same integer solver as
     the audit but implemented independently, the feasible interval from
     all hard bounds (suppressed: 0 to *k* − 1; published *v*: max(*k*,
     *v* − *D*) to *v* + *D*) and all identities, and fails if any count is
     pinned to a value between 1 and *k* − 1. This checks the audit, rather
     than trusting it;
   * **estimation**: it computes the attacker's best estimate (generalised
     least squares over all routes, weighted by the noise variances) and,
     by exact enumeration over the noise restricted to the feasible
     interval, the posterior probability of the most likely true value
     under a uniform prior. It fails if that posterior is above 0.9
     (``MAX_POSTERIOR``, a constant of the test).

   It reports the narrowest interval and the highest posterior for every
   table set. Adding a table, a dimension or a writable dimension therefore
   fails the suite if it opens too many routes.
2. **The suppression pattern.** That a cell is suppressed tells the agent it
   holds fewer than *k* persons. This is the accepted cost of any
   threshold. The audit's own suppressions tell nothing beyond what the
   published values already imply, because they are decided from those
   values only. That is not nothing: the published values may imply that a
   union of suppressed cells is empty (which the audit allows), and an agent
   that replays the audit can tell which suppressions were secondary. What
   the pattern never gives is an exact count between 1 and *k* − 1.
3. **Corrections of the past.** Deleting a member, or correcting a birth
   date, gender, join or leave date, no longer changes any table the agent
   has seen, because releases are frozen. It changes only how the next
   release relates to the frozen ones, and the audit carries that through
   the correction terms, which it protects like any other count. What
   remains is an estimate: the agent can compare a frozen table with a
   newer one and guess that "about one person" was corrected, with the
   noise of both. And the frozen releases keep the errors of the data at
   the time; the owner cannot fix a published figure.
4. **Group disclosure.** Aggregates of *k* or more still say something about
   everyone in them ("most of J2 attend in winter"). That is the purpose of
   statistics. The homogeneity rule removes the cases where the statement is
   certain for every member of the group.
5. **Knowledge the agent brings along.** If the operator tells the agent
   "Anna is the only diverse member of J1", the tables do not add to that,
   since gender is not crossed with group, and small cells are suppressed
   and the others perturbed. But the owner of
   the token can always hand the agent personal data themselves. That is out
   of scope (see the threat model).
6. **Bugs.** The tests below exist so that a future change cannot quietly
   break the rules above. A bug in the audit's identities is the one case
   where the system can be infeasible; it halts new releases for every
   user (see :ref:`development_manual/anonymised_tokens/audit`), which is a
   single, global bit rather than one about this user's cells.

.. _development_manual/anonymised_tokens/options:

Options for the guarantee, and the recommendation
-------------------------------------------------

The first draft of this design relied on *k* and secondary suppression per
table, with rounding off by default. That does not meet the requirement:
with free choices of up to three dimensions and many reference dates, an
agent can routinely difference one table against another, or one date
against the next, and obtain exact small counts. Three designs do meet it.

.. list-table::
   :widths: 18 27 27 28
   :header-rows: 1

   * -
     - A. Linked suppression, exact counts
     - **B. Perturbation (recommended)**
     - C. Differential privacy
   * - How
     - Fixed tables, fixed dates. Secondary suppression is solved jointly
       across *all* tables and *all* reference dates ever published, with
       an LP audit proving every suppressed cell has a wide enough feasible
       interval.
     - Fixed tables, fixed dates, *k*, cell-key perturbation with
       *D* = 2, homogeneity rule, a simulatable feasibility audit over
       the hard bounds, membership history, frozen releases (this
       section).
     - Laplace or Gaussian noise calibrated to a per-user privacy budget ε,
       drawn down by every query.
   * - Guarantee
     - No exact count below *k*, *provided* the published releases are
       frozen and every new release is audited against all earlier ones.
     - No exact count below *k*, by construction. Probabilistic inference
       is bounded only informally (residual risk 1).
     - Formal: bounded influence of any single person on everything the
       agent sees.
   * - Accuracy
     - Exact where published, but much suppression in a section of a few
       hundred members.
     - Every count off by up to ±2, tables do not add up exactly.
     - Noise grows with the number of queries. At section scale, small
       groups' figures become unusable, and the budget runs out.
   * - Cost
     - High: an integer solver (new dependency), frozen per-user releases
       (each user's rights give a different population), and much more
       secondary suppression than B, since exact values pin their
       neighbours far more easily.
     - Medium: a key per person, a keyed lookup, the membership history
       (two models, signal receivers, a repair task), frozen per-user
       releases, and the audit with an integer solver (HiGHS). No privacy
       budget.
     - High: budget accounting per user, careful implementation (floating
       point attacks on naive Laplace sampling), and explaining a budget
       to users.

**Recommendation: B.** The maintainer requires agent writes, and writes
are what make the per-quarter group figures and the audit's write
identities necessary. B gives the "no exact small count" guarantee
without a privacy budget, at the cost of a known, small inaccuracy and the
machinery above. Frozen releases do not conflict with erasure: they hold
aggregates only, which are anonymous. If the maintainer wants a formal
guarantee, C can replace the perturbation function later without changing
the routes, the tables or the tests of the hard guarantee. A cut-down,
read-only form of A is described in the
:ref:`appendix <development_manual/anonymised_tokens/simple>`.


.. _development_manual/anonymised_tokens/writes:

Writes by filter
================

``POST /api/anonymised/members/membership``:

.. code-block:: json

   {
     "operation": "add",
     "group_id": 12,
     "filter": {
       "table": "members",
       "reference": "2026-09-30",
       "cells": [
         {"group": 3, "age_band": "14-15"},
         {"group": 3, "age_band": "16-17"}
       ]
     }
   }

The rule that governs the whole endpoint:

   **The answer to a write depends only on the request, on the token
   owner's rights as configured, and on tables the agent can read anyway.
   It never depends on who is a member of what today.**

Earlier drafts broke this rule twice. The first answered with ``matched``
and ``changed`` counts and offered a ``dry_run``: an exact counting oracle.
The second answered only ``applied`` or ``refused``, but refused when fewer
than *k* members would change. That one bit is enough. Every suppressed cell
holds at least one person, so an agent can take a target group Y whose cell
"Y × 14–15" is published as 0 (so every matched member changes), add four
suppressed cells to it and learn from a refusal that each holds exactly one
person. Adding known single-person cells together with an unknown cell *c*
then tests "*c* ≥ 4", "*c* ≥ 3", "*c* ≥ 2", so about three writes reveal the
exact size of any suppressed cell, well within 20 a day. Using Y as an
accumulator and then adding a ``member-status`` cell (for example inactive ×
14–15) links the tables and reveals an attribute of a person identified this
way, and re-joining the group undoes the trace. Refusing because a member
is outside the user's rights is the same oracle with another threshold.

The endpoint is therefore built as follows.

* **The filter is a union of cells of the** ``members`` **table**, the table
  the write changes. A cell names one value for *every* dimension (group, age
  band), or leaves a dimension out to mean all its values, in which case it is
  one of the table's margins. A cell that leaves the group out selects every
  member of its age band, **including members in no group**, because that is
  what the margin it names counts. There are no free filters, no negation and
  no other dimensions. Cells of ``members-gender`` and ``member-status`` are
  not accepted in v1: moving a gender or status cell into a group would cross
  gender or status with group in the next ``members`` table, a combination the
  fixed tables deliberately do not offer.
* **Every selected cell must be published, non-suppressed, in the latest
  table.** The request names the reference date of the latest ``members``
  table (the end of the last completed quarter). Each cell must be
  published there, in this user's frozen release, as a count of at least
  *k*. The check reads the stored release, not today's data. A cell that
  is suppressed or from another reference date is rejected with 422
  (``cell_not_published``). The agent can see this from the table it has
  already read, so the rejection adds nothing. While the release for the
  quarter that has just ended is not yet served (from the quarter end to
  the fixed release time, see
  :ref:`frozen releases <development_manual/anonymised_tokens/freezing>`,
  or while the quarterly task is halted, see
  :ref:`the audit <development_manual/anonymised_tokens/audit>`), writes
  are refused with 409 (``release_pending``) instead of being accepted
  against the previous release, whose write identities would then span
  two quarters. Because all users' releases are served at the same fixed
  time, this window is the same for every user and does not depend on how
  long any computation took. ``whoami`` names the reference date that
  writes must use, or says that writes are paused until the next release
  time, so this answer too is known in advance. The members the write acts
  on are, among the persons the user may list, those who are in the cell's
  group *today* and who were counted in the cell's age band *in the stored
  release* (the ID sets kept with it, see :ref:`frozen releases
  <development_manual/anonymised_tokens/freezing>`). Taking the band from
  the release keeps the selection the one the agent saw: a member who had
  a birthday since the quarter end, or whose birth date has been corrected
  since, is still selected by the band they were counted in, and a member
  who joined the section after the quarter end is not selected by a
  margin. Nothing about the selected members is reported.
* **Rights are decided structurally, never per member.** The write is
  allowed if the user holds ``members.may_change_member_group`` and may
  change *every* member of the target group and of every group named in the
  cells: through ``members.change_global_member``, or because the group is
  in the ``change_groups`` of the user's ``PermissionMember`` or of the
  ``PermissionGroup`` of a group the user belongs to. These are facts about
  the owner's configured rights, not about the members in the cells. A cell
  that leaves the group out needs ``members.change_global_member``.
  Otherwise the answer is 403 (``group_not_writable``). The catalogue marks
  each group as ``writable`` or not for this user, so this answer, too, is
  known in advance. With the exclusions below, a group in a user's
  ``change_groups`` is never a target (it is named in a permission), so
  only ``members.change_global_member`` makes groups writable (see
  :ref:`who can write <development_manual/anonymised_tokens/writers>`).
* **Some groups are never write targets**, whatever the user's rights,
  because membership in them does more than group people. This is decided
  from configuration, structurally:

  * the youth leader group, ``settings.YOUTH_LEADER_GROUP``. Membership
    makes a person a youth leader in every leader picker, puts them on the
    forward and reply addresses built by ``get_forward_addrs`` and
    ``reply_addrs``, and lets ``get_assoc_addr`` rewrite their mail to an
    association address;
  * every group that is a forward target (``EmailAddress.to_groups``) or an
    allowed sender group (``EmailAddress.allowed_senders``) of a mail
    address. Membership changes who receives the address's mail, or whose
    mail it forwards;
  * every group with a ``PermissionGroup`` that grants anything. Membership
    gives rights;
  * every group named in the ``list_groups``, ``view_groups``,
    ``change_groups`` or ``delete_groups`` of any ``PermissionMember`` or
    ``PermissionGroup``. Membership makes a person visible to, or editable
    by, other accounts;
  * every group in the ``to_groups`` of any ``mailer.Message``, sent or
    not. The recipients of a message are resolved from its groups when it
    is sent, and a sent message can be sent again (the admin's "send
    message" action only warns, with ``some_sent``), so adding members
    would make them receive a message the agent cannot see but someone may
    send later.

  Such groups are marked ``writable: false`` in the catalogue, and a write
  to them is answered 403 (``group_not_writable``), like a group outside the
  user's rights. Removing members from them is excluded for the same
  reasons.
* **No refusal based on today's data.** A request that passes the checks
  above is answered ``202 {"status": "accepted"}``, with no other field,
  whether it changes many members, a few or none. The change itself is made
  afterwards by a Celery task, so the response time does not depend on the
  number of rows either. A write that changes fewer than *k* members is
  applied like any other: its effect cannot be observed before the table
  for the end of the quarter, and there only with perturbation and after
  the audit. The task changes ``Member.group`` through the ORM, so the
  membership history records the change like any other. (The alternative of
  holding such writes for the owner's approval in the frontend, while the
  agent gets the same ``accepted``, is one of the decisions at the end.)
* **Only confirmed members are selected.** The tables count confirmed
  members only, so no cell contains an unconfirmed registration. This also
  keeps ``Member.notify_jugendleiters_about_confirmed_mail``
  (``members/models/member.py``) out of reach: it mails the leaders of a
  member's groups when an *unconfirmed* registration becomes ready, so
  adding an unconfirmed member to a group would have mailed that group's
  leaders later.
* **Waiting-list applicants cannot be added to groups.** They are
  ``MemberWaitingList`` rows, not members; the ``members`` table does not
  count them, so no cell can select them. Inviting them to a group stays a
  frontend action.
* **No dry run.** The agent plans with the tables.
* **Rate limited per user** (``API_ANONYMISED_WRITE_RATE``, default
  ``20/day``), counting every request, including those answered 4xx.
* The target group must already exist; a write to a group that is not in
  the catalogue, including one deleted since the last release, is answered
  422 (``group_not_found``). Anonymised tokens cannot create or edit
  groups. A *cell* may still name a group deleted since the release (the
  cell is in the frozen release); the write is accepted and selects
  nobody from it. What a deletion between the reference date and the next
  release means for the audit is described there (see
  :ref:`the audit <development_manual/anonymised_tokens/audit>`, "Deleted
  groups").
* Changing membership must not cause anything the agent could observe outside
  Kompass. In particular, it must not send email to the members concerned.
  The structural exclusions above cover the mail addresses derived from
  groups; the implementation has to check the remaining signals on
  ``Member.group`` (see the decisions below).
* The audit log records the exact member IDs that were added or removed, so
  a write can be undone from the frontend.

What the write reveals, then: nothing. Every possible answer (422, 403, 409,
``accepted``) is a function of the request, of the latest published table,
of the groups in the catalogue and of the owner's configured rights. In particular, two populations that differ
in one person give the same answers to every sequence of write requests, as
long as their published tables agree. The effect of a write shows only in the
table for the end of the quarter, and only through the composition of the
group on that day. Earlier tables are frozen releases and do not change. That
table is perturbed and audited, with the write's identity (for ``add`` and
``remove``, see :ref:`development_manual/anonymised_tokens/audit`) included,
so "move a set into a group and count the group" yields no exact count either.
How much repeated moves narrow *estimates* (at most one reading per group and
quarter) is residual risk 1, and the property test measures it. For the same
reason, one token may both read statistics and write in this design. Whether
to separate them anyway is left to the maintainer.


.. _development_manual/anonymised_tokens/writers:

Who can write
-------------

Put together, the rules above mean that **only users with**
``members.change_global_member`` **can write**. A user without it may
change only the groups in the ``change_groups`` of their own permissions
or of their groups' permissions, and every such group is named in a
permission and therefore excluded. Such a user's catalogue lists every
group as ``writable: false``, ``whoami`` reports that the token cannot
write, and the token dialog offers the read-write option only to users who
hold the permission. This is stated here because it is a consequence of
the exclusions rather than a rule of its own, and it is the position of
this design for v1.

The alternative is to narrow the exclusions: exclude groups whose
membership *grants* something (a ``PermissionGroup`` that grants rights,
the youth leader group) or *routes mail* (forward targets, allowed senders,
groups addressed by a message), but not groups that are merely named as the
scope of a permission (``list_groups``, ``view_groups``, ``change_groups``,
``delete_groups``). A youth leader with ``change_groups`` = {J1} could then
let an agent fill J1. The trade-off:

* a write into or out of a scope group changes what *other* accounts see
  and may edit. Adding a member to J1 makes them visible to every account
  whose permissions name J1. That is usually what J1 is for, but it is
  done by the agent, not by a person who looked at the member;
* it changes the writing user's *own* population. Removing members from
  the scope group through which the user sees them takes them out of all
  later tables of that user. The audit then needs a further protected
  variable for persons who left the user's population, linked to the
  write like *g*\ ₐ, and the population of the next release depends on
  the agent's writes. The property tests would have to cover this case;
* the rest of the design is unchanged; the rights check stays structural.

This is one of the decisions at the end.

.. _development_manual/anonymised_tokens/writable_leak:

What the ``writable`` flag reveals
----------------------------------

The flag is computed from configuration, never from members, but it does
reveal configuration: that a group is a mail forward target or allowed
sender, grants rights, is named in some permission, or has ever been
addressed by a message. Since messages are created over time, the moment
a group turns ``writable: false`` tells the agent that a message to it was
created around then. These are facts about how the section is organised,
not counts of persons, but an internal group that stands for one person (a
group named after its leader) makes "a message went to this group" a fact
about that person's correspondence, without content or date beyond the
day the flag changed. Hiding the flag would gain nothing, because the 403
for a write to such a group says the same; the leak comes with having
exclusions at all. For users without ``members.change_global_member`` it
does not arise: all their flags are ``false``.

Audit log
=========

A new model, ``logindata.AnonymisedAccessLog``:

.. list-table::
   :widths: 25 75

   * - ``token``
     - FK to ``PersonalAccessToken`` (``SET_NULL``, so the log outlives a
       revoked token), plus the token's name and user copied as text
   * - ``user``
     - FK to the token's user
   * - ``time``
     - when the request was made
   * - ``method``, ``route``
     - the operation, as in the router
       (``GET /api/anonymised/tables/{name}``)
   * - ``parameters``
     - JSON: table, reference date, write filter
   * - ``count``
     - how many requests this row stands for (1, except for aggregated
       refusals, see below)
   * - ``status``
     - HTTP status, and for writes the outcome of the Celery task that
       applied it (``applied`` or ``failed``)
   * - ``cells``, ``suppressed``
     - the number of cells published and suppressed (statistics)
   * - ``affected``
     - JSON list of member IDs changed by a write (server side only)

Where rows are written:

* Authentication only *marks* the request. ``user_for_token`` sets
  ``request.anonymised_audit`` (token, user, refused or not) whenever it sees
  an anonymised token, both when ``AnonymisedBearer`` accepts it and when it
  raises ``anonymised_token`` on any other route.
* A small middleware, ``jdav_web.middleware.AnonymisedAuditMiddleware``
  (next to ``ApiNoCacheMiddleware``), writes the row *after* the response is
  built, if the mark is set. Running after the response means the row
  records the final status code, including those produced by the API's
  exception handlers. ``ATOMIC_REQUESTS`` is not set in this project, so the
  row is committed on its own and survives a failed request.
* For writes, the endpoint creates the request's row itself, before it queues
  the Celery task, and the middleware completes that row instead of adding
  one. The task fills ``affected`` and the write's outcome on it, in the same
  transaction as the membership change. If the change rolls back, ``affected``
  stays empty and the outcome is ``failed``. The agent never sees either.
* Responses to requests that never authenticate (no token, an invalid token)
  are not logged here. They are not tied to an anonymised token.

Bounding the volume of refused probes: an agent that is told to "try every
route" could otherwise write ~300 rows a second until throttled. Refusals with
``anonymised_token`` on routes outside ``/api/anonymised/`` are therefore
aggregated: per token, route and hour there is at most one row, whose
``count`` is incremented. In addition, more than
``API_ANONYMISED_REFUSAL_LIMIT`` (default 50) such refusals for one token in a
day revoke the token and notify its owner. A token that keeps knocking on
denied routes is a manipulated or misused token. Requests on the anonymised
router itself are throttled (see
:ref:`development_manual/anonymised_tokens/throttle`), so one row each stays
bounded.

Visibility and retention:

* Superusers see all entries, and token owners see the entries for their own
  tokens. This is shown in the frontend next to the token list.
* Rows older than ``API_ANONYMISED_AUDIT_RETENTION_DAYS`` (default 365) are deleted
  by a periodic Celery task.
* The log is internal. It is not reachable with an anonymised token.

``auditlog3`` is already a dependency, but it records model changes, not API
requests. A dedicated model keeps the request parameters and the write's
affected rows together, and its retention can be set on its own.


.. _development_manual/anonymised_tokens/registry:

Test strategy: guaranteeing that nothing identifying leaves
===========================================================

The guarantee has to survive future changes: new fields, new routes and new
schemas. Each test below is written so that it fails *by default* when
something new appears, rather than passing silently.

1. Field classification registry
--------------------------------

``contrib/anonymisation.py`` holds ``FIELD_CLASSES``, which maps
``"app_label.Model.field"`` to ``direct``, ``quasi``, ``sensitive`` or
``safe``, with a comment for anything that is not obvious.

*Test:* iterate over ``apps.get_models()`` for the project's own apps
(including reverse relations and M2M fields) and assert that every field is
classified. Adding a field to ``Member`` without classifying it fails the
suite. This mirrors how ``contrib/tests_api_gate.py`` reads the routes from
the API rather than from a hand-written list.

2. Route gate
-------------

*Test* (next to ``tests_api_gate.py``, reusing its ``operations()``):

* For every operation the API serves, call it with an anonymised token, both
  read-only and read-write, of a superuser account. Every operation outside
  ``/api/anonymised/`` answers 403 with code ``anonymised_token``. Routes with
  ``auth=None`` are the exception, as they are open to everyone anyway.
* Assert that the set of operations whose auth callbacks include an
  ``AnonymisedBearer`` equals ``ANONYMISED_ALLOWED``, a hand-written set in the
  test. Adding a route to the anonymised router therefore needs a deliberate
  change to the test, like ``PUBLIC`` there.
* ``/o/userinfo/`` and ``/o/introspect/`` give an anonymised token nothing.

3. Schema walk
--------------

Every property of every response schema reachable from ``ANONYMISED_ALLOWED``
must carry ``json_schema_extra={"x-anonymised": ...}`` with one of these
values:

* ``count`` or ``measure``: an integer or number produced by the disclosure
  control layer
* ``dimension:<name>``: one of the fixed, coarsened dimension vocabularies
* ``entity:<app_label.Model.field>``: a field of a non-person entity, which
  must be ``safe`` in the registry
* ``meta``: *k*, ``suppressed`` flags, the reference date, the token name in
  ``whoami``

*Test:* render the OpenAPI document, start from each allowed operation's
responses (all status codes), follow every ``$ref``, ``items``, ``anyOf`` and
``additionalProperties``, and assert:

* every property has a valid ``x-anonymised``
* every ``entity:`` reference names a ``safe`` field, or a conditionally
  public one (group name) whose serializer applies the ``show_website``
  rule
* no ``string`` property without an ``enum`` appears, except such
  ``entity:`` fields (group and category names)
* no ``format: binary``, ``format: email`` or ``uri`` appears
* ``additionalProperties`` is ``false`` or typed with an ``x-anonymised`` value,
  so no free-form dict can carry anything through

This ties every byte of an anonymised response to a reviewed classification.

4. Canary walk over real responses
----------------------------------

The schema walk checks what the routes *declare*. This test checks what they
*send*.

* A fixture builds a population of about 60 members, waiters, emergency
  contacts, excursions, trainings, Klettertreffs and users. **Every string
  field** of a person holds a unique canary (``"cnry-<field>-<uuid4>"``),
  every birth date is unique, and person primary keys start at 7,000,000 so
  they cannot be confused with counts. One member has a one-of-a-kind gender
  and age band, one group has exactly *k* − 1 members, one internal group
  (no ``show_website``) has a canary as its name, and one training has
  *k* participants who all failed.
* For every operation in ``ANONYMISED_ALLOWED``, the test calls it with every
  table and every reference date (the combinations are few by
  construction), with error-producing parameters, and with writes that are
  accepted and rejected for each reason (422, 403).
* Each JSON response body, including error responses, is walked
  recursively. The test asserts that no canary substring appears, that no
  person primary key appears as a value, that no birth date appears in ISO
  or German format, and that nothing matches an email address, IBAN
  (``schwifty``) or phone-number pattern.
* Each response is also checked against the disclosure control invariants:
  every published person count is suppressed or ≥ *k* (never 0), and no
  outcome row is published with fewer than two outcome categories of at
  least *k*.

5. Disclosure control property tests
------------------------------------

The disclosure control layer is a pure function from a population (persons
with their disclosure keys and dimension values) to the published tables.
Property-based tests (``hypothesis``, a new test dependency) generate random
small populations and check:

* the invariants above, for every table and reference date;
* determinism: the same population gives byte-identical tables, whatever the
  user, token or time of the call;
* **no sequence of calls yields an exact count below k.** The test generates
  a population *P* and a person *x*, and computes every table at every
  reference date, plus every write answer, for *P* and for *P* + *x*
  (the "neighbouring" population that a differencing attack compares). It
  then redraws *x*'s disclosure key many times. For every published value
  that changes between *P* and *P* + *x*, the difference must take more
  than one value across the redraws, and must never be determined by the
  published values alone. An attacker comparing the two worlds therefore
  cannot conclude "exactly one person". The same is done for *P* and
  *P* with *x*'s dimension values changed (a birthday, a group change), and
  for pairs of tables that share a margin;
* **the write answer is a function of published data.** For random
  populations *P* and *P'* whose latest ``members`` tables (as published to
  the user) are identical but whose members differ, every write request
  gets the same status code and body in both. The generator deliberately
  produces such pairs, for example by moving one person between two
  suppressed cells or into a group whose cell is suppressed;
* **the multi-call threshold attack fails.** The test plays the attack from
  :ref:`development_manual/anonymised_tokens/writes` against *P* and
  *P* + *x*: pick a group Y with a suppressed cell, add four suppressed
  cells, then add known cells together with an unknown one, up to the daily
  write budget and repeated over several days. Every answer in the sequence
  must be the same in both worlds, and the tables of the following quarters
  must pass the no-exact-count check above;
* **the audit holds against explicit bound propagation.** For random
  populations, the test publishes every table at every reference date
  through the audit and then, independently of the audit's code, propagates
  the hard bounds (suppressed: 0 to *k* − 1; published *v*: max(*k*,
  *v* − *D*) to *v* + *D*) through every identity, including the write
  identities, and asserts that no cell and no union of suppressed cells in
  one margin is pinned to a value between 1 and *k* − 1. The example from
  :ref:`development_manual/anonymised_tokens/audit` (a margin published at
  *k* with true *k* + 2, a published cell, two suppressed siblings) is a
  fixed case, run once against the old three-dimensional table with exact
  zeros, where the bound propagation must find the pinned cells, and once
  through the audit, which must suppress the margin;
* **the audit is simulatable.** For two populations whose candidate values
  agree on everything decided before a value, the decision to publish or
  suppress that value is the same;
* **published tables do not move.** Applying any sequence of writes,
  other membership changes and corrections (deleting a member, changing a
  birth date, gender, join or leave date, an event's groups, the user's
  rights) leaves every release that has been served byte-identical; only
  the release for the end of the current quarter, not yet computed, can
  differ. The fixed case: a cell published at *k*, one of its members
  deleted, the cell is still served at its frozen value. The ID sets of
  the release for *t* are never output by any route, and they are deleted
  once the release for *t* + 1 has been audited;
* **the audit's system is feasible on the true counts.** For random
  populations and random ``add`` and ``remove`` writes, the true counts and
  true auxiliary terms satisfy every identity and bound the audit builds.
  The generator includes, as fixed cases and with raised probability:
  persons in several groups and activities; members in no group, and a
  ``remove`` of (Y, *a*) whose members had no other group; excursions with
  no group and with no activity, from the start and because their only
  group or activity category was deleted between two releases, with
  participants who also took part in excursions that have groups and
  activities; training records without a date, with ``participated`` or
  ``passed`` empty, and with ``participated`` false; changes made in the
  frontend between the reference date *t* and the day a write is applied
  (members added to and removed from the target group and the selected
  groups, members deleted, a member's only group deleted, the target
  group Y deleted, a selected group deleted), and after it; birth-date
  corrections between *t* and the write and between the write and the
  next release that move a member into or out of the band *a* at *t*,
  in particular a member of both Y and a selected group moved into *a*
  (so that a recomputed *x* would exceed the published
  min(*S*\ ₐ, Y(*a*, *t*))), and a member counted at *t* who is deleted
  before the audit runs; several writes to the same target group in one
  quarter, mixing ``add`` and ``remove``; writes to several target groups
  in one quarter whose order matters for the members in no group:
  "remove (Y, *a*) from Y" where some of Y's members had no other group,
  followed by an ``add`` of the margin of *a* to another group Z (so
  that *q* exceeds *g*\ ₐ(*t*)), the same margin added to Z twice and to
  several groups in turn, and a ``remove`` that undoes an earlier
  ``add`` of a margin; selections that combine group cells and the margin
  of the same band, and selections of a group that an earlier write of
  the quarter changed; a person who
  joined and left in the same year; a person who took part in one
  excursion of a group and led another in the same quarter; a person who
  passed and failed the same training category in the same year, and one
  who passed one category and failed another; multi-group and margin
  selections; empty join and leave dates; deletions and corrections
  between releases. A deliberately wrong identity makes the audit fail
  closed (the quarterly task halts for every user);
* **the audit knows what the agent knows.** Independently of the audit's
  code, the test models a small population per person: for every person
  the set of cells, margins and selections they are in, at every
  reference date. Every published count is then a sum of person-type
  counts, so every constraint that holds for all populations is included
  automatically. For every variable the test computes the feasible
  interval in this exact model and asserts that the audit suppressed
  whatever this model pins between 1 and *k* − 1. A bound missing from
  the audit (such as "each cell ≤ its margin") fails here;
* **the classification of dimensions is right.** For every table, the
  test generates populations and checks that a dimension classified as
  exclusive never puts one person in two cells; a non-exclusive dimension
  that turns out to be exclusive is reported too, as wasted suppression;
* **a halt does not depend on the data or the writes.** For random populations
  *P* and *P'* whose published tables agree, the same random write
  sequence leads to the same next release status (published or halted) and
  the same release time in both, whatever the frontend changes between the
  reference date and the writes; with correct identities it is never
  halted;
* **the quiet scenarios are audited.** Fixed cases in which the general
  system pins nothing but *c*\ ⁺ = *c*\ ⁻ = 0 for one target group would
  pin a cell of Y after an ``add`` or a ``remove`` must be caught by the
  audit, also when another target group's quiet assumption is visibly
  wrong (infeasible) and when the pinned value is *g*\ ₐ after a
  ``remove``. On every generated case with up to four target groups, the
  test enumerates every subset of the quiet assumptions (each target
  group, *g*\ ₐ, flow) with the per-person model and fails on any value
  the audit published that one of them pins. This is the only check of
  the partial assumptions, which the audit does not enumerate;
* **the work budget is deterministic and safe.** The same published
  values give the same node counts and the same withheld values on every
  run and for two populations whose published tables agree; with a budget
  of a few nodes, the release withholds every value from the point where
  the budget ran out, the system stays feasible on the true values, and
  bound propagation finds nothing pinned. A benchmark (not part of the
  suite) reports the nodes and time per release on a generated population
  of production size, to set the default;
* **auxiliary terms are protected.** Fixed cases in which a published
  margin and cells would pin a many-to-many overlap, a write overlap or a
  correction term to a value between 1 and *k* − 1 ("climbing 30, hiking
  20, ski touring suppressed, all activities 54"; one member deleted
  between two years with exact flows; "persons in no group" pinned by a
  published age-band margin and published group cells; a multi-group
  selection's overlap *s*\ ₐ) must be caught by the audit;
* the residual-risk measurement described in
  :ref:`development_manual/anonymised_tokens/residual` (risk 1), including
  the routes that writes create by accumulating cells in a group over
  several quarters. It reports the narrowest interval and the highest
  posterior on any count below *k*, and fails on an exact count or a
  posterior above ``MAX_POSTERIOR``.

6. Membership history tests
---------------------------

* Every way of changing ``Member.group`` in the code base (admin, API,
  SPA routes, ``member_set.add`` and ``remove``, ``clear``, the write task)
  opens and closes ``GroupMembershipPeriod`` rows with that day's date, and
  every way of changing ``active`` does the same for ``ActivePeriod``.
* A test fails if code uses ``bulk_create`` or ``update`` on the group
  through model, or ``update(active=...)`` on members.
* The nightly repair task closes and opens periods so that they match the
  current state, and logs a warning when it had to.
* The ``members`` and ``member-status`` tables are not offered for
  reference dates before the history starts.

7. Write tests
--------------

* A valid write that changes many, few (fewer than *k*) or no members gets
  the same response (status code, headers that depend on the request,
  body). The change is applied by the Celery task in each case.
* A cell that is suppressed or taken from another reference date than
  the latest is rejected with 422
  (``cell_not_published``), as are cells of any table other than
  ``members``; the request schema has no ``dry_run``. The check reads the
  frozen release: a cell published at *k* stays writable after one of its
  members is deleted.
* Rights are checked per group: a user who may change some but not all
  members of a named group gets 403 (``group_not_writable``) whether or not
  the cells currently contain a member outside the user's rights, and the
  answer does not change when such a member joins or leaves the cell.
* The youth leader group, forward-target and allowed-sender groups of an
  ``EmailAddress``, groups with a granting ``PermissionGroup`` and groups
  named in any permission's ``*_groups``, and groups in ``to_groups`` of any
  ``Message``, sent or not, are ``writable: false`` in the catalogue and
  answered 403 for ``add`` and ``remove``, even for a superuser.
* A user without ``members.change_global_member`` sees every group as
  ``writable: false`` and gets 403 for every write, including one to a
  group in their ``change_groups``.
* While the release of the last completed quarter is not served, every
  write is answered 409 (``release_pending``), and ``whoami`` says so.
* A cell that leaves the group out selects members in no group too.
* Unconfirmed members are never selected, and no
  ``notify_jugendleiters_about_confirmed_mail`` mail results from a
  write.
* The write selects members by today's group and by the age band they
  were counted in by the stored release: a member who had a birthday or a
  birth-date correction since then is selected by the old band, and a
  member who joined since the reference date is not selected.
* A write naming a group deleted since the release (in a cell) is accepted
  like any other and acts on nobody; a write to a deleted target group is
  answered 422 (``group_not_found``), like a group that never existed,
  which the catalogue already shows.
* No cell can select a waiting-list applicant.
* Every write request, including 4xx answers, counts against the per-user
  write budget, which is shared by all of the user's tokens. Requests on
  ``/api/anonymised/`` with a session or a full token count against neither
  anonymised budget.
* A read-only anonymised token gets 403.
* No email is sent (``mail.outbox`` is empty, and no mail task is queued).
* The audit row lists exactly the changed members.

All of these run in the normal suite and count towards the backend's 100 %
coverage requirement.


Migration and rollout
=====================

The work is split into pull requests that are each safe on their own:

1. **Membership history.** ``GroupMembershipPeriod``, ``ActivePeriod``,
   their receivers, the repair task and their tests. This is useful on its
   own and goes first, because group figures for a past date are available
   only from the day it is deployed.
2. **Token model and gate.** Add ``PersonalAccessToken.anonymised``
   (``default=False``, so existing tokens stay full tokens and nothing
   changes for them), ``AnonymisedAccessLog`` and its middleware, the
   ``allow_anonymised`` check in ``user_for_token``, ``AnonymisedBearer``, an
   ``/api/anonymised/`` router with only ``whoami``, the field registry and
   its test, and the gate test. At this point an anonymised token can do
   nothing but ``whoami``.
3. **Disclosure control layer** (disclosure keys with a data migration that
   fills them for existing rows, the keyed perturbation, suppression,
   homogeneity rule, the feasibility audit, ``AnonymisedRelease`` and the
   quarterly release task) with its
   property tests, the **catalogue**, the ``members``, ``members-gender``
   and ``member-status`` tables, and the schema walk and canary tests.
4. **The remaining tables** (flows, participation, Klettertreff, trainings,
   waiting list).
5. **Bulk membership writes.**
6. **Frontend.** An "anonymised (for AI assistants)" option when creating a
   token, explained in the dialog, a badge in the token list, the audit log
   view, and a user manual section in German.

Settings (``jdav_web/settings/components/api.py``). They are all prefixed
``API_ANONYMISED_``, because ``API_ANON_THROTTLE_RATE`` already exists there
and means the throttle for *unauthenticated* requests:

.. list-table::
   :widths: 45 20 35
   :header-rows: 1

   * - Setting
     - Default
     - Notes
   * - ``API_ANONYMISED_MIN_CELL_SIZE``
     - 5
     - *k*; a system check refuses values below 3
   * - ``API_ANONYMISED_PERTURBATION``
     - 2
     - *D*; a system check refuses values below 1
   * - ``API_ANONYMISED_CELL_KEY_SECRET``
     - none
     - key of the cell-key HMAC; a system check requires at least 32
       bytes; never rotate
   * - ``API_ANONYMISED_HISTORY_YEARS``
     - 10
     - how far back reference dates go
   * - ``API_ANONYMISED_RELEASE_TIME``
     - 06:00 on the third day
     - when the releases of a quarter end are served, to all users at
       once; local time in ``TIME_ZONE`` (``Europe/Berlin``), like the
       quarter ends themselves
   * - ``API_ANONYMISED_AUDIT_NODE_BUDGET``
     - 2 000 000
     - branch-and-bound nodes per user and release; when they are used
       up, the rest of that release is withheld (deterministic)
   * - ``API_ANONYMISED_THROTTLE_RATE``
     - ``120/hour``
     - per user, all of the user's anonymised tokens together; requests
       with other credentials are not counted
   * - ``API_ANONYMISED_WRITE_RATE``
     - ``20/day``
     - per user, every write request included
   * - ``API_ANONYMISED_REFUSAL_LIMIT``
     - 50
     - refusals on other routes per token and day before it is revoked
   * - ``API_ANONYMISED_AUDIT_RETENTION_DAYS``
     - 365
     -

``frontend/openapi.json`` is regenerated in each step. The new routes are
tagged ``anonymised``.


.. _development_manual/anonymised_tokens/open_questions:

Decisions for the maintainer
============================

The design above already takes a position on each point. These are the ones
the maintainer should confirm or overrule before implementation starts.

The maintainer decided on 2026-12-07 that read-only access is not enough
and that v1 includes the bulk membership writes; that question is closed.

1. **Guarantee: option B** (fixed tables, keyed cell-key perturbation,
   homogeneity rule, feasibility audit, frozen releases), rather than A
   (linked suppression, exact counts) or C (differential privacy). See
   :ref:`development_manual/anonymised_tokens/options`.
2. **k and D:** *k* = 5 (never below 3) and *D* = 2 (never below 1). Is
   ±2 inaccuracy on every count acceptable, including the upward bias of up
   to 0.8 on cells just above *k* that the perturbation table needs so that
   no published value is exact? Is ``highspy`` (the HiGHS solver's
   bindings) acceptable as a new dependency for the audit's integer
   solver, and is a work budget of about an hour per user and release,
   after which the rest of that release is withheld, acceptable?
3. **Posterior bound:** the residual-risk test fails if an attacker's
   posterior on any count below *k* exceeds 0.9 (``MAX_POSTERIOR``). Is
   0.9 the right bound?
4. **Zeros:** true zeros are published as "fewer than *k*", like any small
   cell. The alternative is exact zeros with the audit carrying them as hard
   bounds, which suppresses more of their neighbours.
5. **Flows:** ``member-flows`` publishes joined and left per age band and
   year (a person who joined and left in the same year is in both). With
   the correction term in the audit, the stock-and-flow identity cannot
   pin the number of corrected records, but it costs some suppression. The
   alternative is to publish ``joined`` only (no identity at all), or no
   flows. Which one?
6. **Activity table form:** ``Freizeit.activity`` is many-to-many, so
   ``participation-activities`` counts a person in every activity of their
   excursions, and its "all activities" margin is smaller than the sum of
   its cells; the audit handles this with overlap variables. The
   alternative is a *primary* activity per excursion (a new field), so that
   the cells partition the margin and the table counts each participation
   once. Either way, excursions without an activity are counted in a
   "no activity" cell, and excursions without a group in a "no group" cell
   of ``participation``, so that every margin is the union of its cells.
   Which one?
7. **Role in** ``participation``: with two role cells per group, both of
   which must reach *k*, almost every group's role row is suppressed in a
   quarter (see the homogeneity rule), so the table gives in practice the
   persons per group only. Keep the role dimension, or replace it by
   participants per group and quarter plus youth leaders over all groups
   per year?
8. **Age bands:** under 10, 10–11, 12–13, 14–15, 16–17, 18–26, 27 and
   over, or the LJP/SJR reporting bands? Are the tables in
   :ref:`development_manual/anonymised_tokens/tables` the statistics
   wanted, and is a waiting list by age band wanted later? Is the rule for
   trainings right (a record counts only with a date, ``participated``
   true and ``passed`` set; see
   :ref:`what the cells count <development_manual/anonymised_tokens/cells>`)?
9. **Gender "diverse":** merge with "unknown" in the gender dimension? A
   section with few diverse members would otherwise always see that cell
   suppressed.
10. **Membership history or latest quarter only:** two new models filled by
    signals from every change, so that the group and status dimensions are
    as of the reference date, with group and status figures only from the
    day the history is deployed. The alternative is to publish the group
    and status dimensions only for the latest completed quarter, with no
    history and no past group figures. (Either way the history is worth
    deploying early, since it can only start when it is deployed.)
11. **Reference dates:** year ends of the last 10 years plus the last
    completed quarter, nothing from the current quarter. The releases of a
    quarter end are served to all users at one fixed time (06:00 local
    time, ``Europe/Berlin``, on the third day), and writes pause (409)
    until then. Is that delay acceptable?
12. **Writes:** group membership only, by cells of the ``members`` table
    (group × age band, age band as counted in the stored release) that
    are published with at least *k* in the latest frozen release; no
    counts, no dry run, 20 per user and day; rights checked per group from
    the configured permissions. Filtering by gender, status or training
    outcome is left out of v1, because it would cross those dimensions with
    group. Should one token be able to read tables and write (this design
    allows it)?
13. **Who can write:** as designed, only users with
    ``members.change_global_member``, because every group a narrower right
    covers is named in a permission and so excluded. The alternative is to
    exclude only groups whose membership grants rights or routes mail, so
    that, for example, a youth leader can let an agent fill their own group;
    the cost is that writes then change what other accounts see and the
    writing user's own population, which the audit must carry as another
    protected variable. See
    :ref:`who can write <development_manual/anonymised_tokens/writers>`.
    Which one?
14. **Small writes held for approval:** a valid write is always answered
    ``accepted`` and applied, even when it changes fewer than *k* members or
    none. The alternative is to hold such writes for the owner's approval
    in the frontend, with the same ``accepted`` answer to the agent. Which
    one?
15. **Groups that are never write targets:** the youth leader group,
    forward targets and allowed senders of mail addresses, groups whose
    ``PermissionGroup`` grants rights, groups named in any permission, and
    groups addressed by any message, sent or not (a sent message can be
    sent again). Writes select confirmed members only, which keeps the
    leaders' notification about new registrations out of reach. The
    ``writable`` flag (and the 403) reveal this configuration to the
    agent, including roughly when a group was first addressed by a
    message; is that acceptable? Are there further side effects of
    ``Member.group`` that should exclude a group too?
16. **Internal group names** are hidden ("Gruppe <ID>") unless
    ``show_website`` is set. Is that too strict, for example for internal
    groups the agent is meant to fill?
17. **Refused-probe limit:** revoke a token after 50 refusals on other
    routes in a day, and notify its owner?
18. **Left out of v1, confirm:** sensitive attributes as dimensions
    (swimming, climbing badges, photo consent, allergies), excursion names
    and places, finance and equipment aggregates, and anonymised tokens for
    OAuth applications (no ``anonymised`` OAuth scope).
19. **Audit log:** 365 days, visible to superusers and to the token's
    owner. Should owners get a weekly summary?
20. **Data protection officer:** the tables are meant to be anonymous data
    outside the GDPR, but computing them is processing of personal data.
    To compute the write identities, each release of the ``members``
    table keeps, server side and for one quarter only, which member IDs
    it counted in which group and age band; that is pseudonymous personal
    data, kept for one quarter and never output. Should the section's
    data protection officer review the design, including that storage,
    before rollout?


.. _development_manual/anonymised_tokens/simple:

Appendix: a read-only design (not chosen)
=========================================

An earlier revision proposed this as v1. It is not chosen, because it has
no writes, and is kept for reference and as a fallback.

**What it is.** The token model, central gate, ``/api/anonymised/``
router, catalogue (without the ``writable`` flag), field registry, audit
log and tests 1 to 4 above, with these differences:

* **Read only.** Anonymised tokens are always ``read_only`` (scope
  ``"anonymised read"``). Bulk changes stay with the owner in the SPA.
* **One frozen release per completed year**, over the whole section,
  visible only to tokens of users with ``members.view_global_member``. A
  Celery task runs at 00:30 on 1 January (``TIME_ZONE``) and computes all
  tables from the database *as it is at that moment*: group membership from
  ``Member.group``, ages on 31 December, joins and leaves by their dates in
  the year. Changes made between midnight and the run, and backdated entries
  made later, are simply part of, or missing from, that one snapshot. If the
  run fails it is retried, and the release is whatever the successful run
  computed. It is then stored and never recomputed, so it is a single draw
  whatever happens to the data afterwards.
* **One-dimensional tables with exact counts**: members by age band, by
  gender and by group (a person in two groups counts in both; no
  "all groups" total); ``joined`` during the year (no ``left``, see below);
  distinct participants of the year's excursions per activity category,
  **without** an overall total (``Freizeit.activity`` is many-to-many, so
  "climbing 30, hiking 20, ski touring suppressed, all activities 54" would
  give ski touring at least 4, and the excess of the sum over the total is
  the exact number of persons in two categories); waiting-list total.
* **Suppression.** Every cell below *k*, zero included, is "fewer than
  *k*". In the tables whose cells partition a published total (age,
  gender), the suppressed cells sum to the total minus the published
  ones, exactly; that sum must be 0 or at least *k*, otherwise the smallest
  published cell is suppressed too, and so on. This decision uses
  published values only, but the pattern is not silent: a sum of 0 tells
  the agent that every suppressed cell in the table is empty, and an agent
  that replays the rule can tell which suppression was secondary. Neither
  gives an exact count between 1 and *k* − 1.
* **No flow identity.** Publishing both ``joined`` and ``left`` would give
  total(Y + 1) − total(Y) − joined + left = *r*, the exact number of
  records changed after the earlier release (deletions, backdated or
  edited join and leave dates, empty ``join_date``), often 1 to 4. With
  ``joined`` alone there is no identity across years.

**Parts of this document that do not apply to it:** the ``POST
/api/anonymised/members/membership`` endpoint and the whole of
:ref:`development_manual/anonymised_tokens/writes`; the
``"anonymised read write"`` scope and the write throttle; the
``?reference=`` parameter (the table route takes ``?year=`` from the list
of releases in ``whoami``); per-user populations; the cross tables;
cell-key perturbation, disclosure keys and the cell-key secret; the
feasibility audit and ``highspy``; the homogeneity rule (no outcome dimension);
the membership history; property tests 5 to 7 (replaced by tests of the
suppression rule); rollout steps 1 and 5.
