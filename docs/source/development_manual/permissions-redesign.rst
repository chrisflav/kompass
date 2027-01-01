.. _development_manual/permissions_redesign:

###########################################
Permission model redesign (proposal)
###########################################

.. note::

   This was written as a **design proposal**; section 1 describes the model
   before the redesign. **Status (after 3.1.1):** phase 0 (``manage.py
   access_report``), phase 1 (the ``access`` app, see
   :ref:`development_manual/access`) and phase 2 (the import with its
   before/after comparison, the parity tests) are implemented, and so is the
   core of phase 3: every access decision of the API, the protected media, the
   generated documents and the notifications is made by ``access.policy`` from
   roles. The old tables stay where rights are edited until the role editor
   (phase 4); each change is imported into roles at once (``access.sync``).
   What remains of phase 3 and the later phases is listed in
   :ref:`permissions_redesign/phases`. The decisions are collected in
   :ref:`permissions_redesign/decisions`; D4, D6 and D7 were settled on the
   phase-0 report of the Ludwigsburg database (2027-01-01), see there.

   File and line references are to ``main`` at ``20d9ae74`` (2026-12-09).
   Second revision (2026-12-10), after an independent review: transaction and
   approval mapping, stage locks, registrations, the escalation check, the
   parts of today's model the first draft missed (1.8), the finance ruleset API
   (2.9), two more alternatives (2.11) and a full codename reconciliation
   (appendix A). Third revision (2026-12-10), after a re-review of the
   decided version: the categories and trainings are split so that the
   default groups import without partial sets, the migration-time import only
   reports, ``statements.move_excursion`` stays separate (D10), the finance
   role assignments get a migration step (D5), and superusers without
   ``is_staff`` keep having no Kompass access.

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
* Stage locks are mixed into the permission, and **which right was used
  decides whether the lock applies**. ``Statement.change_obj``
  (``finance/models.py:199``) is ``change_global_statement | (not_submitted &
  (is_creator | leads_excursion))``: the creator and the leaders may change a
  draft only, and a submitted statement can be changed *only* through the
  global grant. That is what the transaction endpoints rely on
  (``guard_transaction_inline``, ``finance/api/guards.py:133-159``, and
  ``guard_edit_transaction`` for ``PATCH``, #486): ``*_transaction`` plus
  ``change_obj_statement`` on a submitted statement means
  ``change_global_statement``, and ``process_statementsubmitted`` alone is
  not enough. Bills of a submitted statement likewise need
  ``change_global_statement`` **and** ``process_statementsubmitted``
  (``guard_change_bill``, ``guards.py:245-265``).

  Where the lock lives differs per action. For *change*, the API repeats it in
  a guard (``guard_statement_draft``, ``guards.py:92``, called by
  ``guard_change_statement`` and ``guard_upload_proof``), so there it is
  checked twice. For *delete*, it lives **only** in the rule:
  ``delete_obj`` is ``not_submitted & (…)`` (``finance/models.py:202``), and
  ``guard_delete_statement`` / ``guard_delete_bill`` (``guards.py:109,273``) add
  no stage check of their own. Removing the rule without moving the lock would
  make submitted statements deletable.

1.5 How the API enforces them
=============================

* ``authorize(request, perm, obj=None)`` / ``authorize_any`` /
  ``get_authorized`` (``contrib/api/perms.py:74-104``) call ``user.has_perm``.
  The ``perm`` is sometimes a rules codename (``members.change_obj_member``),
  sometimes a global codename (``finance.process_statementsubmitted``), and
  sometimes both in sequence (``guard_invite_as_user``: ``may_invite_as_user``
  **and** ``view_obj_member``).
* ``scope_queryset(user, qs, model)`` (``contrib/permissions.py:11-39``) builds
  ``list_global_<model>`` / ``view_global_<model>`` from strings.
  ``list_global`` **without** ``view_global`` is a list-only right: every row
  is listed, annotated ``_viewable``, and the detail still asks ``view_obj``.
  This exists for every model listed through ``scope_queryset``: members,
  excursions, trainings, waiting list, statements (the bill list then hides
  the proofs, ``finance/api/router.py:553-567``) and messages. Without them,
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

1.8 Other places that decide access
===================================

The first draft of this proposal only looked at the API's endpoints. These
places decide access too, and the redesign has to cover them:

**Protected media** (``jdav_web/views.py:204-250``, #446). Uploaded files are
served by directory. ``OWNED_MEDIA`` maps each directory to the model holding
the file and the object checks for it, asked with ``user.has_perm``
(``may_view_file``):

* ``member_documents``, ``registration_forms``, ``people``:
  ``view_obj_member`` on the member, and for an unconfirmed registration also
  ``view_obj_memberunconfirmedproxy`` (``_member_permissions``). ``people``
  images of members published on the website are public;
* ``training_forms``: ``view_obj_membertraining`` on the *member* (the
  inline-era rule) or the member checks above;
* ``bill_images``: ``view_obj_statement`` on the bill's statement;
* ``attachments``: ``view_obj_message`` on the message.

``STAFF_MEDIA`` (``equipment``, ``icons``, ``markdownx``) is served to anyone
with Kompass access (``_may_use_kompass``, i.e. ``is_staff``),
``PUBLIC_MEDIA`` to anyone. The bill and training lists in the API decide the
same per row (``finance/api/router.py:546-567``,
``members/api/router.py:611``).

**Document generation** (``members/api/documents.py``). Member lists, crisis
intervention lists and the other excursion and note-list documents call
``_authorize_view_members`` (``documents.py:101-123``): ``view_global_member``
(line 112), or every member on the list matches
``member_acl_q("view", unconfirmed=True)``. That is ``view_obj_member``,
including unconfirmed members on a list through the ACL, decided in one
query. The crisis list from a selection also needs ``add_global_freizeit``
(``documents.py:394``), the group documents ``members.view_group``
(``documents.py:171,182``).

**"May change" filters for the selection endpoints**
(``members/api/selection.py:115,136``). ``CommonModel.filter_queryset_by_change_permissions``
(``contrib/models.py:29-40``) is ``change_global_<model>`` or a per-model
member filter: ``Freizeit`` uses the led-excursions filter
(``excursion.py:531``), ``Message`` the creator filter plus ``sent=False``
(``mailer/models.py:325-331``). ``MemberNoteList`` overrides the whole method
(``members/models/member_note_list.py:31-37``) with the **plain** codename
``members.change_membernotelist``, not a ``*_global_*`` one.

**Account setup** (``initial_user_setup``, ``logindata/models.py:293-303``).
When a member sets up their login (registration link, ``logindata/views.py:99``
and ``logindata/api/router.py:102``), the new account gets ``is_staff = True``
and is added to the ``auth.Group`` **named** ``"Standard"``. If no group has
that name, the setup fails and no account is created. Renaming the group in
the SPA breaks every login invitation.

**Account flags in the SPA** (``logindata/api/admin_schemas.py:101-102``,
``admin_router.py:218-250``). ``PATCH /api/logindata/users/{id}`` edits
``is_staff`` and ``is_superuser``. ``is_superuser`` may only be changed by a
superuser (line 226). ``is_staff`` may be changed by anyone with
``change_logindatum`` who passes ``_guard_account``. No escalation check looks at what
``is_staff`` brings (sign-in, every relation-based right, ``STAFF_MEDIA``).
With OIDC, both flags are overwritten at the next login anyway (1.6).

**The finance ruleset API** (``finance/rules_api.py``). A ruleset declares
``permissions: tuple[str, ...]`` (``rules_api.py:691``), codenames that its
rules read through ``ctx.permission_holders(codename)``. The engine resolves
them before evaluation with ``finance.engine.context.permission_holders``
(``context.py:109-131``): members whose account holds the codename directly,
through an ``auth.Group``, or as superuser, **as of now**. The Heidelberg
reference ruleset declares ``APPROVER_PERMISSION =
"finance.process_statementsubmitted"`` (``finance/rulesets/heidelberg/__init__.py:72,107``)
and lets anyone holding it sign (line 358, no conflict-of-interest rule). The
engine imports that constant itself (``finance/engine/statements.py:43,630``)
and ``finance_upgrade_check`` names the same codename
(``finance/management/commands/finance_upgrade_check.py:29``). Codenames are
therefore part of the **published ruleset interface** (``CONTEXT_VERSION =
1``, ``rules_api.py:85``), next to ``ctx.role_holders(role)``, which reads the
dated finance ``RoleAssignment`` rows (``finance/store.py:350``).

**Error bodies.** ``authorize`` raises ``PermissionDenied(perm)``, so a 403's
``detail`` is the codename (``contrib/api/perms.py:80-81``). The SPA's
"no access" page and tests read it (``frontend/src/components/noAccess.test.tsx``).

1.9 Pain points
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
   stays as break-glass (every capability except ``kompass.use``, scope
   ``all``), set by OIDC, ``manage.py`` or another superuser in the SPA (D14).
   A superuser still needs the base role to use Kompass, as today a superuser
   still needs ``is_staff`` (2.10).

Capability
   A verb on an area, defined **in code** in one registry
   (``access/capabilities.py``), with a German label and help text for the
   editor. About 60 in total (table in 2.3), instead of 419 codenames. A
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

   Scopes are **not** a chain. ``self`` and ``own`` cover different kinds of
   object (the member record vs things the member created), ``led_groups``
   changes whenever leadership changes and is not comparable with
   ``groups(H)``, and ``led_groups`` vs ``led_excursions`` cover different
   objects again. The only order used is: ``all`` covers every scope, each scope
   covers itself, ``groups(A)`` covers ``groups(B)`` if ``A ⊇ B``, and
   ``members(A)`` covers ``members(B)`` if ``A ⊇ B`` (2.7).

Role
   A named set of *grants* (capability + scope). Examples: "Jugendleiter*in",
   "Geschäftsstelle", "Kassenwart*in", "Materialwart*in", "Vorstand". A role
   can also carry ``oidc_groups`` (provider group names that confer it, 2.6)
   and a ``key`` for the finance rules (D5).

Role assignment
   ``(role, subject, valid_from, valid_to, source, comment)``, where
   ``subject`` is an **account**, a **member** or a **member group** (everyone
   in the Jugendgruppe gets the role). ``source`` is ``manual``, ``oidc`` or
   ``migration``. The dates make rights expire and give the finance rules the
   history they need ("who was treasurer on 2026-03-01").

   The subject has to be able to be a **member**, not only an account, because
   the finance role assignments that D5 merges in (3.1, step 9) name members,
   and past treasurers often have no account (any more). A member assignment
   grants its capabilities through the member's account if there is one and
   to nobody otherwise, and it always counts for the ruleset's
   ``role_holders`` (2.9), which routes by member. Ending an assignment sets
   ``valid_to`` instead of deleting the row, so the history stays. Phase 1
   builds the models this way from the start.

Relation
   Facts the scopes are computed from: ``Group.leiters``,
   ``Freizeit.jugendleiter``, ``created_by``, ``Member.group``. They stay
   domain data. The access module reads them but never copies them.

List vs view
   Every area listed through ``scope_queryset`` today has a list-only right
   (``list_global_<model>``, 1.5). Each such area gets a ``<area>.list``
   capability next to ``<area>.view``: ``list`` puts the row into the list
   (brief fields only, ``permissions.view`` false), ``view`` opens the detail and
   implies ``list``. ``list`` takes the same scopes as ``view``, so the list-only
   rights of leaders (their groups in ``GET /groups``, their groups'
   registrations in ``GET /registrations``) are expressible too, and the
   migration can carry them over exactly (3.1, PQ1).

**Stage locks are not permissions, but statements need two edit rights.** "A sent message can't be changed" and "the youth-leader group can't be
deleted" are state rules of the object. The guard checks them *after* the
capability, as the #484 guards already do, and they raise ``ValidationError``
(422), not 403.

Statements need more than that, because today the lock depends on *how* the
right was granted (1.4): the creator and the excursion leaders may change a
draft only, and only ``change_global_statement`` reaches a submitted
statement. The target keeps that as two capabilities rather than as a rule
about scopes:

* ``statements.edit`` (scopes ``all``, ``own``, ``led_excursions``) is
  **drafts only**, whatever the scope. The draft lock is a guard
  (``guard_statement_draft``), as today.
* ``statements.edit_submitted`` (no scope, i.e. every statement) is the
  separate right to change a submitted, unconfirmed statement: its bills'
  review fields together with ``statements.process``, and its transactions
  together with ``transactions.edit``. It is what ``change_global_statement``
  means on a submitted statement today.

So an approver who holds ``statements.process`` but not
``statements.edit_submitted`` can't touch the bills or transactions of a
statement they created and submitted. Holding ``process`` and
``edit@own`` together does not open it either, because ``own`` never reaches a
submitted statement. That is today's behaviour (four-eyes as far as the
permissions go). Whether a holder of ``edit_submitted`` should be refused on
their *own* statements is a new rule, not parity (PQ4). The alternative,
"scope ``all`` works in every stage, ``own``/``led_*`` only on drafts", says
the same with one capability fewer, but hides a stage rule inside the meaning
of a scope, which nobody editing a role would guess (D10).

Delete has no such split: nobody may delete a submitted statement or its
bills today. Because that lock lives only in the rule today
(``finance/models.py:202``), phase 3 adds it to ``guard_delete_statement`` and
``guard_delete_bill`` **before** the rule goes away. The parity test has a
case for it.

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
  a list/detail mismatch like the ones in 1.9.

This replaces ``has_global_perm``, ``memberize_user``, every predicate in
``*/rules.py`` (except ``finance.rules.may_approve``, which is ruleset routing,
not access), every ``rules_permissions`` table, ``scope_queryset``,
``filter_queryset_by_permissions``, ``filter_queryset_by_change_permissions``,
``member_acl_q``, ``Member.may_*``, ``may_view_field``,
``MemberNoteList.filter_queryset_by_change_permissions``, the ``has_perm``
calls in ``may_view_file`` (protected media) and ``_authorize_view_members``
(documents), and the ``ObjectPermissionBackend``. The **guards** from #484 stay and keep producing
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
     - ``is_staff`` (API gate, ``rules.is_staff``, ``STAFF_MEDIA`` and the
       redirect in ``media_owned``). See D2 and 2.10. Not implied by
       ``is_superuser``: the API refuses a superuser without ``is_staff``
       today (``has_kompass_access``, ``contrib/api/auth.py:56-58``).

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
       (``view_global_member``), member documents and photos (protected
       media), and every generated member list (``_authorize_view_members``,
       ``documents.py:101-123``). On an unconfirmed member the same scopes
       apply, as ``member_acl_q(..., unconfirmed=True)`` does today.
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
     - ``may_change_member_group``. Roles can be assigned to member groups,
       so this is checked like a role assignment (2.7).
   * - ``members.edit_organizational``
     - —
     - ``may_change_organizationals`` (view and write gate)
   * - ``members.view_qualifications``
     - —
     - ``may_see_qualities`` (field, youth-leader search, nav)
   * - ``members.confirm_dav``
     - —
     - ``confirm_dav_membership`` (``guard_confirm_dav_membership``: confirming
       a member's DAV membership number and taking it back, plus
       ``view_obj_member``). The **four-eyes rule** stays in the guard, not in
       a scope: nobody confirms their own membership, unless a superuser. The
       office's link from the daily digest needs no capability. In the
       "Geschäftsstelle" template.
   * - ``members.manage_logins``
     - scoped like ``members.view``
     - ``may_invite_as_user`` + ``view_obj_member``; ``may_set_auth_user``
       (field gate ``user``, ``schemas.py:305,311``) (D6: merge the two?).
       Linking an account is taking it over (2.7).
   * - ``registrations.list``
     - all, led_groups, groups, members
     - ``may_manage_all_registrations``; the led-groups list scope
       (``router.py:467-473``), which is list-only today
   * - ``registrations.view``
     - all, led_groups, groups, members
     - ``may_manage_all_registrations``; ACL ``view_*`` through ``may_view``
       on ``MemberUnconfirmedProxy`` (``view_obj_memberunconfirmedproxy``,
       ``router.py:488``, ``inlines_member.py:232``, protected media)
   * - ``registrations.manage`` (edit, confirm)
     - same
     - ``may_manage_all_registrations``; ACL ``change_*`` through ``may_change``
       (``change_obj_memberunconfirmedproxy``, ``guards.py:292``)
   * - ``registrations.delete``
     - same
     - ``may_manage_all_registrations``; ACL ``delete_*`` through
       ``may_delete`` (``delete_obj_memberunconfirmedproxy``, ``guards.py:301``).
       The proxy's plain ``*_memberunconfirmedproxy`` codenames are dropped.
   * - ``waitinglist.list``
     - all
     - ``list_global_memberwaitinglist`` (list-only, ``router.py:940``)
   * - ``waitinglist.view``
     - all, led_groups
     - ``view_global_memberwaitinglist``;
       ``is_leader_of_relevant_invitation`` (led_groups = invited to a led
       group; ``view_obj_memberwaitinglist``, ``router.py:954``,
       ``inlines_group.py:369``)
   * - ``waitinglist.manage`` (invite, edit, delete, add)
     - all
     - ``{add,change,delete}_global_memberwaitinglist``. Also every
       ``*_global_invitationtogroup`` (no API check today).
   * - ``groups.list``
     - all, led_groups
     - ``members.view_group``; the led-groups list scope
       (``router.py:220-225``), which is list-only today
   * - ``groups.view``
     - all, led_groups
     - ``members.view_group`` (detail, group documents
       ``documents.py:171,182``)
   * - ``groups.manage`` (create, edit, delete, **leaders**)
     - —
     - ``add_group``, ``change_group``, ``delete_group``. Editing
       ``leiters`` changes ``led_groups`` scopes, so it is checked like a role
       assignment (2.7).
   * - ``trainings.list``
     - all
     - ``list_global_membertraining`` (list-only). The list today also follows
       the member *list* ACL (1.4); that is intended difference X1 (3.2).
   * - ``trainings.view``
     - all, self
     - ``view_global_membertraining``; ``is_oneself`` (``view_obj_membertraining``
       on the member, ``guards.py``, ``training_forms`` media)
   * - ``trainings.edit`` (create, edit)
     - all, self
     - ``{add,change}_global_membertraining``; ``is_oneself``
       (``guard_create_training``, ``change_obj_membertraining``,
       ``guards.py:188``, ``inlines_member.py:474,489``, ``router.py:652-705``)
   * - ``trainings.delete``
     - all, self
     - ``delete_global_membertraining``; ``is_oneself``
       (``delete_obj_membertraining``, ``guards.py:192``). Separate from
       ``edit`` because the default group "Trainings" holds add and change
       but not delete (3.1, step 6; D7).
   * - ``trainings.record_success``
     - —
     - ``manage_success_trainings``
   * - ``training_categories.view`` / ``training_categories.manage``
     - —
     - ``view_trainingcategory`` (``guard_view_training_categories``, the
       pickers) / ``{add,change,delete}_trainingcategory``
       (``router.py:1279-1309``)
   * - ``activity_categories.view`` / ``activity_categories.manage``
     - —
     - ``view_activitycategory`` (``guard_view_activity_categories``) /
       ``{add,change,delete}_activitycategory`` (``router.py:1235-1265``).
       Split from the training categories because the default group
       "Trainings" holds every training-category codename and no
       activity-category one (3.1, step 6; D7). ``view`` stays a capability
       of its own: today the pickers are only for holders of the view
       codename, which the group "Standard" doesn't have.
   * - ``klettertreff.view`` / ``klettertreff.manage``
     - —
     - ``view_klettertreff`` / ``{add,change,delete}_klettertreff``
   * - ``notelists.view`` / ``notelists.manage``
     - —
     - ``view_membernotelist`` / ``{add,change,delete}_membernotelist``.
       ``manage`` is also the "may change" filter of the selection endpoints
       (``MemberNoteList.filter_queryset_by_change_permissions``, plain
       ``change_membernotelist``).

**Excursions**

.. list-table::
   :header-rows: 1
   :widths: 30 15 55

   * - Capability
     - Scopes
     - Today
   * - ``excursions.list``
     - all
     - ``list_global_freizeit`` (list-only, ``router.py:325``)
   * - ``excursions.view``
     - all, led_excursions
     - ``view_global_freizeit``; ``is_leader``. This also covers
       participants, LJP, interventions (all use ``view_global_freizeit`` or
       ``is_leader``).
   * - ``excursions.edit`` (incl. participants, LJP, interventions, **leaders**)
     - all, led_excursions
     - ``change_global_freizeit``; ``is_leader`` on ``Freizeit``. The API gates ``NewMemberOnList``,
       ``LJPProposal`` and ``Intervention`` on the parent's
       ``change_obj_freizeit`` (the admin-only model rules there are not
       migrated). Also the selection endpoints' "may change" filter
       (``excursion.py:531``). Editing ``jugendleiter`` changes
       ``led_excursions`` scopes and is checked like a role assignment (2.7).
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
   * - ``statements.list``
     - all
     - ``list_global_statement`` without ``view_global_statement``: every
       statement and bill is listed, proofs hidden (``router.py:248,553-567``)
   * - ``statements.view``
     - all, own, led_excursions
     - ``view_global_statement``; ``is_creator``, ``leads_excursion``
       (``view_obj_statement``: detail, inlines ``inlines.py:69``, rulesets
       ``api/rulesets.py``, ``bill_images`` media);
       ``view_global_billon{statement,excursion}proxy``;
       ``view_obj_statementonexcursionproxy`` (``view_global_freizeit``, see
       note)
   * - ``statements.view_drafts``
     - all
     - ``view_global_statementunsubmitted``. See the product question "board sees drafts".
       ``statements.view@all`` without it hides drafts that aren't ``own``/``led``.
   * - ``statements.edit`` (**drafts only**: fields, bills, proofs, submit)
     - all, own, led_excursions
     - ``change_global_statement``; ``change_global_billon*proxy``;
       ``(is_creator | leads_excursion)`` under ``not_submitted``
       (``change_obj_statement`` in ``guard_change_statement``,
       ``guard_submit_statement``, ``guard_upload_proof``,
       ``guard_change_bill`` on a draft). The draft lock is a guard (2.1).
   * - ``statements.edit_submitted``
     - —
     - ``change_global_statement``, the only grant of ``change_obj_statement``
       on a submitted statement (``finance/models.py:199``). Needed, with
       ``statements.process``, to change a submitted statement's bills
       (``guard_change_bill``, ``guards.py:245-265``), and with
       ``transactions.edit`` for its transactions.
   * - ``statements.move_excursion``
     - led_excursions
     - ``change_obj_statementonexcursionproxy`` = ``is_leader &
       statement_not_submitted`` on the excursion being left
       (``finance/api/router.py:200``, ``_guard_excursion_release``). Only
       scope ``led_excursions``: there is no global grant today, and the guard
       deliberately refuses office users with ``change_global_statement`` (who
       would take the statement out of the excursion's finance overview and
       LJP export). It stays a capability of its own, granted only in the base
       role (3.1, step 5), and is **not** folded into ``statements.edit``:
       folded in, ``statements.edit@all`` (the "Finance" group) would gain the
       move, which is not one of the intended differences X1–X5 (D10).
   * - ``statements.delete``
     - all, own, led_excursions
     - ``delete_global_statement``, ``delete_global_billon*proxy``; same
       relations. Drafts only for everyone (``finance/models.py:202``); the
       lock moves into ``guard_delete_statement`` / ``guard_delete_bill`` (2.1).
   * - ``statements.create``
     - own, led_excursions
     - ``add_global_statement`` + ``rules.is_staff``; ``add_obj_statementonexcursionproxy``
       (``is_leader``, ``check_bindable_excursion``, ``guards.py:81``). ``own``
       = create a free statement. ``led_excursions`` = file one for an
       excursion one leads.
   * - ``statements.process`` (check, generate and bundle transactions,
       reject, confirm, override an approval step, decide ``costs_covered``,
       see transaction ``code`` / ``iban``)
     - —
     - ``process_statementsubmitted``: ``guard_process_statement``,
       ``guard_confirm_statement``, ``confirm_refusal`` (``guards.py:120-196``),
       the override (``router.py:821``), the ``costs_covered`` gate
       (``router.py:142``), the transaction field gates ``code`` and
       ``iban`` (``finance/api/schemas.py:361,367``), and with
       ``edit_submitted`` the bill review (``guards.py:263``). Not enough on
       its own to change bills or transactions.
   * - *(approval: no capability of its own)*
     - —
     - ``approve_obj_statement`` = ``process_statementsubmitted & may_approve``
       (``finance/models.py:207``, ``router.py:795``). The capability is
       ``statements.process``; ``may_approve`` is the ruleset's routing
       (``Statement.may_be_approved_by``) and stays in ``finance``. So this is
       not a capability but a guard: ``check("statements.process")``
       plus the routing. Who the ruleset routes to is 2.9.
   * - ``statements.manage_paid``
     - —
     - ``may_manage_confirmed_statements`` (``guards.py:201``)
   * - ``transactions.view``
     - —
     - ``view_transaction`` (``guard_view_transactions``, ``guards.py:239``)
   * - ``transactions.edit`` (add, change, delete)
     - —
     - ``add_transaction``, ``change_transaction``, ``delete_transaction``
       (``guard_transaction_inline`` / ``guard_edit_transaction``,
       ``guards.py:133-159``; ``inlines.py``; ``router.py``). The guard asks
       ``transactions.edit`` **and** ``statements.edit_submitted``, and the
       statement must be submitted and unconfirmed, which is exactly today's
       ``*_transaction`` + ``change_obj_statement`` on a submitted statement
       (#486). ``statements.process`` alone does not open it, as today. The
       three codenames merge under the lossy-merge rule (3.1, step 6); the
       default group "Finance" holds all three. D7 covers splitting them if the
       report shows partial grants elsewhere.
   * - ``ledgers.manage``
     - —
     - ``{add,change,delete,view}_ledger`` (``finance/api/ledgers.py``)
   * - ``rulesets.view`` / ``rulesets.manage``
     - —
     - ``view_ruleset`` / ``change_ruleset``
   * - ``finance_roles.manage``
     - —
     - ``{add,change,delete,view}_roleassignment`` (``finance/api/rulesets.py:121,128``).
       With D5 the finance roles become access roles with a ``key`` (3.1,
       step 9). This capability stays, and lets its holder assign members to
       those roles and end their assignments, as today. Creating roles or
       changing their grants needs ``roles.manage``. A keyed role that also
       grants capabilities is assigned through the escalation check (2.7) like
       any other.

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
   * - ``messages.list``
     - all
     - ``list_global_message`` (list-only, ``mailer/api/router.py:97,183``)
   * - ``messages.view`` / ``.edit`` / ``.delete``
     - all, own
     - ``{view,change,delete}_global_message``;
       ``is_creator`` (``{view,change,delete}_obj_message``,
       ``mailer/api/guards.py``). Attachments (and the ``attachments`` media)
       follow the message. ``edit@own`` is also the selection endpoints'
       "may change" filter, with ``sent=False`` as a stage lock
       (``mailer/models.py:325-331``).
   * - ``mail_templates.manage``
     - —
     - ``manage_mailtemplate`` (shared templates and other people's, added
       by the mail templates, :ref:`design_mnr/templates`)
   * - ``notifications.manage``
     - —
     - ``manage_notificationrule`` (notification rules, added by the
       notifications, :ref:`design_mnr/notifications`)
   * - ``mail.addresses.manage``
     - —
     - ``{add,change,delete,view}_emailaddress``
   * - ``mail.delivery.manage``
     - —
     - ``{view,change,add,delete}_maildeliverystate``,
       ``{view,change}_deliveryattempt``

**Message recipients.** ``messages.create`` has no scope; the recipients are
checked on their own. A member may be addressed by whoever holds
``members.list`` on that member, and **a group may be addressed by whoever
holds ``members.list`` at a scope covering it** (``all``; ``led_groups`` if
they lead it; ``groups`` naming it). Groups already set on a saved message stay
valid when it is edited, as do its members. The composer offers exactly these
groups (``GET /api/mailer/recipient-groups``). Today this is
``members.api.guards.listable_groups``: ``list_global_member`` or
``members.view_group`` (every group), the groups one leads, and the groups
``Member.group_acl_q("list")`` names (``PermissionMember.list_groups``, and the
``PermissionGroup.list_groups`` of one's own groups), the groups whose members
``scope_queryset`` lists. Two of today's sources have no ``members.list``
of their own: leading a group does not list its members today, and
``members.view_group`` lists none. Phase 2 has to carry them over (the leaders'
role holds ``members.list@led_groups``; the role with ``groups.view`` holds
``members.list@all``) or name them among the intended differences (3.2).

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
       (``logindata/api/admin_router.py``). Today ``change_logindatum`` also
       toggles ``is_staff``; in the target that is a role assignment (2.10).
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
     - ``audit.view_auditentry`` (``AUDIT_PERMISSION``,
       ``audit/permissions.py``, #488–#490): the whole trail (*Protokoll*) and
       every object's history (*Verlauf*). No default group holds it. An
       object's history is also open to whoever may change the object
       (``history_guards``); that half maps to the object's edit capability
       and needs no codename.

**Checks outside the endpoints** (1.8). They call the same ``Grants``:

.. list-table::
   :header-rows: 1
   :widths: 35 65

   * - Today
     - Target
   * - ``OWNED_MEDIA``: ``member_documents``, ``registration_forms``,
       ``people``
     - ``members.view`` on the member; for an unconfirmed one
       ``members.view`` or ``registrations.view``. Published ``people``
       images stay public.
   * - ``OWNED_MEDIA``: ``training_forms``
     - ``trainings.view`` or ``members.view`` on the member
   * - ``OWNED_MEDIA``: ``bill_images`` / ``attachments``
     - ``statements.view`` on the statement / ``messages.view`` on the
       message
   * - ``STAFF_MEDIA`` / ``PUBLIC_MEDIA``
     - ``kompass.use`` / nobody
   * - Generated documents (``_authorize_view_members``)
     - ``members.view`` on every member of the list, as one ``q`` filter
       (the same shape as today's one-query check); plus ``excursions.create``
       for the crisis list from a selection and ``groups.view`` for the group
       documents
   * - Selection targets (``filter_queryset_by_change_permissions``)
     - ``q("excursions.edit")``, ``q("messages.edit")`` + ``sent=False``,
       ``notelists.manage``
   * - ``initial_user_setup``
     - assigns the role flagged ``assign_on_signup`` (2.10)
   * - ``Ruleset.permissions`` / ``permission_holders``
     - capability or role holders at the evaluation date (2.9)
   * - 403 ``detail`` = codename
     - 403 ``detail`` = capability name (``"members.edit"``). The SPA's
       no-access page shows it as text and needs no change.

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

**Escalation** (replaces ``logindata/rights.py``). An actor with
``roles.manage`` may create, change, assign or unassign a role only if **each
grant of the role is covered by one of the actor's own grants**. A grant
``(cap, s)`` is covered by the actor's ``(cap, t)`` if:

* ``t`` is ``all``; or
* ``t`` and ``s`` are the same kind and ``t`` is at least as wide:
  ``groups(A)`` covers ``groups(B)`` if ``A ⊇ B``, ``members(A)`` covers
  ``members(B)`` if ``A ⊇ B``, and ``self``, ``own``, ``led_groups``,
  ``led_excursions`` cover only themselves.

Nothing else covers anything. ``self`` does not cover ``own`` or the other way
round (different objects), and ``led_groups`` neither covers nor is covered by
``groups(H)``, even if the actor happens to lead ``H`` today: leadership
changes, and a check that passes today would silently widen tomorrow. When in
doubt the check refuses, and the editor says why ("Dir fehlt: Mitglieder
bearbeiten (alle)").

**Changes that assign roles in effect** are checked the same way, because a
role can be bound to a member group and ``led_*`` scopes follow leadership:

* ``members.edit_groups`` (adding a member to group G): the actor must cover
  every grant of every role assigned to G, *for the member's account*. Adding
  a member without an account to a group passes, and the check runs again
  when an account is linked (which is a takeover, below).
* ``groups.manage`` changing ``leiters`` of G: the new leader's
  ``led_groups`` grants now reach G's objects. The actor must cover each of
  them for G, i.e. hold the same capability with ``all``, ``groups(⊇{G})``,
  or ``led_groups`` while leading G themselves.
* ``excursions.edit`` changing ``jugendleiter`` of excursion E: the same for
  the new leader's ``led_excursions`` grants on E. An excursion's own leader
  who adds a co-leader passes through their own ``led_excursions`` grant, so
  today's normal flow keeps working.
* Linking a member to an account, a login invitation, setting a password
  (``members.manage_logins``, ``accounts.manage``): **taking over** the
  account, which needs the actor to cover every grant the target holds,
  through any source. This is today's rule (``account_refusal``) with scopes.
* Giving Kompass access, i.e. assigning the base role (2.10).

Removing a member from a group, a leader from a group or excursion, or a role
from an account only takes rights away and is not checked beyond the
capability itself. Leadership no longer needs today's "only a superuser may
take over an account with member rights" special case
(``member_has_rights``, ``rights.py:92``), because leadership-derived rights
are grants and are compared like the rest. These checks are new for group,
leader and excursion edits, which today need no more than the edit right, so
they are listed as intended difference X4 (3.2) and only switched on in
phase 5.

**Audit (#661, PRs #488–#490, merged).** The ``access`` models are captured
by the audit trail like any other model, and three domain events make the log
readable: ``access.role_changed`` (the grant diff: capability, scope before →
after), ``access.assigned`` / ``access.unassigned`` (subject, role, source,
validity). The import (3.1) records one ``access.migrated`` event per role
with its origin (the ``auth.Group``, the per-user set, the ACL row or the
finance role assignment). Reading the trail is ``audit.view`` (2.3), which
replaces ``audit.view_auditentry``. A read-only ``GET /api/access/holders?capability=…``
answers "who may do X, and through which role". Today that needs a manual join
over five tables. It also feeds the finance ruleset (2.9).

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
* **``/me``** gets a new field ``grants: {"members.view": ["led_groups",
  "self"], …}`` that replaces the raw codename list ``permissions``. As built,
  each scope is an object, so that ``groups`` can name its groups
  (``{"members.view": [{"scope": "led_groups", "groups": []}, {"scope":
  "groups", "groups": [17]}]}``), a capability without scopes is held at
  ``all``, and a sibling ``leads: {"groups": […], "excursions": […]}`` says what
  ``led_groups`` and ``led_excursions`` reach, so the SPA can evaluate a grant
  for an object it shows.
  ``capabilities`` keeps its current meaning (#484: booleans such as
  ``create_statement``, each answered by running an endpoint's guard) and is
  not renamed or reshaped; it is computed from ``Grants`` like everything else.
  The ~60 ``can("app.codename")`` checks become ``capable(...)`` where a #484
  capability exists, and ``hasGrant("members.view")`` (any scope) for nav
  entries. Per-object ``permissions`` flags stay as they are. ``permissions``
  stays in ``/me`` (empty after phase 3) until the SPA no longer reads it,
  and is removed in phase 6.

.. _permissions_redesign/rulesets:

2.9 The finance ruleset API
===========================

Codenames are part of the ruleset interface today (1.8): a ruleset lists them
in ``Ruleset.permissions`` and reads ``ctx.permission_holders(codename)``,
and the Heidelberg ruleset routes every approval to the holders of
``finance.process_statementsubmitted``. After the redesign there are no
codenames, so the interface has to change, and rulesets live outside the
Kompass repository (sections import them), so it has to change in a way that
old rulesets survive.

* **New interface version.** ``CONTEXT_VERSION`` becomes ``2``. Version 2
  replaces ``permissions``/``permission_holders`` with
  ``capabilities: tuple[str, ...]`` and ``ctx.capability_holders("statements.process")``.
  ``ctx.role_holders(key)`` stays. With D5 (finance roles merged into roles),
  ``role_holders`` reads the ``key`` of an access role ("kassenwart"), so a
  section can route by role (who is treasurer) or by capability (who may
  process at all), and the Heidelberg ruleset is rewritten to version 2 with
  ``capability_holders("statements.process")``. Only scope-less
  capabilities may be declared: "holders of ``statements.view@own``" means
  nothing.
* **Version 1 rulesets keep working for one release cycle.** The engine
  translates each declared codename through the mapping table (2.3) to a
  capability and answers ``permission_holders(codename)`` with that
  capability's holders. A codename that has no scope-less capability, or none
  at all, makes the ruleset fail the load check that ``finance/engine/versions.py:292-322``
  already runs for ``permissions`` (the ruleset is refused with a message
  naming the codename, and the active ruleset stays as it was).
  ``finance_upgrade_check`` reports version-1 rulesets and untranslatable
  codenames before the upgrade. The ``APPROVER_PERMISSION`` constant that
  ``finance/engine/statements.py:43,630`` imports from the reference ruleset
  is replaced by the capability name in the engine itself.
* **Evaluation date.** Today ``permission_holders`` answers "as of now" and
  ignores dates, while ``role_holders`` reads the dated assignments in force
  on the evaluation day (``RoleAssignment.roles_at``, ``finance/store.py:350``).
  In version 2 both answer for the **evaluation date**: an assignment counts if
  ``valid_from ≤ date ≤ valid_to``. The evaluation date is the day the
  constraints are resolved (an approval: the day of signing; the live
  "who may still sign" view: today), the same day ``roles_at`` uses now, so
  nothing changes for role routing. For capability routing it is new: a
  treasurer whose assignment ended yesterday no longer appears as an
  eligible signer today, which is the point of the validity dates.
  Assignments through member groups count while the member is in the group
  (no history, as today). OIDC assignments are as fresh as the holder's last
  login; a section that routes approvals through OIDC groups should know that
  a removed provider group only takes effect at the next login (D13).
* **Superusers.** ``permission_holders`` counts superusers as holders today.
  ``capability_holders`` does too (break-glass), so Heidelberg's eligible set
  does not shrink.

This belongs to D5: merging finance roles into access roles is what lets one
assignment both grant ``statements.process`` and name the treasurer the rules
route by, with one set of validity dates.

2.10 Kompass access, superusers and new accounts
================================================

* **Kompass access.** With D2, ``is_staff`` stops being edited: an account has
  Kompass access if it holds a role that grants ``kompass.use`` (the base role,
  3.1 step 5). The SPA's ``is_staff`` checkbox in the user editor
  (``LoginUserUpdate``) is replaced by assigning or removing the base role,
  which goes through the escalation check (2.7). Today anyone with
  ``change_logindatum`` may set ``is_staff`` with no check of what it brings.
  This is intended difference X5 and becomes active in phase 5. ``is_staff``
  itself is kept in sync with the base role (for ``authenticate()`` and the
  remaining admin until E1) and stops being read for authorization in phase 3.
* **Superusers without Kompass access.** Today the API refuses every token of
  an account without ``is_staff``, superuser or not (``has_kompass_access`` =
  ``is_active and is_staff``, ``contrib/api/auth.py:56-58``). The target keeps
  that: the superuser short-cut in ``Grants`` answers every capability
  *except* ``kompass.use``, which a superuser, like everyone, only has through
  the base role. The import assigns the base role to ``is_staff`` accounts
  only (3.1, step 5), so a superuser without ``is_staff`` stays locked out of
  the API. This is parity, not an intended difference, and the parity fixture
  has the case (3.2).
* **Superusers.** ``is_superuser`` stays the break-glass flag. Today the SPA
  lets a superuser set it on others (``admin_router.py:226``). The proposal
  keeps that, superuser-only, and adds an audit event; the first draft said
  "only OIDC or ``manage.py``", which would have been a behaviour change for
  sections without OIDC (they would lose the only way to make a second
  superuser without shell access). With OIDC, the next login overwrites it
  either way, as today.
* **New accounts** (``initial_user_setup``). Instead of the group named
  "Standard", a role carries ``assign_on_signup = True`` (at most one). The
  import flags the role made from the ``auth.Group`` "Standard". The setup
  assigns the base role and that role (``source=manual``, no end date). If no
  role is flagged, the setup fails like today's "no Standard group", but the
  SPA's role editor warns about it, and renaming a role no longer breaks
  invitations.

2.11 Alternatives considered
============================

A–D are full redesigns. E keeps most of today's structures and is listed
because it is the cheapest change.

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

**D. Built-in roles in code; administrators only assign holders.** A fixed
set of roles is defined in Kompass's source, each a fixed set of capability
grants with scopes: for example "Mitglied" (base), "Jugendleiter*in",
"Geschäftsstelle", "Finanzen", "Kassenprüfung", "Materialwart*in",
"Website", "Administration". Sections cannot create or edit roles; the SPA
only assigns roles to accounts, member groups or OIDC groups, with validity
dates. It is A without the role editor.

* \+ **Least to maintain.** No role editor, no role API, no grant table, no
  "who may edit which role" rules. The escalation check shrinks to "may assign
  role R", which can be a fixed table in code (Administration assigns
  everything, Geschäftsstelle assigns Jugendleiter*in). Phase 4 is a holder
  list instead of an editor.
* \+ Roles are reviewed in pull requests, documented once in the user
  manual, identical in every section, and covered by ordinary tests. Support
  questions ("what can a Jugendleiterin do?") have one answer.
* − **The migration cannot be lossless.** Today's ``auth.Group`` rows are
  arbitrary codename sets, and per-user grants and ACL rows are arbitrary
  too. Each has to be mapped onto the nearest built-in role, which either
  grants more or less than today. Every mismatch is an intended difference
  that Christian has to approve per account, from the phase-0 report. The
  ``groups(H)`` and ``members(m)`` ACL scopes have no place at all unless a
  role takes a parameter ("Gruppenbetreuung für Gruppe H"), which is a small
  editor again.
* − Every request for a different cut ("Finanzen, but without the ledgers")
  is a code change and a release, for every section at once. Sections differ
  (Heidelberg's finance department vs Ludwigsburg's), so either roles get
  split until they are capabilities again, or settings per section creep in.
* − One-off grants ("Anna: Klettertreffs") are impossible without a new role.

**E. ``auth.Group`` as the role container, with curated codenames.** Keep
Django's groups and ``Permission`` rows, but replace the 419 generated
codenames with the ~60 capabilities as custom codenames on one model
(``access.Capability``, ``Meta.permissions``), and scope variants as separate
codenames (``members.view_all``, ``members.view_led_groups``, …). Everything
else gets ``default_permissions = ()``; the SPA's picker lists only these.

* \+ Smallest change: ``ModelBackend``, ``user.has_perm`` and its per-request
  cache, the existing "Berechtigungsgruppen" editor and the escalation
  arithmetic in ``rights.py`` all keep working. The data migration is a
  codename rename per group.
* \+ No new tables to maintain.
* − Scopes become a cross product of codenames (``members.{list,view,edit,delete}``
  × five scopes), and ``groups(H)``/``members(m)`` can't be codenames, so
  ``PermissionMember``/``PermissionGroup`` stay, and with them two systems and
  the queryset duplication of 1.9.
* − No validity dates, no OIDC mapping and no role key for the finance rules
  without extra tables next to ``auth.Group``, which is half of A anyway.
* − The escalation check still compares codenames and can't tell that
  ``members.view_all`` covers ``members.view_led_groups`` without the scope
  logic of A.

**How they compare for one maintainer.**

.. list-table::
   :header-rows: 1
   :widths: 22 26 26 26

   * -
     - A (roles with scopes)
     - D (built-in roles)
     - E (curated ``auth.Group``)
   * - New code
     - ``access`` app, evaluator, adapters, role editor, escalation
     - evaluator, adapters, holder lists; no editor
     - codename curation; scopes still in ACL code
   * - Migration parity
     - exact (3.2)
     - approximate, per-account approval
     - exact for codenames; ACLs untouched
   * - Section-specific setups
     - by configuration
     - by code change and release
     - by configuration
   * - Ongoing load
     - support for an editor; capability registry changes with features
     - requests for new or split roles
     - two systems (groups + ACLs) stay
   * - Fixes 1.9
     - yes
     - yes
     - partly (names, picker; not ACLs, not lists)

**Recommendation: A, with D's presets.** The import creates the roles of
today's groups, and the registry also ships D's built-in roles as
*templates* that a section can instantiate ("Rolle aus Vorlage anlegen").
That keeps parity and configurability, and gives new sections D's
ready-made setup. If the role editor turns out to be too much to build and
maintain, D is the fallback: everything in A except the editor and the free
grant table stays valid, and the phase-0 report shows how lossy the mapping
onto fixed roles would be before anyone commits to it (D1). A takes C's one
good idea, deriving access from relations rather than storing it, and keeps
the relations in the domain tables where they already are.


*****************************************
3. Migration
*****************************************

3.1 Data migration
==================

.. note::

   **As implemented** (``access/importer.py``, migration ``access/0003``),
   which changes this section where the owner's brief for phase 2 did: the
   migration is **strict**. Before writing, it computes every account's rights
   from the old tables, as today's code reads them, and from the planned
   roles. If any account would lose a right or a codename the mapping doesn't
   know is granted, it raises with the comparison and writes nothing, and
   ``migrate`` fails. A merged capability is granted only where **every**
   codename behind it is held (step 6); a partial set is not skipped but
   compared as what it is, a loss of the codenames held, so the import
   refuses until the operator grants the rest or takes the part away. ``manage.py
   access_import --dry-run`` prints the same comparison without writing; the
   operator runs it before the upgrade (CHANGELOG). Without ``--dry-run`` the
   command re-runs the import, with the same refusal. After the switch, each
   change of the old tables re-runs it leniently (``access.sync``): what
   can't be imported is logged on ``kompass.access``. The base role is split in
   two roles that need no assignment: "Kompass" (``kompass.use``) for every
   account with ``is_staff``, and "Own and led records" (the relation grants of
   step 5) for every account, as the rules gave them whether or not an account
   had Kompass access.

The import is a function, ``access.importer.run()``, run in two
ways:

* once by a ``RunPython`` migration in the new ``access`` app (phase 2), so
  every database has roles after ``migrate``;
* again, as often as needed, by the management command ``manage.py
  access_import`` (``--dry-run`` prints the report only). A Django migration
  that has been applied is not run again, so re-running "the migration"
  is not an option; the command is the re-runnable path.

Each run reads the old tables and replaces every assignment and role with
``source=migration`` (identified by the origin it records: ``auth.Group`` id,
user id, ``PermissionGroup``/``PermissionMember`` id). Roles and assignments
created or edited in Kompass (``source=manual``/``oidc``) are left alone.
Nothing old is deleted, so the result can be compared with the old evaluator
at any time.

1. **Each ``auth.Group``** becomes a ``Role`` with the same name. Its permissions
   map through the table in 2.3. Its users get ``Role`` assignments
   (``source=migration``). The role made from "Standard" gets
   ``assign_on_signup`` (2.10).
2. **Each account's ``user_permissions``** becomes a personal role, or reuses an
   identical one (2.5).
3. **Each ``PermissionGroup``** row on group G becomes a role "Rechte der
   Gruppe G", assigned to **member group G**. Each non-empty field becomes
   grants. The member ACL decides about registrations too today (``may_view``,
   ``may_change`` and ``may_delete`` are the ``*_obj_memberunconfirmedproxy``
   rules), so every level is carried over twice, once for members and once
   for registrations:

   .. list-table::
      :header-rows: 1
      :widths: 30 70

      * - ACL field
        - Grants
      * - ``list_groups={H}`` / ``list_members={m}``
        - ``members.list@groups(H)`` / ``@members(m)``
      * - ``view_groups={H}`` / ``view_members={m}``
        - ``members.view`` and ``registrations.view`` at ``groups(H)`` /
          ``members(m)``
      * - ``change_groups`` / ``change_members``
        - ``members.edit`` and ``registrations.manage`` at the same scope
      * - ``delete_groups`` / ``delete_members``
        - ``members.delete`` and ``registrations.delete`` at the same scope

4. **Each ``PermissionMember``** row on member M becomes a personal role with
   the same grants, assigned to M's account. If M has no account, the
   right is currently dormant: it's assigned anyway and becomes active when an
   account is linked, which is today's behaviour too.
5. **A base role "Kompass"** with ``kompass.use``, ``members.{list,view,edit}@self``,
   ``members.delete@self`` (until D9), ``trainings.{view,edit,delete}@self``,
   ``statements.{view,edit,delete}@own+led_excursions``,
   ``statements.move_excursion@led_excursions`` (the only grant of it: no
   codename maps to it, D10),
   ``excursions.{view,edit,delete}@led_excursions``,
   ``waitinglist.view@led_groups``, ``groups.list@led_groups``,
   ``registrations.list@led_groups`` and ``messages.{view,edit,delete}@own``.
   It is assigned to every ``is_staff`` account. These are the relation-based
   rights that today come from the predicates and the hand-scoped lists, and
   apply to everyone with a member. ``statements.create`` is *not* in it.
   ``rules.is_staff`` allows it for everyone, but the API also wants
   ``add_global_statement``, so it comes from that codename's mapping.

   The two list-only rights of leaders, their own groups in ``GET /groups``
   (detail 403) and their groups' registrations in ``GET /registrations``
   (detail only with an ACL), are carried over exactly with the ``.list``
   capabilities (2.1). Whether leaders should also *open* them is PQ1, a role
   edit after the switch, and no longer blocks phase 2.
6. **Lossy merges.** Where several old codenames become one capability
   (``website.manage``, ``training_categories.manage``,
   ``activity_categories.manage``, ``mail.delivery.manage``,
   ``accounts.manage``, ``transactions.edit``, ``trainings.edit``, …), a role
   gets the capability only if it held **every** codename that has an effect
   in the API (codenames only read by the admin's rules or menu, such as
   ``add_global_memberwaitinglist`` or ``change_global_billon*proxy``, don't
   count). A partial set is a loss of the codenames held, which the
   migration and ``manage.py access_import`` refuse (see above); the
   re-import after an edit of the old tables (``access.sync``) grants a
   partial set nothing either, and logs it. Phase 0 runs the
   report first, so the operator resolves them before the switch (split the
   capability, or change the group). That way nobody silently gains or loses
   access.

   The six default groups (``members/migrations/0010``, ``0043``, ``0045``,
   which only ever add) contain no partial set, so a fresh database imports
   cleanly. That is why ``trainings.delete`` and the two category areas are
   separate capabilities (D7):

   .. list-table::
      :header-rows: 1
      :widths: 18 82

      * - Group
        - Capabilities after the import (codenames that are dropped, 2.4, are
          only reported)
      * - Standard
        - ``excursions.create``, ``messages.create``, ``statements.create``
      * - Finance
        - ``ledgers.manage``, ``statements.{list,view}@all``,
          ``statements.edit@all``, ``statements.edit_submitted``,
          ``statements.process``, ``statements.manage_paid``,
          ``transactions.view``, ``transactions.edit`` (all three codenames),
          ``excursions.{list,view}@all``
      * - Waitinglist
        - ``waitinglist.{list,view}@all``, ``waitinglist.manage``
          (``change`` and ``delete``; ``add`` has no API effect)
      * - Trainings
        - ``members.{list,view,edit}@all``, ``trainings.{list,view}@all``,
          ``trainings.edit@all`` (add and change; no ``trainings.delete``,
          as today), ``training_categories.{view,manage}`` (all four
          codenames; no activity-category capability, as today)
      * - Registrations
        - ``registrations.{list,view,manage,delete}@all``
      * - Material
        - ``members.list@all`` (the ``material.*`` codenames are admin-only
          and dropped)

   The parity test (3.2) asserts this table: the migration's report is empty
   for a database that has only the default groups.
7. **Combined codenames.** ``change_global_statement`` becomes
   ``statements.edit@all`` **and** ``statements.edit_submitted``;
   ``process_statementsubmitted`` becomes ``statements.process``; the ACL
   levels become member and registration grants (step 3). One codename may map
   to several grants, never the other way round.
8. **Ignored codenames** (2.4) that are granted somewhere are listed in the
   report, not migrated.
9. **Finance role assignments** (D5). Each distinct ``RoleAssignment.role``
   (``finance/store.py:320``, e.g. ``kassenwart``) becomes an access role with
   that ``key`` and **no grants**, because a finance role grants nothing
   today. Each ``RoleAssignment`` row becomes one role assignment with the
   **member** as subject (2.1), its ``valid_from``, ``valid_to`` and
   ``comment``, ``source=migration`` and the row id as origin. Every row is
   carried over, including ended ones and those of members without an
   account (past treasurers): the ruleset's ``role_holders`` reads the history
   by member and date (2.9), and an approval of an old statement must still
   find who was treasurer then. Nothing is merged or deduplicated, so
   ``roles_at(day)`` on the old table and ``role_holders`` on the new one
   answer the same for every day, which the parity test checks for every
   boundary date in the data. Whether the "Kassenwart*in" role should also
   grant ``statements.process`` is a role edit after the switch, not part of
   the import. ``finance.RoleAssignment`` is read-only from phase 3 (its API
   writes go to the access tables) and deleted in phase 6.

3.2 Parity proof
================

Two layers. Both compare the **old evaluator** (today's
``user.has_perm`` + ``scope_queryset`` + the hand-scoped lists, the change
filters, ``may_view_file`` and ``_authorize_view_members``, kept as
``access/legacy.py`` until phase 6) with the **new one**, for every
``(user, check, object)`` triple, where a check is anything in appendix A.

**Test (CI).** ``access/tests/parity.py`` builds a fixture with these accounts:

* superuser, no member, plain member, inactive account, OIDC staff account;
* a superuser **without** ``is_staff``: refused by the API (no
  ``kompass.use``) before and after, as today (2.10);
* the six default groups (``Standard``, ``Finance``, ``Waitinglist``,
  ``Trainings``, ``Registrations``, ``Material``) and the benchmark office
  account;
* a group leader without ACL, a group leader with a ``PermissionGroup`` ACL, a
  member with a ``PermissionMember`` ACL on one member and one group
  (``groups(H)``), including the registration of a member of H;
* an excursion ``jugendleiter``, a statement creator;
* **a creator who is also an approver**: holds
  ``process_statementsubmitted`` but not ``change_global_statement``, created
  and submitted a statement. Expected: may approve it under the reference
  ruleset (which has no conflict rule), may not change its bills, transactions
  or fields, may not delete it. A second variant also holds
  ``change_global_statement`` (the "Finance" group) and may change them, as
  today;
* list-only accounts: ``list_global_member`` only, ``list_global_statement``
  only (bills listed, proofs hidden);
* a note-list editor (plain ``change_membernotelist``), an account manager
  with ``change_logindatum`` but no member rights;
* an account in "Finance" and the excursion's ``jugendleiter`` each trying to
  move a draft statement off its excursion: refused for the first, allowed
  for the second (``move_excursion``, D10);
* finance role assignments: a current and an ended ``kassenwart``, one of a
  member without an account. ``role_holders`` must equal ``roles_at`` on each
  boundary date (3.1, step 9).

The fixture's default groups are created by the real migrations, and the
test asserts that the migration-time import reports **no** partial set for
them (3.1, step 6).

The objects are: members inside and outside the led groups and the ACL groups,
an unconfirmed registration, waiters with and without an invitation to a led
group, excursions led directly or by group, statements in every status (free
and on an excursion), bills, transactions, messages sent and unsent,
trainings, emergency contacts, and one uploaded file in each ``OWNED_MEDIA``
directory and in ``STAFF_MEDIA``. The checks: every ``*_obj_*``, every global
codename the API checks, every field gate, every list, the selection targets,
each protected-media directory, each generated document, and
``initial_user_setup``. The test asserts ``old == new`` for every triple and
every list, **except the named intended differences** below. The existing
``contrib/tests_permission_flags.py`` (#484, ~670 flag/endpoint pairs) keeps
running unchanged on top, and a reconciliation test fails if a codename named
in the source is missing from appendix A.

**Intended differences.** These are the only ones phase 3 may show. Each is
asserted explicitly (old value, new value), so a new difference fails the test.

.. list-table::
   :header-rows: 1
   :widths: 6 64 30

   * - #
     - Difference
     - Why / decision
   * - X1
     - The training list no longer follows the member *list* ACL: rows whose
       detail answered 403 disappear from ``GET /members/trainings``.
     - list = detail for trainings (1.4)
   * - X2
     - A group leader's statement list also shows statements of excursions of
       their groups, which they could already open by URL.
     - one adapter for list and detail (1.3)
   * - X3
     - Deleting a submitted statement or bill is refused with 422 (stage
       guard) instead of 403 (rule).
     - stage locks in guards (2.1)
   * - X4
     - Phase 5 only: member-group, group-leader and excursion-leader edits
       are refused when the actor doesn't cover the rights they hand out.
     - 2.7, D11
   * - X5
     - Phase 5 only: giving Kompass access goes through the escalation check.
     - 2.10, D2

Everything that changes on purpose *after* the switch (PQ1–PQ4, D9) is a
role edit or a guard change in its own PR, with its own entry in the changelog.

**On production data.** ``manage.py access_parity`` runs the same comparison
read-only against the live database (all accounts × a sample of each model,
and every list in full) and prints the differing triples, grouped by
intended difference. Christian runs it on Heidelberg and Ludwigsburg before
the switch. Zero differences outside X1–X3, and an empty ``manage.py
access_import --dry-run`` report (no partial sets left), is the gate for
phase 3.

3.3 Product questions
=====================

PQ1–PQ3 are one checkbox each in the new model, PQ4 is a guard rule. The
import keeps **today's** behaviour, and Christian decides whether to change it
afterwards, as a visible, audited role edit (or, for PQ4, a small PR), not as
part of the switch.

PQ1, group leaders viewing their own group
   Today they see their group's registrations and the group in lists, but
   not the members (without an ACL), not the registration detail (without
   ACL), and not the group detail (403). Leaders get the "new registration"
   mail with a link to the detail they can't open
   (``members/models/member.py:471``). The import carries this over exactly
   (``groups.list@led_groups``, ``registrations.list@led_groups``, 3.1 step 5),
   so this can be answered after the switch. *Recommended:* add
   ``registrations.view@led_groups`` and ``groups.view@led_groups`` to the
   base role, so the mail's link opens. **View only**: confirming, editing
   and deleting registrations (``registrations.manage`` / ``.delete``) stay
   with whoever holds them today. Decide ``members.view@led_groups``
   separately; it exposes the children's full records.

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

PQ4, four-eyes on one's own statement
   Today the permissions keep a ``process`` holder without
   ``change_global_statement`` out of their own submitted statement (2.1),
   but a holder of both (the default "Finance" group) may change the bills
   and transactions of a statement they submitted themselves, and the
   Heidelberg ruleset lets anyone with ``process`` sign, including the
   creator. Refusing ``statements.edit_submitted``, ``process`` and approval
   on statements one created or submitted is a guard rule (and, for approval,
   a ruleset ``Forbid``), not a role edit. *Recommended:* yes for approval
   (in the ruleset, where Heidelberg can decide it), decide edits after the
   phase-0 report shows who holds both.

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
     - ``manage.py access_report`` (``logindata/access_report.py``): read-only
       dump of today's grants as text, or JSON with ``--json``. Permission
       groups with their accounts and codenames; per-user permissions and
       every ``auth``/``logindata`` copy that disagrees (1.2); the ACL rows
       per field with examples and whether ``*_members`` is used (D4); group
       and excursion leaders and the finance ``RoleAssignment`` rows with
       dates; per merged capability, the holders that hold only part of its
       codenames (D6, D7, 3.1 step 6); granted codenames unknown to the
       mapping (the import refuses them) or dropped (2.4); superusers and
       ``is_staff`` accounts with and without a mapped codename. Accounts by
       id only, ``--names`` adds usernames. In the docker deployment:
       ``docker compose exec -T master python jdav_web/manage.py
       access_report [--json] > report`` (deployment docs, "Reporting who
       holds which permission").
     - none
     - Independent of E1. Run on Heidelberg/Ludwigsburg, then answer D4, D6,
       D7.
   * - 1
     - ``access`` app: models (``Role`` with ``key``, ``Grant``,
       ``RoleAssignment`` whose subject is an account, a **member** or a
       member group, with validity dates and comment, 2.1), capability
       registry, adapters, ``Grants`` evaluator, ``access/legacy.py``.
       Not wired anywhere. Unit tests.
     - low
     - Independent of E1.
   * - 2
     - Import (3.1: migration + ``access_import`` command, including the
       finance role assignments, step 9), parity test and ``access_parity``
       (3.2). Still not wired.
     - medium (data)
     - Needs 0. The migration only reports partial sets and never fails
       ``migrate``, so it does not wait for them to be resolved; the default
       groups have none (3.1, step 6). Independent of E1.
   * - 3
     - Switch the API: guards call ``check``, lists call ``q``, flags,
       ``/me`` ``capabilities``, media and documents read ``Grants``; ``/me``
       gains ``grants``. The stage locks move into the delete guards first. A
       setting ``[access] engine = legacy | shadow | roles``. ``shadow``
       evaluates both and answers with legacy. Every mismatch is written to
       the plain log (logger ``kompass.access.shadow``, WARNING, one JSON line:
       user, capability, object type and id, old, new, endpoint, deduplicated
       per user/check/object per day), and *additionally* as an audit event
       (the audit trail, #488–#490, is merged). Run ``shadow`` for one release,
       then ``roles``. The switch runs ``manage.py access_import``, which
       refuses while partial sets remain (3.1). From here the finance role API
       writes to the access tables (3.1, step 9).
     - **high**, mitigated by shadow mode and the production parity run
     - **After E1**. While the admin still edits groups and ACLs, the new
       tables would go stale. Alternatively, before E1: the admin's and the
       SPA's permission-group and ACL editors are made read-only, and
       ``manage.py access_import`` is run at the switch (and in ``shadow``
       mode after any change made through ``manage.py``).
   * - 4
     - SPA: "Rollen" editor, holder lists, ``/me`` capabilities, replace the
       ~60 ``can("…")`` checks, drop the ACL inlines.
     - medium
     - After 3.
   * - 5
     - OIDC role mapping (2.6), escalation check incl. group and leader edits
       (2.7, X4), base-role assignment instead of ``is_staff`` (2.10, X5),
       holders endpoint, ruleset interface version 2 (2.9).
     - medium
     - After 3. The audit events (2.7) go to the audit trail (#488–#490,
       merged).
   * - 6
     - Removal: ``rules`` dependency, ``rules_permissions``, ``*/rules.py``,
       ``PermissionMember``/``PermissionGroup``, ``finance.RoleAssignment``,
       ``logindata`` and finance proxies, ``Meta.permissions``, ``default_permissions = ()``,
       ``access/legacy.py``, the raw ``permissions`` in ``/me``.
     - medium (mechanical, large)
     - After E1 and 3–5. The historic migrations ``members/0010``, ``0043``,
       ``0045`` call ``create_permissions`` and ``Permission.objects.get`` for
       codenames of models that will be deleted. Their lists must be trimmed, or
       fresh databases fail to migrate.

**Status.** Phases 0, 1 and 2 are done. Of phase 3, the switch is done: every
guard, list, flag, field gate, protected-media check, generated document,
selection target and notification asks ``access.policy`` (a capability name in
every ``authorize``/``requires``/``requires_on`` call, ``scope_queryset`` on
``q``), and the statement delete lock lives in ``guard_delete_statement`` /
``guard_delete_bill`` (keeping the superuser exemption the rule had). It is
switched directly, without ``[access] engine = legacy | shadow | roles``: the
strict import and the parity tests stand in for the shadow release, and the old
tables stay the editing surface through ``access.sync``. Left for the next
steps, in this order:

1. Done: ``/me`` has ``grants`` and ``leads`` (2.8), and the SPA's checks ask
   them by capability through one helper (``usePermissions().has``,
   ``useGrant``, ``frontend/src/api/me.ts``) instead of the codenames of
   ``permissions``; each names the capability its endpoint's guard asks for.
   The "Rollen" editor is done as well (``/api/access/…``, *Verwaltung* >
   *Rollen*): it lists every role with its grants and holders, creates and
   edits roles made in Kompass, and assigns any role but the implicit ones to
   accounts, members and member groups with validity dates, each write only if
   the caller covers every grant of the role (2.7), and adding a member to a
   group holding roles only if the caller covers theirs. An assignment does
   not start in the past or outlast the caller's own cover. The roles the
   import made stay read-only there, their holders included, because
   ``access.sync`` keeps them in step with the old tables, which stay where
   those rights are edited. So the editor does not
   yet replace the permission-group editor or the ACL inlines, and they are
   kept: they are dropped once the old tables stop being an editing surface
   (with phase 6), together with the "Rechte über diese Gruppe" view of 2.8.
2. ``statements.view_drafts`` read by the statement list and detail (PQ3); the
   import grants it with every ``statements.view@all``, so nothing changes until
   a role holds one without the other.
3. The finance rulesets' ``permission_holders`` and ``finance_upgrade_check``
   through capability holders (interface version 2, 2.9, phase 5), and
   ``equipment.services.inspection_contacts`` through ``equipment.inventory``.
4. The escalation check (2.7, phase 5) in place of ``logindata/rights.py``.
5. Phase 6: the rules backend and ``rules_permissions``, ``Member.may_*``,
   ``member_acl_q``, the old ``scope_queryset`` kept in ``access/legacy.py``,
   the proxies and codenames.

Phases 0, 1, 2, 4 and 6 change no behaviour. Phase 3 changes access **only**
by the intended differences X1–X3 (3.2), which the parity test asserts and
the shadow log shows in production before they take effect. Phase 5 adds X4
and X5, which only refuse more. Everything else that changes behaviour comes
later and separately: PQ1–PQ3 as role edits, PQ4 and D9 as small PRs.

.. _permissions_redesign/decisions:

*****************************************
4. Decisions needed
*****************************************

.. note::

   **Decided by Christian on 2026-12-10: every recommendation below.**
   D1 roles with scopes (A, D's roles as templates); D2 derive Kompass
   access; D3 roles only; D4 on the phase-0 report; D5, D6 yes; D7 one
   capability each unless the report shows partial grants; D8 keep; D9
   carry over, then remove as the first role edit; D10 the separate
   ``statements.edit_submitted``; D11, D12, D13 yes; D14 keep. PQ1: view (not
   edit) on the led groups' registrations and the group,
   ``members.view@led_groups`` decided separately; PQ2 and PQ3 keep today's
   behaviour (no recommendation given); PQ4: forbid approving one's own
   statement in the ruleset, edits decided later.

   **Changed after the decision (third revision), because the decided
   version would have broken phases 1–2:**

   * D10's second half, folding ``statements.move_excursion`` into
     ``statements.edit``, is **dropped**. It was recommended "if the adapter
     stays simple", and it doesn't: today the move is for the excursion's
     youth leaders only, and ``_guard_excursion_release`` deliberately refuses
     office users with ``change_global_statement``. Folded in, the "Finance"
     group's ``statements.edit@all`` would gain the move, a parity break that
     is not one of X1–X5. ``move_excursion`` stays a separate capability.
   * D7 is applied, because the default group "Trainings" holds partial sets
     on every installation: training categories without activity
     categories, and add and change of trainings without delete.
     ``catalogue.manage`` is split into ``training_categories`` and
     ``activity_categories`` (each with ``view`` and ``manage``), and
     ``trainings.delete`` is separate from ``trainings.edit`` (2.3, 3.1
     step 6).
   * The migration-time import only reports and skips partial sets instead of
     failing ``migrate``; only ``manage.py access_import`` at the switch
     refuses them (3.1).
   * D5 gets its migration step (3.1, step 9), and role assignments can have
     a member as subject (2.1).

   **Settled on the phase-0 report of the Ludwigsburg database (Kompass 3.1.1,
   2027-01-01), with the owner's "go with recommended":**

   * **D4: dropped.** No ``*_members`` field of either access list has a row
     (``explicit-member scope (*_members) used (D4): no``). The ``*_groups``
     fields are used: two ``PermissionMember`` rows (the members of accounts 23
     and 30, both leaders of group 17 "Kletterkobolde") name group 17 at all
     four levels; they become roles assigned to the two members, with
     ``members.{list,view,edit,delete}`` and
     ``registrations.{view,manage,delete}`` at ``groups(17)``. The scope
     ``members(…)`` and ``Grant.members`` are gone; an import meeting a
     ``*_members`` row reports it as a lost right and refuses.
   * **D6: merged.** Neither ``members.may_invite_as_user`` nor
     ``members.may_set_auth_user`` is granted anywhere; both are
     ``members.manage_logins``.
   * **D7: one capability each.** ``website.manage``,
     ``mail.delivery.manage`` and ``activity_categories.manage`` are not
     granted at all; ``transactions.edit``, ``training_categories.manage``,
     ``ledgers.manage``, ``klettertreff.manage``, ``notelists.manage``,
     ``trainings.edit``, ``waitinglist.manage`` and ``feedback.manage`` are
     only granted whole.
   * **A merged capability is granted only when all its codenames are
     held** (3.1, step 6). A partial set is compared as a loss of the
     codenames held, and the import refuses. The one partial holder is
     account 17: ``ludwigsburgalpin.{add,change,delete}_termin`` as its own
     permissions, without ``view_termin``, so the import on the report's
     grants refuses with those three listed under "Lost". The operator
     resolves it before the upgrade, by granting ``view_termin`` (account 17
     then holds ``events.manage``, which includes viewing) or by taking the
     three away. The parity tests do the first
     (``access/tests/ludwigsburg.py``, ``RESOLVED``).
   * **The codenames the report called unknown or dropped.** Each is checked
     nowhere in the API or the SPA (the SPA names the menu codenames only in
     tests), so none is carried over and nobody loses access by it:
     ``feedback.add_feedback`` (feedback arrives through the public form),
     ``feedback.*_feedbackresponse`` (answers are written under
     ``change_feedback``), ``members.*_klettertreffattendee`` (attendees are
     edited with the meeting, under ``*_klettertreff``); the proxies'
     ``finance.*_statementunsubmitted``/``*_statementsubmitted`` and
     ``members.*_memberunconfirmedproxy``/``*_newmemberonlist`` codenames
     (admin changelists and inlines; the API gates registrations on
     ``may_manage_all_registrations`` and the object rules, participants on the
     excursion); the menu codenames ``finance.view_bill``,
     ``finance.view_statement``, ``mailer.view_message``,
     ``members.view_member``, ``view_freizeit``, ``view_memberwaitinglist``;
     and ``material.*`` (the old material app, superseded by ``equipment``).
     ``finance.view_global_statementunsubmitted`` is read only by a proxy's
     admin rule; ``view_global_statement`` now also grants
     ``statements.view_drafts``, as it showed drafts (PQ3).

D1
   Roles with scopes (A) over per-object ACLs (B), Zanzibar-lite (C), built-in
   roles in code (D) and curated ``auth.Group`` codenames (E).
   *Recommended: A, shipping D's roles as templates; D is the fallback if the
   role editor is too much to maintain* (2.11).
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
   split, and assignments already have validity dates. It goes together with
   D13 (the ruleset interface). The rows, with their dates and history and
   including members without an account, move in 3.1 step 9; this needs
   assignments to members (2.1, phase 1).
D6
   Merge ``may_invite_as_user`` and ``may_set_auth_user`` into
   ``members.manage_logins``? *Recommended: yes*, if the report shows they're
   granted together.
D7
   Granularity of ``website.manage`` (one vs per CMS area),
   ``catalogue.manage``, ``mail.delivery.manage``, ``transactions.edit``.
   *Recommended: one each, unless the report shows partial grants.* The
   default group "Trainings" shows them on every installation, so
   ``catalogue.manage`` is split per category
   (``training_categories.{view,manage}``,
   ``activity_categories.{view,manage}``) and ``trainings.delete`` is split
   from ``trainings.edit``. The other three stay one each unless the phase-0
   report shows partial grants on a production database.
D8
   Keep the ``list`` vs ``view`` distinction for members ("einfache" vs
   "normale Anzeigeberechtigung")? *Recommended: keep*, the user manual relies
   on it, and extend it as ``.list`` capabilities to every area with a
   list-only right today (2.1), which is what makes the import lossless.
D9
   Members may delete **their own** member record today (``may_delete`` is true
   for oneself, so ``DELETE /api/members/{own id}`` succeeds for any
   account with a member). Keep this in the migration for parity and remove it as the first
   role edit? *Recommended: remove* (not part of this proposal's parity).
D10
   Stage-lock semantics for statements: a separate
   ``statements.edit_submitted`` capability, with ``statements.edit`` (any
   scope) drafts only, or one ``statements.edit`` whose scope ``all`` also
   reaches submitted statements while ``own``/``led_excursions`` stop at the
   draft? *Recommended: the separate capability* (2.1): it says in the editor
   what it does, and keeps a ``process`` holder out of their own submitted
   statement unless explicitly given ``edit_submitted``.
   ``statements.move_excursion`` stays a separate capability (scope
   ``led_excursions``, base role only). Folding it into ``statements.edit``
   was recommended "if the adapter stays simple" and is dropped: it would give
   ``statements.edit@all`` holders the move, which ``_guard_excursion_release``
   refuses them today (2.3).
D11
   Treat edits that hand out rights as role assignments in the escalation
   check: member groups (``members.edit_groups``), group leaders
   (``groups.manage``) and excursion leaders (``excursions.edit``), plus
   granting Kompass access? *Recommended: yes* (2.7). Today these need only
   the edit right; it is a tightening (X4, X5), in phase 5.
D12
   Registrations: split into ``registrations.list`` / ``.view`` /
   ``.manage`` / ``.delete`` with scopes ``all``, ``led_groups``, ``groups``,
   ``members``, and carry the member ACL rows over to both members and
   registrations? *Recommended: yes* (2.3, 3.1 step 3). Without it, ACL rows
   such as ``view_groups={H}`` lose their effect on H's registrations.
D13
   Ruleset interface: ``CONTEXT_VERSION = 2`` with ``capabilities`` /
   ``capability_holders``, version-1 rulesets translated through the
   mapping table for one release cycle and refused at load if a codename
   can't be translated, and holders resolved at the evaluation date from the
   assignments' validity? *Recommended: yes* (2.9).
D14
   ``is_superuser`` stays editable in the SPA by superusers (today's
   behaviour), rather than only by OIDC or ``manage.py``? *Recommended: keep*
   (2.10).
PQ1–PQ4
   The product questions in 3.3. PQ1 (leaders *view* their groups'
   registrations and the group) no longer has to be answered before phase 2.

.. _permissions_redesign/reconciliation:

*****************************************
Appendix A. Codename reconciliation
*****************************************

Generated on ``20d9ae74`` by searching ``jdav_web/`` and ``frontend/src/`` for
every string literal of the form ``"<app>.<codename>"`` (which covers
``has_perm(``, ``authorize(``, ``authorize_any(``, ``get_authorized(``,
``has_global_perm(`` in ``rules_permissions``, ``may_view_field(`` field
gates, ``OWNED_MEDIA``, ``TARGETS`` in the selection endpoints and the SPA's
``can(``), excluding tests, migrations, the admin modules and ``jet.py``;
plus the codenames built from strings (``contrib/permissions.py:27,29``,
``contrib/models.py:35``) and every django-rules predicate. ``permission_required``
is not used anywhere. That gives 169 literal codenames (signal
``dispatch_uid`` strings removed), plus the ``list_global_*`` /
``view_global_*`` / ``change_global_*`` names built from strings for the
models passed to ``scope_queryset`` and the selection endpoints. Each one maps
as below, and the reconciliation test (3.2) fails if a new one appears that
this table doesn't list.

.. list-table::
   :header-rows: 1
   :widths: 50 50

   * - Codenames (where checked)
     - Target
   * - ``members.list_global_member`` (``scope_queryset``),
       ``view_global_member``, ``change_global_member``,
       ``delete_global_member``, ``add_global_member``;
       ``view_obj_member``, ``change_obj_member``, ``delete_obj_member``
       (guards, inlines, media, documents)
     - ``members.list`` / ``.view`` / ``.edit`` / ``.delete`` / ``.create``
   * - ``members.{view,add,change,delete}_obj_emergencycontact``
       (``inlines_member.py``)
     - ``members.view`` / ``members.edit`` on the member
   * - ``members.may_change_member_group``, ``may_change_organizationals``
       (field gates ``schemas.py:265-283``), ``may_see_qualities``,
       ``may_invite_as_user``, ``may_set_auth_user`` (field gates
       ``schemas.py:305,311``)
     - ``members.edit_groups``, ``.edit_organizational``,
       ``.view_qualifications``, ``.manage_logins`` (D6)
   * - ``members.confirm_dav_membership`` (``guard_confirm_dav_membership``)
     - ``members.confirm_dav``
   * - ``members.may_manage_all_registrations``;
       ``{view,change,delete}_obj_memberunconfirmedproxy``
     - ``registrations.list`` / ``.view`` / ``.manage`` / ``.delete``
   * - ``members.{view,add,change,delete}_global_memberwaitinglist``,
       ``list_global_memberwaitinglist``;
       ``{view,change,delete}_obj_memberwaitinglist``
     - ``waitinglist.list`` / ``.view`` / ``.manage``
   * - ``members.view_group``, ``add_group``, ``change_group``,
       ``delete_group``
     - ``groups.list`` / ``.view`` / ``.manage``
   * - ``members.{view,add,change,delete}_global_membertraining``,
       ``list_global_membertraining``;
       ``{view,change,delete}_obj_membertraining``
     - ``trainings.list`` / ``.view`` / ``.edit`` (add, change) /
       ``.delete``
   * - ``members.manage_success_trainings``
     - ``trainings.record_success``
   * - ``members.{view,add,change,delete}_trainingcategory``
     - ``training_categories.view`` / ``.manage``
   * - ``members.{view,add,change,delete}_activitycategory``
     - ``activity_categories.view`` / ``.manage``
   * - ``members.{view,add,change,delete}_klettertreff``
     - ``klettertreff.view`` / ``.manage``
   * - ``members.{view,add,change,delete}_membernotelist`` (incl. the plain
       ``change_membernotelist`` change filter)
     - ``notelists.view`` / ``.manage``
   * - ``members.{view,add,change,delete}_{permissionmember,permissiongroup}``
     - ``roles.view`` / ``roles.manage``
   * - ``members.list_global_freizeit``, ``view_global_freizeit``,
       ``change_global_freizeit``, ``delete_global_freizeit``,
       ``add_global_freizeit``; ``{view,change,delete}_obj_freizeit``
     - ``excursions.list`` / ``.view`` / ``.edit`` / ``.delete`` / ``.create``
       (``add_global_freizeit`` also gates the crisis list from a selection
       and, with ``add/change_group`` and ``change_global_freizeit``, the
       leader pickers ``youth_leaders.py:104-108``: those accept any of the
       four, i.e. ``excursions.create | excursions.edit@all | groups.manage``)
   * - ``members.view_approval_excursion``, ``manage_approval_excursion``
     - ``excursions.view_approval`` / ``.approve``
   * - ``finance.list_global_statement``, ``view_global_statement``,
       ``view_global_statementunsubmitted``, ``view_obj_statement``,
       ``view_global_billon{statement,excursion}proxy``
     - ``statements.list`` / ``.view`` / ``.view_drafts``
   * - ``finance.change_global_statement``, ``change_obj_statement``,
       ``change_global_billon*proxy``
     - ``statements.edit`` (drafts) + ``statements.edit_submitted``
   * - ``finance.change_obj_statementonexcursionproxy``
       (``_guard_excursion_release``)
     - ``statements.move_excursion``, ``led_excursions`` only, not folded
       into ``statements.edit`` (D10)
   * - ``finance.delete_global_statement``, ``delete_obj_statement``,
       ``delete_global_billon*proxy``
     - ``statements.delete``
   * - ``finance.add_global_statement``, ``add_obj_statementonexcursionproxy``
     - ``statements.create``
   * - ``finance.process_statementsubmitted`` (guards, override, field gates
       ``schemas.py:361,367``, ``router.py:142``, the reference ruleset,
       ``finance_upgrade_check``); ``approve_obj_statement``
     - ``statements.process``; approval = ``process`` + routing
   * - ``finance.may_manage_confirmed_statements``
     - ``statements.manage_paid``
   * - ``finance.view_transaction``;
       ``add_transaction``, ``change_transaction``, ``delete_transaction``
     - ``transactions.view``; ``transactions.edit`` (+ ``statements.edit_submitted``)
   * - ``finance.{view,add,change,delete}_ledger``
     - ``ledgers.manage``
   * - ``finance.view_ruleset``, ``change_ruleset``;
       ``finance.{view,add,change,delete}_roleassignment``
     - ``rulesets.view`` / ``.manage``; ``finance_roles.manage`` (D5)
   * - ``mailer.list_global_message``, ``{view,change,delete}_global_message``,
       ``{view,change,delete}_obj_message``, ``add_global_message``
     - ``messages.list`` / ``.view`` / ``.edit`` / ``.delete`` / ``.create``
   * - ``mailer.{view,add,change,delete}_emailaddress``
     - ``mail.addresses.manage``
   * - ``mailer.{view,add,change,delete}_maildeliverystate``,
       ``{view,change}_deliveryattempt``
     - ``mail.delivery.manage``
   * - ``equipment.manage_inventory``, ``manage_lending``
     - ``equipment.inventory`` / ``.lending``
   * - ``startpage.{view,add,change,delete}_{post,section,faq,link,image,memberonpost}``
     - ``website.manage`` (D7)
   * - ``feedback.view_feedback``; ``change_feedback``, ``delete_feedback``
     - ``feedback.view`` / ``.manage``
   * - ``ludwigsburgalpin.{view,add,change,delete}_termin``
     - ``events.manage``
   * - ``logindata.{view,add,change,delete}_logindatum``
       (``admin_router.py``)
     - ``accounts.view`` / ``.manage``
   * - ``logindata.{view,add,change,delete}_registrationpassword``
     - ``accounts.registration_passwords``
   * - ``logindata.create_personalaccesstoken``
     - ``accounts.tokens``
   * - ``logindata.{view,add,change,delete}_authgroup``
     - ``roles.view`` / ``roles.manage``
   * - ``audit.view_auditentry`` (``audit/permissions.py``, merged after
       ``20d9ae74`` in #488–#490)
     - ``audit.view``
   * - ``is_staff`` (``contrib/api/auth.py:58``, ``rules.is_staff``,
       ``_may_use_kompass``), ``is_superuser``
     - ``kompass.use`` (D2); break-glass (2.10) for every capability except
       ``kompass.use``, so a superuser without ``is_staff`` stays refused

**Predicates → scopes.**

.. list-table::
   :header-rows: 1
   :widths: 50 50

   * - Predicate (file)
     - Scope
   * - ``is_oneself``, ``may_view/may_change/may_delete`` self branch
       (``members/rules.py``)
     - ``self``
   * - ``may_view/may_change/may_delete`` ACL branches, ``member_acl_q``
     - ``groups(H)``, ``members(m)``
   * - ``is_leader``, ``is_leader_of_excursion``, ``leads_excursion``
       (``members/rules.py``, ``finance/rules.py``)
     - ``led_excursions``
   * - ``is_leader_of_relevant_invitation``, the led-groups lists
     - ``led_groups``
   * - ``is_creator`` (``finance/rules.py``, ``mailer/rules.py``)
     - ``own``
   * - ``not_submitted``, ``statement_not_submitted``
     - stage guards (2.1)
   * - ``may_approve``
     - ruleset routing, stays in ``finance`` (2.9)
   * - ``memberize_user``, ``has_global_perm``
     - gone (the evaluator works on the account's grants)

**Named but not access checks.** ``finance.forget_deleted_member``,
``logindata.note_password_change``, ``logindata.revoke_tokens_on_password``
are signal ``dispatch_uid`` strings. ``finance.view_bill``,
``view_bill_admin``, ``view_statement``, ``members.view_member``,
``view_freizeit``, ``view_membertraining``, ``view_memberunconfirmedproxy``,
``mailer.view_message``, ``material.*`` appear only in ``jet.py`` (the admin
menu) and are dropped with the admin. ``finance.delete_bill`` and
``members.change_memberunconfirmedproxy`` appear only in frontend tests.
