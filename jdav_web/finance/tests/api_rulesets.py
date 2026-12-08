"""End-to-end tests for the finance store's API: roles, versions, dry run.

The API twin of ``finance/admin_rulesets.py`` and of the admin part of
``finance/tests/commands.py``: the same three things a treasurer does by hand,
with the admin's permissions — plus the object check the admin's dry run did
not make (it evaluated any statement for a holder of ``view_ruleset``).

The router is mounted at ``/api/finance`` (``/roles``, ``/rulesets``).
"""

import datetime
import uuid
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from django.conf import settings
from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.test import override_settings
from django.test import TestCase
from django.utils import timezone
from django.utils.translation import gettext as _
from finance.engine.versions import active_version
from finance.models import Bill
from finance.models import Statement
from finance.store import RoleAssignment
from finance.store import RuleSet
from members.models import DIVERSE
from members.models import Member
from oauth2_provider.models import get_access_token_model
from oauth2_provider.models import get_application_model

from .commands import refused_package

Application = get_application_model()
AccessToken = get_access_token_model()

ROLES = "/api/finance/roles"
RULESETS = "/api/finance/rulesets"


def make_member_user(username):
    user = User.objects.create_user(username=username, password="secret", is_staff=True)
    member = Member.objects.create(
        prename=username.title(),
        lastname="Test",
        birth_date=timezone.now().date(),
        email=settings.TEST_MAIL,
        gender=DIVERSE,
        user=user,
    )
    return user, member


def grant(user, *codenames):
    for codename in codenames:
        user.user_permissions.add(
            Permission.objects.get(content_type__app_label="finance", codename=codename)
        )
    # A fresh instance, so the permission cache is clear.
    return User.objects.get(pk=user.pk)


class ApiTestCase(TestCase):
    def setUp(self):
        self.application = Application.objects.create(
            name="test-client",
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_PASSWORD,
            client_secret="test-secret",
        )
        self.plain_user, self.plain = make_member_user("plain")

    def auth(self, user):
        token = AccessToken.objects.create(
            user=user,
            application=self.application,
            token="tok-{}-{}".format(user.username, uuid.uuid4().hex[:8]),
            expires=timezone.now() + datetime.timedelta(days=1),
            scope="read write kompass-api",
        )
        return {"HTTP_AUTHORIZATION": "Bearer {}".format(token.token)}

    def user_with(self, username, *codenames):
        user, member = make_member_user(username)
        return grant(user, *codenames), member

    def get(self, user, path, **params):
        return self.client.get(path, params, **self.auth(user))

    def post(self, user, path, data=None):
        return self.client.post(
            path, data or {}, content_type="application/json", **self.auth(user)
        )

    def patch(self, user, path, data):
        return self.client.patch(path, data, content_type="application/json", **self.auth(user))

    def delete(self, user, path):
        return self.client.delete(path, **self.auth(user))


