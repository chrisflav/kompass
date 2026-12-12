"""End-to-end tests for the finance ledger REST API.

``Ledger`` is registered with a plain :class:`admin.ModelAdmin`, so it uses the
default Django model permissions (``finance.view_ledger`` / ``add_ledger`` /
``change_ledger`` / ``delete_ledger``) checked globally. These tests exercise the
real OAuth2 bearer authentication path and assert the authorized-200 /
unauthorized-403 behaviour for each endpoint.

The ledger router is mounted centrally at ``/api/finance/ledgers``.
"""

from functools import partial

from contrib.testing import ApiTestMixin
from contrib.testing import grant_permissions
from contrib.testing import make_member_user
from django.test import TestCase
from finance.models import Ledger

grant = partial(grant_permissions, app_label="finance")


class FinanceLedgerApiTestCase(ApiTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.plain_user, cls.plain = make_member_user("plain")
        cls.manager_user, cls.manager = make_member_user("manager")
        cls.manager_user = grant(
            cls.manager_user,
            "view_ledger",
            "add_ledger",
            "change_ledger",
            "delete_ledger",
        )

    # --- list -------------------------------------------------------------

    def test_list_requires_view_permission(self):
        Ledger.objects.create(name="Bank")
        r = self.client.get("/api/finance/ledgers/", **self.auth(self.plain_user))
        self.assertEqual(r.status_code, 403)

    def test_list_with_permission(self):
        bank = Ledger.objects.create(name="Bank")
        cash = Ledger.objects.create(name="Cash")
        r = self.client.get("/api/finance/ledgers/", **self.auth(self.manager_user))
        self.assertEqual(r.status_code, 200)
        self.assertEqual({item["id"] for item in r.json()}, {bank.pk, cash.pk})

    # --- retrieve ---------------------------------------------------------

    def test_retrieve_requires_view_permission(self):
        ledger = Ledger.objects.create(name="Bank")
        r = self.client.get(
            "/api/finance/ledgers/{}".format(ledger.pk), **self.auth(self.plain_user)
        )
        self.assertEqual(r.status_code, 403)

    def test_retrieve_with_permission(self):
        ledger = Ledger.objects.create(name="Bank")
        r = self.client.get(
            "/api/finance/ledgers/{}".format(ledger.pk), **self.auth(self.manager_user)
        )
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["id"], ledger.pk)
        self.assertEqual(body["name"], "Bank")

    def test_retrieve_missing_returns_404(self):
        r = self.client.get("/api/finance/ledgers/999999", **self.auth(self.manager_user))
        self.assertEqual(r.status_code, 404)

    # --- create -----------------------------------------------------------

    def test_create_requires_add_permission(self):
        r = self.client.post(
            "/api/finance/ledgers/",
            data={"name": "Bank"},
            content_type="application/json",
            **self.auth(self.plain_user),
        )
        self.assertEqual(r.status_code, 403)
        self.assertFalse(Ledger.objects.filter(name="Bank").exists())

    def test_create_with_permission(self):
        r = self.client.post(
            "/api/finance/ledgers/",
            data={"name": "Bank"},
            content_type="application/json",
            **self.auth(self.manager_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        ledger = Ledger.objects.get(pk=r.json()["id"])
        self.assertEqual(ledger.name, "Bank")

    def test_create_missing_name_rejected(self):
        r = self.client.post(
            "/api/finance/ledgers/",
            data={},
            content_type="application/json",
            **self.auth(self.manager_user),
        )
        self.assertEqual(r.status_code, 422)

    # --- update -----------------------------------------------------------

    def test_update_requires_change_permission(self):
        ledger = Ledger.objects.create(name="Bank")
        r = self.client.patch(
            "/api/finance/ledgers/{}".format(ledger.pk),
            data={"name": "Renamed"},
            content_type="application/json",
            **self.auth(self.plain_user),
        )
        self.assertEqual(r.status_code, 403)
        ledger.refresh_from_db()
        self.assertEqual(ledger.name, "Bank")

    def test_update_with_permission(self):
        ledger = Ledger.objects.create(name="Bank")
        r = self.client.patch(
            "/api/finance/ledgers/{}".format(ledger.pk),
            data={"name": "Renamed"},
            content_type="application/json",
            **self.auth(self.manager_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        ledger.refresh_from_db()
        self.assertEqual(ledger.name, "Renamed")

    # --- delete -----------------------------------------------------------

    def test_delete_requires_delete_permission(self):
        ledger = Ledger.objects.create(name="Bank")
        r = self.client.delete(
            "/api/finance/ledgers/{}".format(ledger.pk), **self.auth(self.plain_user)
        )
        self.assertEqual(r.status_code, 403)
        self.assertTrue(Ledger.objects.filter(pk=ledger.pk).exists())

    def test_delete_with_permission(self):
        ledger = Ledger.objects.create(name="Bank")
        r = self.client.delete(
            "/api/finance/ledgers/{}".format(ledger.pk), **self.auth(self.manager_user)
        )
        self.assertEqual(r.status_code, 204)
        self.assertFalse(Ledger.objects.filter(pk=ledger.pk).exists())
