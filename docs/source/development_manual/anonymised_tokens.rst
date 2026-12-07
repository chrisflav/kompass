.. _development_manual/anonymised_tokens:

=====================================
Anonymised access tokens (for agents)
=====================================

.. note::

   This is a design for review, not a description of what is implemented.
   Nothing here exists in the code yet. The implementation follows once the
   maintainer has agreed to the design and answered the
   :ref:`open questions <development_manual/anonymised_tokens/open_questions>`.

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


Summary
=======

* A personal access token gets a new property, **anonymised**. An anonymised
  token is refused (403, code ``anonymised_token``) by *every* existing route.
  This is enforced in one place, ``contrib.api.auth.user_for_token``, which
  every bearer-token path already goes through. Routes have to opt in; they
  do not opt out.
* The only routes that accept such a token live under a new prefix,
  ``/api/anon/``. They are built for this purpose: a catalogue of
  non-personal entities, statistics tables with fixed dimensions, and bulk
  membership changes by filter. **No response contains a record about a single
  person.** That includes pseudonymous records, so person IDs, pseudonymous or
  not, are never returned.
* Statistics are protected by a minimum cell size *k* (5 by default, never
  below 3), secondary suppression, coarse dimensions only (age bands, years
  or quarters, groups, categories), and a fixed set of dimensions per table
  instead of free filters.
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
* Facts that are public anyway, such as group names, training times and
  public posts on the section's website.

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

**Disclosure control for aggregates (enforced by policy and tests).** Counts
are only published for cells with at least *k* persons. Dimensions are coarse
and come from a fixed list. Tables are suppressed consistently, so that a
suppressed cell cannot be recovered from the margins of the same table. This
is the standard approach of official statistics. It makes re-identification
impractical, but it is not a mathematical guarantee against every possible
combination of queries (see
:ref:`development_manual/anonymised_tokens/residual`). Only differential
privacy would give such a guarantee. Whether that is worth its cost is an
open question.


Token and scope model
=====================

Data model
----------

``logindata.PersonalAccessToken`` gets one new field:

.. code-block:: python

   anonymised = models.BooleanField(_("anonymised"), default=False)

This field is the source of truth. The access token's ``scope`` string also
gets ``anon`` (``"anon read"`` or ``"anon read write"``), so the property is
visible wherever the toolkit shows scopes. But the check reads the personal
token row, which ``user_for_token`` already loads with ``select_related``.
Tokens issued to OAuth applications have no such row and are never
anonymised. They keep working as they do now. ``anon`` is **not** added to
``OAUTH2_PROVIDER["SCOPES"]``, so no OAuth client can request it through
``/o/authorize/``. Whether third-party applications should get anonymised
tokens through OAuth later is an open question.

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
needs the same permissions it would need from the frontend
(``members.may_change_member_group`` and ``change_obj_member`` for every
affected member). If any affected member is outside the user's rights, the
whole write is refused, and the refusal does not say which member caused it.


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
   attached **only** to the new router mounted at ``/api/anon/``. It accepts
   both anonymised and full tokens, so the frontend can show the same
   statistics. The anonymisation rules apply to every caller of these
   routes, whatever kind of token they use.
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
the ``/api/anon/`` router, and its response schema has to pass the
classification test before it can be added.


The allowlist
=============

Allowed: the ``/api/anon/`` router
----------------------------------

.. list-table::
   :widths: 35 65
   :header-rows: 1

   * - Operation
     - Justification
   * - ``GET /api/anon/whoami``
     - The token's name, *k*, whether it may write, and the dimensions on
       offer. It does **not** include the username or the member.
   * - ``GET /api/anon/catalogue``
     - Non-personal entities the user may list, with their real IDs: groups
       (name, year range, weekday, times, and number of members and leaders
       only if ≥ *k*), activity categories, training categories, and
       excursions (ID, start month, duration in days, groups, tour type,
       approach, difficulty, activities), plus the static choice
       vocabularies. It never includes leaders' names, contact email
       addresses, registration passwords, excursion names, places or
       descriptions.
   * - ``GET /api/anon/stats/members``
     - A table of member counts on a reference date, over at most three
       dimensions: group, age band, gender, membership year, active, and
       status (member / waiting list).
   * - ``GET /api/anon/stats/participation``
     - Excursion participation over time: participant-days, participations
       and distinct participants per month, quarter or year. Dimensions:
       group, activity, tour type, difficulty, age band, gender, and role
       (participant / youth leader).
   * - ``GET /api/anon/stats/klettertreff``
     - Klettertreff attendance per group and period.
   * - ``GET /api/anon/stats/trainings``
     - Trainings per category, year and outcome (participated / passed).
   * - ``GET /api/anon/stats/waiting-list``
     - Waiting-list length and waiting time in bands per year of application
       and age band.
   * - ``POST /api/anon/members/membership``
     - A bulk add or remove of group membership by filter (see
       :ref:`below <development_manual/anonymised_tokens/writes>`). Only
       with a token that is not read-only.