class RoleAssignmentApiTestCase(ApiTestCase):
    """``RoleAssignmentAdmin``: plain CRUD with the default model permissions."""

    def setUp(self):
        super().setUp()
        self.manager_user, self.manager = self.user_with(
            "manager",
            "view_roleassignment",
            "add_roleassignment",
            "change_roleassignment",
            "delete_roleassignment",
        )
        self.assignment = RoleAssignment.objects.create(
            role="kassenwart",
            member=self.manager,
            valid_from=datetime.date(2026, 1, 1),
            comment="gewählt",
        )
        self.url = f"{ROLES}/{self.assignment.pk}"

    # --- refused --------------------------------------------------------------

    def test_without_a_permission_everything_is_refused(self):
        self.assertEqual(self.get(self.plain_user, ROLES).status_code, 403)
        self.assertEqual(self.get(self.plain_user, self.url).status_code, 403)
        self.assertEqual(self.get(self.plain_user, f"{ROLES}/member-options").status_code, 403)
        response = self.post(self.plain_user, ROLES, {"role": "x", "member_id": self.plain.pk})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.patch(self.plain_user, self.url, {"role": "x"}).status_code, 403)
        self.assertEqual(self.delete(self.plain_user, self.url).status_code, 403)
        self.assertEqual(RoleAssignment.objects.get().role, "kassenwart")

    def test_viewing_does_not_allow_writing(self):
        viewer, _member = self.user_with("viewer", "view_roleassignment")
        self.assertEqual(self.get(viewer, ROLES).status_code, 200)
        self.assertEqual(self.get(viewer, f"{ROLES}/member-options").status_code, 403)
        response = self.post(viewer, ROLES, {"role": "x", "member_id": self.plain.pk})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.patch(viewer, self.url, {"role": "x"}).status_code, 403)
        self.assertEqual(self.delete(viewer, self.url).status_code, 403)

    # --- allowed --------------------------------------------------------------

    def test_change_admits_reading_like_the_admin(self):
        changer, _member = self.user_with("changer", "change_roleassignment")
        self.assertEqual(self.get(changer, ROLES).status_code, 200)
        self.assertEqual(self.get(changer, self.url).status_code, 200)
        self.assertEqual(self.get(changer, f"{ROLES}/member-options").status_code, 200)

    def test_the_list_names_the_member_by_reference_only(self):
        response = self.get(self.manager_user, ROLES)
        self.assertEqual(response.status_code, 200)
        [row] = response.json()
        self.assertEqual(row["role"], "kassenwart")
        self.assertEqual(row["member"], {"id": self.manager.pk, "name": self.manager.name})
        self.assertEqual(row["valid_from"], "2026-01-01")
        self.assertIsNone(row["valid_to"])
        self.assertEqual(row["comment"], "gewählt")
        detail = self.get(self.manager_user, self.url).json()
        self.assertEqual(detail, row)

    def test_a_missing_assignment_is_a_404(self):
        self.assertEqual(self.get(self.manager_user, f"{ROLES}/9999").status_code, 404)

    def test_the_member_options_are_the_confirmed_members(self):
        Member.all_objects.filter(pk=self.plain.pk).update(confirmed=False)
        adder, _member = self.user_with("adder", "add_roleassignment")
        response = self.get(adder, f"{ROLES}/member-options")
        self.assertEqual(response.status_code, 200)
        ids = {option["id"] for option in response.json()}
        self.assertIn(self.manager.pk, ids)
        self.assertNotIn(self.plain.pk, ids)
        self.assertEqual(set(response.json()[0]), {"id", "name"})

    def test_a_role_can_be_assigned(self):
        """``test_a_role_can_be_assigned`` of the admin, through the API."""
        response = self.post(
            self.manager_user,
            ROLES,
            {"role": "vorsitz", "member_id": self.plain.pk, "valid_from": "2026-03-01"},
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.plain.finance_roles.get().role, "vorsitz")
        self.assertEqual(response.json()["valid_from"], "2026-03-01")
        self.assertEqual(
            RoleAssignment.roles_at(datetime.date(2026, 4, 1))["vorsitz"], (self.plain.pk,)
        )

    def test_an_assignment_starts_today_when_no_date_is_given(self):
        response = self.post(
            self.manager_user, ROLES, {"role": "vorsitz", "member_id": self.plain.pk}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["valid_from"], timezone.localdate().isoformat())

    def test_a_role_needs_a_name_and_a_confirmed_member(self):
        response = self.post(self.manager_user, ROLES, {"role": "", "member_id": self.plain.pk})
        self.assertEqual(response.status_code, 422)
        self.assertIn("role", response.json()["errors"])
        Member.all_objects.filter(pk=self.plain.pk).update(confirmed=False)
        response = self.post(self.manager_user, ROLES, {"role": "x", "member_id": self.plain.pk})
        self.assertEqual(response.status_code, 422)
        self.assertIn("member_id", response.json()["errors"])
        response = self.patch(self.manager_user, self.url, {"member_id": 9999})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(RoleAssignment.objects.count(), 1)

    def test_an_assignment_can_be_changed(self):
        response = self.patch(
            self.manager_user,
            self.url,
            {"member_id": self.plain.pk, "valid_to": "2026-12-31", "comment": "", "role": None},
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assignment.refresh_from_db()
        self.assertEqual(self.assignment.member, self.plain)
        self.assertEqual(self.assignment.valid_to, datetime.date(2026, 12, 31))
        self.assertEqual(self.assignment.comment, "")
        # `null` for the name leaves it as it is; for the end date it clears it.
        self.assertEqual(self.assignment.role, "kassenwart")
        response = self.patch(self.manager_user, self.url, {"valid_to": None})
        self.assertIsNone(response.json()["valid_to"])

    def test_a_change_is_validated(self):
        response = self.patch(self.manager_user, self.url, {"role": "x" * 51})
        self.assertEqual(response.status_code, 422)
        self.assertIn("role", response.json()["errors"])

    def test_an_assignment_can_be_removed(self):
        self.assertEqual(self.delete(self.manager_user, self.url).status_code, 204)
        self.assertFalse(RoleAssignment.objects.exists())
        self.assertEqual(self.delete(self.manager_user, self.url).status_code, 404)


class RuleSetApiTestCase(ApiTestCase):
    """``RuleSetAdmin``: the versions, read-only, and the import."""

    def setUp(self):
        super().setUp()
        self.viewer_user, self.viewer = self.user_with("viewer", "view_ruleset")
        self.row = active_version()

    def test_without_a_permission_everything_is_refused(self):
        for path in (RULESETS, f"{RULESETS}/{self.row.pk}", f"{RULESETS}/configuration"):
            with self.subTest(path=path):
                self.assertEqual(self.get(self.plain_user, path).status_code, 403)
        self.assertEqual(self.post(self.plain_user, f"{RULESETS}/import").status_code, 403)

    def test_change_admits_the_list_like_the_admin(self):
        changer, _member = self.user_with("changer", "change_ruleset")
        self.assertEqual(self.get(changer, RULESETS).status_code, 200)

    def test_the_version_list(self):
        Statement.objects.create(short_description="Bound")
        response = self.get(self.viewer_user, RULESETS)
        self.assertEqual(response.status_code, 200)
        [row] = [row for row in response.json() if row["id"] == self.row.pk]
        self.assertEqual(row["name"], self.row.name)
        self.assertEqual(row["short_hash"], self.row.short_hash)
        self.assertEqual(row["state"], RuleSet.ACTIVE)
        self.assertEqual(row["state_display"], str(dict(RuleSet.STATE_CHOICES)[RuleSet.ACTIVE]))
        self.assertEqual(row["statement_count"], self.row.statements.count())
        self.assertGreater(row["statement_count"], 0)

    def test_the_configuration_names_where_the_rules_come_from(self):
        response = self.get(self.viewer_user, f"{RULESETS}/configuration")
        self.assertEqual(response.status_code, 200)
        self.assertIn("heidelberg", response.json()["directory"])
        self.assertTrue(response.json()["exists"])

    def test_the_version_page_is_read_only(self):
        """A version, without its sources, and no route that writes one."""
        url = f"{RULESETS}/{self.row.pk}"
        response = self.get(self.viewer_user, url)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["hash"], self.row.hash)
        self.assertEqual(body["params"], self.row.params)
        self.assertEqual(body["manifest"], self.row.manifest)
        self.assertNotIn("sources", body)
        self.assertEqual(self.get(self.viewer_user, f"{RULESETS}/9999").status_code, 404)
        self.assertEqual(self.patch(self.viewer_user, url, {"name": "x"}).status_code, 405)
        self.assertEqual(self.delete(self.viewer_user, url).status_code, 405)

    def test_a_superseding_version_names_its_predecessor(self):
        successor = RuleSet.objects.create(
            name="next", hash="f" * 64, sources={}, params={}, supersedes=self.row
        )
        body = self.get(self.viewer_user, f"{RULESETS}/{successor.pk}").json()
        self.assertEqual(
            body["supersedes"],
            {"id": self.row.pk, "name": self.row.name, "short_hash": self.row.short_hash},
        )

    def test_importing_from_the_configuration(self):
        Statement.objects.all().update(ruleset=None)
        RuleSet.objects.all().delete()
        response = self.post(self.viewer_user, f"{RULESETS}/import")
        self.assertEqual(response.status_code, 200, response.content)
        row = active_version()
        self.assertIsNotNone(row)
        body = response.json()
        self.assertTrue(body["active"])
        self.assertEqual(body["ruleset"]["id"], row.pk)
        self.assertEqual(body["message"], _("%(name)s is now active.") % {"name": str(row)})
        self.assertEqual(body["problems"], [])

    def test_importing_an_unchanged_package_changes_nothing(self):
        count = RuleSet.objects.count()
        response = self.post(self.viewer_user, f"{RULESETS}/import")
        self.assertEqual(response.json()["ruleset"]["id"], self.row.pk)
        self.assertEqual(RuleSet.objects.count(), count)

    def test_importing_from_a_configuration_that_is_not_there(self):
        with override_settings(FINANCE_RULESET="nowhere", CONFIG_DIR_PATH="/tmp"):
            response = self.post(self.viewer_user, f"{RULESETS}/import")
            configuration = self.get(self.viewer_user, f"{RULESETS}/configuration").json()
        self.assertEqual(response.status_code, 422)
        self.assertEqual(
            response.json()["detail"],
            [_("There is no ruleset at %(path)s.") % {"path": "/tmp/nowhere"}],
        )
        self.assertEqual(configuration, {"directory": "/tmp/nowhere", "exists": False})

    def test_importing_a_configuration_that_fails_its_checks(self):
        with TemporaryDirectory() as directory:
            refused_package(directory)
            with override_settings(
                FINANCE_RULESET=Path(directory).name, CONFIG_DIR_PATH=str(Path(directory).parent)
            ):
                response = self.post(self.viewer_user, f"{RULESETS}/import")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertFalse(body["active"])
        self.assertEqual(body["ruleset"]["state"], RuleSet.DRAFT)
        draft = RuleSet.objects.get(pk=body["ruleset"]["id"])
        self.assertEqual(
            body["message"],
            _("%(name)s was stored as a draft and is not active.") % {"name": str(draft)},
        )
        self.assertTrue(any("may not import socket" in problem for problem in body["problems"]))
        # The version in force stays in force.
        self.assertEqual(active_version(), self.row)


