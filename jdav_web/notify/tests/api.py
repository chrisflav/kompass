from contextlib import contextmanager
from unittest import mock

from contrib.testing import ApiTestMixin
from contrib.testing import grant_permissions
from django.conf import settings
from django.core import mail
from django.db import connection
from django.db import transaction
from django.test import override_settings
from django.test import TestCase
from finance.models import Statement
from members.models import Freizeit
from members.models import Group
from members.models.excursion import GEMEINSCHAFTS_TOUR
from notify.models import NotificationRule

from .configurable_triggers import excursion
from .utils import member


@override_settings(FRONTEND_BASE_URL="https://kompass.example")
class TriggerApiTestCase(ApiTestMixin, TestCase):
    """``excursion.created`` and ``statement.submitted`` sent through the API (N4).

    A request is not atomic, so outside of a test a callback registered with
    ``on_commit`` runs at once unless the view opened a transaction itself.
    ``commits`` reproduces that inside the test's transaction: a callback
    registered at the test's own depth runs at once, one registered deeper
    waits until the end of the block, as with ``captureOnCommitCallbacks``.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.creator = member("Carl", "carl@example.com", account=True)
        cls.creator.user = grant_permissions(cls.creator.user, "members.add_global_freizeit")
        # Each sees the new excursion only as one of its leaders.
        cls.leader = member("Lea", "lea@example.com", account=True)
        cls.leader.group.add(Group.objects.get(name=settings.YOUTH_LEADER_GROUP))
        cls.group_leader = member("Gero", "gero@example.com", account=True)
        cls.group = Group.objects.create(name="Gipfelstürmer")
        cls.group.leiters.add(cls.group_leader)
        cls.nobody = member("Nora", "nora@example.com", account=True)
        cls.board = Group.objects.create(name="Vorstand")
        for m in (cls.leader, cls.group_leader, cls.nobody):
            m.group.add(cls.board)
        for m in (cls.creator, cls.leader, cls.group_leader, cls.nobody):
            m.user.is_staff = True
            m.user.save()

    def recipients(self):
        return sorted(m.to[0] for m in mail.outbox)

    @contextmanager
    def commits(self):
        depth = len(connection.atomic_blocks)
        on_commit = transaction.on_commit

        def autocommit(func, *args, **kwargs):
            if len(connection.atomic_blocks) == depth:
                return func()
            return on_commit(func, *args, **kwargs)

        with (
            mock.patch.object(transaction, "on_commit", autocommit),
            self.captureOnCommitCallbacks(execute=True),
        ):
            yield

    def test_excursion_created(self):
        rule = NotificationRule.objects.create(trigger="excursion.created")
        rule.to_groups.add(self.board)
        with self.commits():
            response = self.client.post(
                "/api/members/excursions",
                data={
                    "name": "Klettersteig",
                    "difficulty": 1,
                    "tour_type": GEMEINSCHAFTS_TOUR,
                    "jugendleiter_ids": [self.leader.pk],
                    "group_ids": [self.group.pk],
                },
                content_type="application/json",
                **self.auth(self.creator.user),
            )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(self.recipients(), ["gero@example.com", "lea@example.com"])
        new = Freizeit.objects.get(name="Klettersteig")
        self.assertIn(f"https://kompass.example/kompass/excursions/{new.pk}", mail.outbox[0].body)

    def test_excursion_not_created(self):
        """A refused excursion leaves no row behind and notifies nobody."""
        rule = NotificationRule.objects.create(trigger="excursion.created")
        rule.to_groups.add(self.board)
        with (
            self.commits(),
            mock.patch.object(Freizeit, "add_members", side_effect=RuntimeError),
            self.assertRaises(RuntimeError),
        ):
            self.client.post(
                "/api/members/excursions",
                data={
                    "name": "Klettersteig",
                    "difficulty": 1,
                    "tour_type": GEMEINSCHAFTS_TOUR,
                    "participant_ids": [self.nobody.pk],
                },
                content_type="application/json",
                **self.auth(self.creator.user),
            )
        self.assertFalse(Freizeit.objects.filter(name="Klettersteig").exists())
        self.assertEqual(mail.outbox, [])

    def test_statement_submitted(self):
        rule = NotificationRule.objects.create(
            trigger="statement.submitted", dynamic=["leaders_of_object"]
        )
        rule.to_groups.add(self.board)
        tour = excursion()
        tour.jugendleiter.add(self.leader)
        statement = Statement.objects.create(
            short_description="Hütte", excursion=tour, created_by=self.leader
        )
        with self.commits():
            response = self.client.post(
                f"/api/finance/statements/{statement.pk}/submit",
                **self.auth(self.leader.user),
            )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.recipients(), ["lea@example.com"])
        self.assertEqual(mail.outbox[0].subject, "Abrechnung eingereicht: Ausfahrt Hüttentour")
