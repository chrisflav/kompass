from django.core import mail
from django.test import override_settings
from django.utils import timezone
from members.models import Freizeit
from members.models import GEMEINSCHAFTS_TOUR
from members.models import MUSKELKRAFT_ANREISE

from .utils import BasicMemberTestCase


class AdministrationLinksInMailTestCase(BasicMemberTestCase):
    """The mails to youth leaders link to the object's page in the
    administration: the SPA once ``frontend_base_url`` is set, the admin
    before. ``reverse()`` drops the optional slash of the admin's
    ``^kompass/?`` pattern, so the admin links read ``/de/kompassmembers/…``;
    they resolve all the same, and the SPA redirects that form too."""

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
        self.peter.notify_jugendleiters_about_confirmed_mail()
        self.assertIn(
            "https://neu.example.org/kompass/registrations/{}\n".format(self.peter.pk),
            self._bodies(),
        )
        self.assertNotIn("memberunconfirmedproxy", self._bodies())

    @override_settings(FRONTEND_BASE_URL="")
    def test_new_registration_without_frontend_links_to_the_admin(self):
        self.peter.notify_jugendleiters_about_confirmed_mail()
        self.assertIn(
            "/de/kompassmembers/memberunconfirmedproxy/{}/change/".format(self.peter.pk),
            self._bodies(),
        )

    @override_settings(FRONTEND_BASE_URL="https://neu.example.org")
    def test_participant_list_links_to_the_spa(self):
        self.ex.notify_leaders_crisis_intervention_list()
        self.assertIn(
            "https://neu.example.org/kompass/excursions/{} ".format(self.ex.pk),
            self._bodies(),
        )
        self.assertNotIn("members/freizeit", self._bodies())

    @override_settings(FRONTEND_BASE_URL="")
    def test_participant_list_without_frontend_links_to_the_admin(self):
        self.ex.notify_leaders_crisis_intervention_list()
        self.assertIn(
            "/de/kompassmembers/freizeit/{}/change/".format(self.ex.pk),
            self._bodies(),
        )
