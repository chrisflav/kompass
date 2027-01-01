"""End-to-end tests for the ludwigsburgalpin REST API.

These exercise the real authentication path (OAuth2 bearer tokens) and the
standard Django model-permission gating for ``Termin``. The router is mounted
centrally at ``/api/ludwigsburgalpin`` (mirroring ``/api/members``).
"""

from functools import partial

from contrib.testing import ApiTestMixin
from contrib.testing import grant_permissions
from django.contrib.auth.models import User
from django.test import TestCase
from ludwigsburgalpin.models import Termin
from ludwigsburgalpin.testing import make_termin

BASE = "/api/ludwigsburgalpin"


grant = partial(grant_permissions, app_label="ludwigsburgalpin")


class LudwigsburgalpinApiTestCase(ApiTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.plain_user = User.objects.create_user(
            username="plain", password="secret", is_staff=True
        )
        # The events are one capability, ``events.manage``, which includes
        # viewing them (a view-only grant can't be imported). Like the
        # account on the Ludwigsburg database, this one holds add, change and
        # delete without view.
        cls.viewer_user = grant(
            User.objects.create_user(username="viewer", password="secret", is_staff=True),
            "add_termin",
            "change_termin",
            "delete_termin",
        )
        cls.editor_user = grant(
            User.objects.create_user(username="editor", password="secret", is_staff=True),
            "view_termin",
            "add_termin",
            "change_termin",
            "delete_termin",
        )

    # --- list -------------------------------------------------------------

    def test_list_forbidden_without_permission(self):
        make_termin()
        r = self.client.get(BASE + "/termine", **self.auth(self.plain_user))
        self.assertEqual(r.status_code, 403)

    def test_list_with_permission(self):
        termin = make_termin()
        r = self.client.get(BASE + "/termine", **self.auth(self.viewer_user))
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual({t["id"] for t in body}, {termin.pk})
        self.assertEqual(body[0]["group_display"], "Alpinsportgruppe")
        self.assertEqual(body[0]["category_display"], "Bergwandern")

    # --- retrieve ---------------------------------------------------------

    def test_retrieve_forbidden_without_permission(self):
        termin = make_termin()
        r = self.client.get("{}/termine/{}".format(BASE, termin.pk), **self.auth(self.plain_user))
        self.assertEqual(r.status_code, 403)

    def test_retrieve_with_permission(self):
        termin = make_termin()
        r = self.client.get("{}/termine/{}".format(BASE, termin.pk), **self.auth(self.viewer_user))
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["id"], termin.pk)
        self.assertEqual(body["title"], "Zugspitze")
        self.assertEqual(body["klassifizierung_display"], "Gemeinschaftstour")

    def test_retrieve_missing_returns_404(self):
        r = self.client.get(BASE + "/termine/999999", **self.auth(self.viewer_user))
        self.assertEqual(r.status_code, 404)

    # --- create -----------------------------------------------------------

    def test_create_forbidden_without_permission(self):
        r = self.client.post(
            BASE + "/termine",
            data={
                "title": "Neuer Termin",
                "start_date": "2026-08-01",
                "end_date": "2026-08-02",
                "group": "JUG",
                "responsible": "Erika",
                "email": "erika@example.com",
            },
            content_type="application/json",
            **self.auth(self.plain_user),
        )
        self.assertEqual(r.status_code, 403)
        self.assertFalse(Termin.objects.filter(title="Neuer Termin").exists())

    def test_create_with_permission(self):
        r = self.client.post(
            BASE + "/termine",
            data={
                "title": "Neuer Termin",
                "start_date": "2026-08-01",
                "end_date": "2026-08-02",
                "group": "JUG",
                "responsible": "Erika",
                "email": "erika@example.com",
                "category": "KL",
            },
            content_type="application/json",
            **self.auth(self.editor_user),
        )
        self.assertEqual(r.status_code, 201, r.content)
        termin = Termin.objects.get(title="Neuer Termin")
        self.assertEqual(termin.group, "JUG")
        self.assertEqual(termin.category, "KL")
        # Defaults applied for the fields not sent.
        self.assertEqual(termin.max_participants, 10)
        self.assertEqual(termin.condition, "mittel")

    # --- update -----------------------------------------------------------

    def test_update_forbidden_without_permission(self):
        termin = make_termin()
        r = self.client.patch(
            "{}/termine/{}".format(BASE, termin.pk),
            data={"title": "Geaendert"},
            content_type="application/json",
            **self.auth(self.plain_user),
        )
        self.assertEqual(r.status_code, 403)
        termin.refresh_from_db()
        self.assertEqual(termin.title, "Zugspitze")

    def test_update_with_permission(self):
        termin = make_termin()
        r = self.client.patch(
            "{}/termine/{}".format(BASE, termin.pk),
            data={"title": "Geaendert", "max_participants": 5},
            content_type="application/json",
            **self.auth(self.editor_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        termin.refresh_from_db()
        self.assertEqual(termin.title, "Geaendert")
        self.assertEqual(termin.max_participants, 5)
        # Untouched fields are preserved.
        self.assertEqual(termin.group, "ASG")

    def test_update_validates_untouched_fields(self):
        """The whole Termin is validated, not just the fields the PATCH sends."""
        termin = make_termin()
        Termin.objects.filter(pk=termin.pk).update(group="XYZ")
        r = self.client.patch(
            "{}/termine/{}".format(BASE, termin.pk),
            data={"title": "Geaendert"},
            content_type="application/json",
            **self.auth(self.editor_user),
        )
        self.assertEqual(r.status_code, 422, r.content)
        termin.refresh_from_db()
        self.assertEqual(termin.title, "Zugspitze")

    # --- delete -----------------------------------------------------------

    def test_delete_forbidden_without_permission(self):
        termin = make_termin()
        r = self.client.delete(
            "{}/termine/{}".format(BASE, termin.pk), **self.auth(self.plain_user)
        )
        self.assertEqual(r.status_code, 403)
        self.assertTrue(Termin.objects.filter(pk=termin.pk).exists())

    def test_delete_with_permission(self):
        termin = make_termin()
        r = self.client.delete(
            "{}/termine/{}".format(BASE, termin.pk), **self.auth(self.editor_user)
        )
        self.assertEqual(r.status_code, 204)
        self.assertFalse(Termin.objects.filter(pk=termin.pk).exists())
