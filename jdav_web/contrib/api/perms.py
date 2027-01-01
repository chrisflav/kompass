"""Authorization helpers for the REST API.

They ask the access app (:mod:`access.policy`) by capability name
(``"members.edit"``): with an object, whether the caller's grants reach it;
without one, whether the caller holds the capability at its widest scope
(``all``), which is what a global codename meant. A refusal is a
``PermissionDenied`` naming the capability. See
``contrib.permissions.scope_queryset`` for the list counterpart.
"""

from access.policy import grants_of
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404
from django.utils.translation import gettext_lazy as _


class Forbidden(PermissionDenied):
    """A 403 whose message is written for the user and may be shown to them.

    ``authorize`` raises a plain ``PermissionDenied`` carrying a permission
    codename — an internal detail the client must not print. A refusal that
    explains a rule ("a sent message can no longer be edited") is the opposite:
    it is the only thing that makes the 403 actionable. The two are told apart
    by type rather than by guessing at the string.

    ``code`` names the refusal for a client that has to act on it rather than
    just show it; it is sent along as the answer's ``code``.
    """

    def __init__(self, message="", code=None):
        super().__init__(message)
        self.code = code


def set_scalar_fields(instance, data, fields):
    """Assign the ``fields`` present in ``data`` onto ``instance`` for a PATCH.

    Returns the list of field names that were actually present in ``data`` — the
    changed set to hand to :func:`partial_clean`.

    ``None`` is coerced to ``""`` for a non-nullable string field. Such a field
    (``blank=True, null=False`` — e.g. ``Member.iban``) accepts ``None`` in
    Python and even passes ``full_clean`` (``clean_fields`` skips blank fields
    whose value is empty, and ``None`` counts as empty), yet writing ``NULL`` to
    its NOT NULL column raises an ``IntegrityError`` at ``save()``. Coercing here
    keeps these fields robust to an explicit ``null`` from the client.
    """
    field_map = {f.name: f for f in instance._meta.concrete_fields}
    changed = []
    for name in fields:
        if name not in data:
            continue
        value = data[name]
        field = field_map.get(name)
        if value is None and field is not None and not field.null and field.empty_strings_allowed:
            value = ""
        setattr(instance, name, value)
        changed.append(name)
    return changed


def partial_clean(instance, changed_fields):
    """``full_clean`` an instance validating ONLY the fields being changed.

    PATCH updates a subset of fields, but ``full_clean()`` validates every
    field — so an unchanged, still-empty required field on an existing record
    would spuriously fail. This excludes every concrete field not in
    ``changed_fields`` (M2M relations must be excluded anyway — they are set
    after ``save()``), so validation (choices, IBAN, FK existence, lengths)
    runs on exactly the fields the request touched.
    """
    changed = set(changed_fields)
    exclude = [f.name for f in instance._meta.concrete_fields if f.name not in changed]
    instance.full_clean(exclude=exclude)


def allows(request, capability, obj=None):
    """Whether the caller may ``capability`` on ``obj``, or without one at its
    widest scope (:meth:`access.policy.Grants.can_all`)."""
    grants = grants_of(request.user)
    return grants.can_all(capability) if obj is None else grants.can(capability, obj)


def authorize(request, capability, obj=None):
    """Raise :class:`PermissionDenied` unless :func:`allows`."""
    if not allows(request, capability, obj):
        raise PermissionDenied(capability)


def requires(capability):
    """A guard admitting the holders of ``capability`` at its widest scope, whatever the object."""

    def guard(request, *objects):
        authorize(request, capability)

    return guard


def requires_on(capability, attr=None):
    """A guard admitting the holders of ``capability`` on its object, or on the object's ``attr``."""

    def guard(request, obj):
        authorize(request, capability, getattr(obj, attr) if attr else obj)

    return guard


def authorize_any(request, *capabilities):
    """Raise :class:`PermissionDenied` unless the user holds one of ``capabilities``
    at its widest scope: a page that either lists or edits something."""
    if not any(allows(request, capability) for capability in capabilities):
        raise PermissionDenied(capabilities[0])


def get_authorized(request, source, pk, check):
    """Fetch object ``pk`` of ``source`` (a model or a queryset) once ``check`` allows it, or 403/404.

    ``check`` is a capability, authorized on the object, or a guard,
    called as ``check(request, obj)``. A queryset lets a detail endpoint load
    the relations its schema resolves in bulk.
    """
    obj = get_object_or_404(source, pk=pk)
    if callable(check):
        check(request, obj)
    else:
        authorize(request, check, obj)
    return obj


def save_payload(instance, data, fks=(), m2m=None):
    """Write a create or PATCH payload ``data`` onto ``instance``, validate it and save.

    ``fks`` names the foreign keys the payload sets by ``<name>_id`` and ``m2m``
    maps payload keys to the many-to-many accessors set after ``save()``; every
    other key is a scalar field (see :func:`set_scalar_fields`). Only the fields
    the payload touches are validated (:func:`partial_clean`), so an unrelated
    ``default="" blank=False`` field cannot fail. A new instance is re-read after
    saving, so callable defaults reach the response in their stored form (a
    ``DateField`` defaulting to ``datetime.today`` holds a ``datetime`` until then).
    """
    m2m = m2m or {}
    relations = {f"{name}_id" for name in fks} | set(m2m)
    changed = set_scalar_fields(instance, data, [key for key in data if key not in relations])
    for name in fks:
        if f"{name}_id" in data:
            setattr(instance, f"{name}_id", data[f"{name}_id"])
            changed.append(name)
    partial_clean(instance, changed)
    adding = instance._state.adding
    instance.save()
    if adding:
        instance.refresh_from_db()
    return set_relations(instance, data, m2m)


def set_relations(instance, data, m2m):
    """Set each many-to-many accessor of ``m2m`` whose payload key ``data`` carries."""
    for key, accessor in m2m.items():
        if data.get(key) is not None:
            getattr(instance, accessor).set(data[key])
    return instance


def get_member(request):
    """Return the ``Member`` linked to the authenticated user, or 403.

    The entire object-permission model is expressed in terms of a member, so
    member-scoped endpoints must reject users without one.
    """
    member = getattr(request.user, "member", None)
    if member is None:
        raise Forbidden(_("No member is linked to this account."))
    return member
