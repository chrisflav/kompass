"""Rendering the REST API's OpenAPI document."""

import json

from django.core.serializers.json import DjangoJSONEncoder
from django.utils import translation


def render_schema():
    """Return the OpenAPI document as JSON text, in the source language.

    Every field's ``verbose_name`` and ``help_text`` reaches the schema as a
    title or description, and those are lazy translations. Left to the ambient
    locale they make the export irreproducible: compiled ``.mo`` files are
    gitignored and built at container start, so the same code exported from a
    fresh checkout and from a running container disagrees on hundreds of
    strings, none of them an intended change.

    Pinning to the source language removes the dependency instead of guarding
    it, and English is the right language for this artifact anyway — a
    machine-readable contract read by developers and fed to a type generator,
    not a page shown to a member.

    Titles are already source-language text (see ``freeze_field_titles``),
    but descriptions and the titles django-ninja leaves lazy are proxies that
    only become text when the encoder touches them; dumping outside the
    override would resolve those under whatever language happened to be
    active.
    """
    with translation.override(None):
        from jdav_web.api import api

        return json.dumps(
            api.get_openapi_schema(), cls=DjangoJSONEncoder, ensure_ascii=False, indent=2
        )


def freeze_field_titles():
    """Make django-ninja derive model field titles in the source language.

    A ``ModelSchema`` turns each field's ``verbose_name`` into a title at
    class-definition time, through ``ninja.orm.fields.title_if_lower``: a
    lowercase name is title-cased into a plain string, anything else is kept
    as is. The lowercase check resolves a lazy ``verbose_name`` in whatever
    language is active at that moment, so the outcome depends on which module
    happened to import the schema first. Under German, ``_("name")`` reads
    "Name", is not lowercase and stays a lazy proxy, which an English export
    later renders as an untitled ``name``; under the source language the same
    field becomes the plain string "Name". Guarding the import site cannot fix
    this, since any earlier import of a schema module (a test module, a
    management command) defines the class first.

    Resolving the ``verbose_name`` in the source language before the check
    makes every such title the same plain string however the class came to be
    defined. Must run before the first ``ModelSchema`` is defined, hence from
    ``ContribConfig.ready``.
    """
    from ninja.orm import fields

    title_if_lower = fields.title_if_lower

    def title_in_source_language(s):
        with translation.override(None):
            return title_if_lower(str(s))

    fields.title_if_lower = title_in_source_language
