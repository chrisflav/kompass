.. _development_manual/performance:

===========
Performance
===========

Two management commands measure how the API behaves on a section of realistic size. Both are
for development databases only: they refuse to run unless ``debug`` is on, which a deployment
never is.

Seeding a section of realistic size
-----------------------------------

.. code-block:: bash

    cd jdav_web
    python manage.py migrate
    python manage.py seed_benchmark --scale 1 --today 2026-12-08

On an empty database this creates, at ``--scale 1``, 1500 members with emergency contacts in
40 groups (100 of them youth leaders, two leading each group), 60 registrations, 200 people on the waiting list,
300 excursions over two years with 15–40 people on each list, a statement with bills for each of
them (submitted and paid out where the excursion is older than two months), 5000 messages,
800 pieces of material with reservations and loans, 300 posts, trainings, Klettertreffs, note
lists, feedback and dates. Everything is made through the models, so the finance figures come
from the section's rules like real ones. ``--scale`` multiplies the sizes, ``--seed`` picks
another random layout, and the same arguments always give the same data.

It also creates the three accounts the benchmark signs in as, all with the password ``bench``:

``bench-admin``
    a superuser.
``bench-office``
    the office: every permission of the members, finance, mailer, material, startpage, feedback
    and dates apps, through the auth group *Geschäftsstelle*.
``bench-leader``
    a youth leader who leads two groups, may list every member and see and change the members of
    their groups, and may open excursions, record trainings and write messages.

The code is in ``jdav_web/test_data/benchmark/seed.py``.

Benchmarking the API
--------------------

.. code-block:: bash

    python manage.py benchmark_api --runs 5 --json before.json --markdown before.md
    # change something, then
    python manage.py benchmark_api --runs 5 --compare before.json --markdown after.md

The command calls every ``GET`` route of the API's OpenAPI schema (the schema the frontend's
client is generated from) and the mutations the frontend makes most often (editing an excursion,
a member and a statement, adding a bill, writing a message), as each of the three accounts.
Per route and account it records the number of database queries, the median and 95th percentile
time over ``--runs`` calls after one warm-up call, the size of the response and its status.
Mutations run in a transaction that is rolled back, so the database stays as it was. Left out are
the public secret-key flows, the generated documents (pdflatex) and the sign-in routes.

``--route`` and ``--role`` narrow the run down, ``--top`` shortens the table. The requests go
through Django's test client in the same process: there is no web server or network in the
measurement, only the application and its database. Use the same database engine as production
(MariaDB/MySQL) for numbers that mean something; SQLite answers the same queries much faster and
hides what a missing index costs. On a shared machine the times vary by a factor of two between
runs, so compare query counts first.

Results (December 2026)
-----------------------

Measured on MariaDB 10.11 with ``--scale 1`` and 5–7 runs, before and after the fixes of the
pull request that added these commands. Times in milliseconds (median).

.. list-table::
   :header-rows: 1

   * - Route (office account)
     - Queries before
     - Queries after
     - ms before
     - ms after
   * - ``PATCH /api/finance/statements/{id}``
     - 2934
     - 67
     - 7566
     - 288
   * - ``GET /api/finance/statements/{id}/overview``
     - 1312
     - 16
     - 3186
     - 62
   * - ``POST /api/finance/bills``
     - 298
     - 48
     - 678
     - 118
   * - ``GET /api/finance/rulesets/{id}/dry-run``
     - 289
     - 39
     - 768
     - 96
   * - ``GET /api/finance/statements/{id}/form``
     - 151
     - 26
     - 363
     - 113
   * - ``GET /api/finance/statements/{id}/preflight``
     - 148
     - 23
     - 329
     - 160
   * - ``PATCH /api/members/excursions/{id}``
     - 95
     - 20
     - 168
     - 45
   * - ``GET /api/startpage/public/aktuelles`` (also ``berichte``)
     - 202
     - 3
     - 330
     - 21
   * - ``GET /api/members/registrations``
     - 64
     - 5
     - 110
     - 31
   * - ``GET /api/members/note-lists/{id}``
     - 35
     - 5
     - 68
     - 18

The cause of most of it: every read of an excursion's participant list (the rules read it several
times per evaluation) loaded each participant's member with a query of its own, and the list
itself was looked up without an index on ``(content_type, object_id)``. Saving a statement
evaluated its rules a few times; an API response evaluated them once per money figure. Seeding the
section took 18 minutes for the statements alone before the fixes and 8.5 minutes after (with the test suite running beside it).

What is still slow (all lists without paging, which is by design so far):

