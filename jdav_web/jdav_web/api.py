"""Root NinjaAPI instance for the Kompass REST API.

Mounted at ``/api/`` (see ``jdav_web/urls.py``). App routers are attached here.
The OpenAPI schema is served at ``/api/openapi.json`` and interactive docs at
``/api/docs`` unless ``[api] docs`` is off, as it is by default in a deployment.
This schema is the contract the TypeScript frontend is generated from
(``export_openapi.py`` builds it without either URL).
"""

import json

from contrib.api.auth import OAuth2Bearer
from contrib.api.perms import Forbidden
from contrib.api.throttling import DEFAULT_THROTTLES
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError
from django.core.serializers.json import DjangoJSONEncoder
from django.utils import translation
from ninja import NinjaAPI


def docs_urls(enabled):
    """The URLs of the OpenAPI schema and the interactive docs, or neither."""
    if enabled:
        return {"openapi_url": "/openapi.json", "docs_url": "/docs"}
    return {"openapi_url": None, "docs_url": None}


api = NinjaAPI(
    title="Kompass API",
    version="1.0.0",
    description="REST API for the Kompass administration platform.",
    # Bearer tokens carry no ambient authority (no cookies), so CSRF does not
    # apply. Session-based browser auth can be added later behind ninja's
    # django_auth (which auto-enables CSRF) for a same-origin browsable API.
    auth=OAuth2Bearer(),
    # Coarse DoS backstop: per address for anonymous (public) requests, per
    # token for authenticated ones; the public routes add stricter scoped
    # limits. Rates are configurable (see settings/components/api.py).
    throttle=DEFAULT_THROTTLES,
    **docs_urls(settings.API_DOCS),
)


@api.exception_handler(PermissionDenied)
def on_permission_denied(request, exc):
    # ``displayable`` marks a refusal whose wording was written for the user.
    # Everything else carries a permission codename, which the client replaces
    # with its own generic sentence rather than printing internals.
    body = {"detail": str(exc) or "Forbidden", "displayable": isinstance(exc, Forbidden)}
    # A refusal the client acts on, such as an account without Kompass access.
    if getattr(exc, "code", None):
        body["code"] = exc.code
    return api.create_response(request, body, status=403)


@api.exception_handler(ValidationError)
def on_validation_error(request, exc):
    # Expose per-field errors (from ``full_clean``'s error_dict) so the SPA can
    # render each message on its own input; ``__all__`` holds non-field errors.
    # ``detail`` (flat list) is kept for generic toast display / back-compat.
    if hasattr(exc, "error_dict"):
        errors = {field: [str(m) for m in msgs] for field, msgs in exc.message_dict.items()}
    else:
        errors = {"__all__": [str(m) for m in exc.messages]}
    return api.create_response(request, {"detail": exc.messages, "errors": errors}, status=422)


@api.get("/ping", auth=None, tags=["meta"])
def ping(request):
    """Unauthenticated liveness probe."""
    return {"status": "ok"}


