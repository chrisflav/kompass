.. _development_manual/access:

##############
The access app
##############

The ``access`` app is the permission model that replaces Django's codenames, the
member access lists (``PermissionMember``/``PermissionGroup``), the django-rules
predicates and ``is_staff``. The design, its decisions and the migration plan are
in the permission redesign proposal (PR #493,
``docs/source/development_manual/permissions-redesign.rst``). This page describes
what phase 1 built and where it deviates from the proposal.

.. note::

   **Every access decision goes through the app.** The API's guards
   (``contrib.api.perms.authorize``, ``requires``, ``requires_on``), its
   lists (``contrib.permissions.scope_queryset``), the per-object flags, the
   field gates, the protected media, the generated documents, the selection
   targets and the notifications ask ``access.policy`` by capability. The
   migration ``access/0003`` imports today's grants into roles
   (``access.importer``), and until the SPA has a role editor the old tables
   stay where rights are edited: each change is imported at once
   (``access.sync``). What still reads codenames is listed under "Not yet
   switched" below.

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

``access/mapping.py``
   The table from today's codenames to capabilities, shared by the phase-0
   report (``manage.py access_report``) and the import: mapped, dropped on
   purpose (with the reason next to it) or unknown.

``access/importer.py``
   The import (section 3.1 of the proposal). ``run()`` reads the old tables
   (``Snapshot``), plans the roles (``plan``), compares every account's rights
   before and after (``compare``) and writes (``apply``) unless an account
   would lose a right or an unknown codename is granted: then it raises
   ``ImportRefused`` with the comparison and writes nothing. ``manage.py
   access_import [--dry-run] [--names]`` runs it; the migration runs it
   strictly. Roles and assignments it writes carry an ``origin``; a re-run
   updates exactly those.

``access/sync.py``
   Re-runs the import, leniently, whenever a permission group, an account's
   groups or own permissions, a member access list or a finance role
   assignment changes, when an account or a member group is renamed (the
   roles are named after them), and when an account is deleted.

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

Roles the import makes
======================

* **Each permission group** a role of the same name, assigned to its
  accounts. The one named "Standard" is the role assigned on sign-up.
* **Each account's own permissions** a role "Einzelrechte von …", or the role
  of a permission group with exactly the same grants.
* **Each member access list** a role "Zugriffsliste …", assigned to its member
  group or its member, with ``groups(…)`` grants for members and registrations.
* **"Kompass"** (``kompass.use``), held by every account with ``is_staff``,
  and **"Own and led records"** (oneself, what one created, what one leads),
  held by every account. Neither needs an assignment: ``Grants`` adds them.
* **Each finance role** a role with that ``key`` and no grants, with one
  member assignment per ``finance.RoleAssignment`` row, dates included.

* **Each account holding a merged capability only across its sources** a role
  "Zusammengesetzte Rechte von …" with that capability, assigned to the account
  (see below).

A merged capability (one that several codenames become, such as
``ledgers.manage`` from ``{add,change,delete,view}_ledger``) is granted only
where every codename behind it is held. As in Django, what an account holds is
the sum of its permission groups and its own permissions: a group with add,
change and delete of the ledgers and another with view together grant
``ledgers.manage``. Each group's role holds what is complete inside the group;
what is complete only across an account's sources goes into that account's role
"Zusammengesetzte Rechte" (origin ``auth.user:<id>:combined``), listed in the
dry run under "Combined across permission groups". The sync re-plans on every
change, so the role goes when the set is no longer complete. An account holding
part of a merge even across all its sources gets nothing of it: the comparison
lists the codenames held as lost, so the migration and ``access_import``
refuse, and ``access.sync`` logs it.