The static choice vocabularies (``GET /api/members/enums``,
``/api/members/activities/enums``) contain no personal data. They are not
opened on their original paths. Instead, ``/api/anon/catalogue`` includes
them, so the exception lives in one router.

Denied: everything else
-----------------------

The following is listed so the reasoning can be reviewed. The mechanism does
not need it, because whatever is not on the ``/api/anon/`` router is refused.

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
  open questions).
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
       limits; see open questions)
   * - gender
     - quasi
     - dimension. Small categories are protected by *k* (see the open
       question on merging "diverse")
   * - join date, leave date, created, application date
     - quasi
     - year, or quarter for time series
   * - group membership, youth leader role
     - quasi
     - dimension (group ID from the catalogue)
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
     - dropped (free text or rare; see open questions)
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
   * - group name, year range, weekday, times, ``show_website…`` flags
     - safe
     - as is (public on the website)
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
* **The reference date is coarse.** The member table's reference date and the
  bounds of a participation time series must fall on the end of a quarter or
  month. Otherwise counts on two consecutive days would reveal who joined,
  left or had a birthday on a given day.
* **Error messages must not echo data.** The ``/api/anon/`` router gets its
  own exception handlers. A 404 or 422 names the parameter, never a value
  from the database.


.. _development_manual/anonymised_tokens/sdc:

Statistical disclosure control
==============================

Minimum cell size
-----------------

* ``API_ANON_MIN_CELL_SIZE`` (*k*) defaults to 5. Values below 3 are refused
  at startup by a system check (as in ``logindata.checks``).
* A cell that counts between 1 and *k* − 1 *persons* is published as
  ``{"count": null, "suppressed": true}``. The threshold applies to distinct
  persons, not events. A table of "participations per month" suppresses a
  cell to which fewer than *k* distinct persons contribute, even if it has
  more participations.
* Zero cells are published as 0 (see the open question on homogeneity).
* Sums and averages (participant-days, waiting time) are only published for
  cells that pass the threshold. Averages are rounded to whole days, and no
  minimum or maximum is ever published. An extreme value belongs to a single
  person.

Secondary suppression
---------------------

Each table comes with its margins: totals per dimension value and a grand
total. If exactly one cell in a row, column or other margin is suppressed,
it could be recovered by subtracting the others from the margin. So the next
smallest non-zero cell in that margin is suppressed as well. This is repeated
until no margin has exactly one suppressed cell. Margins themselves follow
the same rules.

Fixed dimensions instead of free filters
----------------------------------------

