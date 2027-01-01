"""One-line resolvers for the API's response schemas.

django-ninja already reads a field off the object by its own name, calls it if
it is a method, lists it if it is a manager and answers a file with its url (see
``ninja.schema.DjangoGetter``, which also converts what a resolver returns the
same way), so a field of the same name needs no resolver at all. These cover the
fields that do, as class attributes::

    class TrainingOut(ModelSchema):
        category: str
        activity_ids: list[int] = []

        resolve_category = attr("category.name")
        resolve_activity_ids = ids("activity")
"""

from access.policy import can_all
from django.db.models import Manager
from ninja import Schema
from pydantic import create_model

from .flags import flags
from .flags import request_of


def attr(path):
    """The value at the dotted ``path``, or ``None`` past a missing link.

    A method on the way is called, so ``"get_skills"`` is the skills.
    """
    names = path.split(".")

    def resolve(obj):
        for name in names:
            if obj is None:
                return None
            obj = getattr(obj, name)
            if callable(obj) and not isinstance(obj, Manager):
                obj = obj()
        return obj

    return staticmethod(resolve)


def text(path):
    """The value at ``path`` as a string, ``""`` for none (a lazy translation, an
    object's ``str``)."""
    get = attr(path).__func__
    return staticmethod(lambda obj: str(get(obj) or ""))


def optional_text(path):
    """The value at ``path`` as a string, or ``None``."""
    get = attr(path).__func__
    return staticmethod(lambda obj: None if (value := get(obj)) is None else str(value))


def display(field):
    """The label of the choice field ``field``."""
    return staticmethod(lambda obj: str(getattr(obj, f"get_{field}_display")()))


def ids(accessor):
    """The primary keys of the related objects behind ``accessor``."""
    return staticmethod(lambda obj: [related.pk for related in getattr(obj, accessor).all()])


def names(accessor):
    """The ``name`` of each related object behind ``accessor``."""
    return staticmethod(lambda obj: [related.name for related in getattr(obj, accessor).all()])


def may_view_field(context, perm) -> bool:
    """Whether the requesting user may see a field the admin hid without the capability ``perm``.

    ``context`` is what django-ninja hands a resolver that asks for it: the
    response's validation context, carrying the request. Serialising without
    one (no request, no user) shows nothing.
    """
    request = request_of(context)
    return request is not None and can_all(request.user, perm)


def gated(perm, path):
    """The value at ``path`` for a caller holding ``perm``, else ``None``.

    The admin's ``field_view_permissions``: without the permission the field
    was left out of the form.
    """
    get = attr(path).__func__

    def resolve(obj, context):
        return get(obj) if may_view_field(context, perm) else None

    return staticmethod(resolve)


def flags_of(compute, schema):
    """The ``permissions`` flags: ``compute(request, obj)`` as a ``schema``."""

    def resolve(obj, context):
        return flags(context, compute, obj, schema)

    return staticmethod(resolve)


def patch_of(schema, name, doc=None):
    """The PATCH payload of the create payload ``schema``: the same fields, each optional.

    A field left out of a PATCH is left alone, so each defaults to ``None``.
    """
    fields = {field: (info.annotation | None, None) for field, info in schema.model_fields.items()}
    return create_model(name, __base__=Schema, __doc__=doc, __module__=schema.__module__, **fields)
