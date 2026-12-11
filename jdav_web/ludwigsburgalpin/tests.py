from django.conf import settings
from django.test import TestCase
from django.utils import timezone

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
                title=f"Foo {i}",
                start_date=timezone.now().date(),
                end_date=timezone.now().date(),
                group=GRUPPE[0][0],
                email=settings.TEST_MAIL,
                category=KATEGORIE[0][0],
                technik=TECHNIK[0][0],
                max_participants=42,
                anforderung_hoehe=10,
            )


class TerminTestCase(BasicTerminTestCase):
    def test_str(self):
        t = Termin.objects.all()[0]
        self.assertEqual(str(t), f"{t.title} {t.group!s}")
