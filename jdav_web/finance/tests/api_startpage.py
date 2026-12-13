"""The start page's statement filters: ``mine`` and ``status`` on ``GET /api/finance/statements``.

Both only narrow what the user may list anyway (``scope_queryset``).
"""

from unittest.mock import patch

from contrib.testing import ApiTestMixin
from contrib.testing import grant_permissions
from contrib.testing import make_member_user
from django.contrib.auth.models import User
from django.test import TestCase
from finance.models import Statement
from members.models import Freizeit
from members.models import GEMEINSCHAFTS_TOUR
from members.models import Group

URL = "/api/finance/statements"


class StatementStartpageFilterTestCase(ApiTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.leader_user, cls.leader = make_member_user("leader")
        cls.other_user, cls.other = make_member_user("other")
        cls.finance_user, cls.finance = make_member_user("finance")
        cls.finance_user = grant_permissions(
            cls.finance_user, "list_global_statement", "view_global_statement", app_label="finance"
        )
        group = Group.objects.create(name="Gämsen")
        group.leiters.add(cls.leader)

        def excursion(name, leaders, groups=()):
            created = Freizeit.objects.create(
                name=name, tour_type=GEMEINSCHAFTS_TOUR, kilometers_traveled=10, difficulty=1
            )
            created.jugendleiter.set(leaders)
            created.groups.set(groups)
            return created

        def statement(name, created_by, excursion=None, status=Statement.UNSUBMITTED):
            return Statement.objects.create(
                short_description=name, created_by=created_by, excursion=excursion, status=status
            )

        cls.created = statement("Hallenmiete", cls.leader)
        cls.led = statement(
            "Frankenjura", cls.other, excursion("Frankenjura", [cls.leader, cls.other])
        )
        cls.submitted = statement("Februar", cls.leader, status=Statement.SUBMITTED)
        cls.confirmed = statement("Januar", cls.leader, status=Statement.CONFIRMED)
        # Excursion of a group the leader leads, but led by someone else.
        cls.group_only = statement(
            "Gruppenfahrt", cls.other, excursion("Gruppenfahrt", [cls.other], [group])
        )
        cls.foreign = statement("Fremd", cls.other)

    def ids(self, user, **params):
        r = self.client.get(URL, params, **self.auth(user))
        self.assertEqual(r.status_code, 200)
        return {s["id"] for s in r.json()}

    def test_mine_is_created_by_the_user_or_for_an_excursion_they_lead(self):
        self.assertEqual(
            self.ids(self.leader_user, mine="true"),
            {self.created.pk, self.led.pk, self.submitted.pk, self.confirmed.pk},
        )

    def test_status_narrows_to_one_status(self):
        self.assertEqual(
            self.ids(self.leader_user, mine="true", status=Statement.UNSUBMITTED),
            {self.created.pk, self.led.pk},
        )
        self.assertEqual(
            self.ids(self.leader_user, mine="true", status=Statement.SUBMITTED),
            {self.submitted.pk},
        )

    def test_mine_narrows_a_global_list_to_the_users_own(self):
        self.assertEqual(len(self.ids(self.finance_user)), 6)
        self.assertEqual(self.ids(self.finance_user, mine="true"), set())
        self.assertEqual(
            self.ids(self.finance_user, status=Statement.SUBMITTED), {self.submitted.pk}
        )

    def test_the_filters_never_add_to_what_the_user_may_list(self):
        for user in (self.leader_user, self.other_user, self.finance_user):
            listed = self.ids(user)
            for params in (
                {"mine": "true"},
                {"status": Statement.UNSUBMITTED},
                {"mine": "true", "status": Statement.SUBMITTED},
            ):
                with self.subTest(user=user.username, params=params):
                    self.assertLessEqual(self.ids(user, **params), listed)

    def test_mine_applies_on_top_of_the_scope(self):
        # Were the scope to leave nothing, ``mine`` must not bring the user's statements back.
        with patch("finance.api.router.scope_queryset", return_value=Statement.objects.none()):
            self.assertEqual(self.ids(self.leader_user, mine="true"), set())

    def test_mine_without_a_member_is_empty(self):
        superuser = User.objects.create_superuser("root", password="secret")
        self.assertEqual(len(self.ids(superuser)), 6)
        self.assertEqual(self.ids(superuser, mine="true"), set())

    def test_an_unknown_status_is_refused(self):
        r = self.client.get(URL, {"status": "offen"}, **self.auth(self.leader_user))
        self.assertEqual(r.status_code, 422)
