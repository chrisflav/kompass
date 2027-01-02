# Changelog

All notable changes to Kompass. Versions are tagged `vX.Y.Z`; see
[Releases](docs/source/development_manual/releases.rst) for how releases and maintenance branches
work. Numbers in parentheses are pull requests on
[chrisflav/kompass](https://github.com/chrisflav/kompass/pulls?q=is%3Apr+is%3Amerged).

## Unreleased

### Upgrade notes

- **Check the access import before upgrading.** Access is now decided by roles (the `access`
  app), and the upgrade's migration `access/0003` turns every permission group, every
  account's own permissions, the member access lists, Kompass access and the finance role
  assignments into roles. It first compares every account's rights before and after. **If any
  account would lose a right, or a permission the import doesn't know is granted, the
  migration stops, prints the comparison and writes no roles.** The master container runs
  `migrate` with `set -o errexit` (`docker/production/entrypoint-master.sh`), so a refused
  migration stops it, and Docker restarts it into the same refusal: Kompass is down until the
  previous image is started again. 3.1.1 doesn't read the `access` app's tables, so it works on
  the partly migrated database; fix what the comparison lists there, then upgrade again.

  3.1.1 has no `access_import` command. Run the new image's command against the current
  database, without migrating: pull the new image (change the tag first if you pinned a
  release), but don't run `docker compose up` yet, and run

  ```
  docker compose pull master
  docker compose run --rm --entrypoint "" master python jdav_web/manage.py access_import --dry-run --names
  ```

  `--entrypoint ""` skips the entrypoint script, so nothing is migrated: the command only
  reads the old tables and prints the comparison (it exits with an error while the import
  would refuse). Alternatively, 3.1.1's `docker compose exec master python
  jdav_web/manage.py access_report --names` lists under "Co-granted codenames" every
  permission group and account holding only part of a merged right (`PARTIAL`); an account
  whose permission groups and own permissions together hold all of it is fine (see below).

  What to do about each part of the dry run:

  - **"Lost"**: rights an account has today and wouldn't have after. Almost always the
    permissions of a merged right that the account holds only in part (next item): grant the
    rest, or take the part away. Then run the dry run again.
  - **"Unknown codenames in use"**: permissions the import doesn't know, named with the
    permission group or account holding them. Take them away (they are left over from an older
    version or a local change), or report them if Kompass should know them.
  - **A member access list naming single members** shows as a lost `…@members(<id>)` right.
    Lists can only name member groups now: replace the member with a group, or remove the
    entry.
  - **"Combined across permission groups"**: accounts that hold a merged right only by adding
    up several permission groups, or a group and their own permissions. Nothing to do: each gets
    a role "Combined rights of …" with that right, which is kept in step when the groups or the
    account's permissions change.
  - **"Gained"**: rights an account gets that it doesn't have today, imported. Read them; take
    the permission away before upgrading if a widening is not wanted.
- **A merged right is granted only when all its permissions are held.** Where several
  permissions became one right (managing events, the website, ledgers, transactions, note
  lists, accounts, access lists, …), an account that doesn't hold all of them doesn't get that
  right, and the dry run lists the permissions it holds under "Lost". As in Django, what
  counts is what the account holds across all its permission groups and its own permissions
  together: a "read" group and a "write" group together hold the whole right. On the
  Ludwigsburg database the only account holding part of one holds add, change and delete of
  the events without view. Editing the permission groups after the upgrade follows the same
  rule.
- The dry run lists under "Not compared" what the comparison can't see: accounts whose
  member access lists make them list the trainings of a group's members today, which they no
  longer do (the training list follows only the training permissions now).
- **Member access lists can no longer name single members** (`*_members`), only groups: no
  production database used them. The import refuses a database where one does.

### Changes

- **Every access check goes through the `access` app**: the API's guards, lists, per-object
  flags, field gates, protected media, generated documents and the notifications ask an
  account's roles by capability (`members.edit`, `statements.process`, …) instead of Django's
  permission codenames and the member access lists. A refusal's `detail` names the capability.
  The permission groups, an account's groups, the member access lists and Kompass access are
  still edited where they were: each change updates the roles made from them.
- **Joining a member group whose access list grants rights needs those rights.** Adding a
  member to such a group (as a member, through a registration, an invitation or a promotion from
  the waiting list) gives them what the list grants, so it takes `roles.manage` and every
  capability the list grants on the groups it names. Editing an access list takes the same:
  `roles.manage` and every capability the new list grants on the groups it names.
- **The sign-up permission group is guarded.** Every account registered through the sign-up
  joins the permission group named "Standard". Renaming a group to or from that name, or
  deleting it (after which every registration fails), is refused unless the caller holds every
  permission of the group concerned.
- Intended differences: the training list no longer lists trainings whose detail was refused
  (it followed the member list's access lists); a group leader's statement list also shows the
  statements of their groups' excursions, which they could already open; holders of
  `view_global_statement` without `list_global_statement` see every statement in the list,
  which each of them could already open.
- **`GET /api/members/me` says what the caller holds by its roles**: `grants` (every
  capability with the scopes it is held at). The member list's rows say whether the caller may change the member
  (`permissions.change`). `capabilities` and the codenames of `permissions` are still sent.
- **Kompass shows what the roles allow.** Every menu entry, button, tab and field that
  depended on a Django permission now asks for the capability the API checks for it, so they
  follow the roles, including the base role and roles held through member groups. What changes
  for the user, in each case to match what the API already allowed or refused:
  - *Zugangstokens* is in every account's menu: everyone may list and revoke their own tokens.
    Only creating one takes the right to create tokens.
  - A right that several permissions make up (the ledgers, the website, the events, the email
    addresses, mail delivery, the finance roles, the accounts, the registration passwords, the
    feedback, the roles and access lists, inviting members and linking accounts) shows its entries
    and buttons only to those who hold all of it. Holding part of it showed them before, and the
    API refused the request.
  - On a selection of members, *Echo anfordern* and *Bestätigung aufheben* are offered when
    the caller may change every selected member, as the API checks member by member. Before,
    they needed the right to change every member.
  - The *Berechtigungen* tab of a member appears only if the caller may also change the
    member, which reading the access list needs.
  - *2FA zurücksetzen* is no longer offered on a superuser's account to someone who isn't one.
- **Rollen**: *Verwaltung* > *Rollen* lists every role with its rights and holders. Holders
  of `roles.manage` create and edit roles, optionally from a template, and assign them to
  accounts, members and member groups with a start, an end and a comment. They can end an
  assignment (the row is kept) or remove it. Each of these steps is refused unless the caller
  holds every right of the role at a scope covering it, and the refusal says what is missing. An
  assignment starts today or later and ends no later than the caller holds those rights itself.
  The roles imported from the permission groups, access lists and finance roles, and who holds
  them, are still edited there. Holders are named only to whoever may see the accounts and
  members. The API is `/api/access/…`.
- **Adding a member to a group that holds a role** (changing the member, creating one, inviting
  or promoting a waiting-list entry) takes `roles.manage` and every right of the group's roles,
  as assigning them does. This is checked for the roles given in the editor as well as for those
  from the group's access list.
- **Linking an account to a member, and inviting a member without one,** take `roles.manage` and
  every right of the roles of the member and of its groups, for as long as the member holds them:
  the account gets those roles. So does changing the email address of a member without an
  account that holds such a role, as the invitation goes there. Superusers need nothing more.
- **Changing how an account signs in needs the rights it holds.** Each of these now takes
  covering every right of the account's roles (assigned to the account, to its member or to the
  member's groups, in force or starting later, also while the account is inactive), for as long
  as the account holds them: changing the email addresses of a member with an account,
  requesting a password reset, inviting or resetting through a login key (checked again when the
  key is used), setting the password, resetting the second factors or exempting the account from
  them, editing or deleting the account in *Verwaltung* > *Benutzer\*innen*, and deleting its
  member. Before, only the account's permissions and the member access lists counted. Superusers,
  and changes to one's own account, need nothing more.
- **Renaming an account is checked like the credential changes above, not only as an edit of
  the account**: it also takes the member rights check (the access lists, and leading groups or
  excursions), which a plain edit (its Kompass access, its groups, …) does not. With
  `OIDC_LINK_EXISTING_BY_USERNAME` on, a sign-in through the identity provider under the new
  username links to the renamed account, taking it over the same way a password change would.
- `manage.py access_import` re-runs the import (`--dry-run`: only compare). The parity tests
  (`access/tests/parity.py`) rebuild the grants of the Ludwigsburg report and compare the old and
  the new decisions for every account, capability and object.

## 3.1.1 (2026-12-31)

### Changes

- The production image includes tikz and pbox, for section templates that use them.
- **The message list is faster**: `/api/mailer/messages` loads the groups of its messages into a
  plain list instead of building a queryset per message, which took most of the time of a long
  list (2000 messages: 170 ms → 130 ms per request on SQLite). The response is unchanged.
  New tests check that the template and e-mail address lists run the same number of queries
  however many rows they have.
- Small simplifications without a change in behaviour: the uploads of link icons, registration
  forms and training certificates name the shared lists of accepted types, `normalize_name` loses
  two flags no caller set, and duplicated test fixtures and frontend helpers are shared.

### Removed

- **More leftovers of the old administration**: the column labels, sort fields and boolean
  markers (`short_description`, `admin_order_field`, `boolean`) on the methods of messages,
  members, waiters, invitations, start-page sections and posts and material; the admin columns of
  the old material inventory (`quantity_real`, `admin_thumbnail`, `ownership_overview`,
  `not_too_old`, with `yearsago` and `MAX_TIME_MATERIAL`) and its unused fixture
  `material/materials.json`; and the write of the long-removed `invited_for_group` field when a
  waiter is invited to a group. In the frontend: `useHelpTexts`, which no page used.

## 3.1.0 (2026-12-21)

### Upgrade notes

- **Tables must be `utf8mb4` on MySQL/MariaDB** (taxis #680). A database created under an older
  server default has tables that refuse arrows, emoji and other characters outside `latin1` or
  the three-byte `utf8`, and saving a message or feedback containing one failed with a server
  error. After upgrading, run `manage.py check --database default`: it warns about tables with
  text columns that are not `utf8mb4` (`mailer.W002`) and names them, typically including
  `mailer_message` and `feedback_feedback`. After a backup, convert every named table with
  `ALTER TABLE … CONVERT TO CHARACTER SET utf8mb4`, using the collation the other tables have
  (MariaDB 10.11: `utf8mb4_general_ci`), as the database notes under "Initial installation" in
  the deployment docs describe; they give a statement that converts them all. New installations
  create the database with `CHARACTER SET utf8mb4`. Migration `mailer/0021` widens two columns
  and runs as usual.

- **Delete the generated documents older versions kept** (#553, taxis #649). Older versions
  wrote every list, proof and export directly into `media/memberlists/` and never deleted it.
  The master container deletes them on its first start after the upgrade. Without the Docker
  images, run `manage.py discard_old_renders` once after upgrading (`--dry-run` lists what it
  would delete).

- **The Celery worker runs two child processes instead of one per CPU** (#558). Set
  `CELERY_CONCURRENCY` in the `celery_worker` container's environment to change it. The
  deployment docs' new section "Memory and worker processes" lists this and the other settings
  of the worker pools (`UWSGI_PROCESSES`, `UWSGI_THREADS`, `UWSGI_RELOAD_ON_RSS`,
  `CELERY_PREFETCH_MULTIPLIER`, `CELERY_MAX_TASKS_PER_CHILD`, `CELERY_MAX_MEMORY_PER_CHILD`) and
  how to set them per service. Optionally, `CELERY_BEAT_EMBEDDED=true` in `.env` runs Celery
  beat inside the worker, which saves another ~110 MB: the `celery_beat` container then idles
  and can be deleted from `docker-compose.yaml`. Nothing needs to be set to upgrade.

- **Pinned service images are not updated by `docker compose pull`.** The compose files name
  MariaDB, memcached and Redis by version tag and digest, so a copy of
  `deploy/docker-compose.yaml` keeps the exact image it names until the line is changed. When
  upgrading, take these lines over from the release's compose file as well. The repository's
  Dependabot configuration (`.github/dependabot.yml`) now proposes new digests and minor or patch
  version tags for the base and service images every week; a new major version is not proposed
  and is upgraded on its own.

### New features

- **Anonymised read-only access tokens for AI agents, switched off** (#562, design #435). A
  personal access token can be created as *anonymised* (`/kompass/tokens`, labelled
  "anonymisiert, nur lesen"): it may only read (`GET`/`HEAD`, everything else is refused with
  `code: "anonymised_read_only"`), and every route but the new `/api/anonymised/` refuses it
  (`code: "anonymised_token"`), checked centrally in the API's authentication. There it reads a
  catalogue, five fixed tables (`klettertreff`, `excursions`, `excursion-participants`,
  `members-group-age`, `members-group-gender`) and, with `feedback.view_feedback`, the feedback
  with e-mail addresses and phone numbers masked and resolved notes older than 12 months left
  out. Each table is served only to holders of the global right to list what it counts, and only
  from stored snapshots: the daily task `members.tasks.take_anonymised_snapshots` (beat entry
  "members: take anonymised snapshots", `[schedules] anonymised_snapshots`, default `"00:00"`)
  takes the member tables at the end of each quarter and freezes the event tables 14 days after
  it, suppressing every cell below *k* persons (`[api] anonymised_min_cell_size`, default 5,
  never below 3) and further cells until an exact audit over every sum of the tables places no
  suppressed cell between bounds less than *k* apart. `manage.py anonymised_snapshots` runs it
  by hand and revises (`--revise members 2026-Q3`, `--revise events 2026`, `--reason`, which is
  published and so may name no date, number, member or group) or deletes (`--delete-all`)
  snapshots; a revision also suppresses every cell whose persons, attendances or participations
  changed by 1 to *k* − 1. Years are deleted after `[api] anonymised_snapshot_years` (5).
  Snapshots are suppressed outside any database transaction, and stored under a lock of their
  year, so that two runs storing snapshots of the same year store one after the other.
  Tokens of third-party applications are refused on `/api/anonymised/` even with the
  `kompass-api` scope. **The feature is off by default** (`[api] anonymised_enabled = false`). The
  legal points in the development manual's "Anonymised access tokens" were signed off on
  2026-12-21; an instance switches it on once it has the documents listed there (provider
  agreement, Art. 30 entry, DPIA screening). While it is off, no such token can be created, `/api/anonymised/` refuses every token and no snapshot is
  taken. Migrations `logindata` 0009 and `members` 0071 add the token flag and the snapshots.

- **A note on each waiting-list invitation** (taxis #684). Whoever manages the waiting list can
  record on an invitation why it was declined (say, the group's weekday does not fit), so the
  next person reading the list knows when it is worth asking again. The note is edited on the
  entry's *Einladungen* tab (`PATCH /api/members/waiters/{id}/invitations/{invitation_id}`,
  `members.change_global_memberwaitinglist`, like changing the entry), and the latest
  invitation's note shows under its status in the list (`/kompass/waiters`), where the search
  finds it too. It is visible to whoever sees the entry. When the entry is taken over directly as
  a member, the non-empty notes are appended to the member's comments with group and date;
  otherwise they are deleted with the entry and its invitations. A migration adds the field
  (`members` 0068).

- **Messages to every group whose members one may list.** A message may now be addressed to
  a group if the writer may list its members: with `members.list_global_member` or
  `members.view_group` every group, otherwise the groups they lead and the groups named in
  their member rights' *May list members of groups* (`PermissionMember.list_groups`), directly
  or through the rights of a group they belong to (`PermissionGroup.list_groups`). Before, only
  `members.view_group` and the groups one leads counted, unlike the individual recipients, who
  were already checked by the list rights. To let youth leaders write to, say, the
  "Jugendleiter" group, grant the group's members list rights on it, for example through the
  *Jugendleiter* group's own group permissions. The composer's group picker and the start
  page's `?group=` preset offer exactly these groups, from the new
  `GET /api/mailer/recipient-groups`; other group pickers and `GET /api/members/groups` are
  unchanged, as is the Klettertreff group check.

### Security

- **Security hardening from the December 2026 audit** (#555):
  - **A message only to an excursion one may see.** Addressing a message to an excursion now
    refuses one the writer may not view, with a 422 on `to_freizeit`. Before, anyone who may
    write messages could mail any excursion's participants and read its participants from the
    answer. An excursion already on the message stays.
  - **A token no longer weakens its own account's sign-in.** The user administration
    (`/api/logindata/users/{id}/reset-two-factor`) refuses to remove one's own second factors;
    they are managed in the two-factor settings, which ask to confirm it is you. One's own
    password is set there (`…/set-password`) only from the frontend's sign-in, not with a
    personal access token or another application's token. The user administration of the
    frontend no longer offers either on one's own account.
  - **Excursion and note-list documents need the list itself.** The documents of an excursion
    (crisis and notes lists, seminar documents, LJP proofs, SJR application) now need
    `members.view_obj_freizeit` on it, and a note list's summary `members.view_membernotelist`.
    Before, being allowed to view each participant was enough, so anyone could download those
    of an excursion without participants, receipts included.
  - **`/confirm` refuses whom the rules exclude from signing.** Under rules with a forbid (for
    example "nobody the statement pays signs it"), the excluded person was refused on
    `/approve` but could pay the statement out on `/confirm` once the quorum was met, as it is
    after an unconfirm. `/confirm` now answers 422 for them.
  - **No link keys in the admins' error mails.** The mail about an error in a request shows the
    values of secret query parameters (`key`, `token`, `code`, …) as `***`, in the URL, the
    `GET` data, `QUERY_STRING` and the `Referer` of the frontend page, and, with
    `[logging] error_report_include_html` on, in the variables of the traceback's frames
    (the request, a view's `key`). Before, a 500 on a public route mailed a key that still
    worked.
  - **Browser security headers for the frontend.** nginx serves the app with
    `X-Frame-Options: SAMEORIGIN`, `X-Content-Type-Options: nosniff` and
    `Referrer-Policy: same-origin`, so other sites cannot frame it and the keys in the links
    of its self-service pages do not reach them as `Referer`. `.venv/` is kept out of the
    image's build context.
  - **`"false"` in quotes is off** for `[oidc] enabled`, `[oidc] link_existing_by_username` and
    `[api] cors_allow_credentials`. Before, a quoted `"false"` counted as on.
  - **pypdf 6.21.4**, which fixes many denial-of-service advisories for crafted PDFs (uploaded
    receipts are read with it), and an updated certifi.

- **Klettertreffs and messages only for groups one may pick.** Creating a Klettertreff, or moving
  one to another group, and addressing a message to groups now refuse a group the caller may not
  pick, with a 422 on the field (`group_id`, `to_groups`). The groups one may pick are those
  `GET /api/members/groups` lists: every group with `members.view_group`, otherwise the groups one
  leads (for messages, also the groups whose members one may list, see above). Before, the API
  checked only the permission to create the Klettertreff or message, so a hand-made request
  could file a Klettertreff under, or write to, any group; the SPA never
  offered those groups. A message's or Klettertreff's groups that are already set stay valid when
  someone with a narrower scope edits it. The start page's group presets
  (`/kompass/klettertreff?new=1&group=`, `/kompass/mailer/messages/new?group=`) likewise ignore a
  group the user cannot pick.

- **Frontend test tooling without known vulnerabilities** (taxis #542). The frontend's tests now
  run on vitest 5 (with `@vitest/coverage-v8` 5), and `npm audit` in `frontend/` reports no
  findings. The previous vitest 3 pulled in versions of tinypool (critical), `@vitest/mocker`,
  `glob`, `minimatch`, `test-exclude` and `semver` with published advisories. All of these are
  development dependencies only; none reached the built frontend.

- **Statements forget their approvals when rejected or unconfirmed.** Rejecting a submitted
  statement and undoing a confirmation now withdraw its signatures, retire the decisions
  recorded on its approval steps (signed, overridden) and mark every bill as not covered, so the
  finance department decides again on what comes back and a payout needs every signature again.
  Withdrawn signatures no longer count but are kept: the approval page lists them below the
  current ones with the date they were withdrawn (`withdrawn_signatures` in
  `GET /api/finance/statements/{id}/approval`, migration `finance/0032`). A dropped override is
  named on the retired approval row. Decisions still carry over while the same submission is
  resolved again, as when a bill is covered after submission. Rejecting, undoing a confirmation,
  signing and overriding an approval step lock the statement and check its stage under that
  lock, so they run one after the other: a signature or override given while the statement is
  taken back is either refused or withdrawn with the others, an override can no longer pay out a
  statement that was rejected since the request read it (which a statement without bills was
  open to), and a reject, undo or override of a statement whose stage changed since the request
  read it is refused with 422.
- **Bill writes are validated like the other writes.** Creating and changing a bill through the
  API checks the fields it sets against the model (length of the short description, digits of
  the amount) and answers 422 instead of storing or failing on the database.
- **Reply-To only from the addresses the composer offers.** A message's Reply-To addresses
  (`reply_to_email_address`) must be ones `GET /api/mailer/email-addresses` lists for the
  writer, so all forwarding addresses with `mailer.view_emailaddress` and none without;
  others answer 422. Addresses already on a message stay.
- **Excursion invitations only to groups whose members one may list.** Inviting groups to an
  excursion's registration (`groups`) now refuses a group outside the ones the mailer offers
  for messages (`GET /api/mailer/recipient-groups`), with a 422, the dry run included. The
  invitation dialog offers those groups. Single members and note lists are unchanged.
- **Joining a group that grants rights.** Adding a member to a group whose access list names
  members or groups (when creating or changing a member, `group_ids`) now also needs
  `members.change_permissiongroup`, the right to edit those lists; otherwise 422. The same
  holds for inviting a waiting-list applicant to such a group and for turning an applicant
  into a registration for it (`POST /api/members/waiters/{id}/invite` and `…/promote`,
  `group_id`), which put the applicant into the group as well. Groups the member already
  belongs to and leaving a group are unchanged.
- **`approved` hidden in excursion lists as in the detail.** Without
  `members.view_approval_excursion`, `approved` is `null` wherever an excursion is listed or
  embedded (`ExcursionBrief`: the excursion list, a member's activities), as on the detail.
- **Material: handovers, loans and single pieces.** Handing material on with a return date now
  needs the approval a loan to the recipient would need, unless one may manage lending, leads
  the material's group, or passes a lent piece on until no later than its loan is due.
  `POST /api/equipment/loans` without lending rights refuses a piece another member holds
  (422 on `parts`); at the pickup of a confirmed reservation, a piece someone keeps without a
  loan can still be chosen. `GET /api/equipment/parts/{id}`, `/parts/lookup` and
  `/parts/match` show the holder and reservations as the piece list does: the holder only when
  it is the caller, and only one's own reservations, unless one may manage inventory or
  lending. Reservation notes and decision comments are limited to 300 characters, deficit and
  inspection comments to 2000.
- **Pinned images and Pillow 13.0.0.** The Dockerfiles and compose files name each base and
  service image by version tag and digest instead of floating tags such as `nginx:latest`,
  `mariadb` and `memcached:alpine`; the versions are those the tags resolved to
  (nginx 1.31, MariaDB 13, memcached 1.6, Redis 6.2). Pillow, which reads uploaded images, is
  updated to 13.0.0.

### Fixes

- **Generated documents no longer stay on disk when generating them fails** (#553, taxis #649).
  A list, form or proof is written into a directory of its own and deleted once it is served or
  sent, but a render that raised on the way (a template that cannot be rendered, `pdflatex` or
  `pandoc` that cannot be started, a PDF that cannot be read or written, a spreadsheet export
  that fails) left that directory, with the members' data written so far, behind. It is now
  deleted in every case. The new `manage.py discard_old_renders` deletes what older versions
  left directly in `media/memberlists/` (lists, proofs and exports named after the document and
  a date) and render directories older than a day, which only an interrupted render leaves; the
  master container runs it on every start.
- **A registration whose alternative email was cleared can be confirmed again** (#550, taxis #659).
  Clearing a pending alternative email (`PATCH /api/members/registrations/{id}`) kept it marked
  as unconfirmed, so *Bestätigen* refused, the forced confirmation found no address to override
  and re-requesting skipped the empty field: the registration could not be confirmed at all. A
  member without an alternative email now always counts as having it confirmed, and a pending
  confirmation link for it is dropped. A migration repairs registrations that are already stuck.
  If clearing the address leaves the registration ready, the youth leaders are notified, as when
  the address is confirmed. The forced confirmation only accepts a JSON `true` for
  `acknowledge` (no longer `"yes"` or `1`), and its button is hidden while the primary email is
  unconfirmed, which the API refuses anyway.
- **Texts of a group without contact email no longer read "None"** (#550, taxis #660). The mail
  confirming a trial meeting said "unter None", and the default invitation text and the
  missing-meeting-time hint said "Gruppenleitung ()". Where a group has no contact email, these
  texts, including customised ones using `{contact_email}`, now name the section's responsible
  address (`[section] responsible_mail`), and so does `{contact_email}` in the mailer's group
  templates, which was left empty. The invite dialog's warning about the missing contact
  email is now the API's text (`missing_contact_email_warning` on `GET /api/members/groups`), the
  same one the invite endpoint refuses with, and says which address the invitation names instead.

- **Leaders learn when a waiter leaves the waiting list** (taxis #697). A waiter who declined an
  invitation and left the waiting list in the same step was deleted together with the invitation
  before the notification was sent, so the group's youth leaders and the inviter never heard of
  it; leaving with the leave link (`POST /leave-waitinglist/{key}`) notified nobody at all. Both
  now notify the leaders and the inviter of every group with an open invitation. The duty
  notifications (`invitation.*`, `registration.ready`) take their text and recipients when the
  event happens and are still sent after the commit, so they arrive also when the waiter or the
  invitation is deleted before the mail goes out, registering through an invitation for example.
  A mail the outgoing server refused is sent with the next digest also in that case; before, the
  digest dropped it. The development docs on mail routing gained a section on who gets which
  mail (section addresses, waiting list notifications) and what to check on an instance when
  someone gets neither.
- **Feedback form: a failed send says why and keeps the text** (taxis #678). When a request got
  no response at all (connection dropped, offline, reset by a proxy, blocked by a browser
  extension), the frontend showed the browser's own error, "Failed to fetch". Every API request
  of the frontend now reports this as "Keine Verbindung zum Server — die Anfrage ist nicht
  angekommen …" instead. The feedback dialog shows any sending error inside the dialog, next to
  the text, which stays for another try; an unsent note is also kept when the dialog is closed or
  the page reloaded (per browser tab) and is discarded once sent. The note is kept per user and
  cleared on signing out, so on a shared device the next user neither sees nor sends it. Sending feedback is no longer
  refused (403) for a signed-in account that still has to set up a mandatory second factor.
- **Group templates render for every group one may address** (#548). Filling in a group template
  (`POST /api/mailer/templates/{id}/render` with `group_id`) required `members.view_group`, so
  youth leaders saw their groups in the template picker and then got a 403, and holders of list
  rights could write to a group but not fill a template for it. It now accepts exactly the groups
  a message may be addressed to (those of `GET /api/mailer/recipient-groups`, whose members the
  caller may list), and refuses others with 403. The template dialog's group picker offers these
  groups. A group template fills in only the group's name, meeting time and contact email; the
  recipient's name stays a placeholder until the message is sent, so list rights are enough.
- **Dashboard links: replacing the icon works again** (taxis #686). The frontend sent the file
  under a form field the API does not read, so every upload was refused, on the phone as on the
  desktop. An icon picked while editing is now also uploaded by "Speichern", once the rest of the
  form is saved, not only by its own "Hochladen" button, which is easy to scroll past on a small
  screen.
- **Less jumping when opening Kompass** (taxis #682). While the workspace's code loads, the
  loading message now shows inside the regular page frame (top bar, content column, footer)
  instead of alone in the top-left corner of a blank page, and the frame is not rebuilt when the
  page arrives. A signed-out visitor goes straight to the sign-in. The top bar's name and
  sections still settle once the account has loaded.
- **Profile menu entries share one font size** (taxis #683). "Abmelden" was larger than the
  entries above it.
- **Messages: a subject can be up to 255 characters, and a longer one is refused visibly**
  (taxis #679). The limit for message and template subjects was 50 characters. The API did not
  check it, so on MariaDB a longer subject failed as a server error, and saving or sending
  failed without saying why. The API now answers 422 on the `subject` field. The composer, the
  message editor and the template editor count the subject against the limit. A subject filled in
  from a template is no longer cut at the limit: it is kept whole and the editor asks for a shorter
  one. Brackets and other punctuation were always accepted.
- **Arrows, emoji and other non-ASCII text in messages and feedback** (taxis #680). Subject and
  body are sent as before (RFC 2047 encoded subject, UTF-8 body), and tests now cover it. The
  server error came from tables that are not `utf8mb4`; see the upgrade note. The feedback form
  counts an emoji as one character, as the API does.

### Changes

- **Start page: everyday actions first** (taxis #695). The start page now opens with the user's
  own work, each section with one primary action and at most five items:
  - *Meine Aktivität*: the user's upcoming excursions (where they are a youth leader), with
    participant count and a message button, under *Neue Ausfahrt*.
  - *Meine Gruppen*: the groups they lead, each with *Klettertreff* (opens the form with the group
    and today's date filled in) and *Nachricht* (opens a message to the group).
  - *Abrechnungen*: their statements in preparation, then the submitted ones greyed, under
    *Neue Abrechnung*.
  - *Material*: a catalogue search, and counts of borrowed material, reservations and requests to
    decide; *Ausgabe* for the material team.
  - The links, collapsed to one row below.

  An action appears only when the user may do it; a section with neither an action nor items is
  left out. On phones the sections stack in that order. `GET /api/members/excursions` takes
  `mine` and `upcoming`, `GET /api/finance/statements` takes `mine` and `status`; both only narrow
  what the user may list. `ExcursionBrief` gains `participant_count`. The excursion and Klettertreff
  lists open their create form for `?new=1` (the latter with `&group=`), the message form presets
  `?group=`, and the material browser `?q=`. The design and its decisions are in
  `docs/source/development_manual/startpage_design.rst`.
- **Material: the catalogue search also matches the description and the article number**
  (taxis #685), so a piece is found by what people call it.
- **Material: a retired piece is no one's any longer** (taxis #687). Retiring ends whoever held
  it, recorded in its custody history; a piece still out on loan stays with its borrower until it
  is taken back. Retiring a set retires the pieces built into it. "My material" leaves out
  retired pieces, including those retired before.
- **Material: taking material along at once sends no reservation mail** (taxis #688). The
  reservation the cart makes to pick "any N of a type" up straight away no longer mails the
  borrower that it is reserved (`take_now` on `POST /api/material/reservations`, honoured only
  for a period starting today). A request to another group still goes out.
- **Material: only PSA is inspected** (taxis #689). Other material gets no inspection, unless it
  was returned damaged, and is retired with the new action "Aussondern"
  (`POST /api/material/parts/{id}/retire`, inventory permission). Only PSA types have an
  inspection interval: it is no longer shown or stored for other types, and existing ones are
  cleared by a migration.
- **Material: the borrower chooses the pieces at pickup** (taxis #692). Picking up a reservation
  of "any N of a type" lists every piece of the type that is free, with its ID and where it is
  (a cupboard, or the person who has it), and nothing is ticked: the borrower ticks the ones
  they take, up to the number reserved (new `GET /api/material/reservations/{id}/candidates`,
  for the borrower or the desk, like picking up). Pieces reserved by their ID stay ticked, and
  others can still be added by their ID. Of another group's pieces, no more can be ticked than
  the group approved (the endpoint returns these `limits`). Handing out fewer pieces of a type
  than were reserved asks first, since the rest of the reservation is then released.
- **Material: what a borrower keeps already is not reserved for them again** (taxis #692).
  A reservation of "any N" no longer takes pieces the borrower holds without a loan (it
  preferred them until now), and the catalogue does not count them as free for them
  (`mine=true` on `GET /api/material/types` and `/types/{id}`). The Materialverwaltung and its
  Sätze still count every free piece, whoever looks. A piece can still be reserved by its ID.
- **Material: sets are put together in the Materialverwaltung** (taxis #693). A new tab
  "Sätze" lists the sets with the types they are made of. The inventory creates a set there
  with its first type, and adds, changes and removes its types, as on the type's page.
- **Material: "Bestand" is now "Materialverwaltung"** (taxis #694), in the menu and the page
  titles.
- **Material: tags are managed on their overview** (taxis #694). Creating a tag keeps one on
  the overview, which lists the types carrying each tag. It renames and deletes tags and takes
  a tag off a type (`DELETE /api/material/categories/{id}/types/{type_id}`, inventory
  permission). The separate page of a tag is gone; old links lead to the overview.
  `GET /api/material/categories` returns each tag's types.
- **Material: a set's own PSA-ID apart from its components'** (taxis #694). On a piece with
  pieces built into it, the field reads "Eigene PSA-ID", and the IDs of its components are
  listed apart under "IDs der Bestandteile".
- **User manual matches the frontend** (taxis #681). The pages the dashboard's
  "Dokumentation" link opens no longer name screens of the old administration: menu paths
  (*Verwaltung* > *Benutzer\*innen*, *Teilnehmende* > *Registrierungen*, *Alle Teilnehmende*),
  confirming a registration via *Aktionen*, where the registration form and photo are, and new
  how-tos for the *Dokumente* menu of an excursion (crisis intervention list, LJP documents, SJR
  application, which was "tbd"). Screens that want a picture carry a TODO comment instead of an
  old screenshot. A frontend test now checks that every link of the manual leads to a page of the
  app, every "*Area* > *Item*" is an entry of the navigation, and nothing points at the admin.
  Instances still on 2.x serve their own, older manual under `/static/docs/`: the manual is built
  into the image, so it is updated by upgrading to 3.0.
- **The member list is about ten times faster.** `GET /api/members/` computed each member's
  activity score with its four subqueries repeated five times over, and the count of excursions
  a member took part in scanned every excursion's participant entries once per member. The score
  is now one expression over the four subqueries, and a new index on the participant entries by
  member and list type (`members` 0070, an index only, which runs as usual) finds a member's
  entries directly. Measured with the benchmark at 600 members on SQLite: 731 ms before, 64 ms
  after; the query count and the scores are unchanged.

- **A third less memory for the same work** (#558). Measured with a section of 1500 members
  under a mix of the frontend's API calls, PDFs and messages to groups:

  | Container | Before | After |
  |---|---:|---:|
  | `spa_master` (4 × 4 uwsgi) | 1030 MB | 730 MB |
  | `master` (old hostname) | 315 MB | 187 MB |
  | `celery_worker` | 462 MB | 228 MB |
  | `celery_beat` | 165 MB | 134 MB |
  | `lmtp` | 152 MB | 121 MB |

  (proportional set size, roughly what `docker stats` shows). The uwsgi master and the Celery worker now
  load the URLconf and the API's schemas before forking their workers and freeze them, so they
  are shared rather than loaded by every worker (`jdav_web/preload.py`); a replaced worker no
  longer spends half a second loading them on its first request. `reload-on-rss` rises from 300
  to 400 MB, as RSS now counts the shared part. The image runs jemalloc as its memory allocator.
  The old hostname's uwsgi, which only redirects, runs one process with two threads. `pypdf`,
  `schwifty`, `openpyxl` and `xlsxwriter` are only imported where they are used, so beat and
  the LMTP router do without them. Requests take as long as before overall: the 95th
  percentile is 10–20 % lower, the median of the API calls 1–4 ms higher.

- **Only one Celery beat sends the periodic jobs**, however many run. Before, with
  `CELERY_BEAT_EMBEDDED=true` set only for `celery_worker` (in a
  `docker-compose.override.yaml`, say), beat ran there and in the `celery_beat` container, and
  every reminder and crisis intervention list went out twice. Every beat now takes a lock in
  Redis before it sends anything (`jdav_web/beat.py`, scheduler
  `jdav_web.beat:SingleBeatScheduler`); a second one stands by, logs which beat holds the lock,
  and takes over when that one stops. A compose file that overrides the beat or worker command
  has to name this scheduler instead of `django_celery_beat.schedulers:DatabaseScheduler`. The
  image's build steps no longer run with jemalloc preloaded; the containers and the test suite
  still do.

### Removed

- **Leftovers of the old administration and unused code**: the admin's forms for messages and
  e-mail addresses (`MessageForm`, `EmailAddressForm`; the forwarding rules they checked stay in
  `forwarding_error`, which the API uses), the old start page's contact box
  (`startpage/contact.html`), the static-recipient check of duty notification rules (the API
  refuses duty rules altogether), and the `django-markdownify` app and its `MARKDOWNIFY` setting,
  which nothing rendered with any more (with it `markdown`, `bleach`, `tinycss2` and
  `webencodings` leave the image).

## 3.0.0 (2026-12-13)

Kompass 3.0 is a single-page application on a REST API, without the Django admin.

### Upgrade notes (read first)

- **The Django admin is gone** (taxis #646). Everything it did is in the frontend under
  `/kompass`, which has had it since 2.1/2.2. Removed with it: the admin and django-jet (with
  django-nested-admin, no longer dependencies), their templates and static files, the admin's
  login page and its routes in Django (`/kompass`, `/admin` and `/jet` forward to the frontend
  now, see below).
  - **The old administration's hostname** (the `nginx` service on port `3001`, e.g.
    `admin.jdav-town.de`, see 2.2) has nothing left to serve: every address there, the
    administration's included (`/de/kompass/members/freizeit/<id>/change/`, `/admin`, `/jet/`),
    answers with a redirect to the same address at `frontend_base_url`, whose router leads to
    the matching page. The service, the port and the hostname's entries in `allowed_hosts` and
    `csrf_trusted_origins` are deprecated: keep them while bookmarks of the old administration
    should keep working, then remove the hostname from the TLS proxy (or redirect it to the main
    domain), from those two settings and from the OIDC provider's redirect URIs, and delete the
    `nginx` service from `docker-compose.yaml`. See "The frontend and the old administration" in
    the deployment docs.
  - **Old static files stay behind.** `collectstatic` never deletes, so the static volume
    (`web_static`) keeps the admin's and django-jet's files (`/static/admin/`, `/static/jet/`).
    They are harmless; to get rid of them, run `python jdav_web/manage.py collectstatic --clear
    --noinput` once in the master container, or remove the volume while the stack is down.
  - **The admin's tables are dropped.** `migrate` imports the admin's history into the audit
    trail first (`audit.0002`, which now reads `django_admin_log` without the admin installed, so
    an installation upgrading from 2.x straight to 3.0 keeps it), then drops `django_admin_log`
    and django-jet's `jet_bookmark` and `jet_pinnedapplication` (`audit.0003`), with the content
    types and permissions of both apps; a group that held one of them simply loses it. Kept, the
    log would keep anybody with history in the old admin from being deleted. Back up
    `django_admin_log` first if you want its raw rows.
  - **Beat schedules of the waiting list and crisis intervention lists.** They used to be set up by
    hand in the admin's periodic-task pages. `migrate` now keeps them: the waiting-list
    confirmation requests and the leaders' heads-up about the crisis intervention list at the
    times of the new `[schedules]` section (both `"10:00"` by default, `""` switches one off),
    the crisis intervention lists themselves at midnight. An entry created by hand for one of
    these tasks is taken over and rescheduled; an installation that never had one gets it, so
    its waiting list starts receiving confirmation requests. See "Waiting list and crisis
    intervention lists" in the deployment docs.
  - **Removed config key:** `[sidebar] disabled_apps`, which hid sections of the admin's sidebar.
    The frontend never read it; an installation that sets it can delete the section, it is
    ignored.
- **Old material data: carry it over now.** The old `material` app (categories, material parts
  and their owners) lost its only pages with the admin, but its tables are still there in 3.0.
  It will be removed in a later release, together with its data. If you have not done so yet,
  run `manage.py migrate_material_to_equipment` (#459) now to copy that data into the new
  material management; see "Migrating old material data" in the deployment docs.
- **`[django] frontend_base_url` can no longer be empty, and every link in a mail goes to the
  new frontend.** It defaults to the main domain (`<protocol>://<base_url>`); an installation
  that set it to `''` has to remove it or set it to the address the frontend is served from
  (for example `'https://jdav-town.de'`). Otherwise `manage.py check`, `migrate` and every other
  management command stop with `mailer.E001`, and the master container does not start. The
  self-service links (echo, registration, waiting list, invitations, mail confirmation,
  unsubscribe, login data), the `List-Unsubscribe` header (now `<frontend>/abmelden`), the group
  page in an invitation (`<frontend>/gruppe/<name>`) and the links to registrations, excursions
  and the material management no longer fall back to the Django pages or the old admin;
  `equipment.W001` is gone with that fallback. Links in mails sent earlier keep working on the
  main domain: the frontend forwards `/de/members/…`, `/de/newsletter/…`, `/login/register`,
  `/LBAlpin/Programm…`, `/de/gruppen/<name>`, `/<section>` and `/<section>/<post>` to their new
  pages, keeping the key.
- **Django renders no public pages any more.** The old member self-service pages (`/members/…`), the
  newsletter unsubscribe page (`/newsletter/…`), the login-data page (`/login/register`), the
  Ludwigsburg event form (`/LBAlpin/Programm…`) and the old website (`/`, `/aktuelles`,
  `/gruppen/…`, sections and posts) are gone with their templates and static files; the frontend has
  all of them. On the administration's hostname, which still reaches Django, those addresses answer
  with a redirect to the same address at `frontend_base_url`, whose router forwards it to the new
  page with its key (`404` where `frontend_base_url` is that very host). The administration itself
  (`/kompass`) is forwarded there too since it was removed (see above). The frontend's nginx no
  longer hands `/newsletter` and `/LBAlpin` to Django. A template a deployment overrode for those
  pages is no longer used, except `startpage/impressum_content.html`, `faq_content.html` and
  `group_introduction.html`, which the frontend shows. Django's own 404 and 500 pages are plain now.
  The `URL` of a section or post (`absolute_urlname` in the API) is its page in the
  frontend, `/bereich/<section>` and `/beitrag/<section>/<post>`.
- **Grant the new permissions.** No default group has any of them; give them to the groups that
  need them (usually the office) in *Verwaltung → Rechtegruppen*:
  - `mailer.manage_mailtemplate` ("Kann geteilte und fremde E-Mail-Vorlagen verwalten"): shared
    mail templates and other people's (see New features);
  - `notify.manage_notificationrule` ("Kann Benachrichtigungsregeln verwalten"): the notification
    rules under *Verwaltung → Benachrichtigungen*;
  - `members.confirm_dav_membership` ("Darf DAV-Mitgliedschaften bestätigen"): confirming a DAV
    membership on the member's page, which editing a member no longer allows;
  - `audit.view_auditentry`: the "Protokoll" page with the whole audit trail.
- **New settings**, all optional with working defaults; see the deployment docs:
  - `[schedules] waiting_confirmation`, `crisis_intervention_notification` (see above);
  - `[fields] member_exclude`, `excursion_exclude`, `group_exclude` ("Hiding fields"); a wrong
    name stops the start with `members.E001`–`E004`;
  - `[section] dav_number_prefix`, `dav_confirmation_mail`, `dav_confirmation_days` ("DAV
    membership numbers");
  - `[finance] statement_reminder_days` (default `14`, `0` = off), `statement_reminder_count`
    (default `3`) ("Statement reminders"); reminders are on by default;
  - `[django] instance_label`, `instance_color` (the banner of test instances);
  - `[audit] retention_days`, `read_retention_days`, `max_list_ids`, `read_buffer_size`,
    `read_buffer_seconds`, `excluded_models`;
  - `[notify] max_per_rule_per_hour`, `[api] invitation_throttle_rate`, `[logging]
    email_worker_errors` and `error_email_interval`;
  - new texts in `texts.toml`: `dav_confirmation_digest`, `statement_reminder`,
    `excursion_participant_registered`, `statement_submitted_notification`,
    `excursion_created_notification`.
- **A Celery worker and beat must run.** Messages are now sent by the worker (see "Messages are
  sent in the background"), not in the request. Migrations create these beat schedules:
  audit pruning (04:15), notification digest (07:00) and delivery pruning (03:50), the DAV
  confirmation digest (07:00), statement reminders (07:00), `mailer: fail stale messages` (every
  ten minutes) and the excursion registration key cleanup (03:30); `migrate` keeps the waiting
  list and crisis intervention schedules (see above).
- **uwsgi** now runs with `die-on-term` (and `enable-threads` on the main site) and is started with
  `exec`, so `docker stop` stops it gracefully. Stop containers with `docker stop`, not `kill`: a
  `SIGKILL` loses the audit-trail reads a worker still buffers.
- **The application image is about 1 GB instead of 7.7 GB** (#267). It is built in stages
  and keeps only what it runs, so check this if your registration form or an image derived from
  Kompass's relied on something else:
  - **TeX Live is trimmed** to what Kompass's documents load: Debian's `texlive-latex-base`,
    `texlive-latex-recommended` and `texlive-fonts-recommended`, plus `cmbright`, `ltablex`,
    `makebarcode`, `textpos` and `titlesec`. All of `texlive-fonts-extra`, `texlive-latex-extra`,
    XeTeX and LuaTeX are gone. A registration form (`templates/members/registration_form.tex`)
    that loads another package stops compiling; the deployment docs show how to add it.
  - **No compiler and no header files**: the image is `python:3.13-slim-trixie`, not
    `python:3.13-trixie`. Installing a Python package with C code in a derived image needs a
    build stage of its own.
  - **The Python packages are in `/opt/venv`** (first on `PATH`), not in `/app/.local`; `uv`
    is still there. The environment belongs to root, so a derived image installs into it with
    `USER root` and `pip install`, not with `pip install --user`.
  - `docker/test/Dockerfile` is gone; `make test` builds the `test` stage of
    `docker/production/Dockerfile`, as CI does.
- **Back up the database before migrating.** Besides dropping the admin's tables (see above),
  `migrate` imports the admin's history into the audit trail and creates the tables of the new
  `audit`, `notify` and `access` apps and of mail templates and excursion invitations.

### New features

- **Addresses can forward to external addresses** (#140). Besides members and groups, an address
  under *E-Mail-Adressen* takes a list of plain external e-mail addresses (`to_external` in the
  API, one per line in the form), so forwarding `anmeldung@` to a mailbox elsewhere no longer
  needs a dummy member and group. Duplicates of a member's address get one copy. Addresses in the
  Kompass domain are refused (they would come straight back), and at most
  `[mail] max_external_forwards` (10) are allowed per address. Editing them needs the same
  permission as the other targets, `mailer.change_emailaddress`.
- **Kompass now keeps an audit trail of the whole application** (the new `audit` app). Every
  create, update and delete of every model is recorded with who made it, when, from which address
  and through which client, which object, and the *names* of the fields that changed, whether it
  came through the API, the remaining Django pages, a Celery task (attributed to the user whose
  request started it) or a management command. **No field values are stored**, old or new, so the
  trail holds no personal or health data beyond who touched which fields of which record. An
  object is named by its model and id only, never by its name, and a failed sign-in does not keep
  the user name that was tried. `QuerySet.update()` is recorded per object. Domain events are recorded too: echo requested,
  answered and failed, registrations, invitations, waiting list, sign-ins and failed sign-ins,
  password resets and changes, second factors, access tokens, OAuth authorisations and tokens,
  group and permission changes, messages sent, delivery suspended and reactivated, statements
  submitted, signed, paid out, rejected and reopened. A request writes its entries with one insert at its
  end. Entries are kept for `[audit] retention_days` (365) and pruned every night by a beat task
  the migration creates. Every response now carries an `X-Request-ID` header. See "Audit trail" in
  the development docs.
- **Reads are in the audit trail too.** Every API read records who saw which object, a list the
  ids it returned (member ids for participant, attendee and youth-leader lists; its count above
  `[audit] max_list_ids`), a document or export download the kind of document (not the file name,
  whether fetched with GET or made by POST), and serving a protected uploaded file the object it
  belongs to (not the file's path). Lists record the names of the filters the route declares, not the
  values. A refused request (403) for one object is recorded as `access.denied`; 404s are not. Keys in links
  (echo, confirmation) are stored as `***`. Reads are kept for `[audit] read_retention_days` (90)
  and written in batches per process (`[audit] read_buffer_size`, `read_buffer_seconds`; also
  written by a timer, at the end of a Celery task and when a worker stops), so an API read costs
  no database write of its own. A `SIGKILL` of a uwsgi worker loses the reads it still buffers (see the upgrade notes).
- **New "Protokoll" page and "Verlauf" tabs.** Auditors (superusers and the new permission
  `audit.view_auditentry`, which no default group has) browse and filter the whole trail. The
  pages of members, excursions, statements and messages get a "Verlauf" tab for whoever may change
  them: who changed which fields (by their German labels) and when, and the object's events, but
  not the names of fields they may not see on the object's page, nor addresses, paths or request
  ids. The Django admin's history is imported into the trail by a migration (proxy models under
  their concrete model, once), reduced to who, when, which object and the names of the changed
  fields, without the admin's descriptions of objects. The imported history is never pruned:
  `[audit] retention_days` applies to the trail's own entries only.
- **Mail templates in the API** (#44, phase T1). `GET/POST/PUT/DELETE /api/mailer/templates`
  stores a name, subject and body with `{placeholder}` fields for one context (none, excursion,
  group, excursion invitation); `GET /api/mailer/templates/placeholders` lists the placeholders
  and `POST /api/mailer/templates/{id}/render` fills in an excursion or group, leaving
  `{prename}`/`{name}` in. Placeholders are checked when a template is saved. Everyone who may
  write messages keeps personal templates; shared templates, and other people's, need the new
  permission `mailer.manage_mailtemplate` ("Kann geteilte und fremde E-Mail-Vorlagen verwalten",
  `mail_templates.manage`), which no group has by default: give it to the office. A template a
  message was made from is archived instead of deleted. Messages record their template
  (`template`), which the `message.sent` audit event names. The Kompass page for them followed with T2.
- **Mail templates in the Kompass** (#44, phase T2). Under *Kommunikation → Vorlagen* everyone who
  may write messages lists, creates, edits, archives and deletes their own templates, with the
  placeholders of the chosen context listed next to the text and a preview against a sample
  excursion or group. Sharing a template, and listing other people's, is offered with
  `mailer.manage_mailtemplate` only. *Neue Nachricht* has a "Vorlage" row: pick a template, and
  for an excursion or group template the excursion or group (taken from the recipients when the
  message goes to exactly one), then *Einsetzen* fills in subject and text, which stay editable.
  A subject longer than 50 characters is cut with a warning. The message detail names the
  template. An excursion's page has *Mail an Teilnehmende*, which opens the composer addressed to
  the excursion and offers its excursion templates.
- **Personalised messages from templates** (#44, phase T3). A message made from a template whose
  subject or text names `{prename}` or `{name}` is sent personalised: every recipient gets a mail
  of their own with their prename and full name filled in, and its own `Message-ID`; addresses
  suspended after bounces are skipped. Only these two fields are replaced, any other brace is
  sent as written. Messages typed by hand, and template messages without these fields, are sent
  exactly as before. The message detail (`personalised` in the API) says when a message is
  personalised. *Senden* and *Versenden* warn when `{placeholders}` would be sent as written.
  Replacing the whole text of an inserted template drops the template from the message. The
  template editor asks before *Zurück* drops unsaved changes, and before the tab is closed.
  Clearing the excursion or group of a template in the composer now clears it. A message names
  a personal template only to its creator and to template managers; others see
  "Persönliche Vorlage".
- **Notification rules and opt-outs** (#28, phase N3). *Verwaltung → Benachrichtigungen* lists the
  notification rules and edits them (trigger, recipients relative to the object, groups and single
  members, immediately or as a daily digest, whether recipients may opt out); it needs the
  permission `notify.manage_notificationrule` (the capability `notifications.manage`). The four
  rules Kompass sends on its own (new registration, invitation confirmed, rejected, left the
  waiting list) are shown read-only: they cannot be changed, deleted, opted out of or given more
  recipients. Everyone finds the notifications that reach them under *Benachrichtigungen* in the
  user menu and can opt out of each one that allows it. The link at the foot of a notification,
  `/benachrichtigung/abbestellen?key=…`, now opens a page that opts out without login, or back
  in. API: `GET /api/notify/triggers`, `GET/POST/PUT/DELETE /api/notify/rules`,
  `GET /api/notify/me`, `PUT /api/notify/me/{rule_id}` and `GET/POST /api/notify/public/opt-out`;
  opting out and back in is recorded as `notification.opted_out` / `notification.opted_in`.
- Two new notification triggers (#28, phase N4): `statement.submitted` fires when a statement is
  handed in, and can reach the youth leaders of its excursion, its creator and chosen groups or
  members; `excursion.created` fires when an excursion is created, and reaches chosen groups or
  members (an excursion records no creator). Recipients get the mail only if their account may
  view the statement or excursion. The mails carry the statement's title or the excursion's name
  and a link, no amounts; their texts are `statement_submitted_notification` and
  `excursion_created_notification` in `texts.toml`. No rule is created for them, so nothing is
  sent until someone sets one up. An excursion created through the API is now written in one
  transaction, so the mail is filtered against the finished excursion (its youth leaders and the
  leaders of its groups get it) and a failed create leaves no half-created excursion. Migrating `notify` back before `0003_delivery_event` no
  longer fails when one member was notified twice about the same object: the earliest delivery
  is kept.
- **Registration for excursions by a personal link, first step (phase R1)** (#120). An invitation per
  excursion and member carries a random key. Behind it,
  `GET /api/members/public/excursion-registration/{key}` shows the excursion and the member's
  prename, and `POST` on the same path registers, declines or withdraws, with one optional
  free-text answer that lands in the participant's comment (`Anmeldung: …`). The link works while
  the excursion's registration is open and before its deadline (default: the excursion's begin,
  never later than its end; a deadline after the end is refused). An optional maximum number of
  participants refuses further registrations, without a waiting list. Withdrawing removes the
  participant entry only when the registration created it: an entry a leader added by hand stays
  on the list. For a trial run without mails,
  `manage.py invite_to_excursion <excursion id> <member ids…> [--question …] [--capacity …]
  [--deadline …]` opens the registration and prints the links; it skips the excursion's own
  leaders. New audit events
  `excursion.registered`, `excursion.registration_declined` and
  `excursion.registration_withdrawn`, without the answer.
- **Leaders invite members to an excursion by mail** (#120, phase R2). Under
  `/api/members/excursions/{id}/`, `GET/PUT registration` reads and sets the registration (open,
  deadline, maximum number of participants, question), `GET invitations` lists the invitations
  with their status and answer, and `POST invitations` with `{recipients: {groups, members,
  notelist}, template_id, dry_run}` invites the members still missing and mails each one their
  personal link. It answers with how many were invited, invited before and left out (opted out
  of the newsletter or without an address, named); `dry_run` only counts, for a confirmation.
  Inviting the same members again sends nothing again: `POST
  /api/members/excursion-invitations/{id}/resend` mails one member's link again, and `DELETE` on
  the same path revokes it. All of it needs the right to edit the excursion
  (`members.change_obj_freizeit`), not the right to write messages; inviting a note list also
  needs the right to view note lists (`members.view_membernotelist`). The mails go out from the
  default sending address with the excursion's leaders as `Reply-To`, sent by a Celery worker,
  which sends nothing if registration has closed in the meantime.
  The text is a mail template of the kind "excursion invitation": the new shared template
  "Einladung zur Ausfahrt" is used when none is chosen, and the office can edit it. Inviting and
  resending have a rate limit of their own, `[api] invitation_throttle_rate` (default `60/h`).
  New audit event `excursion.invitations_sent`, with the number of invitations only.
- **"Anmeldung" tab on the excursion page and the registration page for members** (#120, phase
  R3). Whoever may edit an excursion sees an "Anmeldung" tab: the registration's settings (open
  or closed, deadline, at most its end, maximum number of participants, question), "Einladen" for
  groups, single members and a note list with a choice of the excursion-invitation templates,
  which first counts who would be invited, invited before or left out and asks before sending,
  and the invitations with their status and answer, each with "Erneut senden" and "Widerrufen".
  The link in the mail opens `/freizeit/anmelden?key=…`, where the member sees the excursion
  and their prename only, answers the question and registers, declines or withdraws until the
  deadline. A nightly Celery beat task (`members.tasks.clear_excursion_registration_keys`, 03:30,
  created by a migration) clears the keys of the excursions that are over; the invitations keep
  their status.
- **Consent tick box for excursion registrations and an under-18 marker** (#120, phase R4). In
  the "Anmeldung" tab a leader can set a consent text ("Einverständnis", e.g. that the parents
  agree); the registration page then shows it as a tick box, and registering needs it ticked.
  Only the time of the tick is stored (`consent_at` on the invitation, shown in the invitation
  list as "Einverständnis"); withdrawing clears it. No health data is asked for, and the tick
  does not replace the parents' signed consent on paper. The excursion's participant list marks
  members who are under 18 on its first day with "U18", only for those who may see their birth
  date, and not at all when `birth_date` is hidden (`[fields] member_exclude`). API:
  `consent_text` in `GET/PUT /api/members/excursions/{id}/registration`, `consent_at` in the
  invitations, `consent_text` and `consent` on the public registration page and `consent` in its
  `POST`. Migration `members/0067`.
- **Leaders hear about answers to an excursion invitation** (#120, phase R5). Whenever a member
  registers, declines or withdraws through their personal link, the new notification trigger
  `excursion.participant_registered` fires for the excursion's youth leaders. A migration seeds
  one rule for it: a daily digest to the leaders, which they can opt out of. It is not a duty
  rule: it reaches only leaders whose account may view the excursion (`members.view_obj_freizeit`
  until the permission redesign is switched on); leaders without an account get nothing. The mail
  names the excursion, the member and the new status, with a link to the excursion, never the
  member's answer. The default text is the new `[texts] excursion_participant_registered`.
- **DAV membership numbers of the section, confirmed by the office** (#47, #512 and its
  follow-up). A new or changed number must have the form `NNN/NN/NNNNNN` (e.g.
  `114/00/123456`) in the echo, the member's page and the API; numbers members already have stay valid until they are changed. A new number
  is stored without blanks around `/`. With `[section] dav_number_prefix` (e.g. `"114/"`), the
  forms prefill the prefix and the number must also start with it, unless the member is marked
  "DAV-Mitglied einer anderen Sektion" (`dav_other_section`, set by whoever may change the
  organisational fields). With `[section] dav_confirmation_mail`, a setting of its own, the office
  gets one mail a day listing every new unconfirmed number, each with its own link (valid
  `dav_confirmation_days`, default 30) to confirm the membership; the text is
  `dav_confirmation_digest` in `texts.toml`. Each number is listed once; the numbers members have
  at the upgrade count as listed. Holders of the new permission `members.confirm_dav_membership` ("Darf DAV-Mitgliedschaften bestätigen", #521; editing a member no longer suffices, the office's link from the daily mail needs none; capability `confirm_dav_membership` in `GET /api/members/me`, `members.confirm_dav` in the permission redesign's "Geschäftsstelle" template) can also confirm the number, or take the confirmation
  back, from the member's actions menu, but never their own (four-eyes rule; superusers
  excepted). The member's page shows when it was confirmed. Changing
  the number, in any way, clears the confirmation and invalidates the link. Both settings are off by default. See "DAV membership
  numbers" in the deployment documentation.
- **Fields a section does not use can be hidden** in `settings.toml`: `[fields] member_exclude`,
  `excursion_exclude` and `group_exclude` list model field names, which the Kompass then leaves out
  of the frontend's forms, detail pages, list columns and filters (#179). The values are kept and
  the API still reads and writes them. The public pages (registration, data update) and the
  Excel/PDF exports still show them. Unknown or required names, and unknown keys in `[fields]`,
  stop the start with `members.E001`–`E004`; see "Hiding fields" in the deployment docs. `GET /api/members/me` sends the hidden fields as
  `hidden_fields`.
- **Reminder when an excursion's statement is missing.** 14 days after an excursion ended without
  a submitted statement, its leaders get a mail with a link to create or submit it, repeated every
  14 days, at most three times. Configure with `[finance] statement_reminder_days` (`0` = off) and
  `statement_reminder_count`; the text is `statement_reminder` in `texts.toml`. Only excursions
  that ended within that window are reminded about, so the first run after the upgrade does not
  mail about old excursions. An end before the begin, e.g. an untouched default, counts as the
  begin. Excursions without costs are exempt: the excursion has a new checkbox "Keine Kosten /
  keine Abrechnung nötig" (`no_costs` in the API), editable by whoever may edit the excursion.
  Each reminder is recorded before its mails go out, so a crash or two runs at once never mail
  a leader the same reminder twice (#504).
- **Test and development instances are marked** (#149). With `[django] instance_label` set
  (for example `'TEST'`), every page of the frontend, including the sign-in page, carries a banner with the label and the running version in
  `[django] instance_color` (default `#b3261e`). Production leaves the label empty and shows no
  banner. The development and test configurations set `DEV` and `TEST`.
- **Timetable of the youth groups (Stundenplan)** on the website, at `/gruppen/stundenplan`,
  linked from the Gruppen page and menu (#184). One row per weekday, each group with its time,
  name and years, linking to the group's page. It lists the groups shown on the website that show
  their weekday there; times and years appear only where the group's page shows them too. Served
  anonymously by the new `GET /api/startpage/public/timetable`. In the Kompass, the group list
  has a "Stundenplan" tab with every group the list shows.
- A waiting-list entry can be turned directly into an unconfirmed registration for a group
  ("Direkt als Anmeldung übernehmen" on the waiter's page, `POST
  /api/members/waiters/{id}/promote`), skipping the invitation and the registration form; no mail
  is sent. The registration keeps the waiter's contact data, birth date, comments and application
  text and has to be completed (address, phone number, registration form) before it is
  confirmed. It needs the permissions to invite and to delete waiters (`promote` flag) (#265).
- `manage.py access_report` lists who holds which permission today (permission groups, per-user
  permissions, member access lists, leaders, finance roles, partial grants and codenames unknown
  to the new model), as text or with `--json`. It changes nothing and names accounts by id only
  (`--names` adds usernames). It is phase 0 of the permission redesign (#493); see "Reporting
  who holds which permission" in the deployment docs.

### Changes

- **Messages are sent in the background** (#44, phase T4). *Senden* and *Versenden* queue the
  message, and a Celery worker sends it, so a message to hundreds of members no longer holds the
  request. The message shows "Wird versendet" until it is sent or has failed, and the Kompass
  reports either when the worker is done; a failed message can be sent again. The new
  `send_state` (`""`, `queued`, `sending`, `sent`, `partly_sent`, `failed`) in the message list
  and detail says where it stands ("Teilweise gesendet" when some recipients could not be
  mailed), and `POST /api/mailer/messages/{id}/submit` now answers with the queued message
  instead of `result`. While a message is queued or being sent it cannot be sent again, changed
  or deleted, nor its attachments changed, and the worker claims
  it before sending, so no message goes out twice. Sending is *at most once*: if the worker dies
  or the task is lost, the message is not sent again on its own. Every error in the worker marks
  the message failed, and a new beat task, `mailer: fail stale messages` (every ten minutes,
  created by a migration), marks a message still queued or being sent after 30 minutes failed,
  so it can be sent again by hand. The SPA looks at a message being sent less often the longer
  it takes. Operators: messages are now
  sent only while a Celery worker and beat run, as mails already were. Whether a message is personalised is now decided on every save, and the `message.sent` audit event counts the mails
  actually sent in `recipients`.
- The four notifications Kompass sends on its own now go through the notification system (#28,
  phase N2): "new registration ready" to the group's youth leaders, and "group invitation
  confirmed", "rejected" and "left the waiting list" to the group's youth leaders and the inviter.
  A migration creates one rule for each (no opt-out). They reach the same people, also those
  without an account, at their main address only, with the texts from `texts.toml`. What changes:
  the mails are rendered in the Celery worker after the transaction commits instead of during the
  request; they end with a line saying why
  the recipient gets them ("Du erhältst diese Mail als Jugendleiter*in der Gruppe …"); they no
  longer carry a `List-Unsubscribe` header; and an inviter who also leads the group gets one mail,
  not two. These rules are never held back by `max_per_rule_per_hour`. The notification machinery
  also changed: a rule that went beyond the hourly limit stays on the digest for the rest of the
  hour; a delivery belongs to one event, so the same registration being ready again notifies
  again while a retried task still sends nothing twice; two dispatches of one event running at
  once no longer both mail a recipient; a recipient whose address is missing or suspended is no
  longer retried by every digest; and every dispatch records its `notification.sent` audit
  event, also when everybody was skipped. The permission `notify.manage_notificationrule` is
  mapped to the new capability `notifications.manage` (office role template, `access_report`).
- **Messages resolve their recipients through the new `mailer.recipients.RecipientSet`**, the
  first part of the shared mail layer for templates, notifications and excursion registration
  (#44, #28, #120). Who gets a message is unchanged. The same part adds `mailer.templating`: a
  formatter for `{placeholder}` texts that accepts only bare names, and the placeholders declared
  per kind (recipient, excursion, excursion invitation, group). The second part adds `mailer.outbox.send_personalised` and the Celery
  task `mailer.tasks.send_personalised`: one mail per member with the member's own placeholder
  values (#44, #28). A `newsletter` mail skips members who unsubscribed and keeps the
  `List-Unsubscribe` header; a `notification` reaches them at `email` only and has no such header.
  Both skip addresses suspended after bounces.
- The notification system's machinery (#28, phase N1): a new `notify` app with triggers declared in
  code, notification rules, per-rule opt-outs and a delivery table. `notify.emit(trigger, obj)`
  queues `notify.tasks.dispatch` after the transaction commits; it mails the rule's recipients
  through `send_personalised` (kind `notification`). Recipients of a configurable trigger are
  left out unless their account may view the object; a duty trigger reaches only the people the
  object names. A rule that would send more than `[notify] max_per_rule_per_hour` (default 50)
  mails in an hour sends the rest in the daily digest. Migrations schedule the digest (07:00) and
  the pruning of deliveries older than 90 days (03:50). Each dispatch records a
  `notification.sent` audit event with counts only. `send_personalised` now gives each mail its own
  Message-ID when the texts differ, takes a single reply-to address as a string, and its Celery
  task calls only `per_recipient` functions registered for it.
- With `[logging] email_admins = true`, failed Celery tasks (sending mail among them) and errors of
  the LMTP mail router are now mailed to `[section] admins` too, not only logged. They are sent
  directly through the relay, not through Celery, and each kind of error at most once an hour
  (`[logging] error_email_interval`); `[logging] email_worker_errors = false` turns them off. See
  "Error reports to the admins" in the deployment docs (#501).
- New `access` app, phase 1 of the permission redesign (#493): the tables for roles, their grants
  and role assignments, the registry of capabilities, and the evaluator. **Nothing reads them
  yet**: every permission works exactly as before. `migrate` creates three empty tables
  (`access_role`, `access_grant`, `access_roleassignment`) and no new permissions. See "The
  access app" in the developer docs.
- **The public pages of the new frontend do everything the old Django pages did.** The address
  form behind the `List-Unsubscribe` link: without a key, "Newsletter abbestellen" (`/abmelden`)
  asks for the address and mails an unsubscribe link (`POST /api/mailer/public/unsubscribe/request`,
  the same answer for every address, at most one mail an hour per member). The imprint, the FAQ
  while it has no entries and the group listing show the texts a deployment wrote in
  `templates/startpage/impressum_content.html`, `faq_content.html` and `group_introduction.html`
  (`GET /api/startpage/public/content`), and with `[startpage] redirect_url` the public site
  sends visitors there, as the old one did, except for the imprint (`redirect_url` in
  `/api/startpage/public/site`). The registration and waiting-list forms ask for the old forms'
  declarations again (DAV membership, consent to storing the data), and accepting an invitation
  names the group's times and contact.
- **Documentation.** The user manual links to the pages of the instance it is served by (`/warteliste`,
  `/kompass/...`) instead of jdav-hd.de and the old administration, and describes the frontend
  (#240).
  The deployment guide explains `deploy/docker-compose.yaml` and `deploy/complete`, no longer
  mentions the private Gitea, and describes how a section writes its own `registration_form.tex`
  (#241). The comment on `FRONTEND_OAUTH_REDIRECT_URIS` in the compose files now says what an
  unset variable does (adds `<frontend_base_url>/callback`).
  For 3.0 (taxis #648) the docs no longer describe the admin: the user manual has a page on
  messages, mail templates and notifications and covers excursion registration by link and
  *Mail an Teilnehmende*; the development docs have an architecture overview, the current state
  of the permission redesign and an "Upgrading from 2.2" checklist in the deployment guide.

### Removed

- **The Django admin, django-jet and django-nested-admin** (taxis #646), with their templates,
  static files, login page and routes; see the upgrade notes.
- **The server-rendered public pages** (member self-service, newsletter unsubscribe, login data,
  the Ludwigsburg event form and the old website); see the upgrade notes.
- **The config key `[sidebar] disabled_apps`** and the check `equipment.W001`.
- **django-markdownx** (E2): `/markdownx/upload/` and `/markdownx/markdownify/` are gone. The
  website texts are rendered as before, and images uploaded earlier into `media/markdownx/` are
  still served to Kompass users. The SPA's editor is unchanged. Migration
  `startpage.0007_website_text_textfield` changes nothing in the database.

### Security

- **The login-key page shows only the first name until the registration password is given.**
  `GET /api/logindata/register` returns the member's first name and whether it is a reset, and
  the new `POST /api/logindata/register/verify` checks the registration password and returns the
  suggested username, as the two steps of the old page did. "Passwort setzen" asks for the
  registration password first.

### Fixes

- **The public forms check their fields as the old pages did.** Registration, echo, waiting list
  and the Ludwigsburg event form refuse what the Django forms refused: a malformed e-mail
  address, an unknown gender or event choice, a negative distance, fewer than one participant,
  and text longer than its column (which MySQL used to cut off or answer with an error). The
  echo requires the DAV membership number again. Each error is reported on its field, emergency
  contacts as `emergency_contacts.<n>.<field>`.

## 2.2.0 (2026-12-10)

In 2.2 the Kompass frontend (SPA) becomes the default interface: it serves the main domain, and
the old Django site with its administration moves, unchanged, to a hostname of its own, where it
stays until it is removed in 3.0 (#492). The frontend can now do everything the administration
could, and the API answers with the actions each caller may take. The release also contains the
fixes of a security review (cookies and HSTS, secret keys, OAuth tokens, OIDC account matching,
uploaded files, startpage texts, mail amplification, internal services, documents and secret
links), Django 5.2 LTS, and much faster finance and document pages.

Compared with **v2.1.0** this release contains everything on `main` since that tag (#438–#492).
The audit trail, the removal of the old views and the API simplification are not part of it; they
come with 3.0.

### Upgrade notes (read first)

For operators coming from 2.1.x. Work through the list in order: steps 1–9 before the upgrade,
step 10 is the upgrade, 11–17 right after it. "Upgrading from 2.1" in the deployment docs links
the detailed guides.

**Before the upgrade**

1. **Back up** the database and the `media` directory, so you can go back to 2.1.
2. **Settings that Kompass now refuses to start without** (#438, #456):
   - **A strong secret key whenever `debug` is off.** Whenever `debug` is `false` (the default),
     with or without `deployed`, Kompass stops with `ImproperlyConfigured` if `secret_key` is
     missing (it then defaults to `secret`), is not a string, is empty, `...`, `secret`,
     `secret key` or the key of the development and test configurations, starts with
     `django-insecure-`, or is shorter than 50 characters or made of fewer than 5 different ones
     (the strength Django's `check --deploy` asks for). Only `compilemessages` and `makemessages`
     run without one. Generate one with
     `python3 -c 'import secrets; print(secrets.token_urlsafe(50))'`. The example
     `deploy/config/settings.toml` now ships an empty `secret_key`. Changing the key signs
     everybody out and invalidates password reset links that were already sent.
   - **No debug mode in a deployment:** with `[django] deployed = true`, Kompass refuses
     `debug = true`.
   - **`debug` now defaults to `false` and `allowed_hosts` to no host at all.** Configurations
     that relied on the defaults (`true` and `['*']`) must set them.
   - **Development and test configurations need `deployed = false`.** A local
     `docker/development/config/settings.toml` copied from the old example has `deployed = true`
     and `debug = true` and no longer starts; change `deployed` to `false`, as the example now
     does. To run the OpenAPI export from the host, point `KOMPASS_CONFIG_DIR_PATH` at a
     configuration, e.g. `../.agent/config`.
3. **The TLS proxy has to pass `Host` on** (#438). `X-Forwarded-Host` is no longer trusted by
   default: Django takes the domain from the `Host` header unless
   `[django] use_x_forwarded_host = true`. A TLS proxy that does not pass `Host` on (Apache's
   `ProxyPass` without `ProxyPreserveHost On`, as the deployment docs used to show) gets
   `400 Bad Request` for every request. Add `ProxyPreserveHost On` to each virtual host
   (preferred), or set `use_x_forwarded_host = true`. A deployment now also marks its cookies
   `Secure` and sends `Strict-Transport-Security` for one year on HTTPS responses (`[django]
   secure_cookies`, `hsts_seconds`, `hsts_include_subdomains`); a deployment served over plain
   HTTP has to turn both off.
4. **Databases** (#441): Kompass runs on Django 5.2 LTS. PostgreSQL must be version 14 or later
   (MariaDB 10.5 and MySQL 8.0.11 are still enough). Django now connects to MySQL and MariaDB
   with the `utf8mb4` character set rather than `utf8` (`utf8mb3`); set `charset` in
   `[database.options]` to keep the old one.
5. **Single sign-on (OIDC)** (#448), only with `[oidc] enabled`:
   - **Accounts are matched by `sub`.** Kompass stores the provider's `sub` claim per account
     and no longer finds accounts by the username claim. The first login of an account that
     existed before is refused (logged as `failed to get or create user`) until it is linked.
     Either run `manage.py link_oidc_account <username> <sub>` for every account, or, where users
     cannot choose the username claim at the provider, set `[oidc] link_existing_by_username =
     true` (new, default `false`) **temporarily**, until everybody has signed in once, and turn
     it off again. See "Matching logins to accounts" in the authentication docs.
   - **Staff and superuser status are synced both ways.** `is_staff` ("Kompass-Zugang") and
     `is_superuser` are set on each login to whether the `groups` claim contains `group_staff`
     and `group_superuser`. Accounts given these flags by hand lose them at their next OIDC
     login; add those people to the groups at the provider before upgrading.
6. **Startpage texts are no longer Django templates** (#454). The text of a startpage post or
   section is rendered as markdown only. Template syntax in it (`{{ … }}`, `{% … %}`, for example
   `{% static … %}`) used to be evaluated and is now shown as written. Find such texts with the
   command in "Startpage texts" in the deployment docs and replace them with plain URLs (e.g.
   `/static/img/map.png`). Inline `style` attributes in these texts are dropped too (#466).
7. **OAuth2 clients and scripts** (#440, #466):
   - **Third-party OAuth2 applications need the `kompass-api` scope.** An application that signs
     its users in with Kompass and then calls `/api/` with their token gets `401`. Add
     `kompass-api` to the scopes it requests, and have its users sign in again (and agree on the
     consent page). The frontend and personal access tokens are not affected.
   - **The password grant is gone.** Scripts that got a token from `/o/token/` with
     `grant_type=password` get `400 unsupported_grant_type`; give them a personal access token
     (created in the frontend) instead.
   - **Refresh tokens expire** after `[oauth] refresh_token_expire_days` (new, default `14`)
     unused, and a new password, a first second factor or an administrator resetting someone's
     second factors ends that account's tokens. Long-running clients have to sign in again then.
8. **The compose files** (#465, #466, #492). Replace your `docker-compose.yaml` with the one of
   the release, or carry these changes over into your own:
   - **`REDIS_PASSWORD` in `.env`.** redis now requires a password, and `docker compose` refuses
     to start until `REDIS_PASSWORD` is set in a `.env` file beside `docker-compose.yaml`, e.g.
     `echo "REDIS_PASSWORD=$(tr -dc 'A-Za-z0-9' < /dev/urandom | head -c 32)" >> .env`. Kompass
     reads the same variable; where redis is started some other way, set `[django]
     redis_password` (new) instead.
   - **Internal networks.** redis and memcached moved to an internal `backend` network, nginx
     and the SPA container to a `web` network of their own. Copy the new `networks` sections into
     an adapted compose file; on Kubernetes, add the equivalent `NetworkPolicy` objects (see
     "Networks and internal services" in the deployment docs).
   - **LMTP is no longer published on the host.** Port 8024 of the `lmtp` service is not
     published on `127.0.0.1` any more: an MTA on the host that delivered there has to join a
     network with it instead, see "Reaching the router" in the mail routing docs.
   - **The published ports of `nginx` and `spa` are swapped** (`spa` on `3000`, `nginx` on
     `3001`), see the next step.
   - `FRONTEND_OAUTH_REDIRECT_URIS` is passed on from `.env`; if you put it into the
     `environment` list of `docker-compose.yaml` before, move it to `.env`.
9. **The frontend takes over the main domain; the old administration gets a hostname of its own**
   (#492). The compose files publish the frontend (`spa`) on port `3000`, where the old Django
   site was, and the old site with its administration (`nginx`) on `3001`. An installation that
   pulls the new compose file and changes nothing else serves the frontend on its main domain
   after the next `docker compose up -d`, so prepare these together, following "Making the SPA
   the default" in the deployment docs:
   - **Admin hostname.** The old administration needs a hostname of its own until 3.0.
     **Recommended: swap the hostnames.** An installation that ran the frontend's pilot on its
     own hostname (e.g. `neu.jdav-town.de`) reuses that hostname for the administration: the
     main domain gets the frontend, the former pilot hostname the administration, and the TLS
     proxy, DNS and certificates stay as they are. Otherwise pick a new hostname (e.g.
     `admin.jdav-town.de`), point it at `127.0.0.1:3001` in the TLS proxy, and point the former
     pilot domain at `3000` or redirect it to the main domain.
   - **Settings.** The administration's hostname belongs in `allowed_hosts` and
     `csrf_trusted_origins`, the main domain in `csrf_trusted_origins` and
     `trust_forwarded_proto_hosts` (take the former pilot hostname out of the latter when
     swapping). Leave `[django] host` at the main domain.
   - **`frontend_base_url` now defaults to the main domain** (`<protocol>://<base_url>`), so the
     links in mails lead to the frontend. Remove a `frontend_base_url` set to the pilot's
     hostname or to `''`, or set it to the main domain; `''` keeps the old links to the Django
     pages. Old bookmarks and mail links of the administration and the self-service are
     forwarded by the frontend. In debug mode it defaults to `http://localhost:5173`, the
     frontend's dev server.
   - **`FRONTEND_OAUTH_REDIRECT_URIS`** in `.env`: set it to `https://<main domain>/callback`
     (plus any other domain still serving the frontend). When it is set, the `master` container
     registers **exactly** these redirect URIs on every start (`ensure_frontend_oauth_app
     --replace`, #466): URIs not in the list, added by hand under `/o/applications/` included,
     are removed, so the pilot's URI goes. **Fallback:** unset or blank, the master adds the main
     domain's URI (`<frontend_base_url>/callback`, by default `<protocol>://<base_url>/callback`)
     on every start and leaves the ones already registered (#492).
   - **Passkeys and security keys stay valid.** Leave `[two_factor] webauthn_rp_id` (by default
     the host part of `host`) unchanged: keys registered on the main domain or the pilot keep
     working on both hostnames as long as the relying party ID stays their parent domain. Note
     it before the upgrade (command in the deployment docs) and compare it afterwards. If you set
     `webauthn_origins`, list both hostnames.
   - **OIDC:** the identity provider has to allow the callback on the administration's
     hostname, `https://<admin hostname>/de/oidc/callback/`, as well as the main domain's.
   - **Ingress:** a Kubernetes deployment swaps the backends of its two `Ingress` rules (the
     main domain to the frontend's `Service`, the former pilot hostname to the old nginx), or
     adds a rule and certificate for the new admin hostname. A `NetworkPolicy` admitting only
     the ingress controller to the old nginx has to admit it to the frontend's pods too.
   - On the administration's hostname, Django's pages are sent with `X-Robots-Tag: noindex`,
     and the administration's "View site" link leads to the frontend.

**The upgrade**

10. **Pull and start** the release (`docker compose pull && docker compose up -d`). The `master`
    container runs `migrate`. Expect these migrations:
    - Schema: `logindata` 0006 (new table for the OIDC subject of an account), `members` 0056
      (echo password failures), `equipment` 0006 (ids of migrated old material data), `mailer`
      0013, `members` 0057 and 0058 (indexes only; on a large database these take a moment).
    - Dropping schema nothing used: `finance` 0029 deletes the empty `Receipt` table, `members`
      0059 drops the waiting list's `registration_key` and `registration_expire` columns.
    - No table change: `finance` 0028 and `members` 0055 (labels, help texts and the
      `*_global` permissions of group invitations, which `migrate` creates).
    - Data migrations creating nightly periodic tasks for the beat container:
      `logindata: clear expired tokens` (0007, 03:30), `logindata: clear expired sessions`
      (0008, 03:40) and the pruning of mail delivery attempts after `[mail]
      delivery_attempt_retention_days` (default 90; `mailer` 0014, 03:45).

    `migrate` also lists logins named like a reserved mail address (step 13). The HTML
    documentation is now built into the image instead of by the master on its first start.

**After the upgrade**

11. **Check the result** as described in "Making the SPA the default": `manage.py check`, the
    frontend on the main domain, the administration on its own hostname, a sign-in with a
    passkey, an old bookmark of the administration.
12. **nginx workers no longer run as root** (#465). A `media` directory created by hand on the
    host that is not readable for others answers `403` for uploaded files; run
    `chmod -R o+rX media`.
13. **Reserved usernames** (#463). Mail to `admin@`, `postmaster@`, `webmaster@`, the bounce
    address, a configured section or sending address in the mail domain and the other `[mail]
    reserved_local_parts` is refused with `550` instead of being forwarded to a login of that
    name. `manage.py migrate` and `manage.py check --database default` list such logins (warning
    `mailer.W001`); rename them, or create a forwarding address of that name to route the mail
    somewhere on purpose. Remove any sieve rule still calling the removed commands `reply_addrs`
    and `get_forward_addrs` (#466).
14. **API docs are off in production** (#466). With `[django] deployed = true`, `/api/docs` and
    `/api/openapi.json` answer `404` unless `[api] docs = true`.
15. **Mail rate limits** (#452). Messages to an address with more than one target are limited to
    `[mail] max_list_message_size` (default 10 MiB, `552` above it), and forwarded copies to
    `sender_copies_per_hour` (default 1000) per envelope sender and `address_copies_per_hour`
    (default 2000) per address; mail beyond that is deferred with `450`. Raise them (or set `0`
    to disable a limit) if your lists are larger.
16. **Permissions that changed** — check custom permission groups:
    - Uploaded files (registration forms, receipts, certificates, extra documents, mail
      attachments) need the view permission on the member, statement or message they belong to,
      and member photos are public only for people the public website shows; others get `404`
      (#446). Delete the old exports left in `media/memberlists/` (see "Who sees uploaded files"
      in the deployment docs).
    - Importing a ruleset needs `finance.change_ruleset`, reactivating mail delivery
      `mailer.change_maildeliverystate` (#483); editing a transaction of a submitted statement
      `finance.change_transaction` and `finance.change_global_statement` (#486); the crisis
      intervention list of a member selection `members.add_global_freizeit` (#487). The default
      groups are not affected.
17. **Optional, before 3.0: carry the old material data over** (#459). `manage.py
    migrate_material_to_equipment` copies the categories, material parts and ownerships of the
    old `material` app into the new material management (`equipment`). Nothing runs it
    automatically, and without `--apply` it only reports what it would do. Run it before
    the `material` app and its data are removed (not in 3.0, but in a later release). See "Migrating old
    material data" in the deployment docs.

Settings that are no longer read and can be removed from `settings.toml` and `texts.toml` (they
are ignored): `[LJP] v32_head_organisation`, `[misc] congratulate_members_max`, and the texts
`notify_most_active` and `mail_footer` (#468, #481). New optional settings not mentioned above:
`[echo] max_password_failures` (#462), `[startpage] public_cache_seconds` (#479).

### Security

- **Production settings** (#438, #456): a deployment refuses debug mode and weak or placeholder
  secret keys (see the upgrade notes), marks its session and CSRF cookies `Secure` and sends
  `Strict-Transport-Security` (one year) on responses Django sees as HTTPS, i.e. those for the
  hosts in `trust_forwarded_proto_hosts`. New optional settings in `[django]`: `secure_cookies`
  (default `true` when deployed), `hsts_seconds` (default `31536000` when deployed, `0` sends
  nothing; read as a whole number, so `'3600'` works and `'1y'` stops Kompass),
  `hsts_include_subdomains` (default `false`) and `use_x_forwarded_host` (default `false`).
  `deployed` and `debug` are read like the other boolean settings, so `"false"` as a string means
  false.
- **Public group page** (#506): the anonymous `GET /api/startpage/public/groups/{name}` only
  returns a group's year range, weekday, time and contact e-mail, and whether it has a
  registration link, when the matching *show on website* option is set; otherwise these fields
  are `null` (`has_age_info` and `has_registration_password` are `false`). Before, the endpoint
  returned them regardless and only the frontend hid them, so anyone could read details a section
  chose not to publish. Groups not shown on the website still answer `404`.
- **Django 5.2** (#441): Django is upgraded from 5.1, which no longer gets security fixes since
  December 2025, to 5.2.20 (LTS, supported until April 2028).
- **OAuth2 token policy** (#440):
  - The REST API only accepts tokens meant for it: the frontend's, personal access tokens, and
    those of another application that asked for the new `kompass-api` scope and whose user agreed
    to it on the consent page. That is no restriction to the frontend: such an application acts
    with all its user's rights. An application registered with *skip authorization* gets the
    scope without the user being asked, so leave that off for anything but the frontend. A token
    issued to an application that only signs its users in with Kompass (`openid profile email`)
    is refused with `401`; before, it had the full API rights of its user. An application asking
    for no scope now gets `openid profile email` instead of every scope.
  - Refresh tokens expire after `[oauth] refresh_token_expire_days` (new, default `14`) unused,
    and using one twice ends every token of the same sign-in. Before, they never expired. A
    deactivated account's refresh token is refused.
  - A new password ends the account's OAuth2 tokens, refresh tokens whose access token was
    revoked included, however it is set: the reset link, the user administration of the frontend
    or the old admin, the old admin's own password change, or code saving the user. A reset (the
    reset link, or someone setting another user's password) ends the personal access tokens too;
    setting one's own password from the frontend keeps them and the sign-in it is done from.
    Django rehashing a password at sign-in ends nothing.
  - Adding a first second factor, and an administrator resetting someone's second factors, end
    that account's OAuth2 tokens as well (the administrator's own sign-in, if it is their own
    account, stays), refresh tokens whose access token was revoked included.
  - Expired OAuth2 tokens are deleted every night by the beat container (`cleartokens`).
- **OAuth2 and API** (#466, L14): `/o/token/` no longer offers the password grant, for any
  application: it swapped a password for a token past the second factor, the sign-in throttle
  and the OIDC identity provider. The frontend signs in with the authorization code and is not
  affected. Where `deployed = true`, `/api/docs` and `/api/openapi.json` are no longer served
  (new `[api] docs`, default off in a deployment). The management commands `reply_addrs` and
  `get_forward_addrs`, which old sieve scripts called to look up forwarding targets outside the
  list restrictions, are removed.
- **Frontend OAuth2 application** (#466): with `FRONTEND_OAUTH_REDIRECT_URIS` set, the `master`
  container's entrypoint registers exactly the redirect URIs in it on every start (new
  `ensure_frontend_oauth_app --replace`), so a URI taken out of the list, or the local
  development defaults left by an argument-less run, are unregistered. A variable holding only
  whitespace no longer registers the development defaults, and a malformed URI is refused.
- **OIDC** (#448, M11): a user who could choose the username claim at the provider could sign in
  as the Kompass account of that name, and leaving `group_staff` or `group_superuser` at the
  provider did not take the access away. Logins are now matched by `sub`, and the flags follow
  the groups on each login.
- **Startpage texts** (#454, M8): the text of a post or section was rendered as a Django template
  with the visitor's request in its context, so anybody allowed to edit one could read the
  session cookie of every signed-in visitor, e.g. with `{{ request.COOKIES.sessionid }}` in an
  image URL. The text is now rendered as markdown only. Inline `style` attributes are no longer
  kept, in the old site and in the frontend: they could lay a post over the whole page (#466).
  The previews on the news and report pages are cut after 200 characters of text rather than of
  HTML, which could cut a tag in half.
- **Uploaded files are checked per object** (#446, M6). Registration forms, extra documents,
  training certificates, receipts and mail attachments are served only to those who may see the
  member, statement or message they belong to, not to every staff account; others get `404`.
  Member photos are public only for people the public website shows (youth leaders of groups
  shown on the website, members of groups a post is about, people credited on a post); other
  photos are treated like registration forms. `/media/memberlists/` and directories Kompass does
  not upload to are not served at all, and `/media/` paths containing `..` are refused. File
  names are compared exactly, also where the database ignores case or accents. The bill and
  training lists leave out the receipt or certificate link where the caller may not open it. The
  group overview, the LJP V-BK form and the Ludwigsburg programme export are written to a
  directory of their own per request and deleted once sent, like the PDFs; the programme export
  used to share one fixed file, `memberlists/termine.xlsx`, between all users.
- **Spreadsheet formulas** (#444): the Excel exports (Termine overview, group overview, LJP V-BK
  form) store user-supplied text as text. Before, a value starting with `=`, such as the title of
  an anonymously proposed Termin, became a formula that ran when staff opened the file and could
  send other rows to a foreign server. Values appear unchanged; web addresses in the Termine
  overview are no longer clickable links.
- **Generated documents** (#461, L1–L3): pictures attached to a PDF (receipts) are only read as
  JPEG, PNG or GIF, so a PostScript file uploaded as a picture never reaches Ghostscript.
  Download names no longer start with `-` and are quoted in `Content-Disposition`. In the LaTeX
  templates, `{% firstof %}`, `{% cycle %}`, `{% translate %}`, `{% blocktranslate %}` and
  `{% debug %}` escape the values they output, like `{{ value }}` does.
- **Secret links** (#462, L4–L8): registering with a group invitation is refused once the
  invitation has expired or was rejected, also when the form was opened before. An echo link is
  locked after 10 wrong passwords (the birth date), on the page and in the API alike; the person
  then needs a new echo mail. The number is configurable as `[echo] max_password_failures`. Empty
  or blank keys (`?key=`) are refused by every link page and the API instead of finding somebody
  without a key. The old newsletter unsubscribe page `/newsletter/unsubscribe` gives the same
  answer whether or not the address belongs to a member, mails a member at most one unsubscribe
  link an hour, limits link checks like the API does, and a used unsubscribe link no longer works
  a second time.
- **Incoming mail** (#452): only a `5xx` refusal of the recipient by the relay counts as a hard
  bounce. `4xx` replies (rate limiting), refused envelope senders and refused message content are
  deferred and retried by the MTA, so flooding a list can no longer get its members' addresses
  suspended. Suspended addresses are reactivated in the frontend (*Zustellstatus*) or with
  `POST /api/mailer/delivery-states/reactivate`.
- **Incoming mail amplification** (#452): messages to an address with more than one target are
  limited to `[mail] max_list_message_size` (default 10 MiB, `552` above it). Forwarded copies
  are counted per envelope sender (`sender_copies_per_hour`, default 1000) and per address
  (`address_copies_per_hour`, default 2000) per hour; mail beyond that is deferred with `450` and
  delivered later by the MTA. `0` disables a limit. All copies of a message share one connection
  to the relay, and LMTP transactions are handled in parallel instead of one at a time. See the
  mail routing docs.
- **Mail headers, reserved addresses and mail loops** (#463, L9–L11):
  - Names in outgoing `From` and `Reply-To` headers are quoted or encoded, so a comma or angle
    bracket in a member's name no longer breaks the header. Incoming mail whose author name
    contains an encoded line break is forwarded instead of being deferred until the MTA gives up.
  - Usernames that would become an operator address (`postmaster`, `abuse`, `admin`,
    `hostmaster`, `webmaster`, `noreply`, `root`, … — `[mail] reserved_local_parts`), the bounce
    address or a configured section or sending address in the mail domain are refused for new
    logins, and mail to such an address is no longer forwarded to a login that has one.
    **Existing logins named like that (e.g. `admin`) keep their name but stop receiving mail at
    it** (see the upgrade notes). A forwarding address of such a name still receives its mail.
  - Senders refused by a list's sender restrictions are only sent a bounce if the MTA verified
    them with SPF; otherwise the message is dropped and logged, so forged senders get no
    backscatter. Loops, and out of office replies to addresses with more than one target
    (`Auto-Submitted: auto-replied`, or a vacation reply to a message we forwarded), are dropped
    rather than refused; newsletters, notifications and posts of other mailing lists are
    delivered as before. Only delivery reports count as bounces. Forwarded list copies carry
    `List-Id`, `List-Post` (`NO` for addresses only some senders may write to) and
    `Precedence: list`. Keep Postfix's `reject_unverified_recipient`: the mail routing docs no
    longer suggest dropping it.
- **Internal services** (#465, L12): redis and memcached are reachable only from the Kompass
  containers, on an internal network of the compose files, and redis requires a password: write
  access to memcached meant code execution in the web workers, and to redis sending mail through
  queued tasks. The LMTP port is no longer published on the host. The deployment docs describe
  the networks and the equivalent `NetworkPolicy` for Kubernetes.
- **nginx** (#465, L13) no longer runs its worker processes as root.
- **Permission gaps closed** (no default group is affected, but check custom groups):
  - Importing the finance rules from the configuration (`POST /api/finance/rulesets/import`, and
    the admin's "Import from configuration") stores and activates a version, but accepted anybody
    who could look at the versions (`finance.view_ruleset`), such as a view-only board account.
    It now requires `finance.change_ruleset`. Reactivating suspended forwarding targets
    (`POST /api/mailer/delivery-states/reactivate`, and the admin action) had the same gap and
    now requires `mailer.change_maildeliverystate`. The Kompass app shows both actions only with
    that permission (#483).
  - `PATCH /api/finance/transactions/{id}` accepted anybody with
    `finance.process_statementsubmitted`. Like the admin, which saves the transaction inline
    through the statement, it now requires `finance.change_transaction` and
    `finance.change_global_statement` (as adding and deleting transactions already did), and
    `edit_transactions` follows. The default Finance group holds both. The review page of the
    Kompass app offers adding, deleting and editing transactions only with these permissions and
    only while the statement is submitted and not yet paid out (#486).
  - `POST /api/members/documents/crisis-intervention-list` for a member selection checked only
    that the caller may view each selected member. The admin offered it among the actions
    creating something from a selection, to whoever may create excursions
    (`members.add_global_freizeit`), and the endpoint now requires that too, before the
    per-member check. The Kompass app offers the button only then (#487).

### New features

- **The frontend is the default interface** on the main domain; the old administration stays
  reachable on a hostname of its own until 3.0 (#492). Mails link to the frontend's pages where
  `frontend_base_url` is set, which is now the default (#447), and the frontend forwards old
  bookmarks and mail links of the administration (`/kompass/…`, `/admin/…`, `/jet/…`) to its own
  pages (#447). The frontend's nginx passes `/newsletter/` and `/LBAlpin/` on to Django, so the
  unsubscribe link of every mail and the Ludwigsburg event form keep working on the main domain
  (#453).
- **Everything the administration could do, the frontend can now do too:**
  - Finance: add and delete transactions on a submitted statement, and delete them all to
    generate them again (#439); role assignments, the stored ruleset versions, importing the
    rules from the configuration and a dry run of a version against a statement (#445);
    confirming explains why it is refused and reports a recorded first signature (#460); the
    payout says why a statement can't be confirmed (the statement is not valid, an approval step
    nobody may sign, or an account without a member record), carried as `confirm_refusal` in the
    statement detail (#491).
  - Mailer: the delivery state of forwarding targets (*Zustellstatus*) with reactivating and
    deleting, the delivery attempts (*Zustellprotokoll*), and the result of sending a message
    (#442).
  - Members: put a member selection on a new or existing note list, excursion or message
    (#443); the Klettertreff overview of selected dates (#450); choose the invoice of the SJR
    application, youth leaders and groups on an ad-hoc crisis intervention list, export selected
    Termine, the startpage links and the user manual on the dashboard (#451).
  - The API runs the checks of the admin forms: a valid IBAN, allowed characters in group names
    and startpage URL names, and leaders who are in the youth leader group; the leader pickers
    offer only youth leaders (#449).
- **Responses say which actions the caller may take** (#484). The details of members,
  registrations, groups, excursions, trainings, Klettertreffs, note lists, waiters, statements,
  bills and messages, and the rows of the member, group, training, Klettertreff, note-list,
  waiter and statement lists, carry a `permissions` object (`change`, `delete`, and actions such
  as `submit`, `confirm`, `send`, `invite_as_user` or `documents`). `GET /api/members/me` carries
  `capabilities` for navigation and "new" buttons (`create_statement`, `view_klettertreff`,
  `send_messages` and more). Each flag is answered by the check its endpoint runs, so it says
  exactly what the endpoint will allow. Who may do what is unchanged.
- **Kompass offers exactly the actions you may take** (#476, #485). Edit, delete, submit,
  confirm, send, invite and document buttons, the "new" buttons and the navigation follow those
  flags, so they no longer end in "Dazu fehlt dir die Berechtigung." The navigation hides areas
  (Klettertreffs, Notizlisten, Kategorien, Buchungen, Konten, E-Mail-Adressen, the Website pages,
  Termine, Feedback) from accounts that may not open them. Some actions appear where they were
  hidden although allowed: youth leaders can now delete their excursion, and leaders of a
  statement's excursion can add bills from Belege. Member and training rows you may only list no
  longer open a page that refuses you.
- **Participant pickers search every member** (#487). `GET /api/members/refs?q=` returns the
  confirmed members with every word of `q` in their first or last name, at most 20, as names only
  (`MemberRef`). It is gated like adding the member: with `excursion_id` on changing that
  excursion, with `notelist_id` on changing note lists, and without either (a new excursion) on
  `members.add_global_freizeit`. The participant pickers of excursions and note lists and of the
  new excursion form use it, so they offer every confirmed member, as the admin's participant
  inline did, and no longer only those you may list. `POST /api/members/excursions` likewise
  takes any confirmed members as `participant_ids` (unknown ones are refused with "Unbekannte
  Mitglieder: …"); adding a selection to an existing entry still takes only members from your own
  list, which the selection comes from.
- **Old material data can be carried over** into the new material management with
  `manage.py migrate_material_to_equipment` (#459), see the upgrade notes.
- **Mail delivery** (#464): addresses can be suspended by hand again in *Zustellstatus*
  ("Adresse sperren", `POST /api/mailer/delivery-states/suspend`), as the admin allowed, and
  delivery attempts are deleted after `[mail] delivery_attempt_retention_days` (default 90).
- **Development:** `manage.py seed_benchmark` fills an empty database with a section of
  realistic size and `manage.py benchmark_api` measures every API route as a superuser, the
  office and a youth leader. See "Performance" in the development documentation (#467).

### Changes

- **Finance statements of excursions** load much faster: saving a statement, adding a bill, the
  finance overview and every action that answers with a statement no longer read the excursion's
  participant list one member at a time, and resolve the section's rules once per response
  instead of once per figure. On a section of realistic size (MariaDB, 1500 members, excursions
  of 15–40 people) editing a statement went from about 2900 database queries and 7 s to about
  60 queries, and the overview from about 1300 queries and 3 s to 14. A new index on the
  participant lists (migration `members` 0057) speeds up every read of an excursion's or note
  list's participants (#467). The public news and reports pages, the registrations list and the
  note-list detail no longer run one query per post, registration or member (#467).
- **Excursion and note-list documents** (crisis intervention list, notes list, seminar report,
  LJP proofs, SJR application, note-list summary) decide whether the user may see every member
  on the list in one query instead of several per member, and read the list, the members' skills
  and emergency contacts in bulk: a fixed number of queries however long the list is (an
  excursion of 24 went from about 130–160 queries to 7–27). Who may download what is unchanged.
  A section's ruleset is checked and loaded once per worker process and source text instead of
  on every evaluation of a statement; a changed text is checked anew. The first signature of a
  statement that needs two answers with far fewer queries (#472).
- **Fewer database queries** on pages that check object permissions and on several lists (#469):
  office and admin accounts holding a global permission (*alle Mitglieder sehen*, …) no longer
  pay for the per-object checks on members, registrations, excursions, statements, bills and
  messages; the login account list, the permission group list and an account's detail, the group
  overview export and a public post's detail run a fixed number of queries. `members` 0058 adds
  indexes on the keys of e-mail confirmation, unsubscribe, echo, registration form, invitation
  and waiting list links, and on the dates of excursions and Klettertreffs.
- **The public website's API is cached** (#479). The routes under `/api/startpage/public/`
  answer every visitor alike, so their answers are now kept for 60 seconds (`[startpage]
  public_cache_seconds`, `0` turns it off) and sent with `Cache-Control: public, max-age=60`
  instead of `private, no-store`. A change to a post, section, image, FAQ, group or member shows
  at once; the rest of `/api/` is unchanged.
- **The news and reports pages list 24 posts at a time** (#479), newest first, with a button for
  the older ones, instead of every post of the section. `/api/startpage/public/aktuelles` and
  `/berichte` take `limit` (default 24, at most 100) and `offset`, and answer with `total`.
- Generated documents (PDFs, spreadsheets) are streamed to the browser instead of being read
  into memory first; their render directory is still deleted as soon as the download starts.
  Expired sessions are deleted every night (`logindata: clear expired sessions`, 03:40), as
  expired OAuth tokens already are. The daily ruleset audit (`verify_rulesets`) reads the
  statements in chunks without their snapshots, unsubscribing a newsletter address is one update,
  and adding members to an excursion or message is one write (#479).
- **Kompass (frontend):** the KaTeX math renderer (about 250 kB) is only downloaded for texts
  that contain math; other posts load a Markdown renderer half the size (#467). Unused frontend
  code and dependencies are removed (#477).
- **The startpage links on the dashboard** are shown to everyone signed in, as the admin's index
  did: `GET /api/startpage/links` without `include_hidden` needs no permission any more (#451).
- The application image is about 65 MB smaller: `coverage`, Sphinx and their dependencies
  (20 packages) moved to the `dev` and `docs` dependency groups and are no longer installed in
  it. CI runs the tests in a `test` stage of `docker/production/Dockerfile` that adds `coverage`.
  For a local checkout, `uv sync` still installs `coverage`; build the docs with
  `uv run --group docs sphinx-build -b html docs/source docs/build/html`. The HTML
  documentation under `/static/docs/` is built into the image, in a stage of its own, instead of
  by the master container on its first start, and names the image's version. CI now starts the
  application image with its entrypoint against a throwaway SQLite database (#482).
- CI starts `deploy/complete/docker-compose.yaml` with the images of each build, on an empty
  database and on one the previously published image created, and checks the routing of both
  hostnames (#492). CI fails on a model change without its migration (`make uv check-migrations`,
  #457).
- **Development:** the backend test suite is faster. The data-migration tests migrate back and
  forth once per test class instead of once per test (or call the migration's function
  directly), and carry the tag `migrations`, so `manage.py test --exclude-tag migrations` skips
  them for a quick local run. Whether `frontend/openapi.json` is the current export is now a CI
  step, `make uv check-openapi`, instead of a test. CI no longer writes the HTML coverage
  report, which it never published; `make test` still does (#470). The tests share their
  fixtures per class and no longer leak state between each other (#471, #473, #474, #475), and
  the API has equivalents of the admin's tests (#455, #458).
- Dead code is removed: the management commands `notify_active` (it could not run) and
  `get_assoc_addr`, some templates and static files nothing rendered or linked, and the
  `datetime_short` TeX filter no template used. The setting `[misc] congratulate_members_max`
  and the texts `notify_most_active` and `mail_footer` are no longer read. A `settings.toml` or
  `texts.toml` that still sets them works as before; the keys are ignored (#468).
- The unused V32 form ("Themenorientierte Bildungsmaßnahmen") is removed, together with the
  setting `[LJP] v32_head_organisation`. Nothing has filled the form since the LJP application
  moved to the V-BK spreadsheet (#121); a `settings.toml` that still sets the key works as
  before. Helpers only the tests used are removed as well. Two migrations drop schema nothing
  used: `finance` 0029 deletes the empty `Receipt` table and `members` 0059 drops the waiting
  list's `registration_key` and `registration_expire` columns (#481). The backend reads TOML with
  the standard library's `tomllib` and shares its choice options and test helpers (#478).
- The unused `auditlog3` dependency is removed (#457).

### Fixes

- **Refreshing one's data requires the DAV membership number again** (#500). Since echo mails link
  to the frontend, its form could be saved without the number, which the old form refused (#291).
  The frontend now asks for it, and the API refuses a missing or blank one.
- **Photos taken with a phone are accepted again** (#480). iPhones and many Android phones save
  photos as MPO, a JPEG with further images appended, and every upload form refused them with
  "Filetype not supported." They are now stored and served as JPEG. Receipts stored as WebP
  before uploads were checked are included in the statement PDF again instead of being left out
  with a warning.
- **The loan receipt (Leihschein) PDF compiles again** (#483). It always failed with a server
  error, because the template's header reads the section's settings, which the receipt did not
  pass.
- **The member list counts in the singular too** (#487). Adding one member to an existing entry
  says "1 Teilnehmer*in zur Ausfahrt hinzugefügt." instead of "1 Teilnehmende …", members added
  to a message are "Empfänger*innen", and the prompts and messages for one selected member read
  "1 Teilnehmer*in einladen …", "Die Bestätigung von 1 Teilnehmer*in aufheben?", "1 Einladung
  verschickt." and "1 Bestätigung aufgehoben.".
- **Incoming mail** (#464, follow-ups to #452):
  - A message the relay refuses for good after accepting the recipient (`5xx` to `DATA`) is
    given up for that copy instead of being deferred until the MTA gives up. It does not count
    against the address.
  - The relay closing the connection (`421`, or after a number of messages per connection) gets
    one new connection per message instead of deferring the remaining copies.
  - A message to two addresses sharing a member, delivered in parallel, is no longer sent to
    that member twice.
  - Retries no longer count copies that had already been sent against the hourly limits.
  - The delivery attempts table gets indexes on the local address and creation time.
- Sending a message reports `not_sent` or `partly_sent` correctly instead of always `sent`. A
  message that was not sent keeps its attachments (#464).
- Mail to youth leaders about a new registration and the participant list before an excursion
  link to the frontend's pages instead of the admin's where `frontend_base_url` is set (#447).
- The Klettertreff overview compares attendee ids exactly; the admin's counted member 1 as
  attending when member 11 did (#450).
- Four model changes that had no migration now have one (`finance` 0028, `members` 0055): the
  statement status label "Completed", the required statement short description, the help text of
  an excursion's kilometers and the permissions of group invitations. They change no table;
  `migrate` creates the `*_global` permissions of group invitations (#457).
- Links on the startpage admin entered without a scheme get `https://`, Django 6.0's default,
  instead of `http://`, which also silences Django's deprecation warning about it (#457).

## 2.1.0

2.1 is the last release in which the Django admin is the default interface; the Kompass frontend
(SPA) becomes the default in 3.0. It contains every security fix since 2.0 and all features merged
since. The finance calculations now run on a rules engine. For the default configuration, the
results match v2.0.1 except for the differences listed under [Finance](#finance).

Compared with **v2.0.1** this release contains everything on `main` since that tag. **v2.0.2** and
**v2.0.3** were cut from `release/2.0` and contain backports of #355/#357 (tagged images), #378
(member access list rights) and #389/#391 (rights escalation and account takeover). All of these
are included here, as are #419 and #399, which were backported to `release/2.0` as #422 and #424 after
v2.0.3 was tagged.

### Upgrade notes (read first)

For operators coming from 2.0.x:

- **Check the finance figures with `finance_upgrade_check`** (#430). Back up the database, restore
  it into a staging instance running 2.1.0, let it migrate, and run

  ```console
  docker compose exec master python jdav_web/manage.py finance_upgrade_check
  ```

  The command changes nothing. For every submitted and paid statement it compares the allowance,
  subsidies, org fee, LJP contribution and total computed the v2.0.1 way with what the new engine
  reports. It also checks that at least one *member* holds
  `finance.process_statementsubmitted`, because otherwise nobody can confirm (sign) a statement.
  It prints every difference and exits non-zero if it finds any. Upgrade production only once it
  passes; without a staging instance, run it right after migrating and before anyone works with
  Kompass. See "Upgrading from 2.0" in the deployment docs.
- **The authenticated API and the frontend require `is_staff` ("Kompass-Zugang")** (#414), just as
  the Django admin always did. Tokens of accounts without it, including bot accounts and personal
  access tokens, get `403 no_access`. Give bot accounts `is_staff` before upgrading. OIDC grants
  `is_staff` to members of `group_staff`, but never takes it away: leaving that group does not
  revoke access, so remove "Kompass-Zugang" by hand.
- **User and group management in the API checks the admin's permissions** (#415):
  `logindata.*_logindatum` and `logindata.*_authgroup`, not `auth.*_user`/`auth.*_group`. Grant the
  `logindata` permissions to whoever manages accounts in the frontend; the `auth.*` ones no longer
  grant anything there.
- **Mailing lists with restricted senders need `[mail] authserv_id`** (#426). Messages to
  `internal_only` addresses or addresses with `allowed_senders` are only forwarded if the MTA adds
  an `Authentication-Results` header with this authserv-id that shows a DMARC, SPF or DKIM pass for
  the sender's domain. Until that is configured, every message to such an address is refused
  (`550 5.7.1`). See "Sender authentication" in the mail routing docs.
- **New settings** (all optional; `deploy/config/settings.toml` and the deployment docs describe
  them):
  - `[two_factor] webauthn_rp_id` and `webauthn_origins` (#388, #405): set these **before** anyone
    registers a security key or passkey, since keys are bound to the relying party ID.
    `manage.py check` warns with `logindata.W001` if an origin does not fit the RP ID (#405).
    `[two_factor] required` makes 2FA mandatory by default (#397).
  - `[misc] youth_leader_group` (#261): the group that defines the youth leaders, default
    `Jugendleiter`. `migrate` creates it if it does not exist.
  - `[django] num_proxies` (#425): how many proxies in front of Django are trusted for the client
    address in `X-Forwarded-For`, default `1` (right for the shipped nginx). The rate limits are set
    in `[api]` (`anon_throttle_rate` now defaults to `120/m` instead of `1000/m`,
    `password_throttle_rate`, `secret_key_throttle_rate`, `public_form_throttle_rate`) and by
    `[django] login_failure_limit`, `login_failure_ip_limit` and `login_lockout_seconds`.
  - `[django] frontend_base_url` (existing setting, new use): material mails link into the frontend once it is set;
    `manage.py check` warns with `equipment.W001` while it is empty (#344, #413).
  - `[finance] ruleset`, `ruleset_poll_minutes` and `verify_hours` (#333): the section's finance
    rules package in the config directory, how often (in minutes) to poll it for changes, and how
    often (in hours, default 24, `0` turns it off) the stored statements are verified against their
    rules. **Without `ruleset`, the bundled Heidelberg reference rules
    apply**, which match the stock v2.0.1 calculation. `deploy/config-template/` is a starting
    point for a section's own rules.
  - `[database] engine` (PostgreSQL support), `conn_max_age`, `conn_health_checks` and
    `[database.options]` (#403; connection reuse #329); `KOMPASS_SECRETS_FILE` for keeping secrets in a separate
    TOML file (#396); `[material] holder_notice_days`, `inspection_reminder_days` and
    `inspection_reminder_repeat_days` (#344, #387).
- **Published compose ports bind to `127.0.0.1`** (#425). The shipped compose files now publish
  port `3000` on the loopback interface only, like `3001` and `8024` already were, because nginx
  trusts `X-Forwarded-For` from private addresses. Adapt your own compose file the same way. If your TLS proxy runs on another host, publish the ports on an interface
  only that host can reach.
- **Custom `.tex` templates** (#419). Every `{{ value }}` in a `.tex` template is now LaTeX-escaped
  and pdflatex runs sandboxed. It can no longer open absolute paths, so a custom
  `registration_form.tex` (or other template in the config directory) has to include images by
  a path relative to the static directory (e.g. `general/img/dav_logo_sektion.png`). Values meant
  to be LaTeX must be built as `TexSafe`; `esc_all` still works as an alias.
- **Forwarding addresses that collide with usernames** (#402): run
  `manage.py check_address_collisions` and rename one side of every pair it lists.
- The old `material` app's REST API and frontend pages were removed (#344). Its data and Django
  admin are unchanged; the frontend uses the new `equipment` app.

- API consumers: Klettertreff attendees and leaders are now returned as id and name only (#338).

### Security

- **LaTeX injection:** all values in `.tex` templates are escaped; pdflatex runs with
  `-no-shell-escape`, paranoid file access, a fixed source name and a 60 s timeout; pandoc runs
  with `--sandbox` (#419).
- **Uploads served safely:** the file content decides its type, files are stored under random
  names, and media are served with `nosniff`, a restrictive CSP and `Content-Disposition`. The
  anonymous `/markdownx/upload/` route is closed (#423).
- **Rate limiting by the real client address**, with scoped throttles for the public API and a
  brute-force limit for the login form (#425).
- **Mailing-list sender authentication:** restricted addresses check `Authentication-Results`
  (DMARC/SPF/DKIM) and the `From:` header, not just the envelope sender (#426).
- **API permission parity with the admin:** the API requires `is_staff` (#414), checks the
  `logindata` permissions for user and group management (#415), enforces field view permissions
  (#407), statement stage locks and excursion binding (#410), training success permissions
  (#408), recipient scope for messages and aliases (#409), approval and group edits (#416), and
  more (#420). Responses name members instead of embedding their contact data or IBANs (#412,
  #417, #418).
- **Account takeover and rights escalation:** no takeover through the member link or the password
  reset (#391), no rights escalation through user management or OAuth client registration
  (#389), the account guard also covers deleting and demoting registrations (#411), editing a
  member's access list needs the member permissions (#378).
- **CI:** fork pull requests are built and tested without write access or secrets; no workflow
  runs PR code under `pull_request_target` any more (#399).
- npm audit fixes in the frontend (#323).

### Finance

- **Rules engine** (#333, #339, #340, #341, #342, #343, #345): a section's finance rules are a
  versioned Python package in the config directory (`importruleset`, `checkruleset`,
  `dumpruleset`, `verifyrulesets`). Payouts are materialised and frozen, approvals are driven by
  the rules, and the approval record has its own page. The developer docs have a rules reference
  and a template repository for sections.
- **Equivalent to v2.0.1 for the default configuration**, checked with parity tests against a
  copy of the v2.0.1 arithmetic (#428). The documented differences:
  - A statement's figures **freeze at submission**. v2.0.1 recalculated a submitted statement
    until payout, so edits to the excursion after submission changed the result; 2.1 does not.
  - **Rates bind when a statement is created** (existing statements: during the upgrade), not at
    submission. A changed rate only reaches new statements. Drafts rejected under v2.0.1 are
    re-bound to the current rates (#430).
  - With a non-default per-day LJP rate, the per-day LJP cap can differ from v2.0.1 by 1 ct. The
    90 % cap rounds exactly like v2.0.1 (#428).
  - **Statements paid before the upgrade keep their totals**: allowance, subsidies, org fee and
    LJP contributions are recomputed with the v2.0.1 arithmetic and reconciled with the stored
    transactions (#429).
  - `refunded` on a bill stays editable after submission, until the statement is paid out (#421).
  - Confirming refuses with a reason (e.g. nobody may sign) instead of failing silently (#430).
- The API enforces the admin's stage locks and excursion binding for statements (#410).

### New features

- **Two-factor authentication** with TOTP authenticator apps, security keys and passkeys, recovery
  codes (#388); mandatory 2FA by configuration, permission group or account (#397); clear error
  messages for WebAuthn failures instead of a generic timeout (#405).
- **Personal access tokens**, created and revoked in the frontend (#350).
- **Material management** in the frontend (new `equipment` app): reservations, lending, sizes,
  sets, inventory, PSA inspection reminders, ID search (#344, #347, #349, #367, #383, #385, #386,
  #387).
- **Members:** search youth leaders by qualification (#431); override the confirmation of an
  alternative email address (#434); invite to a group without contact email after acknowledging a
  warning (#432); confirmed group invitations are recorded and shown (#404); configurable youth
  leader group (#261).
- **Mailer:** `external_email` on forwarding addresses in the API and the frontend (#433).
- **LJP report:** methods, pedagogical and alpine goals (#260); intervention duration is optional
  (#403).
- **Feedback:** mark feedback as resolved (#334), answer the sender (#384), and a notice that
  feedback is read by commercial AI models (#436).
- **Excursions and activities:** add several participants at once (#377), add participants
  straight into the list with preset leader and date (#398), participants link to their record
  with their age on the trip (#348).
- **PostgreSQL** as an alternative database (#403); secrets in a separate file (#396).
- **Version shown over the API** (`GET /api/startpage/public/site`) and in the frontend footer,
  stamped into release images (#401); tagged releases publish images under their version
  (#355, #357).
- **Frontend:** dark mode following the system (#326), automatic login when a page needs it (#392),
  photos or drawings in the public news teasers (#310, #319).
- Faster API and frontend: bulk loading of relations, constant-query lists, smaller bundles, more
  uwsgi workers and reused DB connections (#328, #329, #330, #331, #332, #336, #337, #376).

### Fixes

- Mailer: forwarding addresses and usernames kept apart (#402); composing a message on its own
  page with its attachments (#373).
- Members: echo requests independent of the newsletter flag (#375); group checklist layout (#353);
  invitation text without public group pages (#335); only changed groups are sent (#416);
  registration form of unconfirmed registrations; material mail links without frontend (#413).
- Excursions: room and a large editor for the LJP schedule (#369); consistent gender star (#372).
- Material: deleting a type whose pieces are all retired (#364).
- API: OpenAPI titles frozen to the source language (#321); deployment settings kept out of the
  exported contract (#308); generic 5xx messages (#309); selects built from the enums endpoints
  (#311, #324); hidden startpage links filtered server-side (#318).
- Frontend: Klettertreff date buckets in local time (#322); picker caption clicks (#371); danger
  button hover (#370); mobile drawer scrolling (#368); dash-links tile overflow (#315).
- Each PDF renders in its own directory, fixing a race between parallel renders (#317).
- Build and CI: `.git` excluded from the Docker context (#313); Python pinned for Pillow wheels
  (#327); faster tests and a reusable build cache (#400); frontend coverage thresholds enforced
  (#325); public API contract tests (#316).