def _register_routers():
    """Attach app routers. Imported lazily to avoid app-registry import cycles."""
    from access.api.router import router as access_router
    from audit.api import router as audit_router
    from equipment.api.router import router as equipment_router
    from feedback.api.router import router as feedback_router
    from finance.api.documents import router as finance_documents_router
    from finance.api.inlines import router as finance_inlines_router
    from finance.api.ledgers import router as finance_ledgers_router
    from finance.api.router import router as finance_router
    from finance.api.rulesets import router as finance_rulesets_router
    from logindata.api.admin_router import router as logindata_admin_router
    from logindata.api.router import router as logindata_router
    from logindata.api.session_router import router as logindata_session_router
    from logindata.api.tokens_router import router as logindata_tokens_router
    from logindata.api.two_factor_router import router as logindata_two_factor_router
    from ludwigsburgalpin.api.documents import router as ludwigsburgalpin_documents_router
    from ludwigsburgalpin.api.public import router as ludwigsburgalpin_public_router
    from ludwigsburgalpin.api.router import router as ludwigsburgalpin_router
    from mailer.api.public import router as mailer_public_router
    from mailer.api.router import router as mailer_router
    from members.api.anonymised import router as members_anonymised_router
    from members.api.documents import router as members_documents_router
    from members.api.excursion_registration import router as members_excursion_registration_router
    from members.api.inlines_excursion import router as members_inlines_excursion_router
    from members.api.inlines_group import router as members_inlines_group_router
    from members.api.inlines_member import router as members_inlines_router
    from members.api.public import router as members_public_router
    from members.api.router import router as members_router
    from members.api.selection import router as members_selection_router
    from members.api.youth_leaders import router as members_youth_leaders_router
    from notify.api.public import router as notify_public_router
    from notify.api.router import router as notify_router
    from startpage.api.router import router as startpage_router

    # Authenticated (OAuth2 bearer) surfaces.
    api.add_router("/members", members_router, tags=["members"])
    api.add_router("/members/documents", members_documents_router, tags=["members-documents"])
    # Admin-inline related-object CRUD (second/third routers on /members; their
    # routes are all multi-segment/static-prefixed so they don't collide with
    # members_router's terminal /{member_id} route).
    api.add_router("/members", members_inlines_router, tags=["members-inlines"])
    api.add_router("/members", members_inlines_group_router, tags=["members-inlines"])
    api.add_router("/members", members_inlines_excursion_router, tags=["members-inlines"])
    api.add_router("/members", members_excursion_registration_router, tags=["members-inlines"])
    # Static-prefixed (``/youth-leaders/...``), like the inline routers.
    api.add_router("/members", members_youth_leaders_router, tags=["members"])
    api.add_router("/members", members_selection_router, tags=["members"])
    api.add_router("/finance", finance_router, tags=["finance"])
    api.add_router("/finance", finance_inlines_router, tags=["finance"])
    api.add_router("/finance/documents", finance_documents_router, tags=["finance"])
    api.add_router("/finance/ledgers", finance_ledgers_router, tags=["finance"])
    # Static-prefixed (``/roles``, ``/rulesets``), like the inline router.
    api.add_router("/finance", finance_rulesets_router, tags=["finance"])
    api.add_router("/mailer", mailer_router, tags=["mailer"])
    api.add_router("/notify", notify_router, tags=["notify"])
    # The SPA's material management; the old ``material`` app is admin-only.
    api.add_router("/material", equipment_router, tags=["material"])
    api.add_router("/ludwigsburgalpin", ludwigsburgalpin_router, tags=["ludwigsburgalpin"])
    api.add_router(
        "/ludwigsburgalpin/documents",
        ludwigsburgalpin_documents_router,
        tags=["ludwigsburgalpin"],
    )
    api.add_router("/startpage", startpage_router, tags=["startpage"])
    # Read-only; the Protokoll for auditors and the Verlauf of an object.
    api.add_router("/audit", audit_router, tags=["audit"])
    api.add_router("/access", access_router, tags=["access"])
    # Reading is permission-gated inside the router; POST is open to everyone
    # (the feedback button is on the public site too) and attributes the
    # sender when a bearer token is present.
    api.add_router("/feedback", feedback_router, tags=["feedback"])
    # The only routes an anonymised access token reaches, and only to read
    # (``contrib.api.auth.AnonymisedBearer``, the router's own auth).
    api.add_router("/anonymised", members_anonymised_router, tags=["anonymised"])

    # Public (unauthenticated, secret-key or read-only) surfaces. Every route in
    # these routers sets auth=None itself, so the prefix carries no ambient auth.
    api.add_router("/members/public", members_public_router, tags=["members-public"])
    api.add_router("/mailer/public", mailer_public_router, tags=["mailer", "public"])
    api.add_router("/notify/public", notify_public_router, tags=["notify", "public"])
    api.add_router("/logindata", logindata_router, tags=["logindata", "public"])
    api.add_router("/logindata", logindata_admin_router, tags=["logindata"])
    api.add_router("/logindata", logindata_tokens_router, tags=["logindata"])
    api.add_router("/logindata", logindata_two_factor_router, tags=["logindata"])
    api.add_router("/logindata", logindata_session_router, tags=["logindata"])
    api.add_router(
        "/ludwigsburgalpin/public",
        ludwigsburgalpin_public_router,
        tags=["ludwigsburgalpin", "public"],
    )


_register_routers()

# Field titles are plain source-language strings by now (see
# ``contrib.openapi.freeze_field_titles``), but descriptions from help_text,
# and any explicitly lazy title, are still translation proxies. They only
# become text when something finally stringifies them, which would otherwise
# be ``Response``'s JSON encoder, under whichever language the request
# happened to be in. Building the document and forcing them to plain strings
# under ``override(None)``, the way ``contrib.openapi.render_schema`` does for
# the exported copy, keeps a German request from being served German text.
_get_openapi_schema = NinjaAPI.get_openapi_schema


def _get_openapi_schema_in_source_language(self, *args, **kwargs):
    with translation.override(None):
        schema = _get_openapi_schema(self, *args, **kwargs)
        return json.loads(json.dumps(schema, cls=DjangoJSONEncoder))


api.get_openapi_schema = _get_openapi_schema_in_source_language.__get__(api, NinjaAPI)