class DryRunApiTestCase(ApiTestCase):
    """The admin's dry run, with an object check on the statement."""

    def setUp(self):
        super().setUp()
        self.treasurer_user, self.treasurer = self.user_with(
            "treasurer", "view_ruleset", "view_global_statement"
        )
        self.statement = Statement.objects.create(short_description="Admin")
        Bill.objects.create(
            statement=self.statement,
            short_description="Seil",
            amount=Decimal("10.00"),
            costs_covered=True,
            paid_by=self.treasurer,
        )
        self.row = active_version()
        self.url = f"{RULESETS}/{self.row.pk}/dry-run"

    def run_dry(self, user, statement_id=None, url=None):
        return self.get(user, url or self.url, statement_id=statement_id or self.statement.pk)

    def test_a_dry_run_against_a_real_statement(self):
        before = list(self.statement.obligation_set.values_list("pk", "amount_cents"))
        response = self.run_dry(self.treasurer_user)
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(body["ruleset_id"], self.row.pk)
        self.assertEqual(body["statement_id"], self.statement.pk)
        # The payout, the questions the rules would ask, and the signature.
        categories = {transfer["category"] for transfer in body["transfers"]}
        self.assertIn("participant_contribution", categories)
        [bill] = [transfer for transfer in body["transfers"] if transfer["category"] == "bill"]
        self.assertEqual(bill["label"], "Seil")
        self.assertEqual(bill["amount"], 10.0)
        self.assertEqual(
            bill["destination"],
            {"kind": "member", "member": {"id": self.treasurer.pk, "name": self.treasurer.name}},
        )
        self.assertTrue(
            any(i["label"].startswith("Aufwandsentschädigung an") for i in body["inputs"])
        )
        self.assertIn("Freigabe", {constraint["name"] for constraint in body["constraints"]})
        self.assertTrue(body["checks"])
        self.assertEqual(body["errors"], [])
        # Nothing was written: the statement keeps its own record.
        self.assertEqual(
            list(self.statement.obligation_set.values_list("pk", "amount_cents")), before
        )

    def test_the_dry_run_needs_view_ruleset(self):
        # `change_ruleset` admits the list, but the admin's button asks for view.
        changer, _member = self.user_with("changer", "change_ruleset", "view_global_statement")
        self.assertEqual(self.run_dry(changer).status_code, 403)
        self.assertEqual(self.run_dry(self.plain_user).status_code, 403)

    def test_the_dry_run_needs_the_statement_to_be_visible(self):
        """The admin evaluated any statement; the API asks the statement."""
        stranger, _member = self.user_with("stranger", "view_ruleset")
        response = self.run_dry(stranger)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["detail"], "finance.view_obj_statement")
        # Their own statement they may try.
        own = Statement.objects.create(short_description="Eigene", created_by=_member)
        self.assertEqual(self.run_dry(stranger, own.pk).status_code, 200)

    def test_a_dry_run_against_a_statement_that_is_not_there(self):
        self.assertEqual(self.run_dry(self.treasurer_user, 9999).status_code, 404)

    def test_a_dry_run_of_a_version_that_is_not_there(self):
        url = f"{RULESETS}/9999/dry-run"
        self.assertEqual(self.run_dry(self.treasurer_user, url=url).status_code, 404)

    def test_a_dry_run_of_a_version_that_cannot_be_loaded(self):
        row = RuleSet.objects.create(
            name="kaputt",
            hash="e" * 64,
            sources={"__init__.py": "ruleset = 1\n"},
            params={},
            state=RuleSet.DRAFT,
        )
        response = self.run_dry(self.treasurer_user, url=f"{RULESETS}/{row.pk}/dry-run")
        self.assertEqual(response.status_code, 422)
        self.assertIn("does not export", response.json()["detail"][0])
