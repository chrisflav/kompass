.. _development_manual/audit:

===========
Audit trail
===========

Kompass keeps one audit trail (*Protokoll*) for the whole application: who changed, read or did
what, when, and from where. It lives in the ``audit`` app, in a single append-only table
(``audit_auditentry``). Nothing in Kompass changes or deletes an entry; only the nightly retention
task removes entries, by age.

What is recorded
================

Every entry has a *kind*, an *action*, the object it is about (``app_label.model_name`` and its
id), the acting account (or ``task:<name>``, ``command:<name>``, ``system``), how it came in
(``session``, ``oauth:<client id>``, ``token:<id>`` for a personal access token), the client's IP
address (the real one behind ``[django] num_proxies`` proxies, as for the rate limits), its user
agent, the endpoint, and a *request id* that the entries of one request (or one task run, or one
command run) share. Every response carries it as ``X-Request-ID``.

Changes (``write``)
    Every create, update and delete of every model, whatever made it: the API, the remaining
    Django views and the admin, Celery tasks, management commands, signal handlers. An update
    stores the fields that changed, with their old and new value; a create stores the values the
    row was created with; a delete stores what the object was called. Changes to a many-to-many
    relation store the ids added or removed. ``QuerySet.update()`` is recorded once, with the
    values and the number of rows, not per row (that would cost a query).

    Secrets are never stored, only that they changed (``***``): passwords, keys, tokens, hashes
    and IBANs (``AUDIT_REDACTED_FIELDS`` and ``AUDIT_REDACTED_SUFFIXES`` in
    ``settings/components/audit.py``). Files are stored by name, binary data by its size, and
    text longer than 500 characters is cut short.

    Not recorded are the trail itself, sessions, content types, permissions, the admin's own log,
    the Celery beat schedule, OAuth access and refresh tokens, grants and ID tokens (created at
    every sign-in; the events below record sign-ins and personal tokens), and the delivery log of
    the mail forwarding (``mailer.DeliveryAttempt``, a log of its own). A change of
    ``last_login`` alone is not recorded either, as the sign-in event says the same.

Reads (``read``)
    Every successful ``GET`` of the API (``audit/reads.py``): a route answering one object records
    a ``read`` of it; a route answering a list records a ``list`` with the ids of the rows it
    returned, read off the rows the answer was built from (no query, nothing per row but taking
    its id), and the query string (the filter). A list of more than ``[audit] max_list_ids``
    (1000) rows records its count instead of the ids. Anything else (a figure, a summary)
    records a ``read`` of the route, with the object its path names (``/members/{member_id}``
    reads that member). A route answering a file (a document, a PDF, an Excel export) records the
    event ``export.downloaded`` with the file name. A protected uploaded file served under
    ``/media/`` (a registration form, a receipt, a certificate, an attachment) records a
    ``media`` read with the object it belongs to. The public website's routes
    (``/api/startpage/public/``) are not recorded: they answer every visitor alike. Downloads
    from the Django admin are not recorded either; it is about to be removed.

Events (``event``)
    Things that happen beyond a plain change, each recorded where it happens. The registry is
    ``audit/events.py``:

    - members: ``member.echo_requested``, ``member.echo_answered``, ``member.echo_failed`` (an
      expired or locked key, a wrong password), ``member.registration_submitted``,
      ``member.email_confirmed``, ``member.confirmed`` (``forced`` when the alternative address was
      not confirmed), ``member.unconfirmed``, ``member.demoted_to_waiter``,
      ``member.unsubscribed``, ``member.password_reset_requested``, ``member.account_invited``
    - waiting list: ``waiter.registered``, ``waiter.wait_confirmation_requested``,
      ``waiter.wait_confirmed``, ``waiter.unregistered``, ``invitation.sent``,
      ``invitation.accepted``, ``invitation.rejected``
    - accounts: ``auth.login``, ``auth.logout``, ``auth.login_failed`` (password, second factor or
      passkey), ``auth.password_reset_done``, ``auth.two_factor_added``,
      ``auth.two_factor_removed``, ``auth.two_factor_reset``, ``auth.token_created``,
      ``auth.token_revoked``, ``auth.groups_changed`` and ``auth.permissions_changed`` (an
      account's groups or permissions, or a group's permissions)
    - mail: ``message.sent``, ``delivery.suspended`` (by bounces or by hand),
      ``delivery.reactivated``
    - finance: ``statement.submitted``, ``statement.approved`` (a signature),
      ``statement.confirmed`` (paid out), ``statement.rejected``, ``statement.unconfirmed``
    - documents: ``export.downloaded``

    Code records one with ``audit.event("member.echo_requested", obj=member)``; ``actor``
    defaults to the request's user (or the task or command). A name that is not in the registry
    is an error, so add new events there, and to this list.

