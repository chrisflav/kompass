"""End-to-end tests for the public ludwigsburgalpin (Termin submission) API and
for the ``full_clean`` hardening added to the authenticated management router.

The public endpoint is named ``tests_public`` (not ``api_public``) so Django's
``test*.py`` discovery picks it up, mirroring the sibling ``api/tests.py``.
"""

import datetime
import uuid
from functools import partial

from contrib.testing import ApiTestMixin
from contrib.testing import grant_permissions
from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from ludwigsburgalpin.models import Termin
from oauth2_provider.models import get_access_token_model
from oauth2_provider.models import get_application_model

Application = get_application_model()
AccessToken = get_access_token_model()

BASE = "/api/ludwigsburgalpin"


grant = partial(grant_permissions, app_label="ludwigsburgalpin")


class LudwigsburgalpinPublicApiTestCase(TestCase):
    SUBMIT = BASE + "/public/termine"
    ENUMS = BASE + "/public/enums"

    def valid_payload(self, **overrides):
        payload = {
            "title": "Oeffentliche Tour",
            "subtitle": "Untertitel",
            "start_date": "2026-08-01",
            "end_date": "2026-08-03",
            "group": "ASG",
            "category": "BW",
            "condition": "mittel",
            "technik": "leicht",
            "saison": "Sommer",
            "eventart": "Einzeltermin",
            "klassifizierung": "Gemeinschaftstour",
            "anforderung_hoehe": 500,
            "anforderung_strecke": 12,
            "anforderung_dauer": 6,
            "max_participants": 15,
            "responsible": "Max Mustermann",
            "email": "max@example.com",
        }
        payload.update(overrides)
        return payload

    def test_submit_creates_termin_without_auth(self):
        r = self.client.post(
            self.SUBMIT, data=self.valid_payload(), content_type="application/json"
        )
        self.assertEqual(r.status_code, 201, r.content)
        termin = Termin.objects.get(title="Oeffentliche Tour")
        self.assertEqual(termin.group, "ASG")
        self.assertEqual(termin.category, "BW")
        self.assertEqual(termin.max_participants, 15)
        self.assertEqual(r.json()["group_display"], "Alpinsportgruppe")

    def test_submit_optional_contact_fields_default_blank(self):
        payload = self.valid_payload()
        del payload["responsible"]
        del payload["email"]
        r = self.client.post(self.SUBMIT, data=payload, content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        termin = Termin.objects.get(title="Oeffentliche Tour")
        self.assertEqual(termin.responsible, "")
        self.assertEqual(termin.email, "")

    def test_submit_missing_required_field_rejected(self):
        payload = self.valid_payload()
        del payload["group"]
        r = self.client.post(self.SUBMIT, data=payload, content_type="application/json")
        self.assertEqual(r.status_code, 422)

    def assertRefused(self, field, **overrides):
        r = self.client.post(
            self.SUBMIT, data=self.valid_payload(**overrides), content_type="application/json"
        )
        self.assertEqual(r.status_code, 422, r.content)
        if field:
            self.assertIn(field, r.json()["errors"])
        self.assertFalse(Termin.objects.exists())

    def test_submit_checks_the_fields_as_the_form_did(self):
        # `TerminForm` offered the model's choices, minimum numbers, lengths and
        # an email field, and required the two titles.
        self.assertRefused("group", group="XYZ")
        self.assertRefused("klassifizierung", klassifizierung="Party")
        self.assertRefused("anforderung_hoehe", anforderung_hoehe=-1)
        self.assertRefused("max_participants", max_participants=0)
        self.assertRefused("email", email="not-an-address")
        self.assertRefused("phone", phone="1" * 21)
        self.assertRefused("responsible", responsible="x" * 101)
        self.assertRefused(None, title="  ")
        self.assertRefused(None, subtitle="")

    def test_enums_match_the_authenticated_endpoint(self):
        viewer = grant(
            User.objects.create_user(username="lba-enum-viewer", password="secret", is_staff=True),
            "view_termin",
        )
        application = Application.objects.create(
            name="test-client-public-enums",
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_PASSWORD,
            client_secret="test-secret",
        )
        token = AccessToken.objects.create(
            user=viewer,
            application=application,
            token="tok-enums-{}".format(uuid.uuid4().hex[:8]),
            expires=timezone.now() + datetime.timedelta(days=1),
            scope="read write kompass-api",
        )
        authenticated = self.client.get(
            BASE + "/enums", HTTP_AUTHORIZATION="Bearer {}".format(token.token)
        )
        self.assertEqual(authenticated.status_code, 200, authenticated.content)
        self.assertEqual(self.client.get(self.ENUMS).json(), authenticated.json())


class LudwigsburgalpinHardeningApiTestCase(ApiTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.editor = grant(
            User.objects.create_user(username="lba-editor", password="secret", is_staff=True),
            "add_termin",
            "change_termin",
        )

    def test_create_rejects_invalid_choice(self):
        r = self.client.post(
            BASE + "/termine",
            data={
                "title": "Bad",
                "start_date": "2026-08-01",
                "end_date": "2026-08-02",
                "group": "NOPE",  # not a valid GRUPPE choice
                "responsible": "Erika",
                "email": "erika@example.com",
            },
            content_type="application/json",
            **self.auth(self.editor),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertFalse(Termin.objects.filter(title="Bad").exists())

    def test_update_rejects_invalid_choice(self):
        termin = Termin.objects.create(
            title="Editable",
            start_date=datetime.date(2026, 7, 1),
            end_date=datetime.date(2026, 7, 3),
            group="ASG",
            responsible="Max",
            email="max@example.com",
            category="BW",
        )
        r = self.client.patch(
            "{}/termine/{}".format(BASE, termin.pk),
            data={"condition": "unbekannt"},  # not a valid KONDITION choice
            content_type="application/json",
            **self.auth(self.editor),
        )
        self.assertEqual(r.status_code, 422, r.content)
        termin.refresh_from_db()
        self.assertEqual(termin.condition, "mittel")
