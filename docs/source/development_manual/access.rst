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
   implied by ``<area>.view`` at the same scope (D8).

``access/adapters.py``
   One **adapter** per model. It names the field path of each relation a scope
   reads (``groups`` for ``led_groups`` and ``groups(…)``, ``excursions`` for
   ``led_excursions``, ``creator`` for ``own``, ``members`` for ``self`` and
   ``members(…)``). The same path answers the object check from loaded fields
   and builds the queryset filter from literal id lists. Related objects answer
   through their parent: a bill or transaction through its statement, an
   attachment through its message, an LJP proposal or intervention through its
   excursion, an emergency contact through its member. Proxies answer for their
   concrete model.

``access/policy.py``
   The evaluator. ``Grants.for_user(user, day=None)`` or
   ``Grants.for_request(request)`` (computed once per request), then
   ``can(capability, obj=None)``, ``check(capability, obj=None)`` (raises
   ``PermissionDenied`` naming the capability), ``q(capability, model=None)`` and
   ``scopes(capability)``. The module functions ``can``/``check``/``q(user, …)``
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
* An account holds the roles assigned, on the day asked about, to the account,
  to its member, and to the member groups its member is in. A role assigned to
  a member without an account grants nothing until an account is linked.
* A grant row that does not fit the registry (an unknown capability, a scope
  the capability doesn't take) grants nothing.
* Stage locks (a submitted statement, a sent message) are not part of the
  evaluator. They stay in the guards.

Deviations from the proposal
============================

These follow the review of the proposal and the decisions recorded on
2026-12-10:

* ``statements.move_excursion`` **stays a separate capability**, scope
  ``led_excursions``, asked of the excursion being left. The decision note
  folds it into ``statements.edit`` "if the adapter stays simple", but today
  only the excursion's leaders may move a draft away from it, and holders of
  ``change_global_statement`` may not; folding it in would give that to every
  ``statements.edit@all`` holder.
* ``catalogue.manage`` is split into ``catalogue.training_categories`` and
  ``catalogue.activity_categories``, and ``trainings.edit`` (create and edit)
  is separate from ``trainings.delete``: the default group "Trainings" holds
  the training categories and adding and changing trainings, but not the
  activity categories and not deleting trainings.
* ``finance_roles.manage`` is merged into ``roles.manage`` (D5), and
  ``roles.view`` covers the finance role assignments too.
* A ``RoleAssignment``'s subject may also be a **member** (D5): the finance role
  assignments name members, keep their history with validity dates, and past
  members may have no account.
* ``audit.view`` maps to today's ``audit.view_auditentry``.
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
  ``view_activitycategory`` today. Appendix A of the proposal gives them to
  every account. ``legacy.py`` counts the view codenames as part of the
  ``catalogue.*`` capabilities, so the parity test will show this difference
  until it is decided.
