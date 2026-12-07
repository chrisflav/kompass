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
  3) **and** by cell-key perturbation, which is on by default and cannot be
  switched off. No count the agent can see or derive is exact, so differencing
  two answers never yields an exact count below *k*. Cells that would disclose
  an outcome for a whole group (for example "all participants failed") are
  suppressed.
* Bulk writes by filter report **no counts at all**, and their answer
  depends only on the request, on the owner's configured rights and on
  tables the agent can already read, never on today's members. A filter is
  a union of cells that are published with at least *k* in the latest
  ``members`` table, rights are checked per group rather than per member,
  and a valid request is always ``accepted``. Groups that carry mail
  forwards or rights (including the youth leader group) are never targets.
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

* every published count of persons is either 0 (a true zero), suppressed, or
  a perturbed value ≥ *k* whose deviation from the truth the agent cannot
  know (see :ref:`development_manual/anonymised_tokens/sdc`);
* the perturbation is a deterministic function of *which* persons are in a
  cell, so asking the same question again gives the same answer and cannot be
  averaged away;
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
gets ``anonymised`` (``"anonymised read"`` or ``"anonymised read write"``), so the property is
visible wherever the toolkit shows scopes. But the check reads the personal
token row, which ``user_for_token`` already loads with ``select_related``.
Tokens issued to OAuth applications have no such row and are never
anonymised. They keep working as they do now. ``anonymised`` is **not** added to
``OAUTH2_PROVIDER["SCOPES"]``, so no OAuth client can request it through
``/o/authorize/``. Whether third-party applications should get anonymised
tokens through OAuth later is one of the decisions at the end.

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
construction, not refused after the fact.

Statistics computed over the user's rights are a different population for
different users. Two users' agents could difference their answers, but that
needs two accounts acting together, which is out of scope like the owner
themselves. One user's tokens all see the same population, and the
perturbation keys do not depend on the token, so creating a second token
gains nothing.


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
   attached **only** to the new router mounted at ``/api/anonymised/``. It accepts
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
       structural exclusions of the write endpoint. The catalogue contains no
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
not need it, because whatever is not on the ``/api/anonymised/`` router is refused.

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
     - group × age band × gender; counts of members
     - stock on a reference date
   * - ``member-status``
     - status (active / inactive) × age band; counts of members
     - stock on a reference date
   * - ``member-flows``
     - flow (joined / left) × age band; counts of persons
     - per completed year
   * - ``participation``
     - group × role (participant / youth leader); participations, distinct
       participants, participant-days
     - per completed quarter
   * - ``participation-activities``
     - activity × age band; distinct participants
     - per completed year
   * - ``klettertreff``
     - group; attendances, distinct attendees
     - per completed quarter
   * - ``trainings``
     - training category × outcome (passed / not passed); distinct persons
     - per completed year
   * - ``waiting-list``
     - year of application × waiting time band (still waiting, under 1 year,
       1–2 years, over 2 years)
     - stock on a reference date

Gender appears in one table only, and no table has more than three
dimensions. Two choices keep the bulk writes from opening routes between
tables:

* The ``members`` and ``member-status`` tables count members only, and the
  same members. A row total of ``member-status`` (one age band) is the same
  quantity as an age-band margin of ``members``, so the status breakdown
  cannot be recovered by subtracting one table from the other. Waiting-list
  applicants appear only in ``waiting-list``. (An earlier draft had them as
  a third status. Then "members aged 10–11" subtracted from "all aged
  10–11" gave the waiting list of that age, which defeats the homogeneity
  rule below.)
* The group in ``participation`` and ``klettertreff`` is the group of the
  *event* (``Freizeit.groups``, ``Klettertreff.group``), not the current
  groups of the persons. Moving members into a group with a write therefore
  changes only the ``members`` table, and only its group dimension.

Adding a table, or a dimension to a table, is a design change that needs the maintainer's review, and the property test below has to pass
for the extended set.

