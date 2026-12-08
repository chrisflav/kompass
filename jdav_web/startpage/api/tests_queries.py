"""A public post's detail loads its credited people and groups in bulk."""

import datetime

from django.conf import settings
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from members.models import DIVERSE
from members.models import Group
from members.models import Member
from startpage.models import MemberOnPost
from startpage.models import Post
from startpage.models import Section


class PublicPostDetailQueryCountTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.counter = 0
        section = Section.objects.create(title="Aktuelles", urlname=settings.RECENT_SECTION)
        cls.post = Post.objects.create(
            title="Tour", urlname="tour", section=section, date=datetime.date(2026, 1, 1)
        )
        cls.url = "/api/startpage/public/sections/{}/posts/tour".format(settings.RECENT_SECTION)

    def make_member(self):
        self.counter += 1
        return Member.objects.create(
            prename="P{}".format(self.counter),
            lastname="Test",
            birth_date=datetime.date(2010, 1, 1),
            email="p{}@example.org".format(self.counter),
            gender=DIVERSE,
        )

    def make_rows(self, n):
        for _ in range(n):
            self.counter += 1
            group = Group.objects.create(name="Gruppe {}".format(self.counter))
            self.make_member().group.add(group)
            self.make_member().group.add(group)
            self.post.groups.add(group)
            entry = MemberOnPost.objects.create(post=self.post, tag="t")
            entry.members.add(self.make_member(), self.make_member())

    def get(self):
        with CaptureQueriesContext(connection) as ctx:
            r = self.client.get(self.url)
        self.assertEqual(r.status_code, 200, r.content)
        return len(ctx.captured_queries), r.json()

    def test_query_count_does_not_grow_with_people(self):
        self.make_rows(2)
        self.get()
        few, _ = self.get()
        self.make_rows(4)
        many, body = self.get()
        self.assertEqual(few, many)
        self.assertEqual(len(body["people"]), 12)
        self.assertEqual(len(body["people_on_post"]), 6)
        self.assertTrue(all(len(e["members"]) == 2 for e in body["people_on_post"]))
