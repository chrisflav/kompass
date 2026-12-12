"""The public website's API: paged section listings, and the cache in front of it.

``/api/startpage/public/`` answers everyone alike, which is what makes a cache
of it safe at all; ``PublicResponsesAreAnonymousTestCase`` is the proof, with
the cache off, so it compares what the views themselves return.
"""

import datetime

from contrib.testing import ApiTestMixin
from contrib.testing import jpeg_upload
from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import override_settings
from django.test import TestCase
from members.models import DIVERSE
from members.models import Group
from members.models import Member
from startpage import public_cache
from startpage.models import FAQ
from startpage.models import Image
from startpage.models import MemberOnPost
from startpage.models import Post
from startpage.models import Section

AKTUELLES = "/api/startpage/public/aktuelles"

#: Every GET route of the public API, with the fixtures below behind each.
PUBLIC_GETS = [
    "/api/startpage/public/site",
    "/api/startpage/public/navigation",
    "/api/startpage/public/index",
    AKTUELLES,
    "/api/startpage/public/berichte",
    "/api/startpage/public/faqs",
    "/api/startpage/public/groups",
    "/api/startpage/public/groups/Gemsen",
    "/api/startpage/public/timetable",
    "/api/startpage/public/sections",
    "/api/startpage/public/sections/{}".format(settings.ROOT_SECTION),
    "/api/startpage/public/sections/{}/posts/tour".format(settings.RECENT_SECTION),
]

#: Its own local-memory cache: memcached is shared by the parallel workers of a
#: run, and each has a database of its own.
LOCAL_CACHE = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "startpage-public-cache-tests",
    }
}


def make_member(prename, **kwargs):
    return Member.objects.create(
        prename=prename,
        lastname="Test",
        birth_date=datetime.date(2000, 1, 1),
        email=settings.TEST_MAIL,
        gender=DIVERSE,
        **kwargs,
    )


def make_site(cls):
    """A public site with something on every route, people and images included."""
    cls.recent = Section.objects.create(title="Aktuelles", urlname=settings.RECENT_SECTION)
    cls.reports = Section.objects.create(title="Berichte", urlname=settings.REPORTS_SECTION)
    Section.objects.create(title="Verein", urlname=settings.ROOT_SECTION, website_text="Wir.")
    cls.group = Group.objects.create(name="Gemsen", year_from=2010, year_to=2014, show_website=True)
    cls.leader = make_member("Lea")
    cls.group.leiters.add(cls.leader)
    cls.leader.group.add(cls.group)
    cls.post = Post.objects.create(
        title="Tour", urlname="tour", section=cls.recent, date=datetime.date(2026, 3, 1)
    )
    cls.post.groups.add(cls.group)
    Image.objects.create(post=cls.post, f=jpeg_upload())
    people = MemberOnPost.objects.create(post=cls.post, tag="Leitung")
    people.members.add(cls.leader)
    Post.objects.create(title="Bericht", urlname="bericht", section=cls.reports)
    FAQ.objects.create(question="Wann?", answer="Montags.")


class SectionPostsPagingTestCase(TestCase):
    """Aktuelles and Berichte list a page of posts, newest first, not the whole archive."""

    @classmethod
    def setUpTestData(cls):
        section = Section.objects.create(title="Aktuelles", urlname=settings.RECENT_SECTION)
        start = datetime.date(2025, 1, 1)
        cls.posts = [
            Post.objects.create(
                title="Post {}".format(n),
                urlname="post-{}".format(n),
                section=section,
                date=start + datetime.timedelta(days=n),
            )
            for n in range(30)
        ]

    def ids(self, body):
        return [post["id"] for post in body["posts"]]

    def test_the_first_page_is_the_newest(self):
        body = self.client.get(AKTUELLES).json()
        self.assertEqual(body["total"], 30)
        newest = [post.pk for post in reversed(self.posts)]
        self.assertEqual(self.ids(body), newest[:24])

    def test_the_next_page_follows_on(self):
        body = self.client.get(AKTUELLES, {"offset": 24, "limit": 24}).json()
        self.assertEqual(self.ids(body), [post.pk for post in reversed(self.posts[:6])])
        self.assertEqual(body["total"], 30)

    def test_the_page_size_is_bounded(self):
        for query in ({"limit": 101}, {"limit": 0}, {"offset": -1}):
            with self.subTest(query=query):
                self.assertEqual(self.client.get(AKTUELLES, query).status_code, 422)
        self.assertEqual(len(self.client.get(AKTUELLES, {"limit": 100}).json()["posts"]), 30)


