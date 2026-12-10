.. _development_manual/authentication:

==============
Authentication
==============

By default, Kompass uses Django's builtin authentication backend for logging into
the admin pages. For integrating third-party services, Kompass can both authenticate
against a third-party service or provide authentication for third-party services.

The new frontend signs in differently: it sends the browser to the OAuth2
provider mounted at ``/o/`` using Authorization Code + PKCE, and then calls the
REST API with the bearer token it gets back. The password is typed on a page
Django serves — the frontend never sees it. Where OIDC is configured that page
is the provider's; otherwise it is Django's own form at ``/accounts/login/``,
which is mounted outside the language prefixes so it stays reachable on whatever
domain the frontend is served from. See
:ref:`development_manual/deployment` for registering the application.

.. _development_manual/kompass_access:

Kompass access (``is_staff``)
-----------------------------

Only an account with *Kompass access* may use the frontend and the REST API,
just as only such an account could enter the Django admin. Kompass access is
Django's ``is_staff`` flag, shown as "Kompass-Zugang" in the frontend's user
management; an inactive account has none. Without it, the account's rights do
not matter, not even superuser status.

* Accounts created through the registration with a registration password get
  Kompass access, and so do superusers created with ``manage.py
  createsuperuser``. An account created by hand in the user management needs
  "Kompass-Zugang" set to sign in.
* Where OIDC is configured, an account has Kompass access exactly when the
  ``groups`` claim of its last login contained ``group_staff``
  (``OIDC_GROUP_STAFF``, see below). Each login sets the flag again, so
  leaving that group takes the access away at the next login, and a
  "Kompass-Zugang" set by hand lasts only until then.
* Bot accounts used with a personal access token need Kompass access as well.

The check is made in two places:

