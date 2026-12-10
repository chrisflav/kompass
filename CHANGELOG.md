# Changelog

All notable changes to Kompass. Versions are tagged `vX.Y.Z`; see
[Releases](docs/source/development_manual/releases.rst) for how releases and maintenance branches
work. Numbers in parentheses are pull requests on
[chrisflav/kompass](https://github.com/chrisflav/kompass/pulls?q=is%3Apr+is%3Amerged).

## Unreleased

### Upgrade notes (read first)

- **Django renders no public pages any more.** The old member self-service pages (`/members/…`),
  the newsletter unsubscribe page (`/newsletter/…`), the login-data page (`/login/register`), the
  Ludwigsburg event form (`/LBAlpin/Programm…`) and the old website (`/`, `/aktuelles`,
  `/gruppen/…`, sections and posts) are gone with their templates and static files; the
  frontend has all of them. Where one of those addresses still reaches Django, it answers with a
  redirect to the same address at `frontend_base_url`, whose router forwards it to the new page
  with its key, and with `404` where `frontend_base_url` is this very host. The frontend's nginx
  no longer hands `/newsletter` and `/LBAlpin` to Django. A template a deployment overrode for
  those pages is no longer used, except `startpage/impressum_content.html`, `faq_content.html` and
  `group_introduction.html`, which the frontend shows. Django's own 404 and 500 pages are plain
  now. The `URL` of a section or post (`absolute_urlname` in the API and the admin) is its page in
  the frontend, `/bereich/<section>` and `/beitrag/<section>/<post>`.
- **`[django] frontend_base_url` is mandatory, and every link in a mail goes to the new
  frontend.** Set it to the address the frontend is served from (for example
  `'https://jdav-town.de'`). Without it, `manage.py check`, `migrate` and every other management
  command stop with `mailer.E001`, and the master container does not start. The self-service
  links (echo, registration, waiting list, invitations, mail confirmation, unsubscribe, login
  data), the `List-Unsubscribe` header (now `<frontend>/abmelden`), the group page in an
  invitation (`<frontend>/gruppe/<name>`) and the links to registrations, excursions and the
  material management no longer fall back to the Django pages or the old admin;
  `equipment.W001` is gone with that fallback. Links in mails sent earlier keep working where
  the frontend serves the main domain: it forwards `/de/members/…`, `/de/newsletter/…`,
  `/login/register`, `/LBAlpin/Programm…`, `/de/gruppen/<name>`, `/<section>` and
  `/<section>/<post>` to their new pages, keeping the key.
- **Third-party OAuth2 applications lose API access unless they ask for `kompass-api`.** An
  application that signs its users in with Kompass and then calls `/api/` with their token gets
  `401` from now on. Add `kompass-api` to the scopes it requests, and have its users sign in again.
  Its refresh tokens now expire after 14 days unused (`[oauth] refresh_token_expire_days`).
- **Uploaded files are no longer served to every staff account.** A registration form, receipt,
  certificate, extra document or mail attachment now needs the view permission on the member,
  statement or message it belongs to, and member photos are public only for people the public
  website shows. Links that worked for staff with no such permission now answer `404`. See "Who
  sees uploaded files" in the deployment docs.
- **Kompass refuses to start without a strong secret key of its own unless in debug mode.**
  Whenever `debug` is `false` (the default), with or without `deployed`, Kompass stops with
  `ImproperlyConfigured` if `secret_key` is missing (it then defaults to `secret`), is not a
  string, is empty, `...`, `secret`, `secret key` or the key of the development and test
  configurations, starts with `django-insecure-`, or is shorter than 50 characters or made of
  fewer than 5 different ones (the strength Django's `check --deploy` asks for). Only
  `compilemessages` and `makemessages` run without one. With `[django] deployed = true`, it also
  refuses `debug = true`. The example `deploy/config/settings.toml` now ships an empty
  `secret_key`. Generate one with
  `python3 -c 'import secrets; print(secrets.token_urlsafe(50))'`. To run the OpenAPI export from
  the host, point `KOMPASS_CONFIG_DIR_PATH` at a configuration, e.g. `../.agent/config`.
- **`X-Forwarded-Host` is no longer trusted by default.** Django takes the domain from the `Host`
  header unless `[django] use_x_forwarded_host = true`. A TLS proxy that does not pass `Host` on
  (Apache's `ProxyPass` without `ProxyPreserveHost On`, as the deployment docs used to show) now
  gets `400 Bad Request` for every request. Add `ProxyPreserveHost On` to the virtual host
  (preferred), or set `use_x_forwarded_host = true`.
- **`debug` now defaults to `false` and `allowed_hosts` to no host at all.** Configurations that
  relied on the defaults (`true` and `['*']`) must set them.
- **Development and test configurations need `deployed = false`.** A local
  `docker/development/config/settings.toml` copied from the old example has `deployed = true` and
  `debug = true` and no longer starts; change `deployed` to `false`, as the example now does.
- **OIDC logins are matched by `sub`; existing accounts must be linked** (M11). Kompass stores the
  provider's `sub` claim per account and no longer finds accounts by the username claim. The
  first login of an account that existed before is refused (logged as `failed to get or create
  user`) until it is linked: run `manage.py link_oidc_account <username> <sub>` for it, or, where
  users cannot choose the username claim at the provider, set `[oidc] link_existing_by_username
  = true` (new, default `false`) until everybody has signed in once. See "Matching logins to
  accounts" in the authentication docs.
- **OIDC logins now also remove Kompass access and superuser status.** `is_staff` and
  `is_superuser` are set on each login to whether the `groups` claim contains `group_staff` and
  `group_superuser`. Accounts given these flags by hand lose them at their next OIDC login; add
  them to the groups at the provider instead.
- **Django 5.2 needs PostgreSQL 14 or later.** Kompass now runs on Django 5.2 LTS instead of 5.1.
  A PostgreSQL database must be version 14 or later (MariaDB 10.5 and MySQL 8.0.11 are still
  enough). Django now connects to MySQL and MariaDB with the `utf8mb4` character set rather than
  `utf8` (`utf8mb3`); set `charset` in `[database.options]` to keep the old one.
- **Startpage texts are no longer Django templates.** The text of a startpage post or section is
  rendered as markdown only. Template syntax in it (`{{ … }}`, `{% … %}`, for example
  `{% static … %}`) used to be evaluated and is now shown as written. Replace such uses with
  plain URLs before upgrading; see "Startpage texts" in the deployment docs.
- **Old material data can now be carried over, optionally.** `manage.py
  migrate_material_to_equipment` copies the categories, material parts and ownerships of the old
  `material` app into the new material management (`equipment`) as tags, product types and pieces
  held by their owners. Nothing runs it automatically, and without `--apply` it only reports what
  it would do. Run it before upgrading to 3.0, where the `material` app and its data are removed.
  See "Migrating old material data" in the deployment docs.
- **The OAuth2 password grant is gone** (L14). Scripts that got a token from `/o/token/` with
  `grant_type=password` now get `400 unsupported_grant_type`; use a personal access token (created
  in the frontend) instead. With `[django] deployed = true`, `/api/docs` and `/api/openapi.json`
  answer `404` unless `[api] docs = true`. The commands `reply_addrs` and `get_forward_addrs` are
  removed; remove any sieve rule still calling them (see the mail routing docs).
- **`FRONTEND_OAUTH_REDIRECT_URIS` is now the whole list.** Redirect URIs of the frontend
  application that are not in it, added by hand under `/o/applications/` included, are removed
  at the next start of the `master` container.
- **The compose files need `REDIS_PASSWORD` and no longer publish LMTP** (L12). redis now
  requires a password, and `docker compose` refuses to start until `REDIS_PASSWORD` is set in a
  `.env` file beside `docker-compose.yaml` (e.g. `echo "REDIS_PASSWORD=$(tr -dc 'A-Za-z0-9' <
  /dev/urandom | head -c 32)" > .env`). Kompass reads the same variable; where redis is started
  some other way, set `[django] redis_password` (new) instead. redis and memcached moved to an
  internal `backend` network and nginx and the SPA container to a `web` network of their own;
  copy the new `networks` sections into an adapted compose file. Port 8024 of the `lmtp` service
  is no longer published on `127.0.0.1`: an MTA on the host that delivered there has to join a
  network with it instead, see "Reaching the router" in the mail routing docs.
- **nginx workers run as the `nginx` user** (L13) instead of root. A `media` directory created
  by hand on the host that is not readable for others now answers `403` for uploaded files; run
  `chmod -R o+rX media`.
- **Logins named like an operator address no longer receive mail there.** Mail to `admin@`,
  `postmaster@`, `webmaster@`, the bounce address, a configured section or sending address in the
  mail domain and the other `[mail] reserved_local_parts` is refused with `550` instead of being
  forwarded to a login of that name. `manage.py migrate` and `manage.py check --database default`
  list such logins (warning `mailer.W001`); rename them, or create a forwarding address of that
  name to route the mail somewhere on purpose.

### Security

- **The crisis intervention list for a member selection needs the right to create excursions.**
  `POST /api/members/documents/crisis-intervention-list` checked only that the caller may view
  each selected member. The admin offered it among the actions creating something from a
  selection, to whoever may create excursions (`members.add_global_freizeit`), and the endpoint
  now requires that too, before the per-member check. The Kompass app offers the button only then.
- **Importing a ruleset and reactivating mail delivery need the change permission.** Importing
  the finance rules from the configuration (`POST /api/finance/rulesets/import`, and the admin's
  "Import from configuration") stores and activates a version, but accepted anybody who could
  look at the versions (`finance.view_ruleset`), such as a view-only board account. It now
  requires `finance.change_ruleset`. Reactivating suspended forwarding targets
  (`POST /api/mailer/delivery-states/reactivate`, and the admin action) had the same gap and now
  requires `mailer.change_maildeliverystate`. The Kompass app shows both actions only with that
  permission. No default group holds only the view permission, but check custom groups that
  should keep these actions.
- **Editing a transaction of a submitted statement needs the admin's permissions.**
  `PATCH /api/finance/transactions/{id}` accepted anybody with
  `finance.process_statementsubmitted`. Like the admin, which saves the transaction inline through
  the statement, it now requires `finance.change_transaction` and `finance.change_global_statement`
  (as adding and deleting transactions already did), and `edit_transactions` follows. The default
  Finance group holds both. The review page of the Kompass app offers adding, deleting and editing
  transactions only with these permissions and only while the statement is submitted and not yet
  paid out.
- **Internal services** (L12): redis and memcached are reachable only from the Kompass containers,
  on an internal network of the compose files, and redis requires a password: write access to
  memcached meant code execution in the web workers, and to redis sending mail through queued
  tasks. The LMTP port is no longer published on the host. The deployment docs describe the
  networks and the equivalent `NetworkPolicy` for Kubernetes.
- **nginx** (L13) no longer runs its worker processes as root.
- **Startpage texts** (M8): the text of a post or section was rendered as a Django template with
  the visitor's request in its context, so anybody allowed to edit one could read the session
  cookie of every signed-in visitor, e.g. with `{{ request.COOKIES.sessionid }}` in an image URL.
  The text is now rendered as markdown only.
- A deployment (`deployed = true`) marks its session and CSRF cookies `Secure` and sends
  `Strict-Transport-Security` (one year) on responses Django sees as HTTPS, i.e. those for the
  hosts in `trust_forwarded_proto_hosts`. New optional settings in `[django]`: `secure_cookies`
  (default `true` when deployed), `hsts_seconds` (default `31536000` when deployed, `0` sends
  nothing; read as a whole number, so `'3600'` works and `'1y'` stops Kompass),
  `hsts_include_subdomains` (default `false`) and `use_x_forwarded_host` (default
  `false`). See the deployment docs.
- With OIDC, a user who could choose the username claim at the provider could sign in as the
  Kompass account of that name, and leaving `group_staff` or `group_superuser` at the provider
  did not take the access away. Logins are now matched by `sub`, and the flags follow the groups
  on each login.
- `deployed` and `debug` are read like the other boolean settings, so `"false"` as a string
  means false.
- The REST API only accepts tokens meant for it: the frontend's, personal access tokens, and those
  of another application that asked for the new `kompass-api` scope and whose user agreed to it on
  the consent page. That is no restriction to the frontend: such an application acts with all its
  user's rights. An application registered with *skip authorization* gets the scope without the
  user being asked, so leave that off for anything but the frontend. A token issued to an
  application that only signs its users in with Kompass (`openid profile email`) is refused with
  `401`; before, it had the full API rights of its user. An application asking for no scope now
  gets `openid profile email` instead of every scope.
- Refresh tokens expire after `[oauth] refresh_token_expire_days` (new, default `14`) unused, and
  using one twice ends every token of the same sign-in. Before, they never expired. A deactivated
  account's refresh token is refused.
- A new password ends the account's OAuth2 tokens, refresh tokens whose access token was revoked
  included, however it is set: the reset link, the user administration of the frontend or the old
  admin, the old admin's own password change, or code saving the user. A reset (the reset link, or
  someone setting another user's password) ends the personal access tokens too; setting one's own
  password from the frontend keeps them and the sign-in it is done from. Django rehashing a
  password at sign-in ends nothing.
- Adding a first second factor, and an administrator resetting someone's second factors, end that
  account's OAuth2 tokens as well (the administrator's own sign-in, if it is their own account,
  stays), refresh tokens whose access token was revoked included.
- Expired OAuth2 tokens are deleted every night by the beat container (`cleartokens`); a migration
  creates the periodic task `logindata: clear expired tokens`.
- Django is upgraded from 5.1, which no longer gets security fixes since December 2025, to
  5.2.20 (LTS, supported until April 2028).
- The Excel exports (Termine overview, group overview, LJP V-BK form) store user-supplied text
  as text. Before, a value starting with `=`, such as the title of an anonymously proposed
  Termin, became a formula that ran when staff opened the file and could send other rows to a
  foreign server. Values appear unchanged; web addresses in the Termine overview are no longer
  clickable links.
- Uploaded files are checked per object (M6). Registration forms, extra documents, training
  certificates, receipts and mail attachments are served only to those who may see the member,
  statement or message they belong to, not to every staff account; others get `404`. Member
  photos are public only for people the public website shows (youth leaders of groups shown on
  the website, members of groups a post is about, people credited on a post); other photos are
  treated like registration forms. `/media/memberlists/` and directories Kompass does not upload
  to are not served at all, and `/media/` paths containing `..` are refused. File names are
  compared exactly, also where the database ignores case or accents. The bill and training lists
  leave out the receipt or certificate link where the caller may not open it.
- The group overview, the LJP V-BK form and the Ludwigsburg programme export are written to a
  directory of their own per request and deleted once sent, like the PDFs. The programme export
  used to share one fixed file, `memberlists/termine.xlsx`, between all users. Delete the old
  exports left in `media/memberlists/` (see "Who sees uploaded files" in the deployment docs).
- **Incoming mail:** only a `5xx` refusal of the recipient by the relay counts as a hard bounce.
  `4xx` replies (rate limiting), refused envelope senders and refused message content are
  deferred and retried by the MTA, so flooding a list can no longer get its members' addresses
  suspended. Suspended addresses are reactivated in the frontend (*Zustellstatus*) or with
  `POST /api/mailer/delivery-states/reactivate`.
- **Incoming mail amplification:** messages to an address with more than one target are limited to
  `[mail] max_list_message_size` (default 10 MiB, `552` above it). Forwarded copies are counted per
  envelope sender (`sender_copies_per_hour`, default 1000) and per address
  (`address_copies_per_hour`, default 2000) per hour; mail beyond that is deferred with `450` and
  delivered later by the MTA. `0` disables a limit. All copies of a message share one connection to
  the relay, and LMTP transactions are handled in parallel instead of one at a time. See the mail
  routing docs.
- **Generated documents** (L1–L3): pictures attached to a PDF (receipts) are only read as JPEG,
  PNG or GIF, so a PostScript file uploaded as a picture never reaches Ghostscript. Download names
  no longer start with `-` and are quoted in `Content-Disposition`. In the LaTeX templates,
  `{% firstof %}`, `{% cycle %}`, `{% translate %}`, `{% blocktranslate %}` and `{% debug %}`
  escape the values they output, like `{{ value }}` does.
- **Mail headers, reserved addresses and mail loops** (L9–L11):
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

- **Secret links** (L4–L8): registering with a group invitation is refused once the invitation
  has expired or was rejected, also when the form was opened before. An echo link is locked
  after 10 wrong passwords (the birth date), on the page and in the API alike; the person then
  needs a new echo mail. The number is configurable as `[echo] max_password_failures`. Empty
  or blank keys (`?key=`) are refused by every link page and the API instead of finding
  somebody without a key. The old newsletter unsubscribe page `/newsletter/unsubscribe` gives
  the same answer whether or not the address belongs to a member, mails a member at most one
  unsubscribe link an hour, limits link checks like the API does, and a used unsubscribe link
  no longer works a second time.
- **OAuth2 and API** (L14): `/o/token/` no longer offers the password grant, for any
  application: it swapped a password for a token past the second factor, the sign-in throttle
  and the OIDC identity provider. The frontend signs in with the authorization code and is not
  affected. Where `deployed = true`, `/api/docs` and `/api/openapi.json` are no longer served
  (new `[api] docs`, default off in a deployment). The management commands `reply_addrs` and
  `get_forward_addrs`, which old sieve scripts called to look up forwarding targets outside the
  list restrictions, are removed.
- **Frontend OAuth2 application** (#664): the `master` container's entrypoint now registers
  exactly the redirect URIs in `FRONTEND_OAUTH_REDIRECT_URIS` on every start (new
  `ensure_frontend_oauth_app --replace`), so a URI taken out of the list, or the local
  development defaults left by an argument-less run, are unregistered. A variable holding only
  whitespace no longer registers the development defaults, and a malformed URI is refused.
- **Startpage texts:** inline `style` attributes are no longer kept, in the old site and in the
  frontend: they could lay a post over the whole page. The previews on the news and report pages
  are cut after 200 characters of text rather than of HTML, which could cut a tag in half.

### Performance

- **Finance statements of excursions** load much faster: saving a statement, adding a bill, the
  finance overview and every action that answers with a statement no longer read the excursion's
  participant list one member at a time, and resolve the section's rules once per response instead
  of once per figure. On a section of realistic size (MariaDB, 1500 members, excursions of 15–40
  people) editing a statement went from about 2900 database queries and 7 s to about 60 queries,
  and the overview from about 1300 queries and 3 s to 14. A new index on the participant lists
  (migration `members.0057`) speeds up every read of an excursion's or note list's participants.
- The public news and reports pages, the registrations list and the note-list detail no longer
  run one query per post, registration or member.
- **Excursion and note-list documents** (crisis intervention list, notes list, seminar report,
  LJP proofs, SJR application, note-list summary) decide whether the user may see every member on
  the list in one query instead of several per member, and read the list, the members' skills and
  emergency contacts in bulk: a fixed number of queries however long the list is (an excursion of
  24 went from about 130–160 queries to 7–27). Who may download what is unchanged.
- A section's ruleset is checked and loaded once per worker process and source text instead of on
  every evaluation of a statement; a changed text is checked anew. The first signature of a
  statement that needs two answers with far fewer queries.
- **The public website's API is cached.** The routes under `/api/startpage/public/` answer every
  visitor alike, so their answers are now kept for 60 seconds (`[startpage]
  public_cache_seconds`, `0` turns it off) and sent with `Cache-Control: public, max-age=60`
  instead of `private, no-store`. A change to a post, section, image, FAQ, group or member shows
  at once; the rest of `/api/` is unchanged.
- **The news and reports pages list 24 posts at a time,** newest first, with a button for the
  older ones, instead of every post of the section. `/api/startpage/public/aktuelles` and
  `/berichte` take `limit` (default 24, at most 100) and `offset`, and answer with `total`.
- Generated documents (PDFs, spreadsheets) are streamed to the browser instead of being read into
  memory first; their render directory is still deleted as soon as the download starts.
- Expired sessions are deleted every night (`logindata: clear expired sessions`, 03:40, created
  by migration `logindata.0008`), as expired OAuth tokens already are. The daily ruleset audit
  (`verify_rulesets`) reads the statements in chunks without their snapshots, unsubscribing a
  newsletter address is one update, and adding members to an excursion or message is one write.
- **Kompass (frontend):** the KaTeX math renderer (about 250 kB) is only downloaded for texts that
  contain math; other posts load a Markdown renderer half the size.
- **Development:** `manage.py seed_benchmark` fills an empty database with a section of
  realistic size and `manage.py benchmark_api` measures every API route as a superuser, the
  office and a youth leader. See "Performance" in the development documentation.
- **Development:** the backend test suite is faster. The data-migration tests migrate back and
  forth once per test class instead of once per test (or call the migration's function directly),
  and carry the tag `migrations`, so `manage.py test --exclude-tag migrations` skips them for a
  quick local run. Whether `frontend/openapi.json` is the current export is now a CI step,
  `make uv check-openapi`, instead of a test. CI no longer writes the HTML coverage report, which
  it never published; `make test` still does.
- The application image is about 65 MB smaller: `coverage`, Sphinx and their dependencies
  (20 packages) moved to the `dev` and `docs` dependency groups and are no longer installed in
  it. CI runs the tests in a `test` stage of `docker/production/Dockerfile` that adds `coverage`.
  For a local checkout, `uv sync` still installs `coverage`; build the docs with
  `uv run --group docs sphinx-build -b html docs/source docs/build/html`.
  The HTML documentation under `/static/docs/` is built into the image, in a stage of its own,
  instead of by the master container on its first start, and names the image's version. CI now
  starts the application image with its entrypoint against a throwaway SQLite database.

### API

- **Participant pickers search every member.** `GET /api/members/refs?q=` returns the confirmed
  members with every word of `q` in their first or last name, at most 20, as names only
  (`MemberRef`). It is gated like adding the member: with `excursion_id` on changing that
  excursion, with `notelist_id` on changing note lists, and without either (a new excursion) on
  `members.add_global_freizeit`. The participant pickers of excursions and note lists and of the
  new excursion form use it, so they offer every confirmed member, as the admin's participant
  inline did, and no longer only those you may list. `POST /api/members/excursions` likewise
  takes any confirmed members as `participant_ids` (unknown ones are refused with "Unbekannte
  Mitglieder: …"); adding a selection to an existing entry still takes only members from your
  own list, which the selection comes from.
- **Responses say which actions the caller may take.** The details of members, registrations,
  groups, excursions, trainings, Klettertreffs, note lists, waiters, statements, bills and messages,
  and the rows of the member, group, training, Klettertreff, note-list, waiter and statement lists,
  carry a `permissions` object (`change`, `delete`, and actions such as `submit`, `confirm`,
  `send`, `invite_as_user` or `documents`). `GET /api/members/me` carries `capabilities` for
  navigation and "new" buttons (`create_statement`, `view_klettertreff`, `send_messages` and
  more). Each flag is answered by the check its endpoint runs, so it says exactly what the
  endpoint will allow. Who may do what is unchanged.
- **Kompass offers exactly the actions you may take.** Edit, delete, submit, confirm, send,
  invite and document buttons, the "new" buttons and the Klettertreffs, Notizlisten, Kategorien
  and Buchungen navigation entries follow those flags, so they no longer end in "Dazu fehlt dir
  die Berechtigung." Some appear where they were hidden although allowed: youth leaders can now
  delete their excursion, and leaders of a statement's excursion can add bills from Belege.
  Member and training rows you may only list no longer open a page that refuses you.
- **The payout says why a statement can't be confirmed.** Where the confirm buttons are missing,
  the payout stage now gives the reason: the statement is not valid, an approval step nobody may
  sign, or an account without a member record. The statement detail carries it as
  `confirm_refusal`, for those who may view the statement and process submitted statements.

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
- **The public forms check their fields as the old pages did.** Registration, echo, waiting list
  and the Ludwigsburg event form refuse what the Django forms refused: a malformed e-mail
  address, an unknown gender or event choice, a negative distance, fewer than one participant,
  and text longer than its column (which MySQL used to cut off or answer with an error). The
  echo requires the DAV membership number again. Each error is reported on its field, emergency
  contacts as `emergency_contacts.<n>.<field>`.
- **The login-key page shows only the first name until the registration password is given.**
  `GET /api/logindata/register` returns the member's first name and whether it is a reset, and
  the new `POST /api/logindata/register/verify` checks the registration password and returns the
  suggested username, as the two steps of the old page did. "Passwort setzen" asks for the
  registration password first.

### Fixes

- **The member list counts in the singular too.** Adding one member to an existing entry says
  "1 Teilnehmer*in zur Ausfahrt hinzugefügt." instead of "1 Teilnehmende …", members added to a
  message are "Empfänger*innen", and the prompts and messages for one selected member read
  "1 Teilnehmer*in einladen …", "Die Bestätigung von 1 Teilnehmer*in aufheben?", "1 Einladung
  verschickt." and "1 Bestätigung aufgehoben.".
- **Photos taken with a phone are accepted again.** iPhones and many Android phones save photos as
  MPO, a JPEG with further images appended, and every upload form refused them with "Filetype not
  supported." They are now stored and served as JPEG. Receipts stored as WebP before uploads were
  checked are included in the statement PDF again instead of being left out with a warning.
- **Kompass no longer offers pages and buttons that would only answer "Dazu fehlt dir die
  Berechtigung."** The navigation hides Klettertreffs, Notizlisten, Kategorien, Buchungen, Konten,
  E-Mail-Adressen, the Website pages, Termine and Feedback from accounts without the permission to
  open them, and drops an area left empty. "Abrechnung anlegen" on an excursion, "Bearbeiten" on
  groups, Klettertreffs, note lists, categories and accounts, and undoing a confirmed statement are
  shown only to those allowed to do them. Nobody loses an action they could perform.
  Notizlisten is now listed only with the view permission, and the Kategorien page shows only the
  tab whose list the account may open.
- **The loan receipt (Leihschein) PDF compiles again.** It always failed with a server error,
  because the template's header reads the section's settings, which the receipt did not pass.

- **Incoming mail** (follow-ups to #452):
  - A message the relay refuses for good after accepting the recipient (`5xx` to `DATA`) is
    given up for that copy instead of being deferred until the MTA gives up. It does not count
    against the address.
  - The relay closing the connection (`421`, or after a number of messages per connection) gets
    one new connection per message instead of deferring the remaining copies.
  - A message to two addresses sharing a member, delivered in parallel, is no longer sent to that
    member twice.
  - Retries no longer count copies that had already been sent against the hourly limits.
  - Delivery attempts (*Zustellprotokoll*) are deleted after
    `[mail] delivery_attempt_retention_days` (default 90) by a nightly beat task created by the
    migration. The table gets indexes on the local address and creation time.
  - Addresses can be suspended by hand again in *Zustellstatus* ("Adresse sperren",
    `POST /api/mailer/delivery-states/suspend`), as the admin allowed.
- Sending a message reports `not_sent` or `partly_sent` correctly instead of always `sent`. A
  message that was not sent keeps its attachments.
- Four model changes that had no migration now have one (`finance` 0028, `members` 0055): the
  statement status label "Completed", the required statement short description, the help text of
  an excursion's kilometers and the permissions of group invitations. They change no table; `migrate`
  creates the `*_global` permissions of group invitations. CI now fails on a model change without
  its migration (`make uv check-migrations`).
- Links on the startpage admin entered without a scheme get `https://`, Django 6.0's default,
  instead of `http://`, which also silences Django's deprecation warning about it.
- The unused `auditlog3` dependency is removed.
- **Fewer database queries** on pages that check object permissions and on several lists:
  - Office and admin accounts holding a global permission (*alle Mitglieder sehen*, …) no longer
    pay for the per-object checks (group leader, member rights) on members, registrations,
    excursions, statements, bills and messages. Who may do what is unchanged.
  - The login account list, the permission group list and an account's detail, the group
    overview export and a public post's detail now run a fixed number of queries instead of
    several per row.
  - `members` 0058 adds indexes on the keys of e-mail confirmation, unsubscribe, echo,
    registration form, invitation and waiting list links, and on the dates of excursions and
    Klettertreffs. It only creates indexes.
- Dead code is removed: the management commands `notify_active` (it could not run) and
  `get_assoc_addr`, some templates and static files nothing rendered or linked, and the
  `datetime_short` TeX filter no template used. The setting `[misc] congratulate_members_max` and
  the texts `notify_most_active` and `mail_footer` are no longer read. A `settings.toml` or
  `texts.toml` that still sets them works as before; the keys are ignored.
- The unused V32 form ("Themenorientierte Bildungsmaßnahmen") is removed, together with the
  setting `[LJP] v32_head_organisation`. Nothing has filled the form since the LJP application
  moved to the V-BK spreadsheet (#121); a `settings.toml` that still sets the key works as before.
  Helpers only the tests used are removed as well. Two migrations drop schema nothing used:
  `finance` 0029 deletes the empty `Receipt` table and `members` 0059 drops the waiting list's
  `registration_key` and `registration_expire` columns.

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