.. list-table::
   :header-rows: 1

   * - Route
     - Queries
     - ms
     - Size
   * - ``GET /api/mailer/messages`` (without ``since``)
     - 4–6
     - ~1000
     - 590 KiB
   * - ``GET /api/finance/statements``
     - 8–10
     - 700–1000
     - 110 KiB
   * - ``GET /api/members/``
     - 3–6
     - 500–700
     - 430 KiB
   * - ``GET /api/finance/transactions``
     - 2–4
     - ~240
     - 470 KiB
   * - ``GET /api/finance/bills``
     - 2–4
     - ~120
     - 300 KiB

The audit trail
---------------

The audit trail (see :ref:`development_manual/audit`) records every API read. Measured on
MariaDB 10.11 with ``--scale 1``, ``benchmark_api --runs 5 --no-mutations``, the default audit
settings (``read_buffer_size = 100``, ``read_buffer_seconds = 10``) and the same seeded data for
every run (seeded on main, copied with ``mariadb-dump``). Main and the branch with read recording
ran twice each, alternately. Medians over the routes in each row, in milliseconds; the ratio is the
median of each route's ratio to the mean of the two main runs.

.. list-table::
   :header-rows: 1

   * - GET routes answering 200 (by main's p50)
     - Routes
     - Main p50 / p95 (two runs)
     - With the trail p50 / p95 (two runs)
     - Ratio p50
   * - all recorded
     - 273
     - 15.8 / 28.6, 15.8 / 24.2
     - 16.1 / 23.9, 17.3 / 25.5
     - −0.8 %, +0.4 %
   * - under 5 ms
     - 13
     - 2.6 / 4.7, 2.0 / 3.6
     - 3.1 / 4.9, 2.3 / 3.5
     - +26.5 %, +8.3 %
   * - 5–15 ms
     - 114
     - 10.1 / 16.4, 9.9 / 13.4
     - 10.2 / 13.6, 10.7 / 14.3
     - −2.1 %, +1.4 %
   * - 15–50 ms
     - 94
     - 24.8 / 36.3, 23.7 / 34.8
     - 22.0 / 32.8, 23.3 / 31.8
     - −5.5 %, −0.5 %
   * - 50–200 ms
     - 42
     - 76.1 / 119.9, 74.7 / 109.8
     - 72.5 / 101.0, 72.9 / 104.6
     - +5.9 %, −2.2 %
   * - 200 ms and more
     - 10
     - 619.5 / 1039.5, 603.8 / 948.5
     - 644.1 / 1012.6, 634.7 / 997.2
     - +6.7 %, +5.6 %
   * - public website (not recorded)
     - 33
     - 0.9 / 1.5, 1.0 / 1.3
     - 1.0 / 1.3, 1.0 / 1.4
     - +5.9 %, +11.1 %

The two main runs differ by 3.2 % (median route); the public website, which records nothing,
moves by up to 11 %. A read costs no query of its own: in the first run with the trail every
route ran as many queries as on main, in the second three routes ran one more, the call that
filled the buffer.

What a recorded read costs, measured in process rather than end to end (the end-to-end numbers
above are noisier than the effect):

- about 0.2 ms of CPU per request, whatever the route: building the entry and completing it with
  actor, client, address and path (about 0.1 ms), and its share of the buffer's insert, one
  ``bulk_create`` of 100 entries plus its commit (5–7.5 ms, so 0.05–0.1 ms per read; most of it is
  Django preparing 13 fields per row). That share is paid by the request that fills the buffer,
  or by the timer thread;
- about 0.35 µs per row of a list, to take its id;
- about 1 µs per model instance loaded, for the copy ``post_init`` keeps to tell which fields a
  save changed (the write trail). The transaction list loads about 5900 instances: 6 ms of 230.

So the trail adds under 4 % from 5 ms up, where it is below the noise, and about 0.2 ms to the
few routes that answer in 2–3 ms. A raw multi-row ``INSERT`` instead of ``bulk_create`` would
save part of the insert's share, at the price of a write path of its own; it was not done.

The frontend
------------

``npm run build`` in ``frontend/`` prints the size of every chunk. As of this writing (gzip in
brackets): the entry chunk with React, the router, react-query and the public site 325 kB
(100 kB), the workspace (everything under ``/kompass``, one chunk) 445 kB (107 kB), the Markdown
renderer 335 kB (103 kB) and KaTeX 274 kB (83 kB) plus its stylesheet and fonts, which only a text
with a ``$`` in it loads. To see what a chunk is made of, build with ``--sourcemap`` and feed the
maps to a source-map explorer.
