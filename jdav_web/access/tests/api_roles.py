"""The role editor's API: ``/api/access/…``. Its answers are in German, the
deployment's language."""

import datetime
from unittest import mock

from contrib.testing import ApiTestMixin
from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from .. import capabilities
from ..api import guards
from ..models import BASE_ROLE
from ..models import RELATIONS_ROLE
from ..models import Role
from ..models import RoleAssignment
from .fixtures import AccessFixture
from .fixtures import assign
from .fixtures import make_role
from .fixtures import make_user

TODAY = timezone.localdate()


class RolesApiTestCase(AccessFixture, ApiTestMixin, TestCase):
    def setUp(self):
        self.kompass = make_role("kompass.use", name="Zugang")
        # The editor: manages roles and holds a few rights it may hand out.
        self.editor = self.account(
            "editor",
            "roles.manage",
            "ledgers.manage",
            "members.view@led_groups",
            ("members.edit@groups", [self.group_a, self.group_b]),
            # Names the holders and the subjects.
            "accounts.view",
            "members.list@all",
        )
        self.viewer = self.account("viewer", "roles.view")
        self.nobody = self.account("nobody")

    def account(self, name, *grants):
        user = make_user(name)
        assign(self.kompass, user=user)
        if grants:
            assign(make_role(*grants, name=f"Rechte {name}"), user=user)
        return user

    def call(self, user, method, path, payload=None):
        kwargs = (
            {"content_type": "application/json", "data": payload} if payload is not None else {}
        )
        return getattr(self.client, method)(f"/api/access{path}", **kwargs, **self.auth(user))

    def ok(self, response, status=200):
        self.assertEqual(response.status_code, status, response.content)
        return response.json() if response.content else None

    def role(self, *grants, **kwargs):
        return make_role(*grants, name=kwargs.pop("name", "Kasse"), **kwargs)

    # --- reading -------------------------------------------------------------

    def test_the_registry_lists_every_capability_with_its_section_and_scopes(self):
        body = self.ok(self.call(self.viewer, "get", "/capabilities"))
        names = [c["name"] for c in body["capabilities"]]
        self.assertEqual(names, [c.name for c in capabilities.CAPABILITIES])
        sections = {s["key"] for s in body["sections"]}
        self.assertTrue(all(c["section"] in sections for c in body["capabilities"]))
        view = next(c for c in body["capabilities"] if c["name"] == "members.view")
        self.assertEqual(view["scopes"], ["all", "led_groups", "groups", "self"])
        self.assertEqual(
            {s["scope"] for s in body["scopes"]},
            {"all", "led_groups", "led_excursions", "own", "self", "groups"},
        )
        # Templates offer no Kompass access: that is not a role's to give.
        grants = [g for t in body["templates"] for g in t["grants"]]
        self.assertTrue(grants)
        self.assertNotIn("kompass.use", {g["capability"] for g in grants})
        self.assertLessEqual({"A", "B", "C"}, {g["name"] for g in body["groups"]})

    def test_reading_takes_roles_view_or_manage(self):
        for user in (self.viewer, self.editor):
            self.ok(self.call(user, "get", "/roles"))
            self.ok(self.call(user, "get", "/capabilities"))
        for path in ("/roles", "/capabilities", f"/roles/{self.kompass.pk}"):
            self.assertEqual(self.call(self.nobody, "get", path).status_code, 403)

    def test_the_list_counts_grants_and_the_holders_of_today(self):
        role = self.role("ledgers.manage", "events.manage")
        assign(role, user=self.nobody)
        assign(role, group=self.group_a)
        # Ended yesterday, starts tomorrow: not counted.
        day = datetime.timedelta(days=1)
        assign(role, member=self.member_a, valid_from=TODAY - 2 * day, valid_to=TODAY - day)
        assign(role, member=self.member_b, valid_from=TODAY + day)
        rows = {r["name"]: r for r in self.ok(self.call(self.viewer, "get", "/roles"))}
        self.assertEqual(rows["Kasse"]["grant_count"], 2)
        self.assertEqual(rows["Kasse"]["holder_count"], 2)
        self.assertFalse(rows["Kasse"]["imported"])
        self.assertIsNone(rows["Kasse"]["held_by"])

    def test_the_implicit_roles_say_who_holds_them(self):
        base = Role.objects.create(name="Kompass", origin=BASE_ROLE)
        relations = Role.objects.create(name="Beziehungen", origin=RELATIONS_ROLE)
        rows = {r["id"]: r for r in self.ok(self.call(self.viewer, "get", "/roles"))}
        self.assertEqual(rows[base.pk]["held_by"], "staff")
        self.assertEqual(rows[relations.pk]["held_by"], "everyone")
        self.assertTrue(rows[base.pk]["imported"])

    def test_the_detail_lists_grants_holders_and_what_the_caller_may_do(self):
        role = self.role("ledgers.manage", ("members.edit@groups", [self.group_a]))
        assign(role, user=self.nobody, comment="Kasse")
        assign(role, group=self.group_b)
        assign(role, member=self.member_a)
        migrated = assign(role, user=self.viewer, source=RoleAssignment.MIGRATION)
        body = self.ok(self.call(self.editor, "get", f"/roles/{role.pk}"))
        self.assertEqual(
            body["grants"],
            [
                {"capability": "ledgers.manage", "scope": None, "groups": []},
                {
                    "capability": "members.edit",
                    "scope": "groups",
                    "groups": [{"id": self.group_a.pk, "name": "A"}],
                },
            ],
        )
        subjects = {(a["subject"]["kind"], a["subject"]["name"]) for a in body["assignments"]}
        self.assertEqual(
            subjects,
            {
                ("user", "nobody"),
                ("group", "B"),
                ("member", self.member_a.name),
                ("user", "viewer"),
            },
        )
        self.assertEqual(body["permissions"], {"change": True, "delete": True, "assign": True})
        flags = {a["id"]: a["permissions"] for a in body["assignments"]}
        self.assertEqual(flags[migrated.pk], {"change": False, "delete": False})
        self.assertTrue(all(a["active"] for a in body["assignments"]))
        # A viewer may do nothing.
        body = self.ok(self.call(self.viewer, "get", f"/roles/{role.pk}"))
        self.assertEqual(body["permissions"], {"change": False, "delete": False, "assign": False})

    def test_holders_are_named_only_to_who_may_see_them(self):
        role = self.role("ledgers.manage")
        assign(role, user=self.nobody)
        assign(role, member=self.member_a)
        assign(role, group=self.group_b)
        # Without accounts.view or members.list, only the group is named.
        body = self.ok(self.call(self.viewer, "get", f"/roles/{role.pk}"))
        names = {a["subject"]["kind"]: a["subject"]["name"] for a in body["assignments"]}
        self.assertEqual(names, {"user": None, "member": None, "group": "B"})
        # members.list reaches the members it lists: the groups one leads.
        leading = self.account("leading", "roles.view", "accounts.manage")
        assign(make_role("members.list@led_groups", name="Liste"), member=self.leader)
        assign(role, member=self.member_b)
        self.leader.user = leading
        self.leader.save()
        body = self.ok(self.call(leading, "get", f"/roles/{role.pk}"))
        names = {
            (a["subject"]["kind"], a["subject"]["id"]): a["subject"]["name"]
            for a in body["assignments"]
        }
        self.assertEqual(names[("user", self.nobody.pk)], "nobody")
        self.assertEqual(names[("member", self.member_a.pk)], self.member_a.name)
        self.assertIsNone(names[("member", self.member_b.pk)])

    # --- creating and changing ---------------------------------------------------

    def test_create_a_role_with_grants_the_caller_holds(self):
        body = self.ok(
            self.call(
                self.editor,
                "post",
                "/roles",
                {
                    "name": "Kasse",
                    "description": "Die Kasse",
                    "grants": [
                        {"capability": "ledgers.manage"},
                        {"capability": "members.view", "scope": "led_groups"},
                        {
                            "capability": "members.edit",
                            "scope": "groups",
                            "groups": [self.group_a.pk],
                        },
                    ],
                },
            ),
            201,
        )
        role = Role.objects.get(pk=body["id"])
        self.assertEqual(role.origin, "")
        self.assertEqual(
            sorted(str(g) for g in role.grants.all()),
            ["ledgers.manage", "members.edit@groups", "members.view@led_groups"],
        )
        self.assertEqual(
            list(role.grants.get(capability="members.edit").groups.all()), [self.group_a]
        )

    def test_create_refuses_what_the_caller_does_not_cover(self):
        cases = [
            {"capability": "events.manage"},  # not held
            {"capability": "members.view", "scope": "all"},  # held at led_groups only
            # held at groups(A, B), not covering C
            {"capability": "members.edit", "scope": "groups", "groups": [self.group_c.pk]},
        ]
        for grant in cases:
            response = self.call(self.editor, "post", "/roles", {"name": "X", "grants": [grant]})
            self.assertEqual(response.status_code, 403, grant)
            self.assertIn(
                "Du kannst keine Rechte vergeben, die du selbst nicht hast",
                response.json()["detail"],
            )
        self.assertIn("(bestimmte Gruppen: C)", response.json()["detail"])
        self.assertFalse(Role.objects.filter(name="X").exists())

    def test_create_validates_the_grants(self):
        cases = [
            ({"capability": "nope.nothing"}, "Unbekanntes Recht."),
            ({"capability": "kompass.use"}, "Der Kompass-Zugang wird am Konto vergeben"),
            ({"capability": "ledgers.manage", "scope": "all"}, "hat keinen Umfang"),
            (
                {"capability": "members.view", "scope": "own"},
                "kann nicht mit diesem Umfang vergeben werden",
            ),
            ({"capability": "members.view"}, "kann nicht mit diesem Umfang vergeben werden"),
            ({"capability": "members.view", "scope": "groups"}, "Nenne die Gruppen"),
            (
                {"capability": "members.view", "scope": "led_groups", "groups": [self.group_a.pk]},
                "Nenne die Gruppen",
            ),
        ]
        for grant, message in cases:
            response = self.call(self.editor, "post", "/roles", {"name": "X", "grants": [grant]})
            self.assertEqual(response.status_code, 422, grant)
            self.assertIn(message, str(response.json()), grant)
        twice = [{"capability": "ledgers.manage"}, {"capability": "ledgers.manage"}]
        response = self.call(self.editor, "post", "/roles", {"name": "X", "grants": twice})
        self.assertEqual(response.status_code, 422)
        self.assertIn("zweimal mit demselben Umfang", str(response.json()))
        unknown = {"capability": "members.edit", "scope": "groups", "groups": [999999]}
        response = self.call(self.editor, "post", "/roles", {"name": "X", "grants": [unknown]})
        self.assertEqual(response.status_code, 422)
        self.assertIn("Unbekannte Gruppe.", str(response.json()))

    def test_create_refuses_a_taken_name(self):
        response = self.call(self.editor, "post", "/roles", {"name": "Zugang"})
        self.assertEqual(response.status_code, 422)

    def test_names_the_database_holds_equal_are_taken(self):
        """Decided by the database, as for the import: on MariaDB regardless
        of case, accents and trailing spaces. Skipped where the database tells
        them apart (SQLite)."""
        role = self.role("ledgers.manage")
        for name in ("zugang", "Zügang", "Zugang "):
            with self.subTest(name=name):
                if not Role.objects.filter(name=name).exists():  # pragma: no cover
                    self.skipTest("this database tells these names apart")
                response = self.call(self.editor, "post", "/roles", {"name": name})
                self.assertEqual(response.status_code, 422, response.content)
                self.assertIn("name", response.json()["errors"])
                response = self.call(self.editor, "patch", f"/roles/{role.pk}", {"name": name})
                self.assertEqual(response.status_code, 422, response.content)
        self.assertEqual(Role.objects.get(pk=role.pk).name, "Kasse")

    def test_the_names_the_import_falls_back_to_are_refused(self):
        role = self.role("ledgers.manage")
        for name in (
            "Kasse (Import)",
            "Kasse (Import 2)",
            "kasse (import)",
            "Kasse (IMPORT 3)",
            " ~auth.group:3",
            "~Kasse",
        ):
            response = self.call(self.editor, "post", "/roles", {"name": name})
            self.assertEqual(response.status_code, 422, name)
            self.assertIn("name", response.json()["errors"], name)
            response = self.call(self.editor, "patch", f"/roles/{role.pk}", {"name": name})
            self.assertEqual(response.status_code, 422, name)
        self.assertEqual(Role.objects.get(pk=role.pk).name, "Kasse")
        # Only as a suffix or a prefix.
        self.ok(self.call(self.editor, "post", "/roles", {"name": "Import (Import) Kurs"}), 201)

    def test_create_records_the_template(self):
        body = self.ok(
            self.call(self.editor, "post", "/roles", {"name": "X", "template": "kompass"}), 201
        )
        self.assertEqual(Role.objects.get(pk=body["id"]).template, "kompass")
        response = self.call(self.editor, "post", "/roles", {"name": "Y", "template": "nope"})
        self.assertEqual(response.status_code, 422)
        self.assertIn("template", response.json()["errors"])

    def test_writes_take_roles_manage(self):
        role = self.role("ledgers.manage")
        assignment = assign(role, user=self.nobody)
        calls = [
            ("post", "/roles", {"name": "X"}),
            ("patch", f"/roles/{role.pk}", {"name": "Y"}),
            ("delete", f"/roles/{role.pk}", None),
            ("post", f"/roles/{role.pk}/assignments", {"user_id": self.nobody.pk}),
            ("patch", f"/roles/{role.pk}/assignments/{assignment.pk}", {"comment": "x"}),
            ("delete", f"/roles/{role.pk}/assignments/{assignment.pk}", None),
            ("get", "/subjects?q=a", None),
        ]
        for method, path, payload in calls:
            self.assertEqual(self.call(self.viewer, method, path, payload).status_code, 403, path)

    def test_change_name_description_and_grants(self):
        role = self.role("ledgers.manage")
        body = self.ok(
            self.call(
                self.editor,
                "patch",
                f"/roles/{role.pk}",
                {
                    "name": "Kasse neu",
                    "description": "neu",
                    "grants": [{"capability": "members.view", "scope": "led_groups"}],
                },
            )
        )
        self.assertEqual(body["name"], "Kasse neu")
        self.assertEqual(body["description"], "neu")
        self.assertEqual([g["capability"] for g in body["grants"]], ["members.view"])
        # Without grants, they stay.
        body = self.ok(self.call(self.editor, "patch", f"/roles/{role.pk}", {"name": "Kasse"}))
        self.assertEqual([g["capability"] for g in body["grants"]], ["members.view"])

    def test_change_refuses_new_grants_the_caller_does_not_cover(self):
        role = self.role("ledgers.manage")
        response = self.call(
            self.editor, "patch", f"/roles/{role.pk}", {"grants": [{"capability": "events.manage"}]}
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual([str(g) for g in role.grants.all()], ["ledgers.manage"])

    def test_a_role_with_rights_the_caller_lacks_stays_untouched(self):
        role = self.role("ledgers.manage", "events.manage")
        assignment = assign(role, user=self.nobody)
        for method, path, payload in [
            ("patch", f"/roles/{role.pk}", {"name": "Y"}),
            ("delete", f"/roles/{role.pk}", None),
            ("post", f"/roles/{role.pk}/assignments", {"user_id": self.viewer.pk}),
            ("patch", f"/roles/{role.pk}/assignments/{assignment.pk}", {"comment": "x"}),
            ("delete", f"/roles/{role.pk}/assignments/{assignment.pk}", None),
        ]:
            response = self.call(self.editor, method, path, payload)
            self.assertEqual(response.status_code, 403, path)
            self.assertIn("Termine verwalten", response.json()["detail"])
        self.assertTrue(Role.objects.filter(pk=role.pk, name="Kasse").exists())

    def test_imported_roles_are_changed_where_they_come_from(self):
        role = self.role("ledgers.manage", origin="auth.group:7")
        for method, payload in (("patch", {"name": "Y"}), ("delete", None)):
            response = self.call(self.editor, method, f"/roles/{role.pk}", payload)
            self.assertEqual(response.status_code, 422)
            self.assertIn("übernommen wurde", str(response.json()))

    def test_imported_roles_are_not_assigned_by_hand(self):
        """The import changes their grants and deletes them with their source,
        and a finance role's holders are read from the finance roles."""
        for origin in (
            "auth.group:7",
            "auth.user:3",
            "auth.user:3:combined",
            "members.permissiongroup:2",
            "finance.role:kassenwart",
        ):
            role = self.role("ledgers.manage", name=origin, origin=origin)
            # One made by hand before, say: it is not changed here either.
            made = assign(role, user=self.viewer)
            path = f"/roles/{role.pk}/assignments"
            response = self.call(self.editor, "post", path, {"user_id": self.nobody.pk})
            self.assertEqual(response.status_code, 422, origin)
            self.assertIn("Vergib sie dort", str(response.json()))
            for method, payload in (("patch", {"valid_to": None}), ("delete", None)):
                response = self.call(self.editor, method, f"{path}/{made.pk}", payload)
                self.assertEqual(response.status_code, 422, origin)
            body = self.ok(self.call(self.editor, "get", f"/roles/{role.pk}"))
            self.assertFalse(body["permissions"]["assign"])
            self.assertEqual(
                body["assignments"][0]["permissions"], {"change": False, "delete": False}
            )
        self.assertFalse(RoleAssignment.objects.filter(user=self.nobody).exclude(role=self.kompass))

    def test_delete_a_role(self):
        role = self.role("ledgers.manage")
        assign(role, user=self.nobody)
        self.ok(self.call(self.editor, "delete", f"/roles/{role.pk}"), 204)
        self.assertFalse(Role.objects.filter(pk=role.pk).exists())
        self.assertFalse(RoleAssignment.objects.filter(role_id=role.pk).exists())

    def test_a_superuser_may_do_everything_but_grant_kompass_use(self):
        root = User.objects.create_superuser("root", password="secret")
        assign(self.kompass, user=root)
        role = self.role("events.manage", "audit.view")
        self.ok(
            self.call(
                root, "patch", f"/roles/{role.pk}", {"grants": [{"capability": "feedback.manage"}]}
            )
        )
        response = self.call(
            root, "post", "/roles", {"name": "X", "grants": [{"capability": "kompass.use"}]}
        )
        self.assertEqual(response.status_code, 422)

    # --- assignments -------------------------------------------------------------

    def test_assign_to_an_account_a_member_and_a_group(self):
        role = self.role("ledgers.manage")
        start = TODAY + datetime.timedelta(days=3)
        end = TODAY + datetime.timedelta(days=30)
        for subject in (
            {"user_id": self.nobody.pk},
            {"member_id": self.member_a.pk},
            {
                "group_id": self.group_a.pk,
                "valid_from": str(start),
                "valid_to": str(end),
                "comment": "Saison",
            },
        ):
            self.ok(self.call(self.editor, "post", f"/roles/{role.pk}/assignments", subject), 201)
        rows = RoleAssignment.objects.filter(role=role)
        self.assertEqual(rows.count(), 3)
        self.assertTrue(all(r.source == RoleAssignment.MANUAL for r in rows))
        seasonal = rows.get(group=self.group_a)
        self.assertEqual(
            (seasonal.valid_from, seasonal.valid_to, seasonal.comment), (start, end, "Saison")
        )
        self.assertEqual(rows.get(user=self.nobody).valid_from, TODAY)
        body = self.ok(self.call(self.editor, "get", f"/roles/{role.pk}"))
        self.assertFalse(
            next(a for a in body["assignments"] if a["subject"]["kind"] == "group")["active"]
        )
        # The account holds the role's grants now.
        self.assertIn(
            "ledgers.manage",
            self.client.get("/api/members/me", **self.auth(self.nobody)).json()["grants"],
        )

    def test_an_assignment_names_exactly_one_known_subject(self):
        role = self.role("ledgers.manage")
        path = f"/roles/{role.pk}/assignments"
        for payload, field in (
            ({}, "subject"),
            ({"user_id": self.nobody.pk, "group_id": self.group_a.pk}, "subject"),
            ({"user_id": 999999}, "user_id"),
            ({"group_id": 999999}, "group_id"),
            ({"member_id": 999999}, "member_id"),
            # A registration is not a member yet.
            ({"member_id": self.registration_a.pk}, "member_id"),
        ):
            response = self.call(self.editor, "post", path, payload)
            self.assertEqual(response.status_code, 422, payload)
            self.assertIn(field, str(response.json()))
        later = TODAY + datetime.timedelta(days=30)
        response = self.call(
            self.editor,
            "post",
            path,
            {"user_id": self.nobody.pk, "valid_from": str(later), "valid_to": str(TODAY)},
        )
        self.assertEqual(response.status_code, 422)
        self.assertIn("valid_to", str(response.json()))

    def test_an_assignment_does_not_start_in_the_past(self):
        role = self.role("ledgers.manage")
        yesterday = TODAY - datetime.timedelta(days=1)
        path = f"/roles/{role.pk}/assignments"
        response = self.call(
            self.editor, "post", path, {"user_id": self.nobody.pk, "valid_from": str(yesterday)}
        )
        self.assertEqual(response.status_code, 422)
        self.assertIn("valid_from", response.json()["errors"])
        self.assertFalse(RoleAssignment.objects.filter(role=role).exists())
        # Nor is a start moved into the past, earlier or later than it was.
        assignment = assign(role, user=self.nobody, valid_from=TODAY - datetime.timedelta(days=9))
        for day in (10, 3):
            start = TODAY - datetime.timedelta(days=day)
            response = self.call(
                self.editor, "patch", f"{path}/{assignment.pk}", {"valid_from": str(start)}
            )
            self.assertEqual(response.status_code, 422, day)
        assignment.refresh_from_db()
        self.assertEqual(assignment.valid_from, TODAY - datetime.timedelta(days=9))

    def test_the_implicit_roles_are_not_assigned(self):
        base = Role.objects.create(name="Kompass", origin=BASE_ROLE)
        response = self.call(
            self.editor, "post", f"/roles/{base.pk}/assignments", {"user_id": self.nobody.pk}
        )
        self.assertEqual(response.status_code, 422)
        self.assertIn("ohne Zuweisung", str(response.json()))

    def test_end_change_and_delete_an_assignment(self):
        role = self.role("ledgers.manage")
        assignment = assign(role, user=self.nobody, valid_from=TODAY - datetime.timedelta(days=10))
        path = f"/roles/{role.pk}/assignments/{assignment.pk}"
        body = self.ok(
            self.call(self.editor, "patch", path, {"valid_to": str(TODAY), "comment": "Ende"})
        )
        row = next(a for a in body["assignments"] if a["id"] == assignment.pk)
        self.assertEqual((row["valid_to"], row["comment"]), (str(TODAY), "Ende"))
        # Reopened, from today.
        self.ok(self.call(self.editor, "patch", path, {"valid_to": None, "valid_from": None}))
        assignment.refresh_from_db()
        self.assertEqual((assignment.valid_from, assignment.valid_to), (TODAY, None))
        response = self.call(
            self.editor, "patch", path, {"valid_to": str(TODAY - datetime.timedelta(days=1))}
        )
        self.assertEqual(response.status_code, 422)
        body = self.ok(self.call(self.editor, "delete", path))
        self.assertEqual(body["assignments"], [])

    def test_only_assignments_made_by_hand_are_changed(self):
        role = self.role("ledgers.manage")
        for source in (RoleAssignment.MIGRATION, RoleAssignment.OIDC):
            assignment = assign(role, user=self.nobody, source=source)
            path = f"/roles/{role.pk}/assignments/{assignment.pk}"
            for method, payload in (("patch", {"comment": "x"}), ("delete", None)):
                response = self.call(self.editor, method, path, payload)
                self.assertEqual(response.status_code, 422, source)
        other = self.role("ledgers.manage", name="Andere")
        mine = assign(other, user=self.nobody)
        response = self.call(self.editor, "delete", f"/roles/{role.pk}/assignments/{mine.pk}")
        self.assertEqual(response.status_code, 404)

    # --- validity and the caller's own cover -------------------------------------

    def holder_until(self, end, *later):
        """An account that assigns roles and holds ``events.manage`` until
        ``end``, and through ``later`` (``(start, end)`` pairs) after."""
        user = self.account("befristet", "roles.manage")
        held = make_role("events.manage", name="Termine")
        assign(held, user=user, valid_to=end)
        for start, until in later:
            assign(held, user=user, valid_from=start, valid_to=until)
        return user, held.assignments.get(valid_from=TODAY)

    def test_an_assignment_ends_when_the_callers_cover_does(self):
        day = datetime.timedelta(days=1)
        holder, own = self.holder_until(TODAY + day)
        role = self.role("events.manage", name="Termine verteilen")
        path = f"/roles/{role.pk}/assignments"
        for payload in (
            {"user_id": holder.pk},
            {"user_id": self.nobody.pk},
            {"user_id": self.nobody.pk, "valid_to": str(TODAY + 2 * day)},
        ):
            response = self.call(holder, "post", path, payload)
            self.assertEqual(response.status_code, 422, payload)
            self.assertIn((TODAY + day).strftime("%d.%m.%Y"), str(response.json()))
        self.assertFalse(RoleAssignment.objects.filter(role=role).exists())
        self.ok(
            self.call(holder, "post", path, {"user_id": self.nobody.pk, "valid_to": str(TODAY)}),
            201,
        )
        # A role the holder holds itself: its own assignment is not extended.
        held_path = f"/roles/{own.role_id}/assignments"
        for payload in ({"valid_to": None}, {"valid_to": str(TODAY + 5 * day)}):
            response = self.call(holder, "patch", f"{held_path}/{own.pk}", payload)
            self.assertEqual(response.status_code, 422, payload)
        response = self.call(holder, "post", held_path, {"user_id": holder.pk})
        self.assertEqual(response.status_code, 422)
        own.refresh_from_db()
        self.assertEqual(own.valid_to, TODAY + day)
        # Bringing the end forward, or a comment, is fine.
        self.ok(self.call(holder, "patch", f"{held_path}/{own.pk}", {"comment": "Saison"}))
        self.ok(self.call(holder, "patch", f"{held_path}/{own.pk}", {"valid_to": str(TODAY)}))

    def test_a_comment_on_an_assignment_beyond_the_cover_may_change(self):
        holder, _own = self.holder_until(TODAY)
        role = self.role("events.manage", name="Termine verteilen")
        other = assign(role, user=self.nobody)
        path = f"/roles/{role.pk}/assignments/{other.pk}"
        self.ok(self.call(holder, "patch", path, {"comment": "x"}))
        response = self.call(holder, "patch", path, {"valid_from": str(TODAY)})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            self.call(holder, "patch", path, {"valid_to": None}).status_code, 200
        )  # no change of the end
        # Ending it needs no cover beyond today.
        self.ok(self.call(holder, "patch", path, {"valid_to": str(TODAY)}))

    def test_a_later_assignment_continues_the_cover(self):
        day = datetime.timedelta(days=1)
        holder, _own = self.holder_until(
            TODAY + day, (TODAY + 2 * day, TODAY + 9 * day), (TODAY + 5 * day, None)
        )
        role = self.role("events.manage", name="Termine verteilen")
        path = f"/roles/{role.pk}/assignments"
        self.ok(self.call(holder, "post", path, {"user_id": self.nobody.pk}), 201)

    def test_a_gap_in_the_cover_ends_it(self):
        day = datetime.timedelta(days=1)
        holder, _own = self.holder_until(TODAY + day, (TODAY + 3 * day, None))
        role = self.role("events.manage", name="Termine verteilen")
        path = f"/roles/{role.pk}/assignments"
        response = self.call(holder, "post", path, {"user_id": self.nobody.pk})
        self.assertEqual(response.status_code, 422)
        self.assertIn((TODAY + day).strftime("%d.%m.%Y"), str(response.json()))

    def test_cover_through_the_callers_member_and_groups_counts(self):
        day = datetime.timedelta(days=1)
        self.leader.user = self.editor
        self.leader.save()
        assign(make_role("roles.manage", name="Rollen"), user=self.editor)
        held = make_role("events.manage", name="Termine")
        assign(held, member=self.leader, valid_to=TODAY + day)
        assign(held, group=self.group_c, valid_from=TODAY + 2 * day, valid_to=TODAY + 3 * day)
        role = self.role("events.manage", name="Termine verteilen")
        response = self.call(
            self.editor, "post", f"/roles/{role.pk}/assignments", {"user_id": self.nobody.pk}
        )
        self.assertEqual(response.status_code, 422)
        self.assertIn((TODAY + 3 * day).strftime("%d.%m.%Y"), str(response.json()))

    def test_a_superuser_has_no_end(self):
        root = User.objects.create_superuser("root", password="secret")
        assign(self.kompass, user=root, valid_to=TODAY)
        role = self.role("events.manage", name="Termine verteilen")
        self.ok(
            self.call(root, "post", f"/roles/{role.pk}/assignments", {"user_id": self.nobody.pk}),
            201,
        )

    def test_grants_added_to_an_assigned_role_may_not_outlast_the_callers_cover(self):
        """Assigning a role without grants, then adding grants, hands them
        out as much as assigning the role with them: each assignment in force
        or starting later must end by the end of the caller's cover."""
        day = datetime.timedelta(days=1)
        holder, _own = self.holder_until(TODAY + day)
        role = self.role(name="Leer")
        path = f"/roles/{role.pk}/assignments"
        self.ok(self.call(holder, "post", path, {"user_id": holder.pk}), 201)
        self.ok(self.call(holder, "post", path, {"group_id": self.group_c.pk}), 201)
        self.ok(
            self.call(holder, "post", path, {"user_id": self.nobody.pk, "valid_to": str(TODAY)}),
            201,
        )
        assign(role, member=self.member_a, valid_from=TODAY - 2 * day, valid_to=TODAY - day)
        grants = {"grants": [{"capability": "events.manage"}]}
        response = self.call(holder, "patch", f"/roles/{role.pk}", grants)
        self.assertEqual(response.status_code, 422)
        message = str(response.json())
        # Named as the caller may: the account by its id, the group by its name.
        for part in ((TODAY + day).strftime("%d.%m.%Y"), f"Konto {holder.pk}", "C (ohne Ende)"):
            self.assertIn(part, message)
        self.assertNotIn(f"Konto {self.nobody.pk}", message)
        self.assertNotIn("Mitglied", message)
        self.assertFalse(role.grants.exists())
        # Other changes, and grants the role has already, need no such check.
        self.ok(self.call(holder, "patch", f"/roles/{role.pk}", {"description": "x", "grants": []}))
        # Ended by then, the assignments may get the grants.
        for assignment in RoleAssignment.objects.filter(role=role, valid_to__isnull=True):
            change = {"valid_to": str(TODAY + day)}
            self.ok(self.call(holder, "patch", f"{path}/{assignment.pk}", change))
        self.ok(self.call(holder, "patch", f"/roles/{role.pk}", grants))
        self.assertEqual(list(role.grants.values_list("capability", flat=True)), ["events.manage"])
        # Taking grants away reaches no one for longer.
        RoleAssignment.objects.filter(role=role).update(valid_to=None)
        self.ok(self.call(holder, "patch", f"/roles/{role.pk}", {"grants": []}))

    def test_grants_added_name_a_member_holding_the_role_as_the_caller_may(self):
        day = datetime.timedelta(days=1)
        holder, _own = self.holder_until(TODAY + day)
        role = self.role(name="Leer")
        assign(role, member=self.member_a, valid_to=TODAY + 2 * day)
        response = self.call(
            holder, "patch", f"/roles/{role.pk}", {"grants": [{"capability": "events.manage"}]}
        )
        self.assertEqual(response.status_code, 422)
        until = (TODAY + 2 * day).strftime("%d.%m.%Y")
        self.assertIn(f"Mitglied {self.member_a.pk} (bis {until})", str(response.json()))

    def test_grants_added_are_checked_not_those_the_role_keeps(self):
        """A role with a grant the caller holds for a while only, assigned
        without an end: a grant the caller holds without an end may be added,
        one it holds for a while only may not."""
        day = datetime.timedelta(days=1)
        holder, _own = self.holder_until(TODAY + day)
        assign(make_role("ledgers.manage", name="Konten dauerhaft"), user=holder)
        role = self.role("events.manage", name="Termine verteilen")
        assign(role, user=self.nobody)
        kept = {"capability": "events.manage"}
        added = {"grants": [kept, {"capability": "ledgers.manage"}]}
        self.ok(self.call(holder, "patch", f"/roles/{role.pk}", added))
        self.assertEqual(
            sorted(role.grants.values_list("capability", flat=True)),
            ["events.manage", "ledgers.manage"],
        )
        other = self.role("ledgers.manage", name="Konten verteilen")
        assign(other, user=self.nobody)
        response = self.call(
            holder,
            "patch",
            f"/roles/{other.pk}",
            {"grants": [kept, {"capability": "ledgers.manage"}]},
        )
        self.assertEqual(response.status_code, 422)
        self.assertIn((TODAY + day).strftime("%d.%m.%Y"), str(response.json()))

    def test_writes_lock_the_role_before_checking_it(self):
        """Two writes to a role at once, say assigning it without an end and
        adding grants, each check the role's grants against its assignments:
        the role's row is locked before the checks, so the second waits for
        the first and checks what it wrote."""
        if not connection.features.has_select_for_update:  # pragma: no cover
            self.skipTest("this database locks no rows")
        role = self.role("ledgers.manage", name="Gesperrt")
        mine = assign(role, user=self.nobody)
        locked, table = [], connection.ops.quote_name(Role._meta.db_table)

        def checking(check):
            def wrapper(*args, **kwargs):
                sql = [q["sql"] for q in queries.captured_queries]
                locked.append(
                    any(
                        "FOR UPDATE" in q and table in q.split("FOR UPDATE")[0]
                        for q in sql
                    )
                )
                return check(*args, **kwargs)

            return wrapper

        writes = (
            ("patch", f"/roles/{role.pk}", {"grants": [{"capability": "ledgers.manage"}]}, 200),
            ("post", f"/roles/{role.pk}/assignments", {"user_id": self.viewer.pk}, 201),
            ("patch", f"/roles/{role.pk}/assignments/{mine.pk}", {"valid_to": str(TODAY)}, 200),
            ("delete", f"/roles/{role.pk}/assignments/{mine.pk}", None, 200),
        )
        for method, path, payload, status in writes:
            with self.subTest(method=method, path=path):
                locked.clear()
                with (
                    CaptureQueriesContext(connection) as queries,
                    mock.patch.object(guards, "check_covered", checking(guards.check_covered)),
                ):
                    self.ok(self.call(self.editor, method, path, payload), status)
                self.assertTrue(locked)
                self.assertTrue(all(locked), locked)

    # --- subjects ----------------------------------------------------------------

    def test_subjects_are_searched_by_every_word(self):
        body = self.ok(self.call(self.editor, "get", "/subjects?q=Anna Test"))
        self.assertEqual([m["name"] for m in body["members"]], [self.member_a.name])
        self.assertEqual(body["users"], [])
        body = self.ok(self.call(self.editor, "get", "/subjects?q=leit"))
        self.assertEqual([u["name"] for u in body["users"]], ["leiter", "tourleiter"])
        body = self.ok(self.call(self.editor, "get", "/subjects?q=B"))
        self.assertIn({"kind": "group", "id": self.group_b.pk, "name": "B"}, body["groups"])

    def test_subjects_are_only_what_the_caller_may_see(self):
        picker = self.account("picker", "roles.manage", "members.list@led_groups")
        self.leader.user = picker
        self.leader.save()
        body = self.ok(self.call(picker, "get", "/subjects?q=a"))
        self.assertEqual(body["users"], [])
        # The leader leads A: Anna and Clara, not Bert of B.
        self.assertEqual(
            {m["name"] for m in body["members"]}, {self.member_a.name, self.member_ab.name}
        )
        self.assertIn(self.group_a.pk, {g["id"] for g in body["groups"]})
        # A registration is never offered.
        self.assertNotIn(
            self.registration_a.name,
            str(self.ok(self.call(self.editor, "get", "/subjects?q=Dora"))),
        )
