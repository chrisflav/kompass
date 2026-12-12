.. _development_manual/architecture:

=================
Architecture
=================

Since 3.0, Kompass is a single-page application (SPA) in front of a JSON API. The Django
admin, django-jet, django-markdownx and every server-rendered public page are gone; Django
renders no HTML pages for users any more, except the sign-in pages and the OAuth2/OIDC flows.

Overview
========

``frontend/``
   The SPA: React and TypeScript, built with Vite. It serves both the public website
   (``/``, ``/gruppen``, ``/warteliste``, ``/registrierung``, ``/abmelden``,
   ``/freizeit/anmelden``, …) and the logged-in workspace under ``/kompass``. It talks to the
   backend only through the API, as an OAuth2 client of Kompass itself. Its API client is
   generated from ``frontend/openapi.json`` (``npm run gen:api``), which is exported from the
   backend with ``jdav_web/export_openapi.py``. The SPA's router also forwards the addresses
   of the old Django pages and of the old administration to their new pages (see
   :ref:`development_manual/deployment`).

``jdav_web/``
   The Django project. ``jdav_web/jdav_web/api.py`` creates the one ``NinjaAPI`` instance,
   served at ``/api/``, and mounts a router per app (``/api/members``, ``/api/finance``,
   ``/api/mailer``, ``/api/notify``, ``/api/audit``, …). Every API request is authenticated with
   an OAuth2 bearer token (django-oauth-toolkit, see ``contrib/api/auth.py``): the SPA's own
   token, which it obtains as the first-party OAuth application (scopes ``profile email``); a
   personal access token, created in the frontend; or the token of a third-party OAuth
   application, which is accepted only with the ``kompass-api`` scope its user granted it
   explicitly. The public routes (``…/public/…``) are anonymous and throttled. The OpenAPI schema and Swagger UI are
   available with ``[api] docs`` switched on.

Celery
   A worker and a beat container run the background work: sending mail (messages, invitations,
   notifications), echo and waiting-list reminders, digests, reminders and the nightly pruning
   jobs. Beat reads its schedules from django-celery-beat; they are created by migrations or,
   for the configurable ones, kept up to date on ``migrate`` (see "Waiting list and crisis
   intervention lists" in :ref:`development_manual/deployment`).

LMTP router
   Delivers incoming mail to the section's aliases (see :ref:`development_manual/mail_routing`).

Django apps
===========

``members``
   Members, groups, excursions, waiting list, registrations, echo, trainings, the DAV
   membership number confirmation and the excursion registration by link.
``finance``
   Statements, bills, ledgers and the section's finance rules
   (see :ref:`development_manual/finance_rules`).
``mailer``
   Messages, mail templates, the outbox (``send_personalised``), recipients, delivery
   states and bounce handling.
``notify``
   Notification triggers, rules, opt-outs, dispatch and digests.
``audit``
   The audit trail of writes, reads and domain events (see :ref:`development_manual/audit`).
``access``
   The new permission model (roles, grants, capabilities); not wired yet
   (see :ref:`development_manual/access`).
``logindata``
   Accounts, sign-in with password, second factors and passkeys, access tokens, permission
   groups and OIDC (see :ref:`development_manual/authentication`).
``startpage``
   The website's sections, posts and texts, served to the SPA's public pages.
``material``, ``equipment``
   Material management.
``ludwigsburgalpin``, ``feedback``, ``contrib``, ``test_data``
   The Ludwigsburg event form, the feedback button, shared models and helpers, and the test
   data for development instances.

``jdav_web/jdav_web/legacy.py`` answers the addresses of the removed Django pages on the old
administration's hostname with a redirect to ``frontend_base_url``.

Permissions
===========

Access decisions are still made by the model Kompass had before 3.0: Django model permissions
held through permission groups ("Rechtegruppen" in the Kompass) or per account, the member access lists,
"leads this group or excursion" relations and django-rules predicates, combined per model. The
API reports what an account may do as capabilities in ``GET /api/members/me``, which the SPA
uses to show or hide menus and buttons. Permissions added in 3.0 are
``mailer.manage_mailtemplate``, ``notify.manage_notificationrule``,
``members.confirm_dav_membership`` and ``audit.view_auditentry``.

The replacement is described in the :ref:`permission redesign proposal
<development_manual/permissions_redesign>`. Phase 0 (``manage.py access_report``) and phase 1
(the :ref:`access app <development_manual/access>`, with its tables, capabilities and
evaluator) are merged; nothing reads the new tables yet.