How it is written
=================

Entries are collected in memory while a request runs and written with **one bulk insert** once
it is answered (``audit.middleware.AuditMiddleware``), so a request costs one ``INSERT`` however
many rows it touched or read, and a request that recorded nothing costs none. The insert runs
when the response is closed, which the WSGI server does after sending it: the client does not
wait for it. A Celery task run and a
management command run are scopes of their own (a long command writes every 1000 entries).
Outside any scope, in a shell, an entry is written at once.

A change is only collected once the transaction it was made in commits
(``transaction.on_commit``): a change that was rolled back leaves no entry. An event follows its
transaction the same way, except failed attempts (a failed sign-in, a wrong echo password), which
are kept even when the request fails. The insert happens outside the request's transaction; if
it fails, the failure is logged and the response goes out regardless.

A diff needs the values a row was loaded with: ``post_init`` keeps a shallow copy of each
instance's ``__dict__``, connected only for audited models. That is a dictionary copy per loaded
row and no query. A queue (Celery) was not chosen: it would cost a broker round trip per request
instead of a local insert, and lose entries whenever the broker is down.

The table and its size
======================

The table has indexes for the questions asked of it: an object's history (``model``,
``object_id``, ``timestamp``), what an account did (``actor``, ``timestamp``), a time range
(``timestamp``), entries of one kind or action over time (for the retention task and filters),
and the entries of one request (``request_id``).

The retention task (``audit.tasks.prune_audit_log``, every night at 4:15, created by the
migration ``audit.0002_schedule_prune``) deletes, in batches of 5000 rows:

.. code-block:: toml

    [audit]
    # Every entry is kept this many days; 0 keeps them for good.
    retention_days = 365
    # Reads (lists, downloads, files) only this many, as they are the most and the most personal.
    read_retention_days = 90
    # More models or apps to leave out, e.g. "equipment.reservation".
    excluded_models = []
    # More field names to store as *** only.
    redacted_fields = []

A large installation can partition the table by month on ``timestamp`` (on MySQL/MariaDB the
partitioning column has to be part of the primary key, so the key becomes ``(id, timestamp)``;
on PostgreSQL declarative partitioning works on the table as it is) and drop whole partitions
instead of deleting rows. Kompass does not do this itself: at a club's size the indexed deletes
are enough.

Reading the trail
=================

The API is read-only (``audit/api.py``): ``GET /api/audit/entries`` (filters ``model``,
``object_id``, ``actor``, ``action``, ``kind``, ``request_id``, ``since``, ``until``; newest
first, ``offset``/``limit`` with a ``more`` flag rather than a count, which would scan the
table) and ``GET /api/audit/actions`` (the labels). The SPA shows them on the *Protokoll* page.

``GET /api/audit/history/{model}/{object_id}`` is an object's *Verlauf*, a tab on the pages of
members (registrations included), excursions, statements and messages. Who may see it is decided
in ``audit/permissions.py`` alone, so that the coming permission model can map it:

- auditors (superusers and ``audit.view_auditentry``) see the whole trail and every history,
  reads, addresses and clients included;
- whoever may change the object (the same guard as its edit endpoint; for statements also whoever
  may process or manage it at its current stage, for messages also once sent) sees its changes
  and events, but not who read it, nor the IP address, user agent and client of an entry. They
  could see the object's current data anyway, and the changes are what they are responsible for;
  who looked at a record is the auditors' business.

The Django admin's own history (``django_admin_log``) is imported by the migration
``audit.0003_import_admin_log``, as ``write`` entries with the client ``admin`` and the admin's
message, so an object's history reaches back before the trail and survives the admin's removal.

Privacy
=======

The trail holds personal data itself: who looked at whom, and old values of changed fields. Keep
the retention periods as short as your section's rules allow, and name the trail in the record of
processing activities. Access is a permission of its own, ``audit.view_auditentry``, which no
default group has: give it to the few people who audit, or leave it to superusers.
