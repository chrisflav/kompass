.. _development_manual/startpage_design:

########################################
Start page redesign (proposal)
########################################

.. note::

   This is a **design proposal** (taxis #695, from user feedback #16), not a
   description of how Kompass works today. Nothing here is implemented. File
   references are to ``main`` at ``a6763a63`` (3.0.0). The decisions it needs
   are collected in :ref:`startpage_design/questions`.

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
  which is ordered by ``-date`` over *every* excursion the user may list. For an
  office account that is the whole section, and for everyone it is the
  furthest-future trips, not the user's own next ones.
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
     - Excursion row (only if among the three shown) or the list, then
       *Mail an Teilnehmende* (``/mailer/messages/new?excursion=``).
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
     - Upcoming excursions the user leads (``end >= today``, ascending), each
       with date, place, participant count and a *Nachricht* row action
       (``/mailer/messages/new?excursion=<id>``).
     - ``create_excursion`` **or** at least one own upcoming excursion.
   * - Meine Gruppen
     - none (actions are per group)
     - Each led group with weekday/time and two row actions: *Klettertreff*
       (``/kompass/klettertreff?new=1&group=<id>``) and *Nachricht*
       (``/mailer/messages/new?group=<id>``). Year-of-birth info is dropped.
     - The user leads at least one group.
   * - Abrechnungen
     - *Neue Abrechnung* → ``/kompass/finance/statements/new``
     - The user's open statements (status *In Vorbereitung*, created by them
       or for an excursion they lead), with title, excursion and total; then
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

Every action is rendered only when the matching capability from ``GET
/api/members/me`` is true (``create_excursion``, ``create_message``,
``create_klettertreff``, ``create_statement``, ``view_klettertreff``) or, for
per-object actions, when the object's ``permissions`` allow it. A section
without any action and without items is not rendered at all. There are no
disabled buttons and no buttons that end in a 403. Office and finance staff
who lead nothing see only what applies to them (typically Abrechnungen,
Material and the links), and the old "latest of everything" lists do not
come back for them.

Empty states
------------

An empty state appears only when the section has a primary action, so it is
never a dead end:

- Meine Aktivität: "Keine anstehenden Ausfahrten." under *Neue Ausfahrt*.
- Meine Gruppen: hidden (no empty state; a leader without groups has nothing to act on).
- Abrechnungen: "Keine offenen Abrechnungen." under *Neue Abrechnung*.
- Material: the search field is always there; counts that are 0 are left out,
  and with all three at 0 it reads "Du hast kein Material ausgeliehen."
- Loading uses the existing ``ListPanel`` skeleton text; an error in one
  section does not hide the others.

Wireframes
----------

Desktop (≥ 820 px): two columns. The left column is for activities, the right
one for money and material.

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
   | Murmels  Do 16–18   [Klettertreff]| Mein Material →                   |
   |                     [Nachricht]   |                                   |
   +-----------------------------------+-----------------------------------+
   | LINKS  [◉ DAV] [◉ Hütten] [◉ Wetter] …                               |
   +-----------------------------------------------------------------------+

Mobile (< 820 px): one column in the order of the table above; the hero
shrinks to the greeting, the primary action spans the full width under each
section title, and row actions wrap under the row text.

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
   | ABRECHNUNGEN                |
   | [     + Neue Abrechnung    ]|
   | Frankenjura März   84 €     |
   +-----------------------------+
   | MATERIAL                    |
   | [Material suchen…      ][→] |
   | 3 ausgeliehen               |
   +-----------------------------+
   | LINKS (aufklappen ▾)        |
   +-----------------------------+

Data: existing and needed endpoints
-----------------------------------

Usable as they are:

- ``GET /api/members/me``: capabilities, ``member_id``, permissions.
- ``GET /api/members/groups``: led groups (client-side ``leiters`` filter, as today).
- ``GET /api/material/mine``: ``held``, ``held_sizes``, ``reservations``, ``to_decide``.
- ``GET /api/startpage/links``.

Needed on the API:

- ``GET /api/members/excursions``: add ``mine`` (the user is among the
  ``jugendleiter``) and ``upcoming`` (``end >= today``, ordered ascending)
  query parameters. ``ExcursionBrief`` carries no leaders, so this cannot be
  filtered on the client, and listing every excursion for office accounts
  only to keep five of them is wasteful.
- ``GET /api/finance/statements``: add ``mine`` (created by the user or for an
  excursion they lead) and ``status`` query parameters. ``StatementBrief``
  already has ``created_by`` and ``status``, so a client-side filter would
  work as an interim, but the list computes every total and is the heaviest
  call on the page for finance staff.

Needed in the SPA only (no API change):

- ``/kompass/excursions?new=1`` opens the create modal (as ``?members=``
  already does).
- ``/kompass/klettertreff?new=1&group=<id>`` opens the create modal with the
  group preset.
- ``/mailer/messages/new?group=<id>`` presets ``to_groups``.
- ``/kompass/material?q=<text>`` seeds the catalogue search.

A combined ``GET /api/startpage/dashboard`` endpoint is not proposed: the
sections load independently and each fails on its own.


.. _startpage_design/questions:

3. Open questions
=================

1. **Which excursions count as "mine"?** Only those where the user is a
   *Jugendleiter*, or also those of groups they lead? *Default:* both,
   with a group's excursions only if the user is a leader of that group.
2. **Where does the generic "Nachricht senden" live?** *Default:* keep it in
   the hero for messages that are not about one excursion or group. The
   per-row actions cover the common cases.
3. **Should the Klettertreff action create the entry for today directly**
   (one click, then edit attendees) instead of opening the modal? *Default:*
   open the modal with group and today's date preset, because location and
   topic are usually entered right away.
4. **Do office and finance staff get a "Zu prüfen" section** (submitted
   statements, pending registrations)? *Default:* not in this iteration.
   Keep the page leader-centred and propose it separately.
5. **Should the links stay on the start page?** *Default:* yes, as a
   collapsed single row below the work sections. Sections can fill the grid
   without them.
