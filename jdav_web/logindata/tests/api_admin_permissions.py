"""The account and group API checks the permissions the classic admin checks.

``logindata.admin`` unregisters Django's own ``User`` and ``Group`` admins and
registers ``LoginDatumAdmin`` and ``AuthGroupAdmin`` on the ``LoginDatum`` and
``AuthGroup`` proxy models. Django gives a proxy model permissions of its own,
so the admin checks ``logindata.*_logindatum`` and ``logindata.*_authgroup``,
and those are what deployments' permission groups grant. The API gates on the
same ones: an account manager holding them through a group, as in production,
can use every route, while ``auth.*_user`` and ``auth.*_group`` grant nothing.
"""

from contextlib import nullcontext

from contrib.testing import ApiTestMixin
from contrib.testing import hybridmethod
from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.test import TestCase
from django.utils.translation import gettext_lazy as _
from logindata.models import AuthGroup

ACTIONS = ("view", "add", "change", "delete")
PROXY_PERMISSIONS = [
    ("logindata", "{}_{}".format(action, model))
    for model in ("logindatum", "authgroup")
    for action in ACTIONS
]
#: Editing permission groups is ``roles.manage``, which is also the member
#: access list editors' right: a permission group grants it with all of them.
ROLE_EDITORS = [
    ("members", "{}_{}".format(action, model))
    for model in ("permissionmember", "permissiongroup")
    for action in ACTIONS
]
#: The registration passwords are one capability, viewing included.
REGISTRATION_PASSWORDS = [("logindata", f"{action}_registrationpassword") for action in ACTIONS]
#: What reading or managing the accounts, groups and registration passwords
#: takes: the capabilities are one right each, so a group grants all of a
#: capability's codenames or none (a part is refused by the import).
READERS = {
    "view": [("logindata", "view_logindatum"), ("logindata", "view_authgroup")]
    + [("members", f"view_{model}") for model in ("permissionmember", "permissiongroup")]
    + REGISTRATION_PASSWORDS,
    "change": [
        ("logindata", f"{action}_{model}")
        for model in ("logindatum", "authgroup")
        for action in ("add", "change", "delete")
    ]
    + ROLE_EDITORS
    + REGISTRATION_PASSWORDS,
    # Adding only: no read route opens.
    "add": [("logindata", f"add_{model}") for model in ("logindatum", "authgroup")]
    + [("members", f"add_{model}") for model in ("permissionmember", "permissiongroup")]
    + [("logindata", "add_registrationpassword")],
}
AUTH_PERMISSIONS = [
    ("auth", "{}_{}".format(action, model)) for model in ("user", "group") for action in ACTIONS
]
PASSWORD = "noch-ein-langes-pw-7"
READ_MODELS = ("logindatum", "authgroup", "registrationpassword")


def permissions(pairs):
    return [
        Permission.objects.get(content_type__app_label=app_label, codename=codename)
        for app_label, codename in pairs
    ]


