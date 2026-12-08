"""The account and group API checks the permissions the classic admin checks.

``logindata.admin`` unregisters Django's own ``User`` and ``Group`` admins and
registers ``LoginDatumAdmin`` and ``AuthGroupAdmin`` on the ``LoginDatum`` and
``AuthGroup`` proxy models. Django gives a proxy model permissions of its own,
so the admin checks ``logindata.*_logindatum`` and ``logindata.*_authgroup``,
and those are what deployments' permission groups grant. The API gates on the
same ones: an account manager holding them through a group, as in production,
can use every route, while ``auth.*_user`` and ``auth.*_group`` grant nothing.
"""

import datetime
import uuid
from contextlib import nullcontext

from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from logindata.models import AuthGroup
from oauth2_provider.models import get_access_token_model
from oauth2_provider.models import get_application_model

Application = get_application_model()
AccessToken = get_access_token_model()

ACTIONS = ("view", "add", "change", "delete")
PROXY_PERMISSIONS = [
    ("logindata", "{}_{}".format(action, model))
    for model in ("logindatum", "authgroup")
    for action in ACTIONS
]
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


class AccountManagementPermissionsTestCase(TestCase):
    def setUp(self):
        self.application = Application.objects.create(
            name="logindata-client",
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_PASSWORD,
            client_secret="test-secret",
        )
        self.managers = AuthGroup.objects.create(name="Verwaltung")
        self.managers.permissions.add(*permissions(PROXY_PERMISSIONS))
        self.manager = self.staff_in_group("verwaltung", self.managers)
        self.legacy = AuthGroup.objects.create(name="Alte Rechte")
        self.legacy.permissions.add(*permissions(AUTH_PERMISSIONS))
        self.legacy_manager = self.staff_in_group("altverwaltung", self.legacy)
        self.subject = User.objects.create_user("subject", password="secret")
        self.group = AuthGroup.objects.create(name="Jugendleiter")

    def staff_in_group(self, username, group):
        user = User.objects.create_user(username, password="secret", is_staff=True)
        user.groups.add(group)
        return user

    def auth(self, user):
        token = AccessToken.objects.create(
            user=user,
            application=self.application,
            token="tok-{}-{}".format(user.username, uuid.uuid4().hex[:8]),
            expires=timezone.now() + datetime.timedelta(days=1),
            scope="read write kompass-api",
        )
        return {"HTTP_AUTHORIZATION": "Bearer {}".format(token.token)}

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
        self.managers.permissions.remove(*permissions([("logindata", "delete_logindatum")]))
        lacking = permissions([("logindata", "delete_logindatum")])[0]
        self.group.permissions.add(lacking)
        message = _("You cannot grant permissions you do not hold yourself: %(permissions)s") % {
            "permissions": "logindata.delete_logindatum"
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
        self.managers.permissions.remove(*permissions([("logindata", "delete_logindatum")]))
        self.subject.user_permissions.add(*permissions([("logindata", "delete_logindatum")]))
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

    def test_creating_an_account_needs_the_change_permission_too(self):
        # Django's UserAdmin refuses its add view without the change permission.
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
        group.permissions.add(
            *permissions([("logindata", "{}_{}".format(action, m)) for m in READ_MODELS])
        )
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
