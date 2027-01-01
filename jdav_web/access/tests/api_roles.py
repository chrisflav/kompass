"""The role editor's API: ``/api/access/…``. Its answers are in German, the
deployment's language."""

import datetime

from contrib.testing import ApiTestMixin
from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from .. import capabilities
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
        names = [g["name"] for g in body["groups"]]
        self.assertEqual(names, sorted(names))
        self.assertLessEqual({"A", "B", "C"}, set(names))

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
        assign(role, member=self.registration_a)  # unconfirmed members are named too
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
                ("member", self.registration_a.name),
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
        # But they may be assigned by hand.
        self.ok(
            self.call(
                self.editor, "post", f"/roles/{role.pk}/assignments", {"user_id": self.nobody.pk}
            ),
            201,
        )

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
            {"member_id": self.registration_a.pk},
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
        ):
            response = self.call(self.editor, "post", path, payload)
            self.assertEqual(response.status_code, 422, payload)
            self.assertIn(field, str(response.json()))
        response = self.call(
            self.editor,
            "post",
            path,
            {"user_id": self.nobody.pk, "valid_from": "2027-02-01", "valid_to": "2027-01-01"},
        )
        self.assertEqual(response.status_code, 422)
        self.assertIn("valid_to", str(response.json()))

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

    # --- subjects ----------------------------------------------------------------

    def test_subjects_are_searched_by_every_word(self):
        body = self.ok(self.call(self.editor, "get", "/subjects?q=Anna Test"))
        self.assertEqual([m["name"] for m in body["members"]], [self.member_a.name])
        self.assertEqual(body["users"], [])
        body = self.ok(self.call(self.editor, "get", "/subjects?q=leit"))
        self.assertEqual([u["name"] for u in body["users"]], ["leiter", "tourleiter"])
        body = self.ok(self.call(self.editor, "get", "/subjects?q=B"))
        self.assertIn({"kind": "group", "id": self.group_b.pk, "name": "B"}, body["groups"])
