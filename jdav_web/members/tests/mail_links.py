from django.core import mail
from django.test import override_settings
from django.test import TestCase
from django.utils import timezone
from mailer.models import EmailAddress
from members.models import DIVERSE
from members.models import Freizeit
from members.models import GEMEINSCHAFTS_TOUR
from members.models import Group
from members.models import InvitationToGroup
from members.models import MemberWaitingList
from members.models import MUSKELKRAFT_ANREISE

from .utils import BasicMemberTestCase


class AdministrationLinksInMailTestCase(BasicMemberTestCase):
    """The mails to youth leaders link to the object's page in the
    administration of the frontend."""

    def setUp(self):
        super().setUp()
        self.alp.leiters.add(self.fritz)
        self.ex = Freizeit.objects.create(
            name="Wild trip",
            kilometers_traveled=120,
            tour_type=GEMEINSCHAFTS_TOUR,
            tour_approach=MUSKELKRAFT_ANREISE,
            difficulty=1,
            date=timezone.localtime(),
            end=timezone.localtime(),
        )
        self.ex.jugendleiter.add(self.fritz)
        mail.outbox = []

    def _bodies(self):
        return "\n".join(m.body for m in mail.outbox)

    @override_settings(FRONTEND_BASE_URL="https://neu.example.org/")
    def test_new_registration_links_to_the_spa(self):
        self.peter.group.add(self.alp)
        with self.captureOnCommitCallbacks(execute=True):
            self.peter.notify_jugendleiters_about_confirmed_mail()
        self.assertIn(
            "https://neu.example.org/kompass/registrations/{}\n".format(self.peter.pk),
            self._bodies(),
        )
        self.assertNotIn("memberunconfirmedproxy", self._bodies())

    @override_settings(FRONTEND_BASE_URL="https://neu.example.org")
    def test_participant_list_links_to_the_spa(self):
        self.ex.notify_leaders_crisis_intervention_list()
        self.assertIn(
            "https://neu.example.org/kompass/excursions/{} ".format(self.ex.pk),
            self._bodies(),
        )
        self.assertNotIn("members/freizeit", self._bodies())


class InvitationMailLinksTestCase(TestCase):
    """The links in the invitation mail lead to the flows that answer it."""

    @classmethod
    def setUpTestData(cls):
        cls.group = Group.objects.create(name="Test Group")
        cls.group.contact_email = EmailAddress.objects.create(name="testmail")
        cls.group.save()
        cls.waiter = MemberWaitingList.objects.create(
            prename="Waiter",
            lastname="User",
            birth_date=timezone.now().date(),
            email="waiter@example.com",
            gender=DIVERSE,
        )

    def invite(self):
        self.waiter.invite_to_group(self.group)
        invitation = InvitationToGroup.objects.get(waiter=self.waiter)
        return invitation, mail.outbox[-1].body

    @override_settings(FRONTEND_BASE_URL="https://kompass.example.org")
    def test_links_point_at_the_spa_flows(self):
        invitation, body = self.invite()
        for path in ("einladung/annehmen", "einladung/ablehnen", "anmeldung"):
            self.assertIn(
                "https://kompass.example.org/{}?key={}".format(path, invitation.key), body
            )
