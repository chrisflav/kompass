"""Root NinjaAPI instance for the Kompass REST API.

Mounted at ``/api/`` (see ``jdav_web/urls.py``). App routers are attached here.
The OpenAPI schema is served at ``/api/openapi.json`` and interactive docs at
``/api/docs`` — this schema is the contract the TypeScript frontend is
generated from.
"""

import json

from contrib.api.auth import OAuth2Bearer
from contrib.api.perms import Forbidden
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError
from django.core.serializers.json import DjangoJSONEncoder
from django.utils import translation
from ninja import NinjaAPI
from ninja.throttling import AnonRateThrottle
from ninja.throttling import AuthRateThrottle

api = NinjaAPI(
    title="Kompass API",
    version="1.0.0",
    description="REST API for the Kompass administration platform.",
    # Bearer tokens carry no ambient authority (no cookies), so CSRF does not
    # apply. Session-based browser auth can be added later behind ninja's
    # django_auth (which auto-enables CSRF) for a same-origin browsable API.
    auth=OAuth2Bearer(),
    # Coarse DoS backstop: per-IP for anonymous (public) requests, per-user for
    # authenticated ones. Rates are configurable (see settings/components/api.py).
    throttle=[
        AnonRateThrottle(settings.API_ANON_THROTTLE_RATE),
        AuthRateThrottle(settings.API_AUTH_THROTTLE_RATE),
    ],
)


@api.exception_handler(PermissionDenied)
def on_permission_denied(request, exc):
    # ``displayable`` marks a refusal whose wording was written for the user.
    # Everything else carries a permission codename, which the client replaces
    # with its own generic sentence rather than printing internals.
    return api.create_response(
        request,
        {"detail": str(exc) or "Forbidden", "displayable": isinstance(exc, Forbidden)},
        status=403,
    )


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
    from equipment.api.router import router as equipment_router
    from feedback.api.router import router as feedback_router
    from finance.api.documents import router as finance_documents_router
    from finance.api.inlines import router as finance_inlines_router
    from finance.api.ledgers import router as finance_ledgers_router
    from finance.api.router import router as finance_router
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
    from members.api.documents import router as members_documents_router
    from members.api.inlines_excursion import router as members_inlines_excursion_router
    from members.api.inlines_group import router as members_inlines_group_router
    from members.api.inlines_member import router as members_inlines_router
    from members.api.public import router as members_public_router
    from members.api.router import router as members_router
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
    api.add_router("/finance", finance_router, tags=["finance"])
    api.add_router("/finance", finance_inlines_router, tags=["finance"])
    api.add_router("/finance/documents", finance_documents_router, tags=["finance"])
    api.add_router("/finance/ledgers", finance_ledgers_router, tags=["finance"])
    api.add_router("/mailer", mailer_router, tags=["mailer"])
    # The SPA's material management; the old ``material`` app is admin-only.
    api.add_router("/material", equipment_router, tags=["material"])
    api.add_router("/ludwigsburgalpin", ludwigsburgalpin_router, tags=["ludwigsburgalpin"])
    api.add_router(
        "/ludwigsburgalpin/documents",
        ludwigsburgalpin_documents_router,
        tags=["ludwigsburgalpin"],
    )
    api.add_router("/startpage", startpage_router, tags=["startpage"])
    # Reading is permission-gated inside the router; POST is open to everyone
    # (the feedback button is on the public site too) and attributes the
    # sender when a bearer token is present.
    api.add_router("/feedback", feedback_router, tags=["feedback"])

    # Public (unauthenticated, secret-key or read-only) surfaces. Every route in
    # these routers sets auth=None itself, so the prefix carries no ambient auth.
    api.add_router("/members/public", members_public_router, tags=["members-public"])
    api.add_router("/mailer/public", mailer_public_router, tags=["mailer", "public"])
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


# Router modules define ModelSchema classes, and django-ninja resolves each
# field's verbose_name into a title right there, at class-definition time —
# some immediately into a plain string, through a path that forces whatever
# language happens to be active (see ``contrib.openapi`` for the mechanics).
# Importing under the source language once, here, is what the served
# /api/openapi.json needs to match the exported, committed one: both are then
# built from schema classes whose titles were frozen the same way, rather than
# the live ones carrying whatever LANGUAGE_CODE (German) was active at the
# first import of this module.
with translation.override(None):
    _register_routers()

# Some titles aren't frozen by the import above: django-ninja leaves a
# verbose_name lazy whenever it is already capitalized (see
# ``ninja.orm.fields.title_if_lower``), and a lazy proxy only becomes text
# when something finally stringifies it — here, that would otherwise be
# ``Response``'s JSON encoder, under whichever language the request that
# triggered it happened to be in. Building the document and forcing those
# survivors to plain strings in the same ``override(None)`` block, the way
# ``contrib.openapi.render_schema`` does for the exported copy, is what keeps
# a German request from serving a German title here too.
_get_openapi_schema = NinjaAPI.get_openapi_schema


def _get_openapi_schema_in_source_language(self, *args, **kwargs):
    with translation.override(None):
        schema = _get_openapi_schema(self, *args, **kwargs)
        return json.loads(json.dumps(schema, cls=DjangoJSONEncoder))


api.get_openapi_schema = _get_openapi_schema_in_source_language.__get__(api, NinjaAPI)
