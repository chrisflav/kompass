from django.conf import settings
from django.contrib.admin.sites import AdminSite
from django.test import RequestFactory
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .admin import TerminAdmin
from .models import GRUPPE
from .models import KATEGORIE
from .models import TECHNIK
from .models import Termin


class BasicTerminTestCase(TestCase):
    TERMIN_NO = 10

    @classmethod
    def setUpTestData(cls):
        for i in range(BasicTerminTestCase.TERMIN_NO):
            Termin.objects.create(
                title="Foo {}".format(i),
                start_date=timezone.now().date(),
                end_date=timezone.now().date(),
                group=GRUPPE[0][0],
                email=settings.TEST_MAIL,
                category=KATEGORIE[0][0],
                technik=TECHNIK[0][0],
                max_participants=42,
                anforderung_hoehe=10,
            )


class TerminAdminTestCase(BasicTerminTestCase):
    def test_str(self):
        t = Termin.objects.all()[0]
        self.assertEqual(str(t), "{} {}".format(t.title, str(t.group)))

    def test_make_overview(self):
        factory = RequestFactory()
        admin = TerminAdmin(Termin, AdminSite())
        url = reverse("admin:ludwigsburgalpin_termin_changelist")
        request = factory.get(url)

        response = admin.make_overview(request, Termin.objects.all())

        self.assertEqual(
            response["Content-Type"],
            "application/xlsx",
            "The content-type of the generated overview should be an .xlsx file.",
        )