**Reference dates are fixed and bounded.** Stock tables exist for 31 December
of each of the last ``API_ANONYMISED_HISTORY_YEARS`` years (default 10) and for
the end of the last completed quarter. Flow and time-series tables exist for
completed years and quarters in the same range. There is no "year to date"
and no free date. Data from the current, unfinished quarter is never
published, which also means that the effect of a write cannot be seen in any
table before the quarter has ended.

The tables are computed on request over the persons the user may list, so a
user's rights still bound them. Computing them on request rather than
freezing them is safe because of the perturbation below: when a past table
changes (because a member was deleted or a birth date corrected), the
affected cells get fresh noise rather than an exact difference.

Minimum cell size
-----------------

* ``API_ANONYMISED_MIN_CELL_SIZE`` (*k*) defaults to 5. Values below 3 are
  refused at startup by a system check (as in ``logindata.checks``).
* A cell that counts between 1 and *k* − 1 *persons* is published as
  ``{"count": null, "suppressed": true}``. The threshold applies to distinct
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
* The *cell key* of a cell is the sum of the disclosure keys of the distinct
  persons in it, modulo 2³². It depends on *which* persons are in the cell,
  not on who asks, when, or with which token.
* A cell with *n* ≥ *k* persons is published as *n* + *e*, where *e* is an
  integer between −*D* and +*D*, looked up from the cell key in a fixed
  perturbation table (below). *n* + *e* never drops below *k*. *D* is
  ``API_ANONYMISED_PERTURBATION`` (default 2). A system check refuses
  *D* < 1, so it cannot be switched off.
* Zero cells stay 0, and cells of 1 to *k* − 1 are suppressed, as above.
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

Why this meets the guarantee:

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
* For the same reason, secondary suppression is not needed. A suppressed
  cell can only be estimated from margins with the noise of all the cells
  involved.
* Writes add no observations of their own: their answers depend only on the
  request, the owner's configured rights and the published tables (see
  :ref:`development_manual/anonymised_tokens/writes`). What a write changes
  shows up only as new, perturbed tables in later quarters.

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
of the other categories is an estimate of A's passes. When the margin is
published as 0, which is exact, it says outright that nobody in A passed.
So **whenever any row of a table is homogeneity-suppressed, all of that
table's outcome margins are suppressed too.** The row totals and the grand
total stay. The same holds for every other published value that sums an
outcome over several rows, in whichever table it appears. With the tables
above there is none, because ``member-status`` row totals equal ``members``
age margins (see above) and no outcome dimension appears in more than
one table.

Zero cells of population dimensions (group, age band, gender, period) are
published as 0. "No 14–15-year-olds in J1" says nothing about a person that
is not already known to anyone who knows that person's group and age.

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

Rate limits are a backstop, not part of the guarantee. The guarantee comes
from the perturbation and holds however many queries are made.

.. _development_manual/anonymised_tokens/residual:

Residual risk
-------------

Stated plainly, what remains with this design:

1. **Probabilistic inference.** The guarantee is that no count below *k* can
   be determined *exactly*. An agent can still form estimates. If the same
   quantity can be computed along several routes (for example the members of
   a group from the ``members`` table summed over age bands, and summed over
   genders), each route has independent noise, and averaging them narrows
   the estimate. The fixed set of tables limits the number of routes to a
   handful per quantity.

   Writes add routes over time. An agent can move published cells into an
   accumulator group Y, wait for the quarter to end, and read Y's cells in
   the next ``members`` table. If Y already held a known (perturbed) number
   of, say, diverse 14–15-year-olds, Y's new cell minus that number is
   another noisy reading of how many diverse 14–15-year-olds the moved cells
   contain, a cell that may be suppressed in their source group. A new
   reading needs a *different* set of persons in Y (the same set gives the
   same cell key and the same noise), so the agent gets at most one new
   reading per writable group and quarter. Over years that adds up, which is
   why the property test measures it rather than assuming it away.

   **How the test measures it.** The test builds the linear system that
   relates the published values to the true counts: each published value is
   a sum of true cell counts plus its own noise, whose distribution is known
   from the perturbation table. Every identity counts as a route: a margin
   and its cells, a ``member-status`` row total and the matching ``members``
   margin, the same table at two reference dates for persons who did not
   change, and, for writes, one simulated attacker strategy that moves cells
   between all writable groups of the test population in every quarter of
   ``API_ANONYMISED_HISTORY_YEARS`` years (the maximum number of distinct
   compositions, so the most readings). For every true count below *k* the
   test then computes the attacker's best estimate (generalised least
   squares over all routes, weighted by the noise variances) and, by exact
   enumeration over the noise, the posterior probability of the most likely
   true value under a uniform prior. It reports the narrowest interval and
   the highest posterior for every table set. It **fails** if any count
   below *k* has a posterior of 1 (an exact count, which the construction
   rules out) or a posterior above 0.9 (``MAX_POSTERIOR``, a constant of
   the test). Adding a table, a dimension or a writable dimension therefore
   fails the suite if it opens too many routes.
