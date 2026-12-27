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
    Django views, Celery tasks, management commands, signal handlers. **Only the
    names of the fields that changed are stored, never a value**, old or new: an update stores
    ``{"fields": ["email", "phone_number"]}``, a create or a delete stores no fields at all. An
    object is named by its model and id only, never by what ``str()`` of it says (a member's
    name, an address, a token's or a second factor's name, a registration password); the
    interface looks up a current name for objects that still exist. So the trail answers *who changed which fields of
    which object, and when*, and holds no personal data, health data or secrets of its own; the
    record itself shows the current values. Changes to a many-to-many relation store the field
    and the ids added or removed (references to other rows, not values).

    An entry names the concrete model (``auth.user``, ``finance.statement``,
    ``members.member``), also when the change was made through a proxy (``LoginDatum``,
    ``StatementSubmitted``, ``MemberUnconfirmedProxy`` …), so that an object's history is one;
    the proxy is kept as ``proxy`` in the details.

    ``QuerySet.update()`` selects the primary keys of the rows it is about to change first (one
    query per call, never one per row) and records an update of the changed fields for each, so
    such a change appears in each object's history too. That includes the ``SET_NULL`` updates
    of a delete. Above 10 000 rows, it is recorded once, with the fields and the number of rows.
    ``bulk_update`` and ``bulk_create`` are recorded per object.

    Not recorded are the trail itself, sessions, content types, permissions, the Celery beat schedule, OAuth access and refresh tokens, grants and ID tokens (created at
    every sign-in; the events below record sign-ins, OAuth tokens and personal tokens), and the
    delivery log of the mail forwarding (``mailer.DeliveryAttempt``, a log of its own). A change
    of ``last_login`` alone is not recorded either, as the sign-in event says the same, nor one of
    the counters of a second factor (``last_counter``, ``sign_count``, ``last_used``).

Reads (``read``)
    Every successful ``GET`` of the API (``audit/reads.py``): a route answering one object records
    a ``read`` of it; a route answering a list records a ``list`` with the ids of the rows it
    returned, read off the rows the answer was built from (no query, nothing per row but taking
    its id), and the *names* of its filters (``{"filters": ["group", "search"]}``, never what was
    searched for: a search can be a name). Only the query parameters the route declares are kept
    (at most 20 names, 50 characters each); any other key a client sends is left out. Rows that name a member (participants, attendees,
    youth leaders, emergency contacts: a ``member`` or ``member_id``) record the *member* ids, as
    the members are whom the list was about (``via`` names the row model). A list of more than
    ``[audit] max_list_ids`` (1000) rows records its count instead of the ids, and so does a list
    whose rows name nobody known. Anything else (a figure, a summary) records a ``read`` of the
    route, with the object its path names (``/members/{member_id}`` reads that member).

    A response that is a file (``Content-Disposition: attachment`` or ``inline``: a document, a
    PDF, an Excel export) records the event ``export.downloaded`` with the kind of document, the name of the route's
    function (``{"document": "excursion_crisis_intervention_list"}``), never the file name, which
    can hold a member's name; this **whatever the HTTP method**: most documents are made by a
    ``POST``. A protected uploaded file served under ``/media/`` (a registration form, a receipt,
    a certificate, an attachment) records a ``media`` read of the object it belongs to (model and
    id), without the file's path, which is ``***`` in the entry's endpoint too. The
    public website's routes (``/api/startpage/public/``) are not recorded: they answer every
    visitor alike.

    Secrets in a path or query string (parameters called ``key``, ``…_key``, ``token``,
    ``secret``, ``password`` or ``code``, such as the key of an echo or confirmation link) are
    stored as ``***``, for reads and writes alike.

Refusals (``access.denied``)
    A request refused with 403 for a route about one object (its path names it, as above) records
    the security event ``access.denied``: someone tried to see or change what they may not. A 404
    is not recorded: it says nothing about anybody's data, the routes answer it for objects the
    caller may not even know of, and recording it would mostly fill the trail with typos and
    crawlers.

