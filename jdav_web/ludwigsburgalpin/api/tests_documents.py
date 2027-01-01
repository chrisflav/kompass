"""End-to-end tests for the ludwigsburgalpin document API.

These exercise the real authentication path (OAuth2 bearer tokens) and the
standard Django model-permission gating for the ``Termin`` overview export,
which reuses ``TerminAdmin.make_overview``. The router is mounted centrally at
``/api/ludwigsburgalpin/documents``.
"""

from functools import partial

from contrib.testing import ApiTestMixin
from contrib.testing import assert_discarded
from contrib.testing import body
from contrib.testing import grant_permissions
from contrib.testing import spy_render_dirs
from django.contrib.auth.models import User
from django.test import TestCase
from ludwigsburgalpin.testing import make_termin

BASE = "/api/ludwigsburgalpin/documents"


grant = partial(grant_permissions, app_label="ludwigsburgalpin")


class LudwigsburgalpinDocumentsApiTestCase(ApiTestMixin, TestCase):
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

    def post_overview(self, user, payload=None):
        return self.client.post(
            BASE + "/termine/overview",
            data=payload if payload is not None else {},
            content_type="application/json",
            **self.auth(user),
        )

    # --- overview export --------------------------------------------------

    def test_overview_forbidden_without_permission(self):
        make_termin()
        r = self.post_overview(self.plain_user)
        self.assertEqual(r.status_code, 403)

    def test_overview_all_with_permission(self):
        make_termin()
        make_termin(title="Matterhorn")
        r = self.post_overview(self.viewer_user)
        self.assertEqual(r.status_code, 200, body(r))
        self.assertEqual(r["Content-Type"], "application/xlsx")
        self.assertIn("attachment", r["Content-Disposition"])
        self.assertTrue(r.getvalue())

    def test_overview_is_written_apart_and_deleted(self):
        # It used to be written to one fixed ``memberlists/termine.xlsx`` for
        # everyone, and left there.
        make_termin()
        spy, created = spy_render_dirs("ludwigsburgalpin.excel.new_render_dir")
        with spy:
            first = self.post_overview(self.viewer_user)
            second = self.post_overview(self.viewer_user)
        self.assertEqual(first.status_code, 200, body(first))
        self.assertEqual(second.status_code, 200, body(second))
        self.assertEqual(first["Content-Disposition"], 'attachment; filename="termine.xlsx"')
        self.assertTrue(first.getvalue())
        assert_discarded(self, created, count=2)

    def test_overview_selected_ids_with_permission(self):
        termin = make_termin()
        make_termin(title="Matterhorn")
        r = self.post_overview(self.viewer_user, payload={"termin_ids": [termin.pk]})
        self.assertEqual(r.status_code, 200, body(r))
        self.assertEqual(r["Content-Type"], "application/xlsx")

    def test_overview_empty_selection_is_valid(self):
        make_termin()
        r = self.post_overview(self.viewer_user, payload={"termin_ids": []})
        self.assertEqual(r.status_code, 200, body(r))
        self.assertEqual(r["Content-Type"], "application/xlsx")

    def test_overview_invalid_payload_returns_422(self):
        make_termin()
        r = self.post_overview(self.viewer_user, payload={"termin_ids": "notalist"})
        self.assertEqual(r.status_code, 422)