The access-list editors (``members/api/acl.py``) let a caller add a group to a
level of a member access list only if it holds each capability the level
grants at a scope covering that group (``Grants.covers``, ``access.scopes.covers``):
``all``, or ``groups(…)`` naming it. It is the access lists' form of the
permission-group editor's rule, which hands out only codenames the caller
holds. Adding single members (``*_member_ids``) is refused with 422. Adding a
member to a group hands the member the rights of the group's access list, so
``members/api/guards.py`` (``check_rights_groups``) asks the same of who adds
a member to a group, through the same helper: ``roles.manage``, and each
capability the group's list grants at a scope covering the groups it names.
That holds for changing a member (oneself included) or a registration,
creating a member, and inviting or promoting a waiting-list entry (422).

The comparison doesn't model what today's lists derive from the relations and
the member access lists beyond members and registrations. The dry run lists
the one such loss known, the training list following the member access lists
(X1), in a section of its own, "Not compared", which doesn't refuse.

A run that writes locks the base role's row first and reads and writes in one
transaction, so that two edits of the old tables at the same time are imported
one after the other.

What the SPA reads
==================

``GET /api/members/me`` says what the caller holds by its roles:

* ``grants``: every capability held, with its scopes
  (``Grants.held``; a capability without scopes is held at ``all``, a
  ``list`` includes what ``view`` grants, a superuser holds everything but
  ``kompass.use`` at ``all``)::

     "grants": {"members.view": [{"scope": "led_groups", "groups": []},
                                 {"scope": "groups", "groups": [17]}],
                "ledgers.manage": [{"scope": "all", "groups": []}]}

Who leads which group or excursion is not sent: the ``led_*`` scopes are
answered by the server.

The capability names are the enum ``CapabilityName`` of the OpenAPI schema, so
the SPA's checks are typed by them. The SPA asks them through one helper,
``frontend/src/api/me.ts``: ``usePermissions().has(capability, target?)``,
``hasAny(...)`` and ``useGrant(capability, target?)``. Without ``target`` it is
any scope; ``"all"`` is scope ``all``, which is what ``authorize`` without an
object asks (``Grants.can_all``, for a capability that has ``all``). It does
not answer for an object: ``Grants.can`` also refuses objects the capability
does not apply to and skips scopes that do not apply to the object's model, so
the object's own ``permissions`` flags (``allows``) decide. Each check names
the capability the guard of the endpoint behind the button or entry asks for,
at the scope it asks for it. ``capabilities`` (the guards' own answers) and ``permissions`` (the
old codenames) are still sent; phase 6 removes ``permissions``.

The role editor
===============

``access/api/router.py`` (mounted at ``/api/access``) is the API of the SPA's
*Verwaltung* > *Rollen*:

* ``GET /capabilities``: the registry (label, section, scopes), the sections
  (``capabilities.SECTIONS``), the scope labels, the templates
  (``role_templates``, without ``kompass.use``) and the member groups;
* ``GET /roles``, ``GET /roles/{id}``: the roles with their grants, their
  assignments (subject, validity, source, comment) and per-object flags;
* ``POST /roles``, ``PATCH /roles/{id}``, ``DELETE /roles/{id}``;
* ``POST /roles/{id}/assignments``, ``PATCH`` and ``DELETE`` of one;
* ``GET /subjects?q=``: accounts, members and member groups by name.

Reading takes ``roles.view`` or ``roles.manage``. Every write takes
``roles.manage`` and covering each grant of the role (``Grants.covers``),
before and after a change (``access/api/guards.py``), the rule of 2.7 that the
permission-group editor (``logindata/rights.py``) and the access lists
(``members/api/acl.py``) apply. A refusal is a 403 naming what the caller
lacks. The covering check is ``access/escalation.py``, which adding a member
to a member group goes through as well (``check_rights_groups``): the member
then holds every role assigned to the group, whether the import made the
assignment from the group's access list or the editor did, so the caller must
cover those roles' grants too (2.7). Linking an account to a member, and
inviting a member without one, gives the account the roles of the member and
of its groups, and is checked the same way (``logindata.rights.role_refusal``):
it takes ``roles.manage`` and covering their grants for as long as the member
holds them. A member without an account holds nothing, so adding one to a
group is not checked for the group's roles beyond ``check_rights_groups``,
and a public registration into a group, which makes a member without an
account, not at all: the check runs when the account comes.

