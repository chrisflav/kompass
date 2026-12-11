"""Roles, capabilities and scopes: the permission model that replaces Django's
codenames, the member ACLs and the django-rules predicates.

Phase 1 of the redesign (``docs/source/development_manual/access.rst``): the
models, the capability registry, the scope adapters, the evaluator
(:mod:`access.policy`) and the old model's evaluator (:mod:`access.legacy`).
Nothing calls any of it yet; every access decision is still today's.
"""