Events (``event``)
    Things that happen beyond a plain change, each recorded where it happens. The registry is
    ``audit/events.py``:

    - members: ``member.echo_requested``, ``member.echo_answered``, ``member.echo_failed`` (an
      expired or locked key, a wrong password), ``member.registration_submitted``,
      ``member.email_confirmed``, ``member.confirmed`` (``forced`` when the alternative address was
      not confirmed), ``member.unconfirmed``, ``member.demoted_to_waiter``,
      ``member.unsubscribed``, ``member.password_reset_requested``, ``member.account_invited``,
      ``member.dav_confirmation_requested`` (a new DAV membership number was listed in the
      office's daily digest), ``member.dav_membership_confirmed`` (by the office's link or on the
      member's page), ``member.dav_membership_unconfirmed`` (taken back on the member's page)
    - waiting list: ``waiter.registered``, ``waiter.wait_confirmation_requested``,
      ``waiter.wait_confirmed``, ``waiter.unregistered``, ``invitation.sent``,
      ``invitation.accepted``, ``invitation.rejected``
    - excursions: ``excursion.registered``, ``excursion.registration_declined``,
      ``excursion.registration_withdrawn`` (a member answered an invitation by its link; the
      member's id, never the answer), ``excursion.invitations_sent`` (a leader invited members
      or resent one invitation; how many, and for a resend the member's id)
    - accounts: ``auth.login``, ``auth.logout``, ``auth.login_failed`` (password, second factor or
      passkey; a failed password sign-in does not keep the user name tried, which may be an
      e-mail address or a password typed into the wrong field, so it only says that a sign-in
      failed, from which address and client), ``auth.password_reset_done``, ``auth.password_changed`` (any change of an
      account's password, also by an administrator), ``auth.two_factor_added``,
      ``auth.two_factor_removed``, ``auth.two_factor_reset``, ``auth.token_created``,
      ``auth.token_revoked``, ``auth.oauth_authorized`` (an account authorised an OAuth
      application), ``auth.oauth_token_issued``, ``auth.groups_changed`` (also when made from the
      group's side, recorded on each account) and ``auth.permissions_changed`` (an account's
      permissions, or a group's)
    - mail: ``message.sent``, ``delivery.suspended`` (by bounces or by hand),
      ``delivery.reactivated``
    - notifications: ``notification.sent`` (one per dispatch of a rule: the rule, how many
      members it reached and how many it left out, no addresses)
    - finance: ``statement.submitted``, ``statement.approved`` (a signature),
      ``statement.confirmed`` (paid out), ``statement.rejected``, ``statement.unconfirmed``
    - documents: ``export.downloaded``
    - security: ``access.denied``

    Code records one with ``audit.event("member.echo_requested", obj=member)``; ``actor``
    defaults to the request's user (or the task or command). A name that is not in the registry
    is an error, so add new events there, and to this list. Event details hold ids, counts and
    reasons, never personal values (an event says *that* an address was confirmed, not which).

How it is written
=================

Entries are collected in memory while a request runs and written with **one bulk insert** once
it is answered (``audit.middleware.AuditMiddleware``), so a request costs one ``INSERT`` however
many rows it touched, and a request that recorded nothing costs none. The insert runs when the
response is closed, which the WSGI server does after sending it: the client does not wait for
it.

Reads, by far the most frequent entries, are not written by their request at all: each process
keeps them in memory and writes them with one insert once ``[audit] read_buffer_size`` (100) have
come together, once the oldest is ``[audit] read_buffer_seconds`` (10) old (checked whenever a
request ends, and by a timer thread every ``read_buffer_seconds``, so that a quiet worker does not
hold them; the timer logs any error and carries on, and the next read restarts it should it have
died), at the end of every Celery task (a worker child ends with ``os._exit``, which runs no
exit hooks), and when the process stops. So a ``GET`` costs no insert of its own. uWSGI runs with
``die-on-term`` and as PID 1 of its container, so ``docker stop``'s ``SIGTERM`` stops the workers
gracefully and their exit hooks write what is buffered; ``enable-threads`` lets the timer run. The
price is durability: the reads of a worker that is killed rather than stopped (``SIGKILL`` after
``docker stop``'s timeout, a crash, the OOM killer, uWSGI's ``harakiri``) are lost, at most one
buffer's worth (``read_buffer_size`` reads, or ``read_buffer_seconds``' worth); writes and events
are never buffered.
``read_buffer_size = 0`` writes each request's reads at its end instead. Handing reads to Celery
was not chosen: a broker round trip per request costs about what the insert did, and loses
entries whenever the broker is down. A Celery task run and a management command run are scopes of their own (a long command
writes every 1000 entries); the LMTP server (``run_lmtp``) records one scope per message, as
``command:run_lmtp``. A task queued from a request carries that request's user and request id in
a message header, and its entries are attributed to that user (client ``task:<name>``) and share
the request id. Outside any scope, in a shell, an entry is written at once.

A change is only collected once the transaction it was made in commits
(``transaction.on_commit``): a change that was rolled back leaves no entry. An event follows its
transaction the same way, except failed attempts (a failed sign-in, a wrong echo password), which
are kept even when the request fails. The insert happens outside the request's transaction; if
it fails, the failure is logged and the response goes out regardless.

Knowing which fields changed needs the values a row was loaded with: ``post_init`` keeps a
shallow copy of each instance's concrete field values in memory (never stored), connected only
for audited models. That is a small dictionary per loaded row and no query. ``refresh_from_db``
renews it, and ``save(update_fields=…)`` only marks the fields it saved as saved. A queue (Celery) was not chosen: it would cost a broker round trip per request
instead of a local insert, and lose entries whenever the broker is down.

The table and its size
======================

The table has indexes for the questions asked of it: an object's history (``model``,
``object_id``, ``timestamp``), what an account did (``actor``, ``timestamp``), a time range
(``timestamp``), entries of one kind or action over time (for the retention task and filters),
and the entries of one request (``request_id``).

The retention task (``audit.tasks.prune_audit_log``, every night at 4:15, created by the
migration ``audit.0001_initial``) deletes, in batches of 5000 rows, what is older than the
retention periods below. The history imported from the Django admin (client ``admin``, see
below) is never pruned: it is all there is of an object's history before the trail.

.. code-block:: toml

    [audit]
    # Every entry is kept this many days; 0 keeps them for good.
    retention_days = 365
    # Reads (lists, downloads, files) only this many, as they are the most and the most personal.
    read_retention_days = 90
    # Reads are written in batches of this many per process, or once the oldest
    # waited read_buffer_seconds; 0 writes them at the end of each request.
    read_buffer_size = 100
    read_buffer_seconds = 10
    # More models or apps to leave out, e.g. "equipment.reservation".
    excluded_models = []

A large installation can partition the table by month on ``timestamp`` (on MySQL/MariaDB the
partitioning column has to be part of the primary key, so the key becomes ``(id, timestamp)``;
on PostgreSQL declarative partitioning works on the table as it is) and drop whole partitions
instead of deleting rows. Kompass does not do this itself: at a club's size the indexed deletes
are enough.

Reading the trail
=================

The API is read-only (``audit/api.py``): ``GET /api/audit/entries`` (filters ``model``,
``object_id``, ``actor``, ``action``, ``kind``, ``request_id``, ``since``, ``until``; newest
first, ``limit`` with a ``more`` flag rather than a count, which would scan the table; the next
page is ``before_id`` the page's ``next_before_id``, the last entry the server looked at (a
*Verlauf* leaves out entries the viewer may not see, so a page can show fewer, or none, and
paging still moves on), keyset paging that stays one indexed query however far
back; ``offset`` works for the first ``MAX_OFFSET`` (1000) entries only, a deeper one is refused with 422) and ``GET /api/audit/actions`` (the labels). The SPA shows them on the *Protokoll* page.