The agent chooses *which* table to get (at most three dimensions from the
endpoint's list), but it cannot write arbitrary filters. "Members in J1 born
in March 2011 whose name starts with K" cannot even be expressed. This keeps
the number of tables small, so they can be reasoned about.

Rate limits
-----------

The ``/api/anon/`` router gets its own, stricter throttle per token,
``API_ANON_THROTTLE_RATE`` (default ``120/hour``). This limits how fast a
manipulated agent can probe.

.. _development_manual/anonymised_tokens/residual:

Residual risk: combining queries
--------------------------------

*k* and suppression protect each table on its own. An agent can still
combine tables it fetched separately (for example ``group × age band`` and
``group × gender``) or the same table at different reference dates. In rare
cases this narrows a cell below *k*. Fixed dimensions, coarse reference dates
and secondary suppression make this hard, but not impossible. Three ways to
close the gap further, in increasing cost:

1. **Rounding.** Publish every count rounded to a multiple of 5 (or apply
   ONS-style cell-key perturbation). Differences between tables then carry an
   uncertainty of several persons. This is cheap, but it makes small groups'
   numbers less useful.
2. **Precomputed tables.** Compute a fixed set of tables per reference date
   once, with linked suppression across all of them, and serve only those.
3. **Differential privacy.** Use a per-token privacy budget, with each answer
   drawing down the budget and adding calibrated noise. This is the only
   approach with a formal guarantee, but it costs accuracy and needs careful
   implementation.

The proposal for v1 is *k* plus secondary suppression plus fixed dimensions.
Rounding is optional, behind a setting, and the maintainer decides whether to
enable it by default.


.. _development_manual/anonymised_tokens/writes:

Writes by filter
================

``POST /api/anon/members/membership``:

.. code-block:: json

   {
     "operation": "add",
     "group_id": 12,
     "filter": {"groups": [3, 4], "age_bands": ["14-15", "16-17"], "active": true},
     "dry_run": true
   }

* ``filter`` uses the same vocabulary as the statistics dimensions: groups,
  age bands, gender, status, ``active``, membership year, and training
  category with outcome. Within a key, values are OR-ed. Different keys are
  AND-ed. Negation is not supported.
* The matched set is computed over the members the user may list and change.
  If any matched member is outside ``change_obj_member``, the write is
  refused as a whole.
* If the number of members matched **and** the number actually changed (for
  ``add``: matched minus those already in the group) are both at least *k*,
  the change is applied in a single transaction and the answer is
  ``{"status": "applied", "matched": 37, "changed": 12}``. Otherwise nothing
  changes and the answer is ``{"status": "refused", "reason": "too_few"}``.
  This tells the agent only that a cell has fewer than *k* members, which the
  statistics say anyway.
* ``dry_run`` reports the same answer without changing anything, so the agent
  can check what a write would do.
* The response never lists members, not even pseudonymously.
* The target group must already exist. Anonymised tokens cannot create or
  edit groups. If they could, an agent could build ever-finer partitions of
  the data and count them through the group dimension.
* Changing membership must not cause anything the agent could observe outside
  Kompass. In particular, it must not send email to the members concerned.
  The implementation has to check the signals on ``Member.group`` and the
  mailing lists derived from groups (see open questions).
* The audit log records the exact member IDs that were added or removed, so
  a write can be undone from the frontend.

Combining writes with statistics is the strongest version of the
combination attack. An agent could move a small, carefully filtered set into
a group of its own and then count that group. The rule that "changed ≥ *k*"
and the ban on creating groups address this. Whether one token should be
able to both read statistics and write at all is an open question.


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
     - the operation, as in the router (``GET /api/anon/stats/members``)
   * - ``parameters``
     - JSON: dimensions, filter, reference date, ``dry_run``
   * - ``status``
     - HTTP status, and ``applied`` or ``refused`` for writes
   * - ``cells``, ``suppressed``
     - the number of cells published and suppressed (statistics)
   * - ``affected``
     - JSON list of member IDs changed by a write (server side only)

* Rows are written by the ``AnonymisedBearer`` path (one per request,
  including refused ones) and by the write endpoint (``affected``).
* Every request reaches the log, including those refused with
  ``anonymised_token`` on other routes. A rejected attempt by an agent to
  reach a detail view is worth seeing.
* Superusers see all entries, and token owners see the entries for their own
  tokens. This is shown in the frontend next to the token list.
* Rows older than ``API_ANON_AUDIT_RETENTION_DAYS`` (default 365) are deleted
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
  ``/api/anon/`` answers 403 with code ``anonymised_token``. Routes with
  ``auth=None`` are the exception, as they are open to everyone anyway.
* Assert that the set of operations whose auth callbacks include an
  ``AnonymisedBearer`` equals ``ANON_ALLOWED``, a hand-written set in the
  test. Adding a route to the anonymised router therefore needs a deliberate
  change to the test, like ``PUBLIC`` there.
* ``/o/userinfo/`` and ``/o/introspect/`` give an anonymised token nothing.

3. Schema walk
--------------

Every property of every response schema reachable from ``ANON_ALLOWED`` must
carry ``json_schema_extra={"x-anon": ...}`` with one of these values:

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

* every property has a valid ``x-anon``
* every ``entity:`` reference names a ``safe`` field
* no ``string`` property without an ``enum`` appears, except ``entity:``
  fields classified ``safe`` (group and category names)
* no ``format: binary``, ``format: email`` or ``uri`` appears
* ``additionalProperties`` is ``false`` or typed with an ``x-anon`` value,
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
  and age band, and one group has exactly *k* − 1 members.
* For every operation in ``ANON_ALLOWED``, the test calls it with every
  allowed combination of dimensions (the combinations are few by
  construction), with error-producing parameters, and with ``dry_run`` writes.
* Each JSON response body, including error responses, is walked
  recursively. The test asserts that no canary substring appears, that no
  person primary key appears as a value, that no birth date appears in ISO
  or German format, and that nothing matches an email address, IBAN
  (``schwifty``) or phone-number pattern.
* Each response is also checked against the disclosure control invariants:
  every published person count is 0 or ≥ *k*, and no margin has exactly one
  suppressed cell.

5. Disclosure control property tests
------------------------------------

The suppression code is a pure function from a cell table to a published
table. Property-based tests (``hypothesis``, a new test dependency) generate
random tables and check three things: the invariants above, that suppression
never publishes a smaller cell than it hides, and that no suppressed cell can
be derived exactly from the published cells and margins.

6. Write tests
--------------

* Below *k* matched or *k* changed, nothing changes and the answer says
  ``refused``.
* A member outside the user's change rights refuses the whole write.
* A read-only anonymised token gets 403.
* No email is sent (``mail.outbox`` is empty, and no Celery task is queued).
* The audit row lists exactly the changed members.

All of these run in the normal suite and count towards the backend's 100 %
coverage requirement.


Migration and rollout
=====================

The work is split into pull requests that are each safe on their own:

1. **Token model and gate.** Add ``PersonalAccessToken.anonymised``
   (``default=False``, so existing tokens stay full tokens and nothing
   changes for them), ``AnonymisedAccessLog``, the ``allow_anonymised`` check
   in ``user_for_token``, ``AnonymisedBearer``, an ``/api/anon/`` router with
   only ``whoami``, the field registry and its test, and the gate test. At
   this point an anonymised token can do nothing but ``whoami``.
2. **Disclosure control layer, catalogue, member statistics,** and the schema
   walk and canary tests.
3. **Participation, Klettertreff, training and waiting-list statistics.**
4. **Bulk membership writes,** after the open question on combining writes
   with statistics is decided.
5. **Frontend.** An "anonymised (for AI assistants)" option when creating a
   token, explained in the dialog, a badge in the token list, the audit log
   view, and a user manual section in German.

Settings (``settings/components/api.py``): ``API_ANON_MIN_CELL_SIZE`` (5),
``API_ANON_THROTTLE_RATE`` (``120/hour``), ``API_ANON_ROUND_TO`` (1, which
means no rounding), and ``API_ANON_AUDIT_RETENTION_DAYS`` (365). A system
check refuses *k* < 3.

``frontend/openapi.json`` is regenerated in each step. The new routes are
tagged ``anon``.


.. _development_manual/anonymised_tokens/open_questions:

Open questions for the maintainer
=================================

1. **Strength of the guarantee.** Is *k*-anonymity with secondary suppression
   (plus optional rounding) enough? Or is a formal guarantee wanted, meaning
   differential privacy with a per-token budget? The latter costs accuracy
   and implementation effort.
2. **k.** Is 5 the right default? Should it be configurable per section, or
   fixed?
3. **Statistics and writes on one token.** Should a single token be allowed
   both to read statistics and to write by filter? Separating them, so that a
   token is either "anonymised statistics" or "anonymised bulk actions",
   removes the strongest combination attack.
4. **Which bulk actions?** Is group membership (add and remove) enough for
   v1? Are others wanted, such as marking an excursion's participants or
   requesting an echo? Requesting an echo sends mail, so it would need its
   own reasoning.
5. **Side effects of membership changes.** Does adding a member to a group
   notify anyone, for example through mailing lists derived from groups?
   Should anonymised writes be allowed to trigger that?
6. **Age bands.** Are the proposed bands right, or should they follow the
   groups' year ranges or the LJP/SJR reporting bands?
7. **Gender "diverse".** Should it be merged with "unknown" in the gender
   dimension? A section with one diverse member would otherwise always have
   that cell suppressed, and through secondary suppression another cell too.
8. **Zero cells.** Publishing 0 can reveal attributes ("everyone in J1 aged
   14–15 is male"). This is harmless for the v1 dimensions, but it would not
   be for sensitive attributes. Should zero cells be published?
9. **Sensitive attributes as dimensions.** Are any statistics on swimming
   ability, climbing badges, photo consent or allergies (as a yes/no
   attribute) wanted? This proposal excludes them completely.
10. **Excursion names and places.** They are free text but often harmless
    ("Skitour Kleinwalsertal"). Should they be in the catalogue? Some name
    private hosts or families.
11. **Finance and equipment aggregates.** Are costs per excursion or year,
    or inventory and loan counts, wanted in a later step?
12. **OAuth applications.** Should a registered third-party application be
    able to obtain anonymised tokens through ``/o/authorize/`` (which would
    mean registering ``anon`` as a scope)? Or should anonymised tokens stay
    personal access tokens only?
13. **Audit log retention and visibility.** Are 365 days and visibility
    to superusers and owners right? Should owners be notified, for example by
    a weekly summary?
14. **Legal basis.** The statistics count data the section stores. Using
    genuinely anonymous data falls outside the GDPR, but the anonymisation
    itself is processing. Does the section want this design reviewed by its
    data protection officer before rollout?