2. **The suppression pattern.** That a cell is suppressed tells the agent it
   holds between 1 and *k* − 1 persons. This is the accepted cost of any
   threshold.
3. **Group disclosure.** Aggregates of *k* or more still say something about
   everyone in them ("most of J2 attend in winter"). That is the purpose of
   statistics. The homogeneity rule removes the cases where the statement is
   certain for every member of the group.
4. **Knowledge the agent brings along.** If the operator tells the agent
   "Anna is the only diverse member of J1", the tables do not add to that,
   since gender is suppressed or perturbed in small cells. But the owner of
   the token can always hand the agent personal data themselves. That is out
   of scope (see the threat model).
5. **Bugs.** The tests below exist so that a future change cannot quietly
   break the rules above.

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
       *D* = 2, homogeneity rule (this section).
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
     - High: an LP solver (new dependency), frozen per-user releases (each
       user's rights give a different population), and a conflict with
       deletion under GDPR (a frozen release still counts a deleted member;
       recomputing it breaks the audit).
     - Low: a key per person, a lookup table, a pure function. No state
       besides the keys.
     - High: budget accounting per user, careful implementation (floating
       point attacks on naive Laplace sampling), and explaining a budget
       to users.

**Recommendation: B for v1.** It is the only option that gives the
"no exact small count" guarantee without frozen releases or a privacy
budget, and its cost for the agent is a known, small inaccuracy. If the
maintainer wants a formal guarantee, C can replace the perturbation function
later without changing the routes, the tables or the tests of the hard
guarantee.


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
  the write changes. A cell names one value for *every* dimension (group,
  age band, gender), or leaves a dimension out to mean all its values, in
  which case it is one of the table's margins. There are no free filters, no
  negation and no other dimensions. Cells of ``member-status`` (active or
  inactive) are not accepted in v1: moving a status cell into a group would
  cross status with gender (and with group) in the next ``members`` table, a
  combination the fixed tables deliberately do not offer.
* **Every selected cell must be published, non-suppressed, in the latest
  table.** The request names the reference date of the latest ``members``
  table (the end of the last completed quarter). Each cell, as computed for
  this user, must be published there as a count of at least *k*. A cell that
  is suppressed, published as 0, or from another reference date is rejected
  with 422 (``cell_not_published``). The agent can see this from the table
  it has already read, so the rejection adds nothing. The members the write
  acts on are those in the cells *today* (among the persons the user may
  list), but nothing about them is reported.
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
  known in advance.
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
    by, other accounts.

  Such groups are marked ``writable: false`` in the catalogue, and a write
  to them is answered 403 (``group_not_writable``), like a group outside the
  user's rights. Removing members from them is excluded for the same
  reasons.
* **No refusal based on today's data.** A request that passes the checks
  above is answered ``202 {"status": "accepted"}``, with no other field,
  whether it changes many members, a few or none. The change itself is made
  afterwards by a Celery task, so the response time does not depend on the
  number of rows either. A write that changes fewer than *k* members is
  applied like any other: its effect cannot be observed before the next
  quarter's tables, and there only with perturbation. (The alternative of
  holding such writes for the owner's approval in the frontend, while the
  agent gets the same ``accepted``, is one of the decisions at the end.)
