.. _development_manual/permissions_redesign:

###########################################
Permission model redesign (proposal)
###########################################

.. note::

   This is a **design proposal**, not a description of how Kompass works today.
   Nothing in it is implemented. It is written for the maintainer to decide on
   before anyone implements it. The decisions it needs are collected in
   :ref:`permissions_redesign/decisions`.

   File and line references are to ``main`` at ``20d9ae74`` (2026-12-09).

Permissions in Kompass come from four places: Django model permissions (with
two copies of the account permissions), a member-to-member access list, "leads
this group or excursion" relations, and ``is_staff``. django-rules combines them per model,
and each model does it a little differently. Much of this exists only because the
Django admin needed it, and the admin is being removed (taxis #624, "E1"). This
document lists what exists today (section 1), proposes one model to replace all
of it (section 2), and gives a migration that changes nobody's access and proves
it (section 3).

In one paragraph: **an account holds roles. A role is a named, curated set of
capabilities, and each capability is granted with a scope (all, the groups I
lead, the excursions I lead, my own, myself, or named groups). Roles are
assigned to accounts, to member groups or by OIDC group.** One module,
``access``, answers both "may this user do X to this object" and "which objects
may this user do X to" from the same grant data. The API guards, the
per-object flags and the list querysets all go through it.


*****************************************
1. Today's model
*****************************************

1.1 Django model permissions
============================

Kompass uses ``django.contrib.auth``'s ``Permission`` table as its global
permission store. Rights reach an account through ``user.user_permissions``
and ``user.groups`` (the "Berechtigungsgruppen"), and ``ModelBackend``
evaluates them (``jdav_web/settings/components/authentication.py:6-10``).

**Every model with ``CommonModel`` gets six codenames instead of four.**
``CommonModel.Meta.default_permissions`` (``contrib/models.py:10-17``) is
``add_global``, ``change_global``, ``view_global``, ``delete_global``,
``list_global`` and plain ``view``. Plain ``add``/``change``/``delete`` do not
exist for these models. Plain ``view_<model>`` exists only because the admin's
menu (``settings/components/jet.py:17,19,50,57,59``) and changelist need it to
show the model at all. The API never checks it.

**Custom codenames** are declared in ``Meta.permissions``:

.. list-table::
   :header-rows: 1
   :widths: 40 35 25

   * - Codename
     - Declared at
     - Checked by the API/SPA?
   * - ``members.may_see_qualities``
     - ``members/models/member.py:195``
     - yes (field gate, youth-leader search, nav)
   * - ``members.may_set_auth_user``
     - ``member.py:196``
     - yes (field gate ``user``)
   * - ``members.may_change_member_group``
     - ``member.py:197``
     - yes (field gate ``group_ids``)
   * - ``members.may_invite_as_user``
     - ``member.py:198``
     - yes (``guards.py:271,284``)
   * - ``members.may_change_organizationals``
     - ``member.py:199``
     - yes (field gate, 4 fields)
   * - ``members.may_manage_all_registrations``
     - ``members/models/member_unconfirmed.py:25``
     - yes (``router.py:467``, rules)
   * - ``members.may_manage_waiting_list``
     - ``members/models/waiting_list.py:50``
     - **no, unused**
   * - ``members.manage_success_trainings``
     - ``members/models/training.py:64``
     - yes (``router.py:645``)
   * - ``members.manage_approval_excursion`` / ``view_approval_excursion``
     - ``members/models/excursion.py:129-132``
     - yes (field gates)
   * - ``finance.may_edit_submitted_statements``
     - ``finance/models.py:190``
     - **no, unused**
   * - ``finance.process_statementsubmitted``
     - ``finance/models.py:1377`` (on the proxy ``StatementSubmitted``)
     - yes (guards, rules, the Heidelberg ruleset's ``APPROVER_PERMISSION``)
   * - ``finance.may_manage_confirmed_statements``
     - ``finance/models.py:1394`` (on the proxy ``StatementConfirmed``)
     - yes (``finance/api/guards.py:201``)
   * - ``mailer.submit_mails``
     - ``mailer/models.py:336``
     - **no, unused**
   * - ``equipment.manage_inventory`` / ``manage_lending``
     - ``equipment/models.py:251-254``
     - yes (the whole equipment API)
   * - ``logindata.create_personalaccesstoken``
     - ``logindata/models.py:84``
     - yes

**How many codenames there are.** Counted with
``django.contrib.auth.management._get_all_permissions`` over every installed
model. A codename counts as "referenced" if a backend or frontend source file
names it literally (``"app.codename"``). The rules codenames that are built from
strings (``list_global_<model>`` in ``scope_queryset``) are counted too.

.. list-table::
   :header-rows: 1
   :widths: 30 15 15 40

   * - App
     - Codenames
     - Referenced
     - Notes
   * - ``members``
     - 106
     - ~62
     - 17 ``CommonModel`` models × 6, plus 11 custom
   * - ``finance``
     - 79
     - 30
     - 7 statement/bill **proxy** models × 6 each, almost all unused
   * - ``equipment``
     - 66
     - 2
     - only ``manage_inventory`` / ``manage_lending`` matter
   * - ``startpage``
     - 24
     - 24
     - plain ``add/change/delete/view`` per CMS model
   * - ``mailer``
     - 23
     - 15
     -
   * - ``logindata``
     - 17
     - 13
     - the proxies ``logindatum`` / ``authgroup`` (see 1.2)
   * - ``auth``
     - 12
     - 0 that grant anything
     - since #415, ``auth.*_user/_group`` grant nothing
   * - ``material``
     - 12
     - 2 (menu only)
     - legacy app, superseded by ``equipment`` (dead-code report A13)
   * - ``feedback`` / ``ludwigsburgalpin``
     - 8 / 4
     - 3 / 4
     -
   * - ``oauth2_provider``, ``django_celery_beat``, ``jet``, ``admin``, ``contenttypes``, ``sessions``
     - 68
     - 0
     - admin-only
   * - **Total**
     - **419**
     - **~160**
     -

So **about three quarters of the permission picker in the SPA's
"Berechtigungsgruppen" editor** (``GET /api/logindata/permissions``,
``logindata/api/admin_router.py:403-410``, which lists *every* ``Permission``
row) **cannot change anything**. An administrator cannot tell the 160 that work
from the 260 that don't.

1.2 Two copies of the account permissions: ``logindata`` proxies vs ``auth``
============================================================================

``logindata.AuthGroup`` and ``logindata.LoginDatum`` (``logindata/models.py:9,16``)
are proxy models of ``auth.Group`` and ``auth.User``. They exist so the admin
can show users and groups under "Zugangsdaten" instead of "Authentication".
Since Django 2.2, a proxy model has its own permission rows, so there are two
sets: ``auth.{add,change,delete,view}_{user,group}`` and
``logindata.{add,change,delete,view}_{logindatum,authgroup}``. The admin checks
the proxy set. Until #415, the API checked the ``auth`` set (taxis #632, A7),
so account managers got 403 in the SPA, and holders of the ``auth`` set, which does
nothing in the admin, could manage accounts. Since #415, only the
``logindata`` set counts (``admin_router.py:163-446``). The ``auth`` set is still
in the database and still shows up in the picker.

The same proxy pattern exists in ``finance``. ``StatementOnExcursionProxy``,
``StatementUnSubmitted``, ``StatementSubmitted``, ``StatementConfirmed``,
``BillOnExcursionProxy`` and ``BillOnStatementProxy`` (``finance/models.py:1329-1510``)
were admin inlines or changelists. Each brings its own six codenames and its own
``rules_permissions``. The API still checks some of them
(``add_obj_statementonexcursionproxy`` in ``finance/api/guards.py:81``,
``process_statementsubmitted``, ``may_manage_confirmed_statements``,
``*_global_billon*proxy`` in the bill rules), so they can't be deleted
together with the admin without moving those permissions first.

1.3 Object-level access
=======================

Object access has five independent sources:

1. **Member access lists (ACLs).** ``PermissionMember`` and ``PermissionGroup``
   (``members/models/permission.py:8,52``) each have eight M2M fields,
   ``{list,view,change,delete}_{members,groups}``. A ``PermissionMember`` row
   says "*this member* may list/view/change/delete *these members* and *the
   members of these groups*". A ``PermissionGroup`` row says the same for
   *every member of this group*. They are evaluated twice, in two different
   ways:

   * per object: ``Member.may_view/may_change/may_delete``
     (``members/models/member.py:638-695``). Python loops over
     ``self.group.all()``, ``self.permissions.*.all()`` and
     ``other.group.all()``, costing O(groups) queries per call;
   * per queryset: ``Member.member_acl_q(action)`` (``member.py:544-578``), 4
     subqueries per action, used by ``filter_members_by_permissions`` and for
     the ``_viewable`` annotation.

   ``member_acl_q`` only knows ``list`` and ``view``. ``change`` and ``delete``
   have no queryset form, and ``PermissionGroup.change_members`` has the
   irregular related name ``group_members_changeable_by_group``
   (``permission.py:69``), which would break the name-derivation scheme if
   anyone tried. Every member is also implicitly in its own ACL. ``may_view``,
   ``may_change`` **and ``may_delete``** return ``True`` for ``self.pk == other.pk``,
   so any account linked to a member may ``DELETE /api/members/{own id}``
   (``members/api/router.py:1402``). This may not be intended (see
   decision D9).

2. **Group leaders.** ``Group.leiters`` (``members/models/group.py:48``). Leading
   a group gives:

   * the group's **excursions** (``filter_excursions_by_permissions``,
     ``member.py:625``; ``_is_leader``, ``members/rules.py:49-57``);
   * the group's **registrations in the list only**
     (``router.py:456-473``). The detail (``view_obj_memberunconfirmedproxy``)
     goes through the member ACL instead;
   * waiting-list applicants **invited to** the group
     (``is_leader_of_relevant_invitation``, ``members/rules.py:73``);
   * the group **in the list only** (``list_groups``, ``router.py:209-225``).
     ``GET /groups/{id}`` needs the global ``members.view_group``
     (``router.py:259``), so a leader's own group page answers 403;
   * **not** the group's members. A leader sees their group's children only if
     an ACL says so.

3. **Excursion leaders.** ``Freizeit.jugendleiter`` (``members/models/excursion.py:62``).
   ``_is_leader(member, excursion)`` is "in ``jugendleiter`` *or* leads one of
   the excursion's groups". It gives change/delete of the excursion, its
   participant list, LJP proposal, interventions, its statement and bills
   (``leads_excursion``, ``finance/rules.py:30``). The statement **list**
   (``filter_statements_by_permissions``, ``member.py:618-623``) only uses
   ``created_by`` or ``excursion__jugendleiter``, without the group-leader half. So a
   group leader can open a statement by URL that their list doesn't show.

4. **Creator.** ``is_creator`` for statements (``finance/rules.py:11``) and
   messages (``mailer/rules.py:7``).

5. **The youth-leader group** (``settings.YOUTH_LEADER_GROUP``, default
   "Jugendleiter"). This is an ordinary member group. Being in it grants **no access**. It only
   decides who may be *chosen* as an excursion or group leader
   (``members/api/validation.py:11-15``) and who appears in the youth-leader
   search. It is protected from deletion (``group.py:93``).

**``is_staff`` ("Kompass-Zugang")** is the gate in front of all of this. The API
refuses any bearer token whose user is not ``is_active and is_staff``
(``contrib/api/auth.py:58``, #414), and the OAuth authorize view does the same
for the SPA's client. ``rules.is_staff`` is also the *object* rule for creating
a statement (``finance/models.py:193,1356``). So ``is_staff`` is both "may sign
in" and a permission.

1.4 django-rules predicates
===========================

``rules.permissions.ObjectPermissionBackend`` answers
``user.has_perm("app.<action>_obj_<model>", obj)`` from each model's
``Meta.rules_permissions`` (``RulesModelMixin``). Building blocks:

* ``has_global_perm(name)`` (``contrib/rules.py:13``) wraps ``user.has_perm(name)``,
  i.e. asks ``ModelBackend`` (cached per request);
* ``memberize_user`` (``contrib/rules.py:4``) swaps the user for
  ``user.member``, returning ``False`` without one;
* the object predicates ``may_view/may_change/may_delete/is_oneself``,
  ``is_leader``, ``is_leader_of_excursion``, ``is_leader_of_relevant_invitation``,
  ``statement_not_submitted`` (``members/rules.py``); ``is_creator``,
  ``not_submitted``, ``leads_excursion``, ``may_approve`` (``finance/rules.py``);
  ``is_creator`` (``mailer/rules.py``).

There are 17 ``rules_permissions`` tables: ``members/models/{member,excursion,training,
member_on_list,invitation,waiting_list,emergency_contact,member_unconfirmed,ljp×2}.py``,
``finance/models.py:191,1334,1355,1470,1490``, ``mailer/models.py:337,373``.
They follow the same pattern, ``has_global_perm("<app>.<action>_global_<model>") |
<relation>``, with exceptions that only the admin explains:

* ``MemberTraining``'s rules take the **member**, not the training, because the
  model was an admin inline (``training.py:66``). The API passes
  ``training.member`` (``members/api/router.py:676``). The list is scoped by the
  *member list ACL* (``member.py:520``), the detail by ``is_oneself``, so the
  list shows trainings whose detail answers 403.
* ``EmergencyContact`` borrows the member's ``*_global_member`` codenames.
  ``Attachment`` uses ``view_global_message`` for **add**.
* ``NewMemberOnList``, ``LJPProposal``, ``Intervention`` and
  ``StatementOnExcursionProxy`` use ``view_global_freizeit`` for view but have no
  global change. In the admin, an office user who may change every excursion
  may not change its participant list unless they lead it. The API already
  ignores these model rules and gates the inlines on the parent's
  ``change_obj_freizeit`` (``members/api/inlines_excursion.py:7-16``). The
  model rules and the API disagree, and only the API survives E1.
* Stage locks are mixed into the permission: ``not_submitted`` /
  ``statement_not_submitted`` in the statement and bill rules,
  ``process_statementsubmitted | not_submitted`` for bill changes. The API also
  has separate stage guards (``guard_statement_draft``,
  ``finance/api/guards.py:92``), so the same lock is checked in two places.

1.5 How the API enforces them
=============================

* ``authorize(request, perm, obj=None)`` / ``authorize_any`` /
  ``get_authorized`` (``contrib/api/perms.py:74-104``) call ``user.has_perm``.
  The ``perm`` is sometimes a rules codename (``members.change_obj_member``),
  sometimes a global codename (``finance.process_statementsubmitted``), and
  sometimes both in sequence (``guard_invite_as_user``: ``may_invite_as_user``
  **and** ``view_obj_member``).
* ``scope_queryset(user, qs, model)`` (``contrib/permissions.py:11-39``) builds
  ``list_global_<model>`` / ``view_global_<model>`` from strings. Without them,
  it dispatches by **model class name** through
  ``Member.filter_queryset_by_permissions`` (``member.py:485-541``, a
  17-branch ``if/elif`` that returns the unfiltered queryset for half the
  models and is ``# pragma: no cover``).
* A third queryset path, ``CommonModel.filter_queryset_by_change_permissions``
  (``contrib/models.py:29``), is used for the selection endpoints
  (``members/api/selection.py:115``).
* Several lists don't use ``scope_queryset`` and scope by hand:
  ``list_groups`` (``view_group`` or led groups), ``list_registrations``
  (``may_manage_all_registrations`` or led groups).
* #484 moved every endpoint's check into a **guard** function
  (``members/api/guards.py``, ``finance/api/guards.py``, ``mailer/api/guards.py``)
  and computes the per-object ``permissions`` flags by running those guards
  (``contrib/api/flags.py:47``). This is the right shape, and the target model keeps it.
  ``Capabilities`` (``members/api/capabilities.py``) does the same for
  "may create X" without an object.
* Field-level gates: ``may_view_field(context, perm)``
  (``members/api/schemas.py:85``) for ``may_change_organizationals``,
  ``may_set_auth_user``, ``view_approval_excursion``. The write side checks the
  same codenames in the update endpoints.

**The SPA** reads two things from ``GET /api/members/me``
(``router.py:518-540``): ``permissions``, the raw codename list
(``user.get_all_permissions()``, empty for superusers), and ``capabilities``
plus per-object ``permissions`` flags. ``usePermissions().can("app.codename")``
(``frontend/src/api/me.ts:102``) is still used for **about 60 codenames**
(nav entries in ``components/SiteHeader.tsx``, buttons in the admin and finance
pages). Only the newer pages use ``capable(...)`` / ``allows(obj, flag)``.

1.6 Accounts, OIDC and per-user permissions
===========================================

* OIDC (``logindata/oidc.py:101-112``, #448) sets ``is_staff`` and
  ``is_superuser`` on every login to whether the ``groups`` claim contains
  ``[oidc] group_staff`` / ``group_superuser``. Provider groups map to nothing
  else. Permission groups must still be assigned in Kompass by hand.
* ``user.user_permissions`` (per-user grants) can only be edited in the Django
  admin, and only by a superuser (``logindata/admin.py:130-137``). The SPA's user
  editor (``LoginUserUpdate``, ``logindata/api/admin_schemas.py:92``) edits
  ``group_ids`` only. Tests and the benchmark seed use per-user grants
  (``contrib/testing.py:213``, ``test_data/benchmark/seed.py:518``), and
  production may too.
* Escalation guard (``logindata/rights.py``): granting a group or taking over
  an account needs the actor to hold every codename involved
  (``missing_permissions``, ``account_refusal``). Because ACLs and leadership
  can't be compared as codenames, any account with *member* rights can only
  be taken over by a superuser (``member_has_rights``, ``rights.py:92``).
* The ACL rows can be edited in the SPA as inlines on members and groups
  (``members/api/inlines_member.py``, ``inlines_group.py:86-160``) behind the
  ``members.*_permissionmember`` / ``*_permissiongroup`` codenames. The SPA shows
  them as raw member and group ID lists.

1.7 Where permissions are granted in practice
=============================================

* **Default permission groups** created by data migrations:
  ``members/migrations/0010_create_default_permission_groups.py`` (``Standard``,
  ``Finance``, ``Waitinglist``, ``Trainings``, ``Registrations``, ``Material``),
  and redefined in ``0043`` and ``0045``. After ``0045``, ``Standard`` is the
  admin-menu ``view_*`` codenames plus ``add_global_freizeit``,
  ``add_global_message`` and ``add_global_statement``. ``Finance`` holds the ledgers,
  transactions, ``view_global_statement``, ``change_global_statement``,
  ``process_statementsubmitted``, ``may_manage_confirmed_statements`` and
  ``list/view_global_freizeit``.
* **Youth-leader group** (``0053_create_youth_leader_group.py``): a member
  group with no permissions.
* **Benchmark seed** (``test_data/benchmark/seed.py:95-110``) models the usual
  section: an office account in a "Geschäftsstelle" group with *all*
  codenames of eight apps, and a youth leader with ``add_global_freizeit``,
  ``add_global_membertraining`` and ``add_global_message`` as per-user grants,
  plus leadership of groups.
* **Docs**: ``user_manual/members.rst:33,112-118`` explains "einfache
  Anzeigeberechtigung" (list) vs "normale Ansichtberechtigung" (view), i.e. the
  ACL levels. ``development_manual/authentication.rst:22-40`` covers
  ``is_staff``. ``deployment.rst:678-698`` covers the approver permission.
  No document describes a Heidelberg or Ludwigsburg setup. The production grants
  are only in the production databases, so phase 0 of the migration
  (:ref:`permissions_redesign/phases`) starts by reading them.

1.8 Pain points
===============

Duplicates
   ``auth.*_user`` vs ``logindata.*_logindatum``. ``view_global_statement`` vs
   ``view_global_statementunsubmitted`` vs ``view_global_statementsubmitted``.
   Six codenames per proxy model for one table. ``may_invite_as_user`` vs
   ``may_set_auth_user`` (both decide who signs in as a member).

Naming
   ``may_*``, ``manage_*``, ``*_global_*``, ``process_*``, ``submit_*`` all mean
   "may do X", and the German admin labels are the only description.
   ``view_memberwaitinglist`` is the admin menu, ``view_global_memberwaitinglist``
   is the data.

Same thing checked two ways
   Member ACL: Python loops (``may_view``) vs ``Q`` (``member_acl_q``).
   Statements: ``leads_excursion`` (with group leaders) vs the list filter
   (without). Stage locks: in the rules *and* in the guards. List
   scope vs detail rule for registrations, groups and trainings (1.3, 1.4). Three
   queryset paths (``scope_queryset``, ``filter_queryset_by_permissions``,
   ``filter_queryset_by_change_permissions``).

Can't be expressed
   "A leader may see their group's members" needs an ACL row per group. It is not a
   rule, so a new group or a new leader needs a manual edit. "The treasurer
   (``RoleAssignment`` ``kassenwart``) may approve" is a *finance role* that
   grants nothing: the permission is a separate grant to the same person.
   "May view statements, but not drafts" needs proxy codenames. Nothing
   expires: a board member who leaves keeps every right until someone removes
   it. OIDC can't grant anything beyond staff/superuser.

Only the admin could edit
   Per-user permissions. Which codenames are meaningful (only the admin's
   behaviour tells).

Cost
   ``Member.may_*`` is O(groups) queries per object. ``is_leader`` is 2+G. The
   member list's ``_viewable`` annotation is 4 subqueries, and the list filter
   is 4 more per row. #469 ordered the predicates so the cached global permission is
   asked first (perf report F3, done), and #472 made the document checks
   set-based (F2, done). But a leader without global permissions still pays
   the full price on every object, and the #484 flags run every guard for every
   object in a response, which multiplies it.


*****************************************
2. Target model
*****************************************

2.1 Concepts
============

Account
   ``auth.User``, for authentication only: password, second factor, OIDC
   subject, ``is_active``. It holds **no** permissions itself. ``is_superuser``
   stays as break-glass (every capability, scope ``all``), set only by OIDC or
   ``manage.py``.

Capability
   A verb on an area, defined **in code** in one registry
   (``access/capabilities.py``), with a German label and help text for the
   editor. About 45 in total (table in 2.3), instead of 419 codenames. A
   capability says whether it takes a scope (``members.view`` does,
   ``finance.ledgers.manage`` doesn't).

Scope
   *Which* objects an object capability applies to. A fixed set of kinds,
   each computed from domain data, never stored as tuples:

   .. list-table::
      :header-rows: 1
      :widths: 18 82

      * - Scope
        - Means
      * - ``all``
        - every object
      * - ``led_groups``
        - objects belonging to a group whose ``leiters`` include the member
          (members of the group, its registrations, applicants invited to it,
          its excursions, the group itself)
      * - ``led_excursions``
        - excursions the member is in ``jugendleiter`` of, or leads a group of,
          and what hangs off them (participants, LJP, statement, bills)
      * - ``own``
        - objects the member created (``created_by``: statements, messages)
      * - ``self``
        - the member record and what hangs off it (trainings, emergency contacts)
      * - ``groups``
        - members of explicitly named groups. This replaces the ``*_groups`` ACLs.
      * - ``members``
        - explicitly named members. This replaces the ``*_members`` ACLs. Only
          if D4 keeps it.

   Scopes are ordered for the escalation check: ``self`` ⊂ ``own`` ⊂
   ``led_*`` ⊂ ``groups``/``members`` ⊂ ``all``, with ``groups(A) ⊆ groups(B)``
   if ``A ⊆ B``.

Role
   A named set of *grants* (capability + scope). Examples: "Jugendleiter*in",
   "Geschäftsstelle", "Kassenwart*in", "Materialwart*in", "Vorstand". A role
   can also carry ``oidc_groups`` (provider group names that confer it, 2.6)
   and a ``key`` for the finance rules (D5).

Role assignment
   ``(role, subject, valid_from, valid_to, source)``, where ``subject`` is an
   **account** or a **member group** (everyone in the Jugendgruppe gets the role).
   ``source`` is ``manual``, ``oidc`` or ``migration``. The dates make rights expire
   and give the finance rules the history they need ("who was treasurer
   on 2026-03-01").

Relation
   Facts the scopes are computed from: ``Group.leiters``,
   ``Freizeit.jugendleiter``, ``created_by``, ``Member.group``. They stay
   domain data. The access module reads them but never copies them.

**Stage locks are not permissions.** "A submitted statement can't be edited",
"a sent message can't be changed" and "the youth-leader group can't be deleted"
are state rules of the object. The guard checks them *after* the capability, as
the #484 guards already do. They raise ``ValidationError`` (422), not 403. The
permission layer never sees ``not_submitted``.

2.2 One evaluation path
=======================

.. code-block:: python

   # access/policy.py, the only place that decides access
   grants = Grants.for_request(request)     # computed once per request, cached
   grants.can("members.view")               # any scope at all (nav, "new" buttons)
   grants.can("members.view", member)       # this object
   grants.check("members.edit", member)     # raises PermissionDenied
   grants.q("members.view", Member)         # Q for querysets
   grants.scopes("members.view")            # {Scope.LED_GROUPS, Scope.SELF}

``Grants.for_request`` costs **three queries** for any user. The first loads
the user's active role assignments (direct, through their member's groups, and
by OIDC source) with each role's grants, one query with ``prefetch``. The second
loads the ids of the groups the member leads, and the third the ids of the
excursions they lead. The member's own group ids come with the second query. After that:

* ``can(cap, obj)`` is in-memory set logic. Each model registers an
  **adapter** (``access/adapters.py``) that answers "which groups / excursion /
  creator / member does this object belong to" from already-loaded fields.
  A list response that prefetches ``group`` evaluates every row's flags with
  no extra queries.
* ``q(cap, model)`` builds the queryset filter from the same adapter, as
  ``group__in=[ids]`` / ``created_by=member`` / ``pk__in=[ids]``. These are
  literal id lists, not correlated subqueries.
* The parity test (3.2) also checks, for every adapter, that
  ``can(cap, obj) == qs.filter(q(cap)).filter(pk=obj.pk).exists()``. That rules out
  a list/detail mismatch like the ones in 1.8.

This replaces ``has_global_perm``, ``memberize_user``, every predicate in
``*/rules.py`` (except ``finance.rules.may_approve``, which is ruleset routing,
not access), every ``rules_permissions`` table, ``scope_queryset``,
``filter_queryset_by_permissions``, ``filter_queryset_by_change_permissions``,
``member_acl_q``, ``Member.may_*``, ``may_view_field`` and the
``ObjectPermissionBackend``. The **guards** from #484 stay and keep producing
the flags. Only their first line changes, from ``authorize(request,
"members.change_obj_member", member)`` to ``check(request, "members.edit",
member)``.

``user.has_perm`` is no longer used for authorization. ``ModelBackend`` stays
for ``authenticate()`` only.

2.3 Capabilities, and the mapping from today
============================================

Each row lists the target capability, the scopes it accepts, and **every** existing
codename, ACL or relation that maps onto it. "global" means the
``*_global_<model>`` codename, which becomes scope ``all``. Codenames not listed are
dropped without replacement (2.4).

**Kompass**

.. list-table::
   :header-rows: 1
   :widths: 30 15 55

   * - Capability
     - Scopes
     - Today
   * - ``kompass.use``
     - —
     - ``is_staff`` (API gate, ``rules.is_staff``). See D2.

**Members**

.. list-table::
   :header-rows: 1
   :widths: 30 15 55

   * - Capability
     - Scopes
     - Today
   * - ``members.list`` (name only: lists, pickers)
     - all, led_groups, groups, members, self
     - ``list_global_member``; ACL ``list_members``/``list_groups``; self
   * - ``members.view`` (full record)
     - same
     - ``view_global_member``; ACL ``view_*``; self. Also emergency contacts
       (``view_global_member``).
   * - ``members.edit``
     - same
     - ``change_global_member``; ACL ``change_*``; self. Also emergency contacts
       (add + change).
   * - ``members.delete``
     - same (D9: ``self``?)
     - ``delete_global_member``; ACL ``delete_*``; self
   * - ``members.create``
     - —
     - ``add_global_member``
   * - ``members.edit_groups`` (the *Gruppe* field)
     - —
     - ``may_change_member_group``
   * - ``members.edit_organizational``
     - —
     - ``may_change_organizationals`` (view and write gate)
   * - ``members.view_qualifications``
     - —
     - ``may_see_qualities`` (field, youth-leader search, nav)
   * - ``members.manage_logins``
     - scoped like ``members.view``
     - ``may_invite_as_user`` + ``view_obj_member``; ``may_set_auth_user``
       (D6: merge the two?)
   * - ``registrations.manage``
     - all, led_groups
     - ``may_manage_all_registrations``; the led-groups list scope
       (``router.py:467``); the ACL ``may_view/change/delete`` on
       ``MemberUnconfirmedProxy``. The proxy's plain ``*_memberunconfirmedproxy``
       codenames are dropped.
   * - ``waitinglist.view``
     - all, led_groups
     - ``view_global_memberwaitinglist``, ``list_global_memberwaitinglist``;
       ``is_leader_of_relevant_invitation`` (led_groups = invited to a led
       group)
   * - ``waitinglist.manage`` (invite, edit, delete, add)
     - all
     - ``{add,change,delete}_global_memberwaitinglist``. Also every
       ``*_global_invitationtogroup`` (no API check today).
   * - ``groups.view``
     - all, led_groups
     - ``members.view_group``; the led-groups list scope
       (``router.py:220-225``)
   * - ``groups.manage`` (create, edit, delete)
     - —
     - ``add_group``, ``change_group``, ``delete_group``
   * - ``trainings.view``
     - all, self (the list today also follows the member *list* ACL, see 1.4.
       That is an intended difference in the parity test.)
     - ``view_global_membertraining``, ``list_global_membertraining``;
       ``is_oneself``
   * - ``trainings.edit`` (create, edit, delete)
     - all, self
     - ``{add,change,delete}_global_membertraining``; ``is_oneself``
   * - ``trainings.record_success``
     - —
     - ``manage_success_trainings``
   * - ``catalogue.manage`` (training and activity categories)
     - —
     - ``{add,change,delete,view}_{trainingcategory,activitycategory}``
   * - ``klettertreff.view`` / ``klettertreff.manage``
     - —
     - ``view_klettertreff`` / ``{add,change,delete}_klettertreff``
   * - ``notelists.view`` / ``notelists.manage``
     - —
     - ``view_membernotelist`` / ``{add,change,delete}_membernotelist``

**Excursions**

.. list-table::
   :header-rows: 1
   :widths: 30 15 55

   * - Capability
     - Scopes
     - Today
   * - ``excursions.view``
     - all, led_excursions
     - ``view_global_freizeit``, ``list_global_freizeit``; ``is_leader``. This also covers
       participants, LJP, interventions (all use ``view_global_freizeit`` or
       ``is_leader``).
   * - ``excursions.edit`` (incl. participants, LJP, interventions)
     - all, led_excursions
     - ``change_global_freizeit``; ``is_leader`` on ``Freizeit``. The API gates ``NewMemberOnList``,
       ``LJPProposal`` and ``Intervention`` on the parent's
       ``change_obj_freizeit`` (the admin-only model rules there are not
       migrated).
   * - ``excursions.delete``
     - all, led_excursions
     - ``delete_global_freizeit``; ``is_leader``
   * - ``excursions.create``
     - —
     - ``add_global_freizeit``
   * - ``excursions.view_approval`` / ``excursions.approve``
     - —
     - ``view_approval_excursion`` / ``manage_approval_excursion``

**Finance**

.. list-table::
   :header-rows: 1
   :widths: 30 15 55

   * - Capability
     - Scopes
     - Today
   * - ``statements.view``
     - all, own, led_excursions
     - ``view_global_statement``, ``list_global_statement``; ``is_creator``,
       ``leads_excursion``; ``view_global_billon{statement,excursion}proxy``;
       ``view_obj_statementonexcursionproxy`` (``view_global_freizeit``, see
       note)
   * - ``statements.view_drafts``
     - all
     - ``view_global_statementunsubmitted``. See the product question "board sees drafts".
       ``statements.view@all`` without it hides drafts that aren't ``own``/``led``.
   * - ``statements.edit`` (draft: fields, bills, proofs, submit)
     - all, own, led_excursions
     - ``change_global_statement``; ``change_global_billon*proxy``;
       ``(is_creator | leads_excursion)`` under ``not_submitted`` (the lock moves
       to the guard)
   * - ``statements.delete``
     - all, own, led_excursions
     - ``delete_global_statement``, ``delete_global_billon*proxy``; same
       relations
   * - ``statements.create``
     - own, led_excursions
     - ``add_global_statement`` + ``rules.is_staff``; ``add_obj_statementonexcursionproxy``
       (``is_leader``). ``own`` = create a free statement. ``led_excursions`` = file
       one for an excursion one leads.
   * - ``statements.process`` (check, edit submitted, approve, confirm, transactions)
     - —
     - ``process_statementsubmitted`` (also the Heidelberg ``APPROVER_PERMISSION``;
       ``permission_holders`` in ``finance/engine/context.py:108`` reads the role
       grants instead of ``Permission`` rows)
   * - ``statements.manage_paid``
     - —
     - ``may_manage_confirmed_statements``
   * - ``transactions.view`` / ``ledgers.manage``
     - —
     - ``view_transaction`` / ``{add,change,delete,view}_ledger``. Transaction
       add/change/delete stay tied to ``statements.process`` plus statement
       access (#486).
   * - ``rulesets.view`` / ``rulesets.manage``
     - —
     - ``view_ruleset`` / ``change_ruleset``
   * - ``finance_roles.manage``
     - —
     - ``{add,change,delete,view}_roleassignment``. Becomes ``roles.manage`` if D5
       merges finance roles into roles.

**Mail**

.. list-table::
   :header-rows: 1
   :widths: 30 15 55

   * - Capability
     - Scopes
     - Today
   * - ``messages.create``
     - —
     - ``add_global_message`` (plus the internal-address check in
       ``guard_sender``, which stays a guard)
   * - ``messages.view`` / ``.edit`` / ``.delete``
     - all, own
     - ``{view,change,delete}_global_message``, ``list_global_message``;
       ``is_creator``. Attachments follow the message.
   * - ``mail.addresses.manage``
     - —
     - ``{add,change,delete,view}_emailaddress``
   * - ``mail.delivery.manage``
     - —
     - ``{view,change,add,delete}_maildeliverystate``,
       ``{view,change}_deliveryattempt``

**Other areas**

.. list-table::
   :header-rows: 1
   :widths: 30 15 55

   * - Capability
     - Scopes
     - Today
   * - ``equipment.inventory`` / ``equipment.lending``
     - —
     - ``manage_inventory`` / ``manage_lending``. The 64 default codenames are
       dropped.
   * - ``website.manage``
     - —
     - the 24 ``startpage.{add,change,delete,view}_{post,section,faq,link,image,memberonpost}``
       (granularity: D7)
   * - ``feedback.view`` / ``feedback.manage``
     - —
     - ``view_feedback`` / ``change_feedback``, ``delete_feedback``
   * - ``events.manage``
     - —
     - ``ludwigsburgalpin.*_termin``
   * - ``accounts.view`` / ``accounts.manage``
     - —
     - ``logindata.view_logindatum`` / ``{add,change,delete}_logindatum``
   * - ``accounts.registration_passwords``
     - —
     - ``logindata.*_registrationpassword``
   * - ``accounts.tokens``
     - —
     - ``logindata.create_personalaccesstoken``
   * - ``roles.view`` / ``roles.manage``
     - —
     - ``logindata.*_authgroup``; ``members.*_permissionmember``,
       ``members.*_permissiongroup`` (the ACL editors become role editors)
   * - ``audit.view``
     - —
     - new (#661)

2.4 What disappears
===================

* **The ``auth.Permission`` / ``auth.Group`` machinery** as a source of
  authorization. That means ``user_permissions``, ``groups``, ``ModelBackend.has_perm``,
  ``rules.permissions.ObjectPermissionBackend`` and the ``rules`` dependency. ``auth.Group``
  rows become roles in the migration (3.1). Afterwards the tables are just unused Django
  tables (``auth`` must stay installed for ``User``).
* **Every** ``Meta.permissions``, ``Meta.rules_permissions`` and
  ``CommonModel.Meta.default_permissions``. After the change, models declare
  ``default_permissions = ()``, so no new ``Permission`` rows are created.
* **The ``logindata`` proxies** ``AuthGroup`` and ``LoginDatum``, and their
  codenames. With the admin gone, nothing needs a second app label for users
  and groups. The account API reads ``User`` and the role API reads ``Role``.
* **The finance proxies** ``StatementOnExcursionProxy``,
  ``StatementUnSubmitted``, ``StatementSubmitted``, ``StatementConfirmed``,
  ``Bill*Proxy`` and their managers, once nothing checks their codenames. What
  they encoded (stage, excursion vs free statement) is a filter on
  ``Statement``.
* ``PermissionMember``, ``PermissionGroup`` and their 16 M2M tables.
* ``*/rules.py`` (except the ``may_approve`` routing, which moves into
  ``finance``), ``contrib/rules.py``, ``contrib/permissions.py``,
  ``Member.filter_*_by_permissions``, ``Member.may_*``, ``member_acl_q``.
* ``logindata/rights.py``'s codename arithmetic and ``member_has_rights``. Replaced
  by the scope-aware escalation check (2.7).
* The raw ``permissions`` list in ``/me``, and ``usePermissions().can/canAny``
  in the SPA.
* The unused codenames above (``may_manage_waiting_list``,
  ``may_edit_submitted_statements``, ``submit_mails``, all
  ``*_global_*`` of proxies/inlines, every ``auth.*``, ``material.*``,
  ``oauth2_provider.*``, ``django_celery_beat.*``, ``jet.*``, ``admin.*``,
  ``contenttypes.*``, ``sessions.*``) are not migrated. The migration reports any
  that are granted (3.1).

2.5 Per-user permissions
========================

**Recommendation: roles only (D3).** Every right an account has comes from a
role it holds, directly or through a member group or OIDC. That keeps "why may
Anna do this?" answerable in one place, and the SPA has nothing like the
admin's per-user picker to rebuild. A one-off grant is a role with one member
("Anna: Klettertreffs"), and the editor makes that cheap (2.8). The migration
turns each account's distinct set of ``user_permissions`` into such a personal role. If an existing role has exactly the same grants, it reuses that role instead.

2.6 OIDC
========

A role gets ``oidc_groups: list[str]``. On every OIDC login, ``update_user``
(``logindata/oidc.py:101``) sets the account's ``source="oidc"`` assignments to
exactly the roles whose ``oidc_groups`` intersect the ``groups`` claim. It never
touches ``manual`` or ``migration`` assignments, which mirrors what #448 does for the
flags. ``[oidc] group_staff`` becomes the ``oidc_groups`` of the base role that
grants ``kompass.use`` (D2). ``group_superuser`` keeps setting
``is_superuser``. For a section whose provider has no groups, nothing changes:
roles are assigned in Kompass.

2.7 Escalation check and audit
==============================

**Escalation** (replaces ``logindata/rights.py``): an actor with
``roles.manage`` may create, change, assign or unassign a role only if **each
grant of the role is covered by one of the actor's own grants**: the same
capability with a scope at least as wide (scope order in 2.1). Taking over an
account (password, linking a member, login invitation) needs the actor to cover
every grant the target holds, including those through member groups. This is
the same rule as today. Leadership no longer needs the "only a superuser"
special case, because it is part of the grants and can be compared like the
rest. The editor shows *why* a role can't be assigned ("Dir fehlt:
Mitglieder bearbeiten (alle)").

**Audit (#661, PRs #488–#490).** The ``access`` models are captured like any
other model, and three domain events make the log readable:
``access.role_changed`` (the grant diff: capability, scope before → after),
``access.assigned`` / ``access.unassigned`` (subject, role, source, validity).
The data migration records one ``access.migrated`` event per role with its
origin (the ``auth.Group``, the per-user set, or the ACL row). On top of that, a
read-only ``GET /api/access/holders?capability=…`` answers "who may do X, and
through which role". Today that needs a manual join over five tables. It also
feeds the finance ``permission_holders``.

2.8 How the SPA edits it
========================

* **Rollen** (replaces "Berechtigungsgruppen" and both ACL inlines). The list shows the
  name, number of holders and OIDC groups. The detail has one section per area
  (Mitglieder, Ausfahrten, Finanzen, …) with one row per capability: a checkbox,
  and for scoped capabilities a scope dropdown ("alle", "meine Gruppen",
  "meine Ausfahrten", "eigene", "nur ich selbst", "bestimmte Gruppen…"). Labels
  and help texts come from the capability registry via ``GET
  /api/access/capabilities``, so the SPA hard-codes no capability names in the editor.
* **Holders**, on the role page and on the user page: accounts, member groups,
  validity dates, source (OIDC assignments read-only).
* **Member and group pages** show "Rechte über diese Gruppe": the roles whose
  ``groups`` scope names it. This replaces the ID lists of
  ``PermissionGroupOut``.
* **``/me``** returns ``capabilities: {"members.view": ["led_groups", "self"],
  …}`` instead of the codename list. ``can(...)`` becomes ``capable(...)`` for the
  remaining ~60 nav and button checks. Per-object ``permissions`` flags stay
  as they are.

2.9 Alternatives considered
===========================

All three are full redesigns. None keeps today's structures.

**A. Roles with scopes (recommended).** Described above.

* \+ Few, readable concepts: a maintainer reads one role and knows what it
  grants. Easy to audit and to show in the SPA.
* \+ Leadership becomes a scope, so new groups and new leaders need no edits.
* \+ Cheap: 3 queries per request, set logic per object, id-list filters.
* − Fixed scope kinds. A new kind of relation ("leaders of the Bezirk") needs
  code. In a section tool that's a feature, but it is a limit.
* − Explicit-member scopes (``members``) are a small ACL inside the model. D4
  decides whether to keep them.

**B. Capability ACLs per object.** Generalize ``PermissionMember`` to every
model: rows of ``(subject, capability, object)``.

* \+ Maximally flexible. Any single object can be shared with anyone.
* − Exactly today's problem at a larger scale: rights live in thousands of rows,
  "who may see member X" means a join, new objects need rows (who creates them?),
  and nobody can review it. List filtering is a subquery per source.
* − Leadership would have to be copied into ACL rows and kept in sync.

**C. Relationship-based (Zanzibar-lite).** Store tuples like
``group:3#leader@member:5``, ``member:9#in@group:3`` and define permissions as
rewrite rules (``member.viewer = in.group.leader ∪ …``), evaluated by a small
check/expand engine.

* \+ Uniform and very expressive. New relations are config, not code.
* − Group membership, leaders, excursion leaders and creators are already in the
  domain tables. Tuples would duplicate them and need syncing on every
  change, or the engine would need computed relations, which is option A with
  more machinery.
* − List queries ("all members I may view") need a reverse expansion or a
  materialized index. That is real engineering for ~100 accounts per section.
* − Harder for a single maintainer to read and debug.

**Recommendation: A.** It takes C's one good idea, deriving access from
relations rather than storing it, and keeps the relations in the domain
tables where they already are.


*****************************************
3. Migration
*****************************************

3.1 Data migration
==================

One ``RunPython`` migration in the new ``access`` app. It reads the old tables and
writes roles. Nothing old is deleted in it, so it can be re-run and compared.

1. **Each ``auth.Group``** becomes a ``Role`` with the same name. Its permissions
   map through the table in 2.3. Its users get ``Role`` assignments
   (``source=migration``).
2. **Each account's ``user_permissions``** becomes a personal role, or reuses an
   identical one (2.5).
3. **Each ``PermissionGroup``** row on group G becomes a role "Rechte der
   Gruppe G". Each non-empty field becomes a grant: ``view_groups={H}`` →
   ``members.view@groups(H)``, ``view_members={m}`` → ``members.view@members(m)``.
   The role is assigned to **member group G**.
4. **Each ``PermissionMember``** row on member M becomes a personal role with
   the same grants, assigned to M's account. If M has no account, the
   right is currently dormant: it's assigned anyway and becomes active when an
   account is linked, which is today's behaviour too.
5. **A base role "Kompass"** with ``kompass.use``, ``members.{list,view,edit}@self``,
   ``members.delete@self`` (until D9), ``trainings.{view,edit}@self``,
   ``statements.{view,edit,delete}@own+led_excursions``,
   ``excursions.{view,edit,delete}@led_excursions``,
   ``waitinglist.view@led_groups`` and ``messages.{view,edit,delete}@own``. It is
   assigned to every ``is_staff`` account. These are the relation-based rights
   that today come from the predicates and apply to everyone with a member.
   ``statements.create`` is *not* in it. ``rules.is_staff`` allows it for everyone,
   but the API also wants ``add_global_statement``, so it comes from that
   codename's mapping.

   Two of today's rights are **list-only** and can't be expressed, because a
   scope grants list and detail together: a leader's own groups in
   ``GET /groups`` (detail 403) and their groups' registrations in
   ``GET /registrations`` (detail only with an ACL, although the
   "new registration" mail sends the leader a link to the detail,
   ``members/models/member.py:471``). The migration can either grant both, or neither. This is
   PQ1, and it must be answered before phase 2. Whichever it is, it is listed as an
   intended difference in the parity test.
6. **Lossy merges.** Where several old codenames become one capability
   (``website.manage``, ``catalogue.manage``, ``mail.delivery.manage``,
   ``accounts.manage``, …), a role gets the capability only if it held
   **every** codename that has an effect. Partial sets are **refused**: the
   migration stops and lists them. Phase 0 runs the report first, so the
   operator resolves them beforehand (split the capability, or change the group).
   That way nobody silently gains or loses access.
7. **Ignored codenames** (2.4) that are granted somewhere are listed in the
   report, not migrated.

3.2 Parity proof
================

Two layers. Both compare the **old evaluator** (today's
``user.has_perm`` + ``scope_queryset`` + the hand-scoped lists, kept as
``access/legacy.py`` until phase 6) with the **new one**, for every
``(user, capability, object)`` triple.

**Test (CI).** ``access/tests/parity.py`` builds a fixture with these accounts:
superuser, no member, plain member, the six default groups
(``Standard``, ``Finance``, ``Waitinglist``, ``Trainings``, ``Registrations``,
``Material``), the benchmark office account, a group leader without ACL, a
group leader with a ``PermissionGroup`` ACL, a member with a
``PermissionMember`` ACL on one member and one group, an excursion
``jugendleiter``, a statement creator, an OIDC staff account and an inactive
account. The objects are: members inside and outside the led groups and the
ACL groups, an unconfirmed registration, waiters with and without an invitation to a
led group, excursions led directly or by group, statements in every status
(free and on an excursion), bills, messages sent and unsent, trainings, and
emergency contacts. Each old check (every ``*_obj_*``, every global codename the
API checks, every list) is mapped to its new capability. The test asserts
``old == new`` for every triple and every list, **except a named list of
intended differences**, each tied to a decision below (for example "group leader
sees led-excursion statements in the list"). The existing
``contrib/tests_permission_flags.py`` (#484, ~670 flag/endpoint pairs) keeps
running unchanged on top.

**On production data.** ``manage.py access_parity`` runs the same comparison
read-only against the live database (all accounts × a sample of each model,
and every list in full) and prints the differing triples. Christian runs it on
Heidelberg and Ludwigsburg before the switch. Zero unexplained differences is
the gate for phase 3.

3.3 Product questions
=====================

Each is one checkbox in the new model. The migration keeps **today's**
behaviour, and Christian decides whether to change it afterwards, as a visible,
audited role edit and not a code change.

PQ1, group leaders viewing their own group
   Today they see their group's registrations and the group in lists, but
   not the members (without an ACL), not the registration detail (without
   ACL), and not the group detail (403). In the new model,
   ``members.view@led_groups``, ``registrations.manage@led_groups`` and
   ``groups.view@led_groups`` in "Jugendleiter*in". Leaders get the
   registration mail with a link to the detail they can't open. Because the
   list-only rights can't be carried over (3.1, step 5), this one has to be
   answered **before** phase 2. *Recommended:* grant
   ``registrations.manage@led_groups`` and ``groups.view@led_groups`` in the
   base role, and decide ``members.view@led_groups`` separately (it exposes
   the children's full records).

PQ2, excursion leaders creating statements
   Today it needs ``add_global_statement`` (in "Standard" since ``0045``)
   **and** leading the excursion (``add_obj_statementonexcursionproxy`` →
   ``is_leader``, ``finance/api/guards.py:81``). Leading alone isn't enough. In the new model it is
   ``statements.create@led_excursions``. The migration grants it exactly to
   ``add_global_statement`` holders. Putting it in the base role (every leader
   may) is a one-checkbox change.

PQ3, board seeing drafts
   Today ``view_global_statement`` (in "Finance") shows drafts too.
   ``view_global_statementunsubmitted`` only matters in the admin. A board
   member who should check submitted statements but not read drafts can't be
   expressed in the API today. In the new
   model, ``statements.view@all`` with or without ``statements.view_drafts``.
   The migration gives ``view_drafts`` to every ``view_global_statement`` holder,
   which is parity.

.. _permissions_redesign/phases:

3.4 Phases
==========

.. list-table::
   :header-rows: 1
   :widths: 6 44 20 30

   * - #
     - PR
     - Risk
     - Depends on / notes
   * - 0
     - ``manage.py access_report``: read-only dump of today's grants (groups,
       per-user, ACL rows, leaders, unused or lossy codenames) as text/JSON.
     - none
     - Independent of E1. Run on Heidelberg/Ludwigsburg, then answer D4, D7.
   * - 1
     - ``access`` app: models (``Role``, ``Grant``, ``RoleAssignment``),
       capability registry, adapters, ``Grants`` evaluator, ``access/legacy.py``.
       Not wired anywhere. Unit tests.
     - low
     - Independent of E1.
   * - 2
     - Data migration (3.1), parity test and ``access_parity`` (3.2).
       Still not wired.
     - medium (data)
     - Needs 0 answered. Independent of E1.
   * - 3
     - Switch the API: guards call ``check``, lists call ``q``, flags and
       ``/me`` capabilities read ``Grants``. A setting ``[access] engine =
       legacy | shadow | roles``. ``shadow`` evaluates both, answers with
       legacy, and logs every mismatch as an audit event. Run ``shadow`` for one
       release, then ``roles``.
     - **high**, mitigated by shadow mode and the production parity run
     - **After E1**. While the admin still edits groups and ACLs, the new
       tables would go stale. Alternatively, the migration is re-run at the
       switch and the admin's permission and ACL pages are made read-only.
   * - 4
     - SPA: "Rollen" editor, holder lists, ``/me`` capabilities, replace the
       ~60 ``can("…")`` checks, drop the ACL inlines.
     - medium
     - After 3.
   * - 5
     - OIDC role mapping (2.6), escalation check (2.7), audit events, holders
       endpoint, ``permission_holders`` on grants. D2 (``is_staff``).
     - medium
     - After 3. Audit events need #488–#490.
   * - 6
     - Removal: ``rules`` dependency, ``rules_permissions``, ``*/rules.py``,
       ``PermissionMember``/``PermissionGroup``, ``logindata`` and finance
       proxies, ``Meta.permissions``, ``default_permissions = ()``,
       ``access/legacy.py``, the raw ``permissions`` in ``/me``.
     - medium (mechanical, large)
     - After E1 and 3–5. The historic migrations ``members/0010``, ``0043``,
       ``0045`` call ``create_permissions`` and ``Permission.objects.get`` for
       codenames of models that will be deleted. Their lists must be trimmed, or
       fresh databases fail to migrate.

Every phase except 3 and 6 changes no behaviour. Phase 3 changes none either, proven
by 3.2. The behaviour changes come later, as role edits for PQ1–PQ3.

.. _permissions_redesign/decisions:

*****************************************
4. Decisions needed
*****************************************

D1
   Roles with scopes (A) over per-object ACLs (B) and Zanzibar-lite (C).
   *Recommended: A.*
D2
   Kompass access: keep an explicit ``is_staff``-like flag, or derive it from
   holding a role with ``kompass.use``? *Recommended: derive it.* One fewer
   concept, and OIDC's ``group_staff`` maps onto the base role.
D3
   Per-user permissions: keep direct grants, or roles only? *Recommended: roles
   only*, with personal roles created by the migration.
D4
   Explicit-member scope (``members(…)``, from ``PermissionMember.*_members``):
   keep, or drop once the phase-0 report shows nobody uses it?
   *Recommended: decide on the report.*
D5
   Merge finance ``RoleAssignment`` (``kassenwart``, …) into roles, so one
   role both grants ``statements.process`` and is what the ruleset routes
   approvals by? *Recommended: yes*. It removes the "role that grants nothing"
   split, and assignments already have validity dates.
D6
   Merge ``may_invite_as_user`` and ``may_set_auth_user`` into
   ``members.manage_logins``? *Recommended: yes*, if the report shows they're
   granted together.
D7
   Granularity of ``website.manage`` (one vs per CMS area),
   ``catalogue.manage``, ``mail.delivery.manage``. *Recommended: one each,
   unless the report shows partial grants.*
D8
   Keep the ``list`` vs ``view`` distinction for members ("einfache" vs
   "normale Anzeigeberechtigung")? *Recommended: keep*, the user manual relies
   on it.
D9
   Members may delete **their own** member record today (``may_delete`` is true
   for oneself, so ``DELETE /api/members/{own id}`` succeeds for any
   account with a member). Keep this in the migration for parity and remove it as the first
   role edit? *Recommended: remove* (not part of this proposal's parity).
PQ1–PQ3
   The three product questions in 3.3.
