.. _development_manual/startpage_design:

########################################
Start page redesign
########################################

.. note::

   Designed for taxis #695 (user feedback #16) and implemented as described
   here; the answers to its open questions are under
   :ref:`startpage_design/decisions`. "Current state" describes the start page
   before the change, on ``main`` at ``a6763a63`` (3.0.0).

Goal: a typical youth leader reaches their everyday tasks from ``/kompass/``
directly, instead of through lists and the navigation menu.

1. Current state
================

The start page is ``frontend/src/pages/Dashboard.tsx`` (the ``index`` route in
``frontend/src/kompassRoutes.tsx``; it is not under ``features/``). It shows:

- **Hero**: greeting, section name, a *Nachricht senden* button (only with the
  ``create_message`` capability), a *Dokumentation* link and today's date.
- **Meine Gruppen**: up to three groups the user leads (``GET
  /api/members/groups``, filtered client-side by ``leiters``), each with its
  time and the year-of-birth range (``age_info``). Link to all groups.
- **Neueste Ausfahrten**: the first three of ``GET /api/members/excursions``,
  ordered by ``-date`` over *every* excursion the user may list (for office
  accounts the whole section): the furthest-future trips, not the user's own.
- **Neueste Abrechnungen**: the first three of ``GET /api/finance/statements``
  (ordered by ``-submitted_date``, all visible statements), with status and total.
- **Nützliche Links**: the ``GET /api/startpage/links`` grid.

There is no material section. Clicks from the start page to the form of each
everyday task, for a leader with the usual permissions:

.. list-table::
   :header-rows: 1
   :widths: 30 10 60

   * - Task
     - Clicks
     - Path today
   * - New excursion
     - 2
     - *Alle Ausfahrten →*, *Neue Ausfahrt* (modal). No direct URL.
   * - New message to an excursion
     - 2–4
     - Excursion row (if among the three) or the list, then *Mail an
       Teilnehmende* (``/kompass/mailer/messages/new?excursion=``).
   * - New message to a group
     - 1 + picker
     - *Nachricht senden*, then choose the group by hand; there is no
       ``?group=`` preset.
   * - New Klettertreff
     - 3 + picker
     - Menu *Aktivitäten* › *Klettertreffs*, *Neuer Klettertreff*, choose the
       group by hand (``KlettertreffCreateForm`` has no preset).
   * - New statement
     - 2
     - *Alle Abrechnungen →*, *Neue Abrechnung* (``/finance/statements/new``).
   * - Material
     - 2
     - Menu *Material* › *Materialbrowser* / *Mein Material*.


2. Proposal
===========

Four sections, in this order, followed by the links. Each has **one primary
action** in its header and a short list of the user's own items below it.

.. list-table::
   :header-rows: 1
   :widths: 16 22 36 26

   * - Section
     - Primary action
     - Items (max. 5, then "Alle …")
     - Shown when
   * - Meine Aktivität
     - *Neue Ausfahrt* → ``/kompass/excursions?new=1``
     - Upcoming excursions the user leads (``mine``, see below; ascending),
       each with date, place, participant count and a *Nachricht* row action
       (``/kompass/mailer/messages/new?excursion=<id>``).
     - ``create_excursion`` **or** at least one own upcoming excursion.
   * - Meine Gruppen
     - none (actions are per group)
     - Each led group with weekday/time and two row actions: *Klettertreff*
       (``/kompass/klettertreff?new=1&group=<id>``) and *Nachricht*
       (``/kompass/mailer/messages/new?group=<id>``). Year-of-birth info is dropped.
     - The user leads at least one group.
   * - Abrechnungen
     - *Neue Abrechnung* → ``/kompass/finance/statements/new``
     - The user's open statements (status *In Vorbereitung*, created by them
       or for an excursion they are a youth leader of), with title and total; then
       submitted ones awaiting completion, greyed.
     - ``create_statement`` **or** at least one own open statement.
   * - Material
     - Search field → ``/kompass/material?q=<text>``
     - Counts from *Mein Material*: held parts, open reservations, requests to
       decide (only if > 0), each linking to ``/kompass/material/mine``. With
       ``equipment.manage_lending``: an *Ausgabe* link.
     - The account is linked to a member (``has_member``).
   * - Links
     - –
     - Today's link grid, collapsed to one row of icons.
     - At least one visible link.

Row actions are small ghost buttons at the end of the row; the row itself
still links to the detail page. On touch screens the two group actions are
icon + label, never icon-only.

Permissions: never a disabled button
------------------------------------

An action is rendered only when **all** its capabilities from ``GET
/api/members/me`` are true, so no button is disabled or ends in a 403:

.. list-table::
   :header-rows: 1
   :widths: 40 60

   * - Action
     - Required capability (or permission)
   * - *Neue Ausfahrt*
     - ``create_excursion``
   * - *Klettertreff* (group row)
     - ``view_klettertreff`` (the list it opens) **and** ``create_klettertreff``
   * - *Nachricht* (excursion / group row), *Nachricht senden*
     - ``create_message``; ``send_messages`` decides whether sending is possible
   * - *Neue Abrechnung*
     - ``create_statement``
   * - *Ausgabe* (Material)
     - ``equipment.manage_lending``

A section without any action and without items is not rendered, so office and
finance staff who lead nothing typically see Abrechnungen, Material and links.

