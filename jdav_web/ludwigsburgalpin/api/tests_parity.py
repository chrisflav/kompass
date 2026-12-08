"""Tests for the admin-parity additions to the ludwigsburgalpin API.

Covers the ``responsible`` column now exposed in ``TerminBrief`` and the new
``GET /enums`` endpoint that surfaces the Termin choice-field options. The
OAuth2 bearer-token auth path and permission gating mirror ``tests.py``.
"""

import datetime

from contrib.testing import ApiTestMixin
from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.test import TestCase
from ludwigsburgalpin.models import Termin
from oauth2_provider.models import get_access_token_model
from oauth2_provider.models import get_application_model

Application = get_application_model()
AccessToken = get_access_token_model()

BASE = "/api/ludwigsburgalpin"


def grant(user, *codenames):
    for codename in codenames:
        user.user_permissions.add(
            Permission.objects.get(content_type__app_label="ludwigsburgalpin", codename=codename)
        )
    return User.objects.get(pk=user.pk)


def make_termin(title="Zugspitze"):
    return Termin.objects.create(
        title=title,
        subtitle="Untertitel",
        start_date=datetime.date(2026, 7, 1),
        end_date=datetime.date(2026, 7, 3),
        group="ASG",
        responsible="Max Mustermann",
        email="max@example.com",
        category="BW",
    )


class LudwigsburgalpinParityTestCase(ApiTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.plain_user = User.objects.create_user(
            username="plain", password="secret", is_staff=True
        )
        cls.viewer_user = grant(
            User.objects.create_user(username="viewer", password="secret", is_staff=True),
            "view_termin",
        )

    # --- brief now exposes responsible ------------------------------------

    def test_brief_exposes_responsible(self):
        make_termin()
        r = self.client.get(BASE + "/termine", **self.auth(self.viewer_user))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()[0]["responsible"], "Max Mustermann")

    # --- enums ------------------------------------------------------------

    def test_enums_forbidden_without_permission(self):
        r = self.client.get(BASE + "/enums", **self.auth(self.plain_user))
        self.assertEqual(r.status_code, 403)

    def test_enums_with_permission(self):
        r = self.client.get(BASE + "/enums", **self.auth(self.viewer_user))
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertEqual(
            set(body.keys()),
            {
                "group",
                "category",
                "condition",
                "technik",
                "saison",
                "eventart",
                "klassifizierung",
            },
        )
        self.assertIn(
            {"value": "ASG", "label": "Alpinsportgruppe", "default": False}, body["group"]
        )
        self.assertIn({"value": "BW", "label": "Bergwandern", "default": False}, body["category"])
        self.assertIn(
            {"value": "Gemeinschaftstour", "label": "Gemeinschaftstour", "default": True},
            body["klassifizierung"],
        )

    def test_enums_flag_the_model_default(self):
        r = self.client.get(BASE + "/enums", **self.auth(self.viewer_user))
        body = r.json()
        # ``category`` defaults to SON on the model; ``group`` has no default at
        # all, so nothing in its list is marked and the form picks the first.
        self.assertEqual([c["value"] for c in body["category"] if c["default"]], ["SON"])
        self.assertEqual([c["value"] for c in body["group"] if c["default"]], [])
        # With nothing marked, the create form preselects ``GRUPPE[0]``, so the
        # order of that list is load-bearing where it used to be a literal in
        # the SPA. Reordering it changes what a new Termin defaults to.
        self.assertEqual(body["group"][0]["value"], "ASG")