Deciding how an account signs in hands out its grants as well. So every
change of that, and every other change to someone else's account, requires
covering the grants of the account's roles for as long as it holds them
(``logindata.rights.account_refusal``, with the assignments of
``escalation.account_assignments``): to the account, to its member and to the
member's groups, in force or starting later, whether the account is active or
not. ``credential_refusal`` adds the member access lists and leading groups or
excursions, and every path that changes how an account signs in goes through
it: the member's email addresses, a password reset, the login key (checked
again against its issuer when it is used, ``login_key_member``), setting the
password, resetting or exempting from the second factors, and deleting the
member. Unlike linking, this takes no ``roles.manage``: the account keeps the
roles it holds. Superusers, and a change to one's own account, are exempt.

The roles the import made are read-only (422), and so is who holds them: the
import updates their grants in place and deletes them when their source goes,
so a hand assignment would change or vanish unseen, and the finance rules read
the finance roles' own assignments. The import names its roles after their
source, and where a role made here or another imported role has that name,
the first free of "X (Import)", "X (Import 2)", …: an imported role that
already holds the name keeps it, and the newcomer falls back. Names longer
than the 100 characters of ``Role.name`` (permission groups and usernames
take 150) are cut and end in "…", before the suffix. The editor refuses
names ending in "(Import)" or starting with "~" (the import's names while
renaming), in any case. Whether a name is taken is asked of the database, as
the unique constraint on ``Role.name`` decides it: MariaDB's collation holds
names equal that differ only in case, accents or trailing spaces. The
assignments OIDC will make are read-only too. ``access.sync`` never touches
manual assignments or roles without an ``origin``. The base role and the role
of the relations are not assigned, and no role made here may grant
``kompass.use``: Kompass access stays on the account (2.10, X5 in phase 5).

An assignment starts today or later: nothing rewrites past days. It ends no
later than the caller covers the role's grants itself
(``escalation.covered_until``, by the caller's assignments through its
account, member and groups, in force or starting later; none for a
superuser), so a holder whose rights end cannot hand them out, to itself or
to someone else, for longer. Bringing an end forward or changing the comment
needs no more than assigning. Only confirmed members are assigned. The same
end applies wherever grants reach holders otherwise
(``escalation.outlasting``): adding grants to a role takes every assignment
of it in force or starting later to end by the caller's cover of the new
grants (the refusal names those assignments), and adding a member to a group
takes every role assigned to the group to end by the caller's cover of it.

The holders of a role and the picker of ``/subjects`` name an account only to
whoever holds ``accounts.view`` or ``accounts.manage``, and a member only
where ``members.list`` reaches it; the others come with ``name: null``.

Not yet switched
================

These still read codenames or leadership directly. They are not access
checks of the API, or they are the editing surface the import reads:

* the finance rulesets' ``permission_holders`` and ``finance_upgrade_check``
  (the approval routing; the ruleset interface version 2 of proposal 2.9);
* ``equipment.services.inspection_contacts`` (who is told about PSA
  inspections: the holders of ``equipment.manage_inventory``);
* the escalation check of the account and permission-group editors
  (``logindata/rights.py``), which compares the codenames those editors
  hand out;
* ``GET /api/members/me``'s ``permissions``, the raw codenames of the old
  tables, which the SPA no longer reads: it asks ``grants`` (below);
* ``statements.view_drafts``, which the import grants with
  ``statements.view@all``; the statement list doesn't read it yet (PQ3);
* the django-rules object rules and ``Member.may_*``/``member_acl_q``, which
  only ``access/legacy.py`` reads now, for the parity tests.

Open points from phase 1
========================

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