class AccountManagementPermissionsTestCase(ApiTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.managers = AuthGroup.objects.create(name="Verwaltung")
        cls.managers.permissions.add(*permissions(PROXY_PERMISSIONS + ROLE_EDITORS))
        cls.manager = cls.staff_in_group("verwaltung", cls.managers)
        cls.legacy = AuthGroup.objects.create(name="Alte Rechte")
        cls.legacy.permissions.add(*permissions(AUTH_PERMISSIONS))
        cls.legacy_manager = cls.staff_in_group("altverwaltung", cls.legacy)
        cls.subject = User.objects.create_user("subject", password="secret")
        cls.group = AuthGroup.objects.create(name="Jugendleiter")

    @hybridmethod
    def staff_in_group(self, username, group):
        user = User.objects.create_user(username, password="secret", is_staff=True)
        user.groups.add(group)
        return user

    def request(self, method, path, payload=None, **headers):
        if payload is None:
            return getattr(self.client, method)(path, **headers)
        return getattr(self.client, method)(
            path, data=payload, content_type="application/json", **headers
        )

    def routes(self):
        """Every user and group route, with a payload it accepts, and the status it answers."""
        users = "/api/logindata/users"
        subject = "{}/{}".format(users, self.subject.pk)
        groups = "/api/logindata/permission-groups"
        group = "{}/{}".format(groups, self.group.pk)
        password = {"new_password1": PASSWORD, "new_password2": PASSWORD}
        return [
            ("get", users, None, 200),
            ("post", users, {"username": "neu", "password1": PASSWORD, "password2": PASSWORD}, 201),
            ("get", subject, None, 200),
            ("patch", subject, {"is_active": True, "group_ids": [self.group.pk]}, 200),
            ("post", subject + "/set-password", password, 200),
            ("post", subject + "/reset-two-factor", None, 200),
            ("get", groups, None, 200),
            ("post", groups, {"name": "Kasse", "permission_ids": []}, 201),
            ("get", group, None, 200),
            ("patch", group, {"name": "Betreuer"}, 200),
            ("get", "/api/logindata/permissions", None, 200),
            ("delete", group, None, 204),
            ("delete", subject, None, 204),
        ]

    def test_the_proxy_permissions_through_a_group_open_every_route(self):
        headers = self.auth(self.manager)
        for method, path, payload, status in self.routes():
            with self.subTest(method=method, path=path):
                # Resetting the second factors is logged as a warning.
                resets = path.endswith("reset-two-factor")
                logs = self.assertLogs("logindata.api.admin_router", "WARNING")
                with logs if resets else nullcontext():
                    r = self.request(method, path, payload, **headers)
                self.assertEqual(r.status_code, status, r.content)
        self.assertFalse(User.objects.filter(pk=self.subject.pk).exists())
        self.assertFalse(AuthGroup.objects.filter(pk=self.group.pk).exists())

    def test_the_auth_permissions_open_no_route(self):
        headers = self.auth(self.legacy_manager)
        for method, path, payload, _status in self.routes():
            with self.subTest(method=method, path=path):
                r = self.request(method, path, payload, **headers)
                self.assertEqual(r.status_code, 403, r.content)
        self.assertTrue(User.objects.filter(pk=self.subject.pk).exists())
        self.assertTrue(AuthGroup.objects.filter(pk=self.group.pk).exists())
        self.assertFalse(User.objects.filter(username="neu").exists())

    def test_the_picker_offers_the_proxy_permissions(self):
        r = self.client.get("/api/logindata/permissions", **self.auth(self.manager))
        self.assertEqual(r.status_code, 200, r.content)
        codenames = {row["codename"] for row in r.json()}
        for app_label, codename in PROXY_PERMISSIONS:
            self.assertIn("{}.{}".format(app_label, codename), codenames)

    def test_held_proxy_permissions_can_be_handed_out(self):
        # The guard compares against the caller's group permissions, which are
        # reported under the proxy's app label just like the ones granted.
        held = permissions([("logindata", "view_logindatum"), ("logindata", "change_authgroup")])
        r = self.request(
            "post",
            "/api/logindata/permission-groups",
            {"name": "Helfer", "permission_ids": [p.pk for p in held]},
            **self.auth(self.manager),
        )
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(
            {p["codename"] for p in r.json()["permissions"]},
            {"logindata.view_logindatum", "logindata.change_authgroup"},
        )
        r = self.request(
            "patch",
            "/api/logindata/users/{}".format(self.subject.pk),
            {"group_ids": [self.managers.pk]},
            **self.auth(self.manager),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(list(self.subject.groups.all()), [self.managers])

    def test_proxy_permissions_the_caller_lacks_cannot_be_handed_out(self):
        lacking = permissions([("logindata", "create_personalaccesstoken")])[0]
        self.group.permissions.add(lacking)
        message = _("You cannot grant permissions you do not hold yourself: %(permissions)s") % {
            "permissions": "logindata.create_personalaccesstoken"
        }
        headers = self.auth(self.manager)
        r = self.request(
            "post",
            "/api/logindata/permission-groups",
            {"name": "Helfer", "permission_ids": [lacking.pk]},
            **headers,
        )
        self.assertEqual(r.status_code, 403, r.content)
        self.assertEqual(r.json()["detail"], str(message))
        r = self.request(
            "patch",
            "/api/logindata/users/{}".format(self.subject.pk),
            {"group_ids": [self.group.pk]},
            **headers,
        )
        self.assertEqual(r.status_code, 403, r.content)
        self.assertEqual(r.json()["detail"], str(message))
        self.assertFalse(self.subject.groups.exists())

    def test_an_account_with_proxy_permissions_the_caller_lacks_is_left_alone(self):
        self.subject.user_permissions.add(
            *permissions([("logindata", "create_personalaccesstoken")])
        )
        headers = self.auth(self.manager)
        url = "/api/logindata/users/{}".format(self.subject.pk)
        r = self.request("patch", url, {"is_active": False}, **headers)
        self.assertEqual(r.status_code, 403, r.content)
        r = self.request(
            "post",
            url + "/set-password",
            {"new_password1": PASSWORD, "new_password2": PASSWORD},
            **headers,
        )
        self.assertEqual(r.status_code, 403, r.content)
        self.subject.refresh_from_db()
        self.assertTrue(self.subject.is_active)
        self.assertTrue(self.subject.check_password("secret"))

    def test_part_of_the_account_codenames_is_none_of_them(self):
        # Managing accounts is one capability: a group holding only some of
        # its codenames grants none of it (the import lists that as a loss).
        self.managers.permissions.remove(*permissions([("logindata", "change_logindatum")]))
        payload = {"username": "neu", "password1": PASSWORD, "password2": PASSWORD}
        headers = self.auth(self.manager)
        r = self.request("post", "/api/logindata/users", payload, **headers)
        self.assertEqual(r.status_code, 403, r.content)
        self.assertFalse(User.objects.filter(username="neu").exists())
        self.managers.permissions.add(*permissions([("logindata", "change_logindatum")]))
        r = self.request("post", "/api/logindata/users", payload, **headers)
        self.assertEqual(r.status_code, 201, r.content)

    def read_routes(self):
        return [
            "/api/logindata/users",
            "/api/logindata/users/{}".format(self.subject.pk),
            "/api/logindata/permission-groups",
            "/api/logindata/permission-groups/{}".format(self.group.pk),
            "/api/logindata/permissions",
            "/api/logindata/registration-passwords",
        ]

    def reader(self, action):
        group = AuthGroup.objects.create(name="Nur {}".format(action))
        group.permissions.add(*permissions(READERS[action]))
        return self.staff_in_group("nur-{}".format(action), group)

    def test_view_or_change_opens_the_read_routes(self):
        # The admin's view gate admits view_* or change_*.
        for action in ("view", "change"):
            headers = self.auth(self.reader(action))
            for path in self.read_routes():
                with self.subTest(action=action, path=path):
                    r = self.client.get(path, **headers)
                    self.assertEqual(r.status_code, 200, r.content)

    def test_neither_view_nor_change_opens_no_read_route(self):
        headers = self.auth(self.reader("add"))
        for path in self.read_routes():
            with self.subTest(path=path):
                r = self.client.get(path, **headers)
                self.assertEqual(r.status_code, 403, r.content)