* **Waiting-list applicants cannot be added to groups.** They are
  ``MemberWaitingList`` rows, not members; the ``members`` table does not
  count them, so no cell can select them. Inviting them to a group stays a
  frontend action.
* **No dry run.** The agent plans with the tables.
* **Rate limited per user** (``API_ANONYMISED_WRITE_RATE``, default
  ``20/day``), counting every request, including those answered 4xx.
* The target group must already exist. Anonymised tokens cannot create or
  edit groups.
* Changing membership must not cause anything the agent could observe outside
  Kompass. In particular, it must not send email to the members concerned.
  The structural exclusions above cover the mail addresses derived from
  groups; the implementation has to check the remaining signals on
  ``Member.group`` (see the decisions below).
* The audit log records the exact member IDs that were added or removed, so
  a write can be undone from the frontend.

What the write reveals, then: nothing. Every possible answer (422, 403,
``accepted``) is a function of the request, of the latest published table
and of the owner's configured rights. In particular, two populations that
differ in one person give the same answers to every sequence of write
requests, as long as their published tables agree. The effect of a write
shows only in the tables of the next completed quarter, with perturbation,
so "move a set into a group and count the group" yields no exact count
either. How much repeated moves narrow *estimates* is residual risk 1, and
the property test measures it. For the same reason, one token may both read
statistics and write in this design. Whether to separate them anyway is
left to the maintainer.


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
* For writes, the endpoint creates the request's row itself, before it
  queues the Celery task, and the middleware completes that row instead of
  adding one. The task fills ``affected`` and the write's outcome on it, in the same transaction as the membership
  change. If the change rolls back, ``affected`` stays empty and the outcome
  is ``failed``. The agent never sees either.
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

Every property of every response schema reachable from ``ANONYMISED_ALLOWED`` must
carry ``json_schema_extra={"x-anonymised": ...}`` with one of these values:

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
  every published person count is 0, suppressed or ≥ *k*, and no outcome
  row is published with fewer than two outcome categories of at least *k*.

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
  suppressed cells or into a group whose cell is published as 0;
* **the multi-call threshold attack fails.** The test plays the attack from
  :ref:`development_manual/anonymised_tokens/writes` against *P* and
  *P* + *x*: pick a group Y with a cell published as 0, add four suppressed
  cells, then add known cells together with an unknown one, up to the daily
  write budget and repeated over several days. Every answer in the sequence
  must be the same in both worlds, and the tables of the following quarters
  must pass the no-exact-count check above;
* the residual-risk measurement described in
  :ref:`development_manual/anonymised_tokens/residual` (risk 1), including
  the routes that writes create by accumulating cells in a group over
  several quarters. It reports the narrowest interval and the highest
  posterior on any count below *k*, and fails on an exact count or a
  posterior above ``MAX_POSTERIOR``.

6. Write tests
--------------

* A valid write that changes many, few (fewer than *k*) or no members gets
  the same response (status code, headers that depend on the request,
  body). The change is applied by the Celery task in each case.
* A cell that is suppressed, published as 0, or taken from another
  reference date than the latest is rejected with 422
  (``cell_not_published``), as are cells of any table other than
  ``members``; the request schema has no ``dry_run``.
* Rights are checked per group: a user who may change some but not all
  members of a named group gets 403 (``group_not_writable``) whether or not
  the cells currently contain a member outside the user's rights, and the
  answer does not change when such a member joins or leaves the cell.
* The youth leader group, forward-target and allowed-sender groups of an
  ``EmailAddress``, groups with a granting ``PermissionGroup`` and groups
  named in any permission's ``*_groups`` are ``writable: false`` in the
  catalogue and answered 403 for ``add`` and ``remove``, even for a
  superuser.
* No cell can select a waiting-list applicant.
* Every write request, including 4xx answers, counts against the per-user
  write budget, which is shared by all of the user's tokens.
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
   changes for them), ``AnonymisedAccessLog`` and its middleware, the
   ``allow_anonymised`` check in ``user_for_token``, ``AnonymisedBearer``, an
   ``/api/anonymised/`` router with only ``whoami``, the field registry and
   its test, and the gate test. At this point an anonymised token can do
   nothing but ``whoami``.
