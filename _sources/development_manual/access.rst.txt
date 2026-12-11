.. _development_manual/access:

#########################
The access app (phase 1)
#########################

The ``access`` app is the permission model that replaces Django's codenames, the
member access lists (``PermissionMember``/``PermissionGroup``), the django-rules
predicates and ``is_staff``. The design, its decisions and the migration plan are
in the permission redesign proposal (PR #493,
``docs/source/development_manual/permissions-redesign.rst``). This page describes
what phase 1 built and where it deviates from the proposal.

.. note::

   **Nothing uses the app yet.** No API guard, list, flag, ``/me``, media check
   or SPA page reads it, and no data is imported into it (that is phase 2).
   Every access decision is still made by the old model. ``migrate`` only
   creates three empty tables.

In one paragraph: an account holds **roles**. A role is a named set of
**grants**, each a **capability** (``members.edit``) with a **scope** (``all``,
the groups I lead, the excursions I lead, my own, myself, named groups or named
members). Roles are assigned to accounts, member groups or members, with
validity dates.

Modules
=======

``access/models.py``
   ``Role`` (``name``, ``description``, the finance routing ``key`` (D5),
   ``oidc_groups``, ``assign_on_signup``, the ``template`` it was made from),
   ``Grant`` (``role``, ``capability``, ``scope``, and the ``groups``/``members``
   that ``groups(…)``/``members(…)`` name) and ``RoleAssignment`` (``role``, one
   subject out of ``user``, ``group`` and ``member``, ``valid_from``/``valid_to``,
   ``source`` ``manual``/``oidc``/``migration``, the import's ``origin``,
   ``comment``). ``RoleAssignment.objects.valid_at(day)`` is the assignments in
   force on a day, both ends included. The models have no codenames
   (``default_permissions = ()``), so the permission picker of today's
   "Berechtigungsgruppen" editor does not change.

``access/scopes.py``
   The scope kinds, ``ScopeGrant`` (a scope with the groups or members it names)
   and ``covers(held, wanted)``, the order the escalation check (phase 5) uses:
   ``all`` covers everything, ``groups(A)`` covers ``groups(B)`` if ``A ⊇ B``
   (the same for ``members``), and every other scope covers only itself.

``access/capabilities.py``
   The **capability registry**: every capability, its German label, the scopes
   it takes and the model its objects are. ``<area>.list`` capabilities are
   implied by ``<area>.view`` at the same scope (D8). The category lists have a
   ``view`` and a ``manage`` each (``training_categories.*``,
   ``activity_categories.*``): the pickers need ``view``, which the default
   group "Standard" doesn't hold. ``finance_roles.manage`` assigns members to
   the finance roles (the roles with a ``key``) and ends their assignments;
   ``roles.manage`` creates and edits roles (2.3).

``access/adapters.py``
   One **adapter** per model. It names the field path of each relation a scope
   reads (``groups`` for ``led_groups`` and ``groups(…)``, ``excursions`` for
   ``led_excursions``, ``creator`` for ``own``, ``members`` for ``self`` and
   ``members(…)``). The same path answers the object check from loaded fields
   and builds the queryset filter from literal id lists. Related objects answer
   through their parent: a bill or transaction through its statement, an
   attachment through its message, an LJP proposal or intervention through its
   excursion, an emergency contact through its member. Proxies answer for their
   concrete model. An adapter may admit only some of its model's objects, at
   every scope including ``all``: ``registrations.*`` use an adapter of their
   own that admits the unconfirmed members only, so a confirmed member is no
   registration, not even to a superuser.

``access/policy.py``
   The evaluator. ``Grants.for_user(user, day=None)`` or
   ``Grants.for_request(request)`` (computed once per request), then
   ``can(capability, obj=None)``, ``check(capability, obj=None)`` (raises
   ``PermissionDenied`` naming the capability), ``q(capability, model=None)`` and
   ``scopes(capability)``. ``day`` applies to the role assignments only: the
   groups and excursions the member leads are always today's. The module functions ``can``/``check``/``q(user, …)``
   do the same for one call. Without an object, ``can`` asks for any scope.
   Loading the grants is one query, plus one each for named groups and members
   when there are any; the led groups and excursions are one query each, the
   first time a check needs them.

``access/role_templates.py``
   The built-in roles shipped as templates (D1): Kompass (the base role),
   Jugendleiter*in, Geschäftsstelle, Finanzen, Kassenprüfung, Materialwart*in,
   Website and Administration. Data only, nothing creates them yet.

``access/legacy.py``
   The old model's answer for every capability, for the parity test of phase 2:
   ``check(user, capability, obj=None)`` and ``queryset(user, capability, qs)``.
   Without an object it is the capability at scope ``all`` (every codename it
   merges); with one, today's object rule or today's list.

Rules of the evaluator
======================

* Inactive and anonymous accounts hold nothing.
* A superuser holds every capability at ``all``, **except** ``kompass.use``,
  which comes from a role as for everyone else. A superuser without ``is_staff``
  can't use Kompass today (``contrib/api/auth.py``), and must not gain it.
* An account holds the roles assigned, on the day asked about (today by
  default), to the account, to its member, and to the member groups its member
  is in. The day selects the assignments only: ``led_groups`` and
  ``led_excursions`` always read today's leaders. A role assigned to a member
  without an account grants nothing until an account is linked.
* A grant row that does not fit the registry (an unknown capability, a scope
  the capability doesn't take) grants nothing.
* Stage locks (a submitted statement, a sent message) are not part of the
  evaluator. They stay in the guards.

Deviations from the proposal
============================

The app follows the third revision of the proposal (#493), which already has
the separate ``statements.move_excursion`` (D10), the category areas
``training_categories.{view,manage}`` and ``activity_categories.{view,manage}``,
``trainings.edit`` apart from ``trainings.delete``, ``finance_roles.manage``
next to ``roles.manage`` (D5), members as assignment subjects (2.1) and
``audit.view``. What is left differs in detail:

* Every ``.list`` capability takes the same scopes as its ``.view`` (2.1); the
  table in 2.3 listed only ``all`` for some of them.
* ``statements.create`` is asked of the statement about to be created:
  ``own`` is a statement of no excursion, ``led_excursions`` one for an
  excursion the member leads.
* ``Role.key`` is unique where set (``NULL`` otherwise), and "at most one role
  is assigned on sign-up" is checked in ``Role.clean``: MySQL has no
  conditional unique constraints.
* The base template "Kompass" has no ``members.delete@self`` (D9). The role the
  import creates for today's accounts (phase 2) still has it, for parity.

Open points for phase 2
=======================

* ``view`` implies ``list`` (D8). Today ``view_global_<model>`` without
  ``list_global_<model>`` lists only the rows of the member's own scope. The
  import has to grant ``.view@all`` only where both codenames are held, or the
  parity test shows the difference.
* The category pickers need ``members.view_trainingcategory`` /
  ``view_activitycategory`` today, which become ``training_categories.view`` /
  ``activity_categories.view`` (Appendix A). ``legacy.py`` maps each view
  codename to its ``view`` capability alone, so an account holding only the
  view codename imports without a partial set. The base template "Kompass"
  doesn't hold them, as "Standard" doesn't today.
* ``legacy.py`` answers ``registrations.*`` with today's rules, which are
  asked of ``MemberUnconfirmedProxy`` rows; the new side admits unconfirmed
  members only. The parity test compares them on registrations.