class PublicResponsesAreAnonymousTestCase(ApiTestMixin, TestCase):
    """A signed-in visitor gets byte for byte what an anonymous one gets."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        make_site(cls)
        cls.user = User.objects.create_superuser("chef", password="secret")
        make_member("Chef", user=cls.user)

    def test_every_public_route_answers_everyone_alike(self):
        for url in PUBLIC_GETS:
            with self.subTest(url=url):
                anonymous = self.client.get(url)
                self.assertEqual(anonymous.status_code, 200, anonymous.content)
                bearer = self.client.get(url, **self.auth(self.user))
                self.client.force_login(self.user)
                session = self.client.get(url)
                self.client.logout()
                self.assertEqual(bearer.status_code, 200)
                self.assertEqual(session.status_code, 200)
                self.assertEqual(bearer.content, anonymous.content)
                self.assertEqual(session.content, anonymous.content)


@override_settings(PUBLIC_API_CACHE_SECONDS=60, CACHES=LOCAL_CACHE)
class PublicCacheTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        make_site(cls)

    def setUp(self):
        cache.clear()

    def test_a_repeat_is_answered_from_the_cache(self):
        first = self.client.get(AKTUELLES)
        self.assertEqual(first["Cache-Control"], "public, max-age=60")
        with self.assertNumQueries(0):
            second = self.client.get(AKTUELLES)
        self.assertEqual(second.content, first.content)
        self.assertEqual(second["Cache-Control"], "public, max-age=60")

    def test_each_query_string_is_kept_apart(self):
        self.client.get(AKTUELLES)
        paged = self.client.get(AKTUELLES, {"limit": 1, "offset": 1})
        self.assertEqual(paged.json()["posts"], [])

    def test_a_new_post_shows_at_once(self):
        self.client.get(AKTUELLES)
        Post.objects.create(title="Neu", urlname="neu", section=self.recent)
        titles = [post["title"] for post in self.client.get(AKTUELLES).json()["posts"]]
        self.assertIn("Neu", titles)

    def test_a_changed_section_shows_at_once(self):
        self.client.get(AKTUELLES)
        self.recent.title = "Neues"
        self.recent.save()
        self.assertEqual(self.client.get(AKTUELLES).json()["section"]["title"], "Neues")

    def test_a_deleted_post_goes_at_once(self):
        url = PUBLIC_GETS[-1]
        self.assertEqual(self.client.get(url).status_code, 200)
        self.post.delete()
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_a_new_group_leader_shows_at_once(self):
        url = "/api/startpage/public/groups/Gemsen"
        self.client.get(url)
        self.group.leiters.add(make_member("Neo"))
        names = [person["name"] for person in self.client.get(url).json()["people"]]
        self.assertEqual(len(names), 2)

    def test_errors_are_not_kept(self):
        url = "/api/startpage/public/sections/neu"
        missing = self.client.get(url)
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing["Cache-Control"], "private, no-store")
        Section.objects.create(title="Neu", urlname="neu")
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_the_rest_of_the_api_stays_private(self):
        response = self.client.get("/api/ping")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "private, no-store")

    def test_an_evicted_version_starts_afresh(self):
        self.client.get(AKTUELLES)
        cache.delete(public_cache.VERSION_KEY)
        # The section, the count, the page and its images: from the database.
        with self.assertNumQueries(4):
            self.client.get(AKTUELLES)
        self.assertIsNotNone(cache.get(public_cache.VERSION_KEY))


class PublicCacheOffTestCase(TestCase):
    """``public_cache_seconds = 0`` (as in the test run): every request reaches the view."""

    def test_nothing_is_kept(self):
        Section.objects.create(title="Aktuelles", urlname=settings.RECENT_SECTION)
        self.client.get(AKTUELLES)
        with self.assertNumQueries(3):
            response = self.client.get(AKTUELLES)
        self.assertEqual(response["Cache-Control"], "private, no-store")
