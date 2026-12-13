"""The start page's excursion filters: ``mine`` and ``upcoming`` on ``GET /api/members/excursions``.

Both only narrow what the user may list anyway (``scope_queryset``).
"""

import datetime
from unittest.mock import patch

from contrib.testing import ApiTestMixin
from contrib.testing import grant_permissions
from contrib.testing import make_member_user
from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from members.models import Freizeit
from members.models import GEMEINSCHAFTS_TOUR
from members.models import Group
from members.models import NewMemberOnList

URL = "/api/members/excursions"


def excursion(name, days, length=1, leaders=(), groups=()):
    """An excursion starting ``days`` from now and lasting ``length`` days."""
    start = timezone.now() + datetime.timedelta(days=days)
    created = Freizeit.objects.create(
        name=name,
        tour_type=GEMEINSCHAFTS_TOUR,
        kilometers_traveled=10,
        difficulty=1,
        date=start,
        end=start + datetime.timedelta(days=length),
    )
    created.jugendleiter.set(leaders)
    created.groups.set(groups)
    return created


class ExcursionStartpageFilterTestCase(ApiTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.leader_user, cls.leader = make_member_user("leader")
        cls.other_user, cls.other = make_member_user("other")
        cls.office_user, cls.office = make_member_user("office")
        cls.office_user = grant_permissions(
            cls.office_user, "list_global_freizeit", "view_global_freizeit", app_label="members"
        )
        cls.group = Group.objects.create(name="Gämsen")
        cls.group.leiters.add(cls.leader)

        cls.led_next = excursion("Ostertour", 10, leaders=[cls.leader])
        cls.led_soon = excursion("Frankenjura", 3, leaders=[cls.leader, cls.other])
        cls.led_past = excursion("Herbst", -30, leaders=[cls.leader])
        # Runs today: started yesterday, ends tomorrow.
        cls.led_running = excursion("Läuft", -1, length=2, leaders=[cls.leader])
        # The leader's group goes, but someone else leads it.
        cls.group_only = excursion("Gruppenfahrt", 5, leaders=[cls.other], groups=[cls.group])
        cls.foreign = excursion("Fremd", 4, leaders=[cls.other])

    def ids(self, user, **params):
        r = self.client.get(URL, params, **self.auth(user))
        self.assertEqual(r.status_code, 200)
        return [e["id"] for e in r.json()]

    def test_mine_is_only_where_the_user_is_a_youth_leader(self):
        mine = self.ids(self.leader_user, mine="true")
        self.assertEqual(
            set(mine),
            {self.led_next.pk, self.led_soon.pk, self.led_past.pk, self.led_running.pk},
        )
        # The led group's excursion is listed without the filter, not with it.
        self.assertIn(self.group_only.pk, self.ids(self.leader_user))
        self.assertNotIn(self.group_only.pk, mine)

    def test_upcoming_is_soonest_first_and_keeps_running_excursions(self):
        self.assertEqual(
            self.ids(self.leader_user, mine="true", upcoming="true"),
            [self.led_running.pk, self.led_soon.pk, self.led_next.pk],
        )

    def test_upcoming_counts_the_start_when_the_end_was_left_before_it(self):
        # ``end`` defaults to the creation time, so a planned excursion may end "before" it starts.
        planned = excursion("Geplant", 20, leaders=[self.leader])
        Freizeit.objects.filter(pk=planned.pk).update(
            end=timezone.now() - datetime.timedelta(days=1)
        )
        self.assertIn(planned.pk, self.ids(self.leader_user, mine="true", upcoming="true"))

    def test_mine_narrows_a_global_list_to_the_users_own(self):
        self.excursion_lead = excursion("Büro", 2, leaders=[self.office])
        self.assertEqual(len(self.ids(self.office_user)), 7)
        self.assertEqual(self.ids(self.office_user, mine="true"), [self.excursion_lead.pk])

    def test_the_filters_never_add_to_what_the_user_may_list(self):
        for user in (self.leader_user, self.other_user, self.office_user):
            listed = set(self.ids(user))
            for params in (
                {"mine": "true"},
                {"upcoming": "true"},
                {"mine": "true", "upcoming": "true"},
            ):
                with self.subTest(user=user.username, params=params):
                    self.assertLessEqual(set(self.ids(user, **params)), listed)

    def test_mine_applies_on_top_of_the_scope(self):
        # Were the scope to leave nothing, ``mine`` must not bring the user's excursions back.
        with patch("members.api.router.scope_queryset", return_value=Freizeit.objects.none()):
            self.assertEqual(self.ids(self.leader_user, mine="true", upcoming="true"), [])

    def test_mine_without_a_member_is_empty(self):
        superuser = User.objects.create_superuser("root", password="secret")
        self.assertEqual(len(self.ids(superuser)), 6)
        self.assertEqual(self.ids(superuser, mine="true"), [])

    def test_the_brief_counts_participants_without_the_leaders(self):
        NewMemberOnList.objects.create(member=self.other, memberlist=self.led_soon)
        NewMemberOnList.objects.create(member=self.office, memberlist=self.led_soon)
        r = self.client.get(URL, {"mine": "true"}, **self.auth(self.leader_user))
        counts = {e["id"]: e["participant_count"] for e in r.json()}
        # ``other`` leads it too, so only ``office`` is a participant.
        self.assertEqual(counts[self.led_soon.pk], 1)
        self.assertEqual(counts[self.led_next.pk], 0)