``GET /api/audit/history/{model}/{object_id}`` is an object's *Verlauf*, a tab on the pages of
members (registrations included), excursions, statements and messages. Who may see it is decided
in ``audit/permissions.py`` alone, so that the coming permission model can map it:

- auditors (superusers and ``audit.view_auditentry``) see the whole trail and every history,
  reads, addresses and clients included;
- whoever may change the object (the same guard as its edit endpoint; for statements also whoever
  may process or manage it at its current stage, for messages also once sent) sees its changes
  and events, but not who read it, nor the IP address, user agent, client, path and request id
  of an entry. They could see the object's current data anyway, and the changes are what they are
  responsible for; who looked at a record is the auditors' business. Nor do they see the *names*
  of fields the object's API schema hides from them: ``contrib/api/field_permissions.py`` is the
  one table both use (a member's ``user`` needs ``members.may_set_auth_user``, its
  ``good_conduct_certificate_presented_date``, ``has_key`` and ``has_free_ticket_gym``
  ``members.may_change_organizationals``; an excursion's ``approved`` and
  ``approval_comments`` ``members.view_approval_excursion``; a transaction's ``code`` and
  ``iban`` ``finance.process_statementsubmitted``). An entry that changed only such fields is
  left out. Of an entry's details they get the known keys only (``HISTORY_KEYS``: ``fields``,
  ``relations``, ``inlines``, ``rows``, ``proxy``, ``field``, ``added``, ``removed``,
  ``reason``, ``count``); anything else stays with the auditors.

The detail objects carry a ``view_history`` flag (``permissions.view_history``), computed by
the endpoint's own ``may_view_history``; the SPA shows the *Verlauf* tab by it. An entry's
``field_labels`` give the changed fields' ``verbose_name`` in the request's language.

The Django admin's own history (``django_admin_log``) is imported by the migration
``audit.0002_import_admin_log``, as ``write`` entries with the client ``admin``, so an object's
history reaches back before the trail and survives the admin's removal in 3.0. The migration
reads the table the admin left behind, and ``audit.0003_drop_admin_tables`` drops it afterwards,
together with django-jet's tables and the content types and permissions of both apps. They keep what any entry
keeps, nothing more: the admin's ``change_message`` (``[{"changed": {"fields": ["E-Mail"]}},
{"added": {"name": "Notfallkontakt", "object": "Hans Müller"}}]``) is reduced to the names of the
changed fields (``{"fields": ["email"]}``: the admin logged the fields' labels, which are mapped
back to the model's fields in German and English; a label that names no field is dropped) and,
for inline objects added, changed or deleted, their model only (``{"inlines": [{"action":
"added", "model": "members.emergencycontact"}]}``). Neither the admin's ``object_repr`` nor an
inline object's description nor a message that is no such JSON is kept. The imported entries are
kept for good, whatever ``retention_days`` says.

Privacy
=======

The trail holds little personal data itself: who looked at or changed which record, and which of
its fields, never the values. Keep the retention periods as short as your section's rules allow,
and name the trail in the record of processing activities. Access is a permission of its own, ``audit.view_auditentry``, which no
default group has: give it to the few people who audit, or leave it to superusers.
