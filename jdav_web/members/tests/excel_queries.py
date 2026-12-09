"""The group overview export reads groups, members and leaders in bulk."""

from io import BytesIO

import openpyxl
from contrib.testing import body
from contrib.testing import make_member_user
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from .api import grant
from .api_queries import QueryCountMixin

URL = "/api/members/documents/groups/overview"


class GroupOverviewQueryCountTestCase(QueryCountMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        user, _ = make_member_user("viewer")
        cls.user = grant(user, "view_group")

    def make_groups(self, n):
        for _ in range(n):
            group = self.make_group()
            group.show_website = True
            group.save()
            leader = self.make_member("yl")
            members = [leader, self.make_member(), self.make_member()]
            for member in members:
                member.group.add(group)
            group.leiters.add(leader, self.make_member("ext"))

    def export(self):
        headers = self.auth(self.user)
        with CaptureQueriesContext(connection) as ctx:
            r = self.client.post(URL, **headers)
        self.assertEqual(r.status_code, 200, body(r))
        sheet = openpyxl.load_workbook(BytesIO(r.getvalue())).active
        rows = [
            [cell.value for cell in row]
            for row in sheet.iter_rows(min_row=3, max_col=7)
            if row[0].value
        ]
        return len(ctx.captured_queries), rows

    def test_query_count_does_not_grow_with_groups(self):
        self.make_groups(3)
        self.export()
        few, _ = self.export()
        self.make_groups(6)
        many, rows = self.export()
        self.assertEqual(few, many)
        rows = [row for row in rows if row[0].startswith("Gruppe ")]
        self.assertEqual(len(rows), 9)
        for name, _wd, _times, _years, tn, yl, leaders in rows:
            with self.subTest(group=name):
                # Two members and one leader in the group, a second leader outside it.
                self.assertEqual((tn, yl), (2, 1))
                self.assertEqual(len(leaders.split(", ")), 2)