Empty states
------------

An empty state appears only under a primary action, so it is never a dead end:

- Meine Aktivität: "Keine anstehenden Ausfahrten." under *Neue Ausfahrt*.
- Meine Gruppen: hidden (no empty state). When the groups fail to load, whether
  the user leads one is unknown, so the section shows its error instead.
- Abrechnungen: "Keine offenen Abrechnungen." under *Neue Abrechnung*.
- Material: zero counts are left out; all zero reads "Du hast kein Material
  ausgeliehen." The search field is always there.
- While loading, a section's ``ListPanel`` reads "Lädt…"; errors ("Konnte nicht
  geladen werden.") stay within their section.

Wireframes
----------

Desktop (≥ 820 px): activities left, money and material right.

.. code-block:: text

   +-----------------------------------------------------------------------+
   | (K) Willkommen, Alex            Kompass · JDAV …   [Nachricht senden] |
   |                                                  Dokumentation ↗      |
   +-----------------------------------+-----------------------------------+
   | MEINE AKTIVITÄT  [+ Neue Ausfahrt]| ABRECHNUNGEN  [+ Neue Abrechnung] |
   | Sa 14.03. Frankenjura  12 TN  [✉] | Frankenjura März   in Vorb. 84 €  |
   | Fr 03.04. Ostertour     8 TN  [✉] | Hallenmiete Feb    eingereicht    |
   | Alle Ausfahrten →                 | Alle Abrechnungen →               |
   +-----------------------------------+-----------------------------------+
   | MEINE GRUPPEN                     | MATERIAL                          |
   | Gämsen   Di 17–19   [Klettertreff]| [ Material suchen…          ][→]  |
   |                     [Nachricht]   | 3 ausgeliehen · 1 Reservierung    |
   |                                   | Mein Material →                   |
   +-----------------------------------+-----------------------------------+
   | LINKS  [◉ DAV] [◉ Hütten] [◉ Wetter] …                               |
   +-----------------------------------------------------------------------+

Mobile (< 820 px): one column in table order; the hero shrinks to the
greeting, primary actions span the full width, row actions wrap.

.. code-block:: text

   +-----------------------------+
   | Willkommen, Alex [Nachricht]|
   +-----------------------------+
   | MEINE AKTIVITÄT             |
   | [      + Neue Ausfahrt     ]|
   | Sa 14.03. Frankenjura       |
   |   12 TN          [✉ Nachr.] |
   | Alle Ausfahrten →           |
   +-----------------------------+
   | MEINE GRUPPEN               |
   | Gämsen · Di 17–19           |
   | [Klettertreff] [Nachricht]  |
   +-----------------------------+
   | ABRECHNUNGEN, MATERIAL, …   |
   +-----------------------------+

Data: existing and needed endpoints
-----------------------------------

Usable as they are:

- ``GET /api/members/me``: capabilities, ``member_id``, permissions.
- ``GET /api/members/groups``: led groups (client-side ``leiters`` filter, as today).
- ``GET /api/material/mine``: ``held``, ``held_sizes``, ``reservations``, ``to_decide``.
- ``GET /api/startpage/links``.

Needed on the API:

- ``GET /api/members/excursions``: add ``mine`` and ``upcoming`` query
  parameters. ``mine`` keeps the excursions where the user is among the
  ``jugendleiter`` (decision 1); excursions of groups they lead count only if
  they lead the excursion too. ``upcoming`` keeps those that end today or later
  (or start then), ordered ascending. ``ExcursionBrief`` gains
  ``participant_count`` (without the leaders). The brief carries no leaders,
  so the client cannot filter, and listing every excursion to keep five is wasteful.
- ``GET /api/finance/statements``: add ``mine`` (created by the user or for an
  excursion they are a youth leader of) and ``status`` query parameters. The
  start page asks for status 0 (*In Vorbereitung*) and 1 (*Eingereicht*). ``StatementBrief``
  has ``created_by`` and ``status``, but the list computes every total and
  is the heaviest call on the page for finance staff.

Needed in the SPA only (no API change):

- ``/kompass/excursions?new=1`` opens the create modal (like ``?members=``).
- ``/kompass/klettertreff?new=1&group=<id>``: create modal, group preset.
- ``/kompass/mailer/messages/new?group=<id>`` presets ``to_groups``.
- ``/kompass/material?q=<text>`` seeds the catalogue search.

The ``mine``, ``upcoming`` and ``status`` filters only **narrow** the existing
``scope_queryset(...)`` result and never widen what a user may see; "for an
excursion they lead" adds no statement outside that scope. A combined
``GET /api/startpage/dashboard`` endpoint is not proposed: the sections load
and fail independently.

.. _startpage_design/decisions:

3. Decisions
============

Christian's answers to the proposal's open questions:

1. **"Mine" are only the excursions the user leads** as a *Jugendleiter*, not
   also those of groups they lead (the proposal's default was both).
2. **The generic "Nachricht senden" stays in the hero**, for messages not about
   one excursion or group.
3. **The Klettertreff action opens the modal** with the group and today's date
   preset; it does not create the entry in one click.
4. **No "Zu prüfen" section** for office or finance staff in this iteration.
5. **The links stay**, as a collapsed single row below the work sections;
   *Alle Links* opens the full tiles with their descriptions.
