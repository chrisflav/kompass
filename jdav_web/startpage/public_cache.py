"""A short server-side cache for the public website's API (``/api/startpage/public/``).

Those routes take ``auth=None`` and answer every visitor alike, whoever is
signed in: nothing in them is per-user. They are also what crawlers and every
visit of the public site ask for, so their responses are kept for
``PUBLIC_API_CACHE_SECONDS`` (``[startpage] public_cache_seconds``) and sent
with ``Cache-Control: public`` for as long.

Every key carries a version, and a change to what the public site shows — a
post, a section, a group, a member credited or leading a group — replaces the
version, so the next request misses. Nothing has to know which URLs a change
touched; the old entries are left to expire. What the public routes read only
in passing (a group's contact address, its registration passwords) is not
watched: a change there shows once the entries expire.
"""

import time

from django.conf import settings
from django.core.cache import cache
from django.db.models.signals import m2m_changed
from django.db.models.signals import post_delete
from django.db.models.signals import post_save

PREFIX = "/api/startpage/public/"
VERSION_KEY = "startpage:public:version"


def cacheable(request):
    """Whether ``request`` is one the public cache answers."""
    return (
        settings.PUBLIC_API_CACHE_SECONDS > 0
        and request.method == "GET"
        and request.path.startswith(PREFIX)
    )


def _key(request):
    version = cache.get(VERSION_KEY)
    if version is None:
        # Evicted or never set: a fresh value, never one an older entry carries.
        cache.add(VERSION_KEY, time.time_ns(), None)
        version = cache.get(VERSION_KEY)
    return f"startpage:public:{version}:{request.get_full_path()}"


def get(request):
    return cache.get(_key(request))


def store(request, response):
    if response.status_code == 200:
        cache.set(_key(request), response, settings.PUBLIC_API_CACHE_SECONDS)


def invalidate(**kwargs):
    """Start over: every entry stored so far carries the old version."""
    cache.set(VERSION_KEY, time.time_ns(), None)


def connect():
    """Invalidate on every change to what the public routes return."""
    from members.models import Group
    from members.models import Member

    from .models import FAQ
    from .models import Image
    from .models import MemberOnPost
    from .models import Post
    from .models import Section

    for model in (Section, Post, Image, MemberOnPost, FAQ, Group, Member):
        post_save.connect(invalidate, sender=model, dispatch_uid=f"public-cache-save-{model}")
        post_delete.connect(invalidate, sender=model, dispatch_uid=f"public-cache-delete-{model}")
    for through in (
        Post.groups.through,
        MemberOnPost.members.through,
        Member.group.through,
        Group.leiters.through,
    ):
        m2m_changed.connect(invalidate, sender=through, dispatch_uid=f"public-cache-m2m-{through}")