2. **Disclosure control layer** (disclosure keys with a data migration that
   fills them for existing rows, perturbation, suppression, homogeneity
   rule) with its property tests, the **catalogue**, the ``members`` and
   ``member-status`` tables, and the schema walk and canary tests.
3. **The remaining tables** (flows, participation, Klettertreff, trainings,
   waiting list).
4. **Bulk membership writes.**
5. **Frontend.** An "anonymised (for AI assistants)" option when creating a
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
   * - ``API_ANONYMISED_HISTORY_YEARS``
     - 10
     - how far back reference dates go
   * - ``API_ANONYMISED_THROTTLE_RATE``
     - ``120/hour``
     - per user, all of the user's anonymised tokens together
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

1. **Guarantee: option B** (fixed tables, cell-key perturbation with
   *D* = 2 always on, *k* = 5, homogeneity rule), rather than A (linked
   suppression, exact counts) or C (differential privacy). See
   :ref:`development_manual/anonymised_tokens/options`. Is ±2 inaccuracy on
   every count acceptable, including the upward bias of up to 0.8 on cells
   just above *k* that the perturbation table needs so that no published
   value is exact? And is 0.9 the right bound for the residual-risk test
   (the highest posterior an attacker may reach on any count below *k*)?
2. **The table list** in :ref:`development_manual/anonymised_tokens/tables`:
   are these the statistics wanted? Are the age bands (under 10, 10–11,
   12–13, 14–15, 16–17, 18–26, 27 and over) right, or should they follow
   the LJP/SJR reporting bands? Waiting-list applicants now appear only in
   ``waiting-list`` (by application year and waiting time, not by age), so
   that ``member-status`` and ``members`` count the same people. Is a
   waiting list by age band wanted later?
3. **Reference dates:** year ends of the last 10 years plus the last
   completed quarter, nothing from the current quarter.
4. **Writes:** group membership only, by cells of the ``members`` table
   that are published with at least *k* in the latest table; no counts, no
   dry run, 20 per user and day; rights checked per group from the
   configured permissions, so a user needs change rights over *whole*
   groups to write. Filtering by ``member-status`` (active / inactive) and
   by training outcome ("everyone who passed course X") is left out of v1,
   because it would cross those dimensions with group and gender. Should
   either come later, and should one token be able to read tables and write
   at all (this design allows it)?
5. **Writes below k:** a valid write is always answered ``accepted`` and
   applied, even when it changes fewer than *k* members or none. The
   alternative is to hold such writes for the owner's approval in the
   frontend, with the same ``accepted`` answer to the agent. That adds a
   human check on small, targeted changes, at the cost of a pending-changes
   view. Which one?
6. **Groups that are never write targets:** the youth leader group, forward
   targets and allowed senders of mail addresses, groups whose
   ``PermissionGroup`` grants rights, and groups named in any permission.
   Anonymised writes must not send mail. Are there further side effects of
   ``Member.group`` (signals, mailing lists outside ``EmailAddress``,
   unsent messages addressed to a group) that should exclude a group too?
   Waiting-list applicants cannot be added to groups by an anonymised token
   at all.
7. **Gender "diverse":** merge with "unknown" in the gender dimension? A
   section with few diverse members would otherwise always see that cell
   suppressed.
8. **Internal group names** are hidden ("Gruppe <ID>") unless
   ``show_website`` is set. Is that too strict, for example for internal
   groups the agent is meant to fill?
9. **Refused-probe limit:** revoke a token after 50 refusals on other routes
   in a day, and notify its owner?
10. **Left out of v1, confirm:** sensitive attributes as dimensions
    (swimming, climbing badges, photo consent, allergies), excursion names
    and places, finance and equipment aggregates, and anonymised tokens for
    OAuth applications (no ``anonymised`` OAuth scope).
11. **Audit log:** 365 days, visible to superusers and to the token's owner.
    Should owners get a weekly summary?
12. **Data protection officer:** the tables are meant to be anonymous data
    outside the GDPR, but computing them is processing of personal data.
    Should the section's data protection officer review the design before
    rollout?