* The REST API refuses the token of an account without Kompass access on every
  route that takes one (403, ``{"code": "no_access", "detail": "Your account
  has no access to Kompass. …"}``), whatever the token's age. The frontend
  shows a "no access" screen with a sign-out button for that answer. The one
  route open to such a token is ``POST /api/logindata/logout``, so the screen
  can sign out. Taking the flag away therefore ends access at once. This
  answer comes before the one asking to set up a mandatory second factor,
  which would not let such an account in anyway.
* ``/o/authorize/`` does not authorize the frontend's own OAuth application
  (``FRONTEND_OAUTH_CLIENT_ID``) for such an account. It ends the browser's
  session at Kompass (not at an OIDC provider) and shows a page that says
  why. Other OAuth applications registered with the provider are unaffected.

Routes without authentication (registration, the waiting list, invitations,
unsubscribing, the public website's content, sending feedback) stay open to
everyone. The Django login views and the second factor are unaffected too:
the check comes after signing in.

Two-factor authentication
-------------------------

Where Kompass checks passwords itself (OIDC is off), every user can add second
factors from the frontend: authenticator apps (TOTP), WebAuthn security keys and
passkeys, and ten one-time recovery codes. It is optional unless it is made
mandatory (see :ref:`below <development_manual/authentication/mandatory>`).

A user with a second factor who gives the right password at ``/accounts/login/``
is not logged in yet. The session only notes the account, the password hash's
fingerprint and a five-minute deadline, and ``/accounts/login/two-factor/``
calls ``login()`` once a factor checks out. ``/o/authorize/`` therefore never
sees a half-authenticated session. A passkey (a discoverable credential created
with user verification) also logs in on its own from the login page's "Mit
Sicherheitsschlüssel anmelden" button. The admin's own login form under
``/kompass`` is replaced by a redirect to ``/accounts/login/``, and the OAuth2
*password* grant is refused for accounts with a second factor, so neither is a
way around it.

Attempts are counted per account before they are checked: every five of them
without a successful second factor lock the second step, first for fifteen
minutes, then twice as long each further time, up to a day. Attempts to confirm
the frontend's 2FA settings count too. The first lock is mailed to the user, once
until a second factor succeeds again. Adding the first factor revokes the
account's other OAuth2 tokens (not the session doing it, nor personal access
tokens): a token obtained with the password alone does not outlive it.

The frontend's 2FA settings first confirm who is signed in
(``POST /api/logindata/two-factor/confirm``): with a second factor where the
account has one, with the password where it has none. That elevates the access
token it was made with, and only it, for ten minutes; every endpoint that shows
or changes factors requires the elevation.

TOTP secrets are stored encrypted with a key derived from ``SECRET_KEY``. When
rotating it, keep the old key in Django's ``SECRET_KEY_FALLBACKS``, or every
authenticator app has to be set up again; Kompass logs an error for each app it
can no longer decrypt, and does not count those logins against the user.
Recovery codes are stored hashed. Personal access tokens are unaffected: they
are created after signing in.

An account's factors can be removed by anyone with ``logindata.change_logindatum`` (a
superuser's only by a superuser) from the user's page in the frontend. Each such
reset is logged as a warning by ``logindata.api.admin_router``. The user is
mailed when a factor is added, removed or reset. The mails' texts can be
changed in ``texts.toml`` as ``two_factor_locked``, ``two_factor_added`` (with
``{factor}``, ``{time}`` and ``{tokens}``, the note on revoked personal access
tokens), ``two_factor_removed`` (with ``{factor}``) and ``two_factor_reset``,
each with ``{name}``.

.. _development_manual/authentication/mandatory:

Mandatory second factor
^^^^^^^^^^^^^^^^^^^^^^^

A second factor can be made mandatory for every account, per permission group
("Rechtegruppe") and per account. Groups and accounts each have one of
"inherit" (the default), "required" and "not required", set on their pages in
the frontend's administration or in the classic admin. Whether a factor is
mandatory for an account (``logindata.two_factor.mandatory_for``) is decided in
this order:

1. the account's own "required" or "not required";
2. otherwise "required" if any of its groups requires it;
3. otherwise "not required" if any of its groups says so (and none requires it);
4. otherwise ``[two_factor] required`` from ``settings.toml``.

Making a factor mandatory is open to anyone who may change the account
(``logindata.change_logindatum``) or group (``logindata.change_authgroup``).
Exempting one, by a
weaker setting or by a change of groups that leaves an account exempt, follows
the rule for resetting its factors: a non-superuser cannot exempt a superuser,
an account with rights they lack (also through its member record), or their own
account, nor a group that holds permissions they lack or has such a member.
The same applies to deleting a group that requires a second factor.

An account that must have a second factor and has none yet is not logged in by
its password. ``/accounts/login/two-factor/setup/`` asks it to set up an
authenticator app or a security key first, under the same rules as the second
step (no session, a fifteen-minute deadline, attempts counted towards the
lockout, the password hash's fingerprint), shows the recovery codes and only
then calls ``login()``. Since anyone who knows the password can do this, the
user is mailed about the new factor, as for any factor added. The account's
other OAuth2 tokens and its personal access tokens from before are revoked. A
passkey still signs in on its own. Until the account
has a factor, the API answers its
access tokens, personal ones included, with 403 ("Für dein Konto ist die
Zwei-Faktor-Authentifizierung vorgeschrieben…"); signing out still works, and
signing in again leads to the setup. Its last factor cannot be removed in the
frontend. An administrator's reset is allowed; the account then sets up a new
factor at its next login. A browser session opened before the duty (or before
the reset) is ended by ``logindata.middleware.TwoFactorSetupMiddleware`` at
its next page, including ``/o/authorize/`` and protected media, which sends it
to the login.

Where OIDC is enabled, the identity provider is responsible for second factors:
nothing is mandatory in Kompass, and none of the above applies.

Configuration
^^^^^^^^^^^^^

WebAuthn ties a security key to a *relying party ID*, a domain, and accepts it
only on the listed origins. Each origin must be that domain or a subdomain of
it. The defaults usually fit:

.. code-block:: toml

    [two_factor]
    # Default: the host part of [django] host.
    webauthn_rp_id = 'jdav-town.de'
    # Default: "<protocol>://<host>", [django] frontend_base_url and
    # [django] csrf_trusted_origins, i.e. every origin serving /accounts/login/.
    webauthn_origins = ['https://jdav-town.de', 'https://admin.jdav-town.de']
    # The name a browser shows when creating a key, and the issuer in
    # authenticator apps. Default: "Kompass".
    webauthn_rp_name = 'Kompass JDAV Town'
    # Whether a second factor is mandatory for every account whose groups
    # and own setting do not say otherwise. Ignored where OIDC is enabled.
    # Default: false.
    required = true

In the production setup the frontend and ``/accounts/`` share one origin, the
main domain, so a key registered in the frontend's settings works on its login
page. The old administration's hostname until 3.0 (``admin.jdav-town.de`` next
to ``jdav-town.de``, see :ref:`development_manual/deployment/frontend`) is a
subdomain, so the default relying party ID covers both. If the frontend runs on
an unrelated domain, set ``webauthn_rp_id`` to the frontend's domain: keys then
only work there, and the old interface's login falls back to the other factors.

Changing ``webauthn_rp_id`` later invalidates every registered security key.

A browser only uses security keys on a page whose host is the relying party ID
or a subdomain of it. Elsewhere it refuses with a ``SecurityError`` before any
key is asked. The relying party ID defaults to ``[django] host``, but the
default origins also contain ``frontend_base_url`` and
``csrf_trusted_origins``. So a login page on a domain that proxies
``/accounts/`` and is no subdomain of ``host`` is listed as an origin, yet every
key fails there. ``manage.py check`` warns about such origins
(``logindata.W001``). Each request for WebAuthn options also checks the page it
comes from, by its ``Origin`` header. Once per process and origin,
``logindata.two_factor`` logs a warning when that page lies outside the relying
party ID or is missing from ``webauthn_origins``. Neither check changes what is
accepted.

When a key fails, the login pages say why: the options request failed (with
its HTTP status), the browser cancelled or timed out (``NotAllowedError``), the
page lies outside the relying party ID (``SecurityError``, with the page's host
and the relying party ID), the key is already registered
(``InvalidStateError``), the browser or key lacks a feature
(``NotSupportedError``), or the browser has no WebAuthn at all. Any other error
is shown by its name. The browser console logs the full error.

Using Kompass as an OAuth2 Provider
-----------------------------------

Kompass can act as an OAuth2/OIDC provider for other applications.

Configuration
^^^^^^^^^^^^^

Generate an RSA key pair:

.. code-block:: bash

    openssl genrsa -out oidc_private.key 4096
    cat oidc_private.key  # Copy to settings.toml

Then add your private key to ``settings.toml``:

.. code-block:: toml

    [oauth]
    oidc_rsa_private_key = """
    -----BEGIN PRIVATE KEY-----
    your-private-key-here
    -----END PRIVATE KEY-----
    """

Registering Client Applications
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

To add a new client application, navigate to ``https://your-domain.de/o/applications/``
and follow the instructions.

Such an application learns who its user is (scopes ``openid``, ``profile``,
``email``), but its token is no key to the REST API. An application that is to
use the API in its user's name has to ask for the ``kompass-api`` scope, which
the user is shown and has to agree to; with it, the application has all its
user's rights. Do not tick *skip authorization* for it, or the user is never
asked. Refresh tokens expire after ``[oauth] refresh_token_expire_days``
(default 14) unused, and a new password ends the account's tokens; see
:ref:`development_manual/deployment/oauth-tokens` for the details.

Using Third-Party OIDC Authentication
-------------------------------------

Kompass can authenticate users against an external OpenID Connect provider
(e.g., Authentik, Keycloak, Auth0, Okta).

Configuration
^^^^^^^^^^^^^

Add the following section to your ``settings.toml`` file:

.. code-block:: toml

    [oidc]
    # Enable OIDC authentication
    enabled = true
    # Relying Party (RP) client ID from your OIDC provider
    rp_client_id = 'your-client-id'
    # Relying Party (RP) client secret from your OIDC provider
    rp_client_secret = 'your-client-secret'
    # OIDC Provider (OP) authorization endpoint URL
    op_authorization_endpoint = 'https://your-provider.example.com/application/o/authorize/'
    # OIDC Provider (OP) token endpoint URL
    op_token_endpoint = 'https://your-provider.example.com/application/o/token/'
    # OIDC Provider (OP) user info endpoint URL
    op_user_endpoint = 'https://your-provider.example.com/application/o/userinfo/'
    # OIDC Provider (OP) JSON Web Key Set (JWKS) endpoint URL
    op_jwks_endpoint = 'https://your-provider.example.com/application/o/jwks/'
    # Signature algorithm for verifying ID tokens (typically RS256)
    rp_sign_algo = 'RS256'
    # Space-separated list of OAuth scopes to request
    rp_scopes = 'openid email profile'
    # Claim name in the ID token containing the username
    claim_username = 'preferred_username'
    # Group name in the ID token that grants staff permissions
    group_staff = 'kompass-staff'
    # Group name in the ID token that grants superuser permissions
    group_superuser = 'kompass-admins'
    # Link an existing, unlinked local user whose username equals the username
    # claim at the first login (default false). Only for migrating, see below.
    link_existing_by_username = false

When OIDC is enabled, signing in to the frontend (and to the old administration) redirects to the OIDC provider. Users are automatically created or updated based on the ID token claims. Staff and superuser permissions are set on every login to whether the ``groups`` claim contains ``group_staff`` and ``group_superuser``: someone removed from a group at the provider loses the permission at their next login, and the flags cannot be granted in Kompass by hand to an account that signs in through the provider. Staff status is Kompass access: a user outside ``group_staff`` signs in at the provider but cannot use the frontend or the REST API (see :ref:`development_manual/kompass_access`).

.. _development_manual/oidc_accounts:

Matching logins to accounts
^^^^^^^^^^^^^^^^^^^^^^^^^^^

A login is matched to a Kompass account by the provider's ``sub`` claim, the identifier that
never changes for an account at the provider. Kompass stores it per account (an *OIDC account*).
The username claim (``claim_username``) only names an account created at the first login; when
it changes later, the account keeps its name.

If the first login of a subject comes with a username that an account in Kompass already has,
the login is refused and logged (``failed to get or create user``). Otherwise anybody who can
choose that claim at the provider could sign in as, for example, an existing administrator.
Link such an account explicitly to the subject at the provider:

.. code-block:: console

    docker compose exec master python jdav_web/manage.py link_oidc_account <username> <sub>

``--unlink`` instead of ``<sub>`` removes the link, for example before linking the account to
another account at the provider.

Installations that used OIDC before Kompass stored ``sub`` have no links. Every account that has
signed in through the provider needs one, or its next login is refused. Where users cannot
choose or change the username claim at the provider, set ``link_existing_by_username = true``
until the accounts have signed in once: the first login of a subject then links the unlinked
account of that name (and logs it). Turn it off again afterwards.

OIDC Provider Setup
^^^^^^^^^^^^^^^^^^^

When registering Kompass in your OIDC provider:

- Set the **Redirect URI** to: ``https://your-kompass-domain.com/de/oidc/callback/``, and, as
  long as the old administration has a hostname of its own (see
  :ref:`development_manual/deployment/frontend`), also to
  ``https://<administration-hostname>/de/oidc/callback/``
- Use **Confidential** client type
- Enable **Authorization Code** grant type
- Include scopes: ``openid``, ``email``, ``profile``
- Ensure the provider sends ``groups`` claim if using permission groups
