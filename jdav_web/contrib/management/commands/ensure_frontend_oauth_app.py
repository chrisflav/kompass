"""Register the public OAuth2 application the Kompass SPA logs in with.

The SPA is a browser app, so it is a *public* client: it cannot keep a secret,
and it uses Authorization-Code + PKCE. The code it receives is worthless without
the verifier it kept, which is what makes a secretless client safe.

``skip_authorization`` is set because this is a first-party application — asking
our own users to grant our own frontend access to their own data would be a
consent dialog with no decision in it.

Deployments run this once per frontend origin, e.g.::

    python manage.py ensure_frontend_oauth_app \\
        --redirect-uri https://jdav-town.de/callback

The client id defaults to ``[oauth] frontend_client_id``, the client the
provider enforces PKCE for; the master container's entrypoint runs this with
``--replace`` on every start for the URIs in ``FRONTEND_OAUTH_REDIRECT_URIS``,
and with ``--deployment-default`` where that is unset.

Every run resets the application to what the frontend needs: public, no
secret, the authorization code grant, no consent screen. Only the redirect
URIs are kept, unless ``--replace`` is given.
"""

from urllib.parse import urlsplit

from django.conf import settings
from django.core.management.base import BaseCommand
from django.core.management.base import CommandError
from oauth2_provider.models import get_application_model

DEFAULT_REDIRECT_URIS = [
    # The Vite dev server, so a checkout works without arguments.
    "http://localhost:5173/callback",
    "http://127.0.0.1:5173/callback",
]


def deployment_redirect_uri():
    """The frontend's redirect URI on this deployment: ``<frontend_base_url>/callback``.

    Where ``frontend_base_url`` is empty (the old site still serves the main
    domain), ``<protocol>://<base_url>/callback``.
    """
    base = settings.FRONTEND_BASE_URL or "{}://{}".format(settings.PROTOCOL, settings.BASE_URL)
    return "{}/callback".format(base.rstrip("/"))


def redirect_uri_problem(uri):
    """What is wrong with ``uri`` as a redirect URI, or ``None``.

    An absolute http or https URL with a host and without a fragment, as RFC 6749
    asks; the frontend's is ``<origin>/callback``.
    """
    try:
        parts = urlsplit(uri)
        hostname = parts.hostname
    except ValueError:
        return "is not a URL"
    if parts.scheme not in ("http", "https") or not hostname:
        return "is not an absolute http or https URL"
    if parts.fragment or uri.endswith("#"):
        return "has a fragment"
    if any(c.isspace() for c in uri):
        return "contains whitespace"
    return None


class Command(BaseCommand):
    help = "Create or update the public OAuth2 application the SPA logs in with."

    def add_arguments(self, parser):
        parser.add_argument(
            "--client-id",
            default=None,
            help=(
                "OAuth2 client id the frontend build is configured with; "
                "defaults to [oauth] frontend_client_id."
            ),
        )
        parser.add_argument(
            "--redirect-uri",
            action="append",
            dest="redirect_uris",
            metavar="URL",
            help=(
                "Allowed redirect URI, normally <frontend-origin>/callback. "
                "Repeat for several. Added to any already registered (see --replace); the local "
                "dev defaults are used only when creating the application."
            ),
        )
        parser.add_argument(
            "--replace",
            action="store_true",
            help=(
                "Register exactly the given redirect URIs and drop all others. "
                "Needs at least one --redirect-uri."
            ),
        )
        parser.add_argument(
            "--deployment-default",
            action="store_true",
            help=(
                "Add <frontend_base_url>/callback, by default <protocol>://<base_url>/callback: "
                "the frontend's redirect URI on this deployment's main domain."
            ),
        )
        parser.add_argument(
            "--name",
            default="Kompass Frontend",
            help="Human-readable name shown in the OAuth application list.",
        )

    def handle(self, *args, **options):
        Application = get_application_model()
        client_id = options["client_id"] or settings.FRONTEND_OAUTH_CLIENT_ID
        given = options["redirect_uris"] or []
        if options["deployment_default"]:
            given = given + [deployment_redirect_uri()]
        for uri in given:
            problem = redirect_uri_problem(uri)
            if problem:
                raise CommandError(f"The redirect URI {uri!r} {problem}.")
        if options["replace"] and not given:
            # Replacing with nothing would lock the frontend out, and the dev
            # defaults are no stand-in for a deployment's own URIs.
            raise CommandError("--replace needs at least one --redirect-uri.")
        app = Application.objects.filter(client_id=client_id).first()

        # Without --replace, redirect URIs are ADDED: re-running this to register
        # a second frontend origin must not silently unregister the first, and an
        # argument-less run against an existing application must not swap
        # production's URIs for the local development defaults.
        existing = app.redirect_uris.split() if app and not options["replace"] else []
        supplied = given or ([] if app else DEFAULT_REDIRECT_URIS)
        redirect_uris = list(dict.fromkeys(existing + supplied))

        if app is None:
            app = Application(client_id=client_id)
        app.name = options["name"]
        app.client_type = Application.CLIENT_PUBLIC
        app.authorization_grant_type = Application.GRANT_AUTHORIZATION_CODE
        app.client_secret = ""
        app.redirect_uris = "\n".join(redirect_uris)
        app.skip_authorization = True
        created = app.pk is None
        app.save()

        verb = "Created" if created else "Updated"
        self.stdout.write(
            self.style.SUCCESS(
                "{} public OAuth2 application '{}' for: {}".format(
                    verb, app.client_id, ", ".join(redirect_uris) or "(no redirect URI)"
                )
            )
        )
