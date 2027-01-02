"""End-to-end tests for the logindata administration API.

These cover the three model admins the SPA replaced: login accounts, permission
groups and the shared registration password. Each resource is walked through
its full list/create/read/update/delete cycle, and each is checked to refuse a
caller without the matching ``logindata.*`` permission — those are the same
permissions ``LoginDatumAdmin`` and ``AuthGroupAdmin`` check on their proxy
models.

The two places with behaviour rather than plumbing get their own cases: user
creation and password changes go through Django's own auth forms, so their
validators must surface as 422, and deleting a user must refuse to delete the
caller's own account.

None of it may raise the caller's own rights: a superuser's account and the
superuser flag are left to superusers, and a permission (directly or through a
rights group) can only be handed out by someone who holds it.
"""

from access import capabilities
from access.models import RoleAssignment
from access.tests.fixtures import assign
from access.tests.fixtures import make_role
from contrib.api.auth import NO_ACCESS
from contrib.testing import ApiTestMixin
from contrib.testing import grant_rights as grant
from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.test import override_settings
from django.test import TestCase
from django.utils import timezone
from django.utils import translation
from django.utils.translation import gettext_lazy as _
from logindata.models import AuthGroup
from logindata.models import RegistrationPassword
from logindata.rights import account_refusal
from logindata.rights import ACCOUNT_ROLES_NOT_HELD
from logindata.rights import MEMBER_RIGHTS
from logindata.rights import STRONGER_ACCOUNT
from mailer.models import EmailAddress
from members.models import DIVERSE
from members.models import Group as MemberGroup
from members.models import Member


class LogindataAdminApiTestCase(ApiTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.admin_user = User.objects.create_user(
            "logindataadmin", password="secret", is_staff=True
        )
        cls.superuser = User.objects.create_superuser("logindatasuper", password="secret")
        cls.target_superuser = User.objects.create_superuser("chef", password="secret")
        # Has Kompass access but no rights, so the refusals below are the rights checks.
        cls.plain_user = User.objects.create_user(
            "logindataplain", password="secret", is_staff=True
        )
        cls.subject = User.objects.create_user("subject", password="secret")
        cls.group = AuthGroup.objects.create(name="Jugendleiter")

    def as_admin(self, *perms):
        return self.auth(grant(self.admin_user, *perms))

    def post(self, path, payload, **headers):
        return self.client.post(path, data=payload, content_type="application/json", **headers)

    def patch(self, path, payload, **headers):
        return self.client.patch(path, data=payload, content_type="application/json", **headers)

    # --- users ------------------------------------------------------------

    def test_list_users(self):
        r = self.client.get("/api/logindata/users", **self.as_admin("logindata.view_logindatum"))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIn("subject", {row["username"] for row in r.json()})

    def test_list_users_forbidden(self):
        r = self.client.get("/api/logindata/users", **self.auth(self.plain_user))
        self.assertEqual(r.status_code, 403)

    def test_list_users_names_the_linked_member(self):
        # The list is the SPA's account overview, where an account is only
        # recognisable by the person behind it.
        member = Member.objects.create(
            prename="Hannah", lastname="Beckers", gender=DIVERSE, email="h@example.org"
        )
        member.user = self.subject
        member.save()

        r = self.client.get("/api/logindata/users", **self.as_admin("logindata.view_logindatum"))
        self.assertEqual(r.status_code, 200, r.content)
        row = next(row for row in r.json() if row["username"] == "subject")
        self.assertEqual(row["member_name"], member.name)

    def test_create_user(self):
        r = self.post(
            "/api/logindata/users",
            {
                "username": "neuling",
                "password1": "ein-langes-passwort-42",
                "password2": "ein-langes-passwort-42",
            },
            **self.as_admin("logindata.add_logindatum", "logindata.change_logindatum"),
        )
        self.assertEqual(r.status_code, 201, r.content)
        self.assertTrue(User.objects.filter(username="neuling").exists())

    def test_create_user_surfaces_form_errors(self):
        # Django's own UserCreationForm validates this, and its complaint has to
        # reach the client per field rather than as a 500.
        r = self.post(
            "/api/logindata/users",
            {"username": "neuling", "password1": "abc", "password2": "xyz"},
            **self.as_admin("logindata.add_logindatum", "logindata.change_logindatum"),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("password2", r.json()["errors"])
        self.assertFalse(User.objects.filter(username="neuling").exists())

    def test_create_user_rejects_a_forwarding_address(self):
        # mail to the login's personal address would reach the alias instead
        EmailAddress.objects.create(name="vorstand")
        r = self.post(
            "/api/logindata/users",
            {
                "username": "Vorstand",
                "password1": "ein-langes-passwort-42",
                "password2": "ein-langes-passwort-42",
            },
            **self.as_admin("logindata.add_logindatum", "logindata.change_logindatum"),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("username", r.json()["errors"])
        self.assertFalse(User.objects.filter(username="Vorstand").exists())

    def test_create_user_rejects_a_reserved_address(self):
        r = self.post(
            "/api/logindata/users",
            {
                "username": "abuse",
                "password1": "ein-langes-passwort-42",
                "password2": "ein-langes-passwort-42",
            },
            **self.as_admin("logindata.add_logindatum", "logindata.change_logindatum"),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("username", r.json()["errors"])
        self.assertFalse(User.objects.filter(username="abuse").exists())

    def test_create_user_forbidden(self):
        r = self.post(
            "/api/logindata/users",
            {"username": "nope", "password1": "x", "password2": "x"},
            **self.auth(self.plain_user),
        )
        self.assertEqual(r.status_code, 403)

    def test_retrieve_user(self):
        r = self.client.get(
            "/api/logindata/users/{}".format(self.subject.pk),
            **self.as_admin("logindata.view_logindatum"),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["username"], "subject")

    def test_update_user(self):
        r = self.patch(
            "/api/logindata/users/{}".format(self.subject.pk),
            {"is_staff": True, "username": "umbenannt", "group_ids": [self.group.pk]},
            **self.as_admin("logindata.change_logindatum"),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.subject.refresh_from_db()
        self.assertTrue(self.subject.is_staff)
        self.assertEqual(self.subject.username, "umbenannt")
        self.assertEqual(list(self.subject.groups.all()), [self.group])

    def test_update_user_rejects_a_duplicate_username(self):
        r = self.patch(
            "/api/logindata/users/{}".format(self.subject.pk),
            {"username": self.plain_user.username},
            **self.as_admin("logindata.change_logindatum"),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.subject.refresh_from_db()
        self.assertEqual(self.subject.username, "subject")

    def test_update_user_rejects_a_forwarding_address(self):
        EmailAddress.objects.create(name="vorstand")
        r = self.patch(
            "/api/logindata/users/{}".format(self.subject.pk),
            {"username": "vorstand"},
            **self.as_admin("logindata.change_logindatum"),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("username", r.json()["errors"])
        self.subject.refresh_from_db()
        self.assertEqual(self.subject.username, "subject")

    def test_update_user_that_already_collides_can_still_be_edited(self):
        # the SPA sends the username back unchanged with every edit
        EmailAddress.objects.create(name="subject")
        r = self.patch(
            "/api/logindata/users/{}".format(self.subject.pk),
            {"username": "Subject", "is_active": False},
            **self.as_admin("logindata.change_logindatum"),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.subject.refresh_from_db()
        self.assertEqual(self.subject.username, "Subject")
        self.assertFalse(self.subject.is_active)

    def test_update_user_forbidden(self):
        r = self.patch(
            "/api/logindata/users/{}".format(self.subject.pk),
            {"is_superuser": True},
            **self.auth(self.plain_user),
        )
        self.assertEqual(r.status_code, 403)
        self.subject.refresh_from_db()
        self.assertFalse(self.subject.is_superuser)

    def test_set_user_password(self):
        r = self.post(
            "/api/logindata/users/{}/set-password".format(self.subject.pk),
            {"new_password1": "noch-ein-langes-pw-7", "new_password2": "noch-ein-langes-pw-7"},
            **self.as_admin("logindata.change_logindatum"),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.subject.refresh_from_db()
        self.assertTrue(self.subject.check_password("noch-ein-langes-pw-7"))

    def test_set_user_password_surfaces_validator_errors(self):
        r = self.post(
            "/api/logindata/users/{}/set-password".format(self.subject.pk),
            {"new_password1": "123", "new_password2": "123"},
            **self.as_admin("logindata.change_logindatum"),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("new_password2", r.json()["errors"])
        self.subject.refresh_from_db()
        self.assertFalse(self.subject.check_password("123"))

    def test_delete_user(self):
        r = self.client.delete(
            "/api/logindata/users/{}".format(self.subject.pk),
            **self.as_admin("logindata.delete_logindatum"),
        )
        self.assertEqual(r.status_code, 204, r.content)
        self.assertFalse(User.objects.filter(pk=self.subject.pk).exists())

    def test_delete_own_account_refused(self):
        # Locking yourself out is not an operation the API should offer.
        headers = self.as_admin("logindata.delete_logindatum")
        r = self.client.delete("/api/logindata/users/{}".format(self.admin_user.pk), **headers)
        self.assertEqual(r.status_code, 422, r.content)
        self.assertTrue(User.objects.filter(pk=self.admin_user.pk).exists())

    def test_delete_user_forbidden(self):
        r = self.client.delete(
            "/api/logindata/users/{}".format(self.subject.pk), **self.auth(self.plain_user)
        )
        self.assertEqual(r.status_code, 403)
        self.assertTrue(User.objects.filter(pk=self.subject.pk).exists())

    # --- permission groups ------------------------------------------------

    def _some_permission(self):
        return Permission.objects.filter(content_type__app_label="members").first()

    def test_list_permission_groups(self):
        r = self.client.get(
            "/api/logindata/permission-groups", **self.as_admin("logindata.view_authgroup")
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIn("Jugendleiter", {row["name"] for row in r.json()})

    def test_create_permission_group(self):
        perm = self._some_permission()
        self.admin_user.user_permissions.add(perm)
        r = self.post(
            "/api/logindata/permission-groups",
            {"name": "Kassenwart", "permission_ids": [perm.pk]},
            **self.as_admin("logindata.add_authgroup"),
        )
        self.assertEqual(r.status_code, 201, r.content)
        created = AuthGroup.objects.get(name="Kassenwart")
        self.assertEqual(list(created.permissions.all()), [perm])

    def test_create_permission_group_rejects_a_duplicate_name(self):
        r = self.post(
            "/api/logindata/permission-groups",
            {"name": "Jugendleiter"},
            **self.as_admin("logindata.add_authgroup"),
        )
        self.assertEqual(r.status_code, 422, r.content)

    def test_retrieve_permission_group_lists_its_permissions(self):
        perm = self._some_permission()
        self.group.permissions.add(perm)
        r = self.client.get(
            "/api/logindata/permission-groups/{}".format(self.group.pk),
            **self.as_admin("logindata.view_authgroup"),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIn(perm.pk, {p["id"] for p in r.json()["permissions"]})

    def test_update_permission_group(self):
        perm = self._some_permission()
        self.admin_user.user_permissions.add(perm)
        r = self.patch(
            "/api/logindata/permission-groups/{}".format(self.group.pk),
            {"name": "Betreuer", "permission_ids": [perm.pk]},
            **self.as_admin("logindata.change_authgroup"),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.group.refresh_from_db()
        self.assertEqual(self.group.name, "Betreuer")
        self.assertEqual(list(self.group.permissions.all()), [perm])

    def test_delete_permission_group(self):
        r = self.client.delete(
            "/api/logindata/permission-groups/{}".format(self.group.pk),
            **self.as_admin("logindata.delete_authgroup"),
        )
        self.assertEqual(r.status_code, 204, r.content)
        self.assertFalse(AuthGroup.objects.filter(pk=self.group.pk).exists())

    def test_permission_group_routes_forbidden(self):
        headers = self.auth(self.plain_user)
        self.assertEqual(
            self.client.get("/api/logindata/permission-groups", **headers).status_code, 403
        )
        self.assertEqual(
            self.post("/api/logindata/permission-groups", {"name": "x"}, **headers).status_code,
            403,
        )
        self.assertEqual(
            self.client.delete(
                "/api/logindata/permission-groups/{}".format(self.group.pk), **headers
            ).status_code,
            403,
        )

    def test_list_permissions_for_the_picker(self):
        r = self.client.get(
            "/api/logindata/permissions", **self.as_admin("logindata.view_authgroup")
        )
        self.assertEqual(r.status_code, 200, r.content)
        codenames = {row["codename"] for row in r.json()}
        self.assertIn("members.view_group", codenames)

    def test_list_permissions_forbidden(self):
        r = self.client.get("/api/logindata/permissions", **self.auth(self.plain_user))
        self.assertEqual(r.status_code, 403)

    # --- registration password --------------------------------------------

    def test_registration_password_crud(self):
        headers = self.as_admin(
            "logindata.view_registrationpassword",
            "logindata.add_registrationpassword",
            "logindata.change_registrationpassword",
            "logindata.delete_registrationpassword",
        )
        created = self.post(
            "/api/logindata/registration-passwords", {"password": "geheim-123"}, **headers
        )
        self.assertEqual(created.status_code, 201, created.content)
        entry_id = created.json()["id"]

        listed = self.client.get("/api/logindata/registration-passwords", **headers)
        self.assertEqual(listed.status_code, 200, listed.content)
        self.assertIn(entry_id, {row["id"] for row in listed.json()})

        updated = self.patch(
            "/api/logindata/registration-passwords/{}".format(entry_id),
            {"password": "anders-456"},
            **headers,
        )
        self.assertEqual(updated.status_code, 200, updated.content)
        self.assertEqual(RegistrationPassword.objects.get(pk=entry_id).password, "anders-456")

        removed = self.client.delete(
            "/api/logindata/registration-passwords/{}".format(entry_id), **headers
        )
        self.assertEqual(removed.status_code, 204, removed.content)
        self.assertFalse(RegistrationPassword.objects.filter(pk=entry_id).exists())

    def test_registration_password_routes_forbidden(self):
        entry = RegistrationPassword.objects.create(password="geheim-789")
        headers = self.auth(self.plain_user)
        self.assertEqual(
            self.client.get("/api/logindata/registration-passwords", **headers).status_code, 403
        )
        self.assertEqual(
            self.post(
                "/api/logindata/registration-passwords", {"password": "x"}, **headers
            ).status_code,
            403,
        )
        self.assertEqual(
            self.patch(
                "/api/logindata/registration-passwords/{}".format(entry.pk),
                {"password": "x"},
                **headers,
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.delete(
                "/api/logindata/registration-passwords/{}".format(entry.pk), **headers
            ).status_code,
            403,
        )

    # --- escalation guards ------------------------------------------------

    def assertRefused(self, response, message):
        # The refusal is shown to the user, so it is compared translated.
        self.assertEqual(response.status_code, 403, response.content)
        self.assertEqual(response.json()["detail"], str(message))
        self.assertTrue(response.json()["displayable"])

    def missing_permission(self, perm):
        return _("You cannot grant permissions you do not hold yourself: %(permissions)s") % {
            "permissions": "{}.{}".format(perm.content_type.app_label, perm.codename)
        }

    def user_url(self, user, suffix=""):
        return "/api/logindata/users/{}{}".format(user.pk, suffix)

    def test_promoting_anyone_to_superuser_is_refused(self):
        headers = self.as_admin("logindata.change_logindatum")
        for user in (self.admin_user, self.subject):
            with self.subTest(user=user.username):
                r = self.patch(self.user_url(user), {"is_superuser": True}, **headers)
                self.assertRefused(r, _("Only a superuser may grant or revoke superuser status."))
                user.refresh_from_db()
                self.assertFalse(user.is_superuser)

    def test_an_unchanged_superuser_flag_is_accepted(self):
        # The SPA sends every field back, including a flag it did not change.
        r = self.patch(
            self.user_url(self.subject),
            {"username": "umbenannt", "is_superuser": False},
            **self.as_admin("logindata.change_logindatum"),
        )
        self.assertEqual(r.status_code, 200, r.content)

    def test_a_superuser_may_promote(self):
        r = self.patch(
            self.user_url(self.subject), {"is_superuser": True}, **self.auth(self.superuser)
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.subject.refresh_from_db()
        self.assertTrue(self.subject.is_superuser)

    def test_a_superuser_account_is_left_to_superusers(self):
        headers = self.as_admin("logindata.change_logindatum", "logindata.delete_logindatum")
        message = _("Only a superuser may change a superuser account.")
        for payload in ({"is_superuser": False}, {"is_active": False}, {"username": "x"}):
            with self.subTest(payload=payload):
                self.assertRefused(
                    self.patch(self.user_url(self.target_superuser), payload, **headers), message
                )
        self.assertRefused(
            self.post(
                self.user_url(self.target_superuser, "/set-password"),
                {"new_password1": "noch-ein-langes-pw-7", "new_password2": "noch-ein-langes-pw-7"},
                **headers,
            ),
            message,
        )
        self.assertRefused(
            self.client.delete(self.user_url(self.target_superuser), **headers), message
        )

        self.target_superuser.refresh_from_db()
        self.assertTrue(self.target_superuser.is_superuser)
        self.assertTrue(self.target_superuser.is_active)
        self.assertEqual(self.target_superuser.username, "chef")
        self.assertTrue(self.target_superuser.check_password("secret"))

    def test_a_superuser_may_change_a_superuser_account(self):
        headers = self.auth(self.superuser)
        r = self.patch(self.user_url(self.target_superuser), {"is_active": False}, **headers)
        self.assertEqual(r.status_code, 200, r.content)
        r = self.post(
            self.user_url(self.target_superuser, "/set-password"),
            {"new_password1": "noch-ein-langes-pw-7", "new_password2": "noch-ein-langes-pw-7"},
            **headers,
        )
        self.assertEqual(r.status_code, 200, r.content)
        r = self.client.delete(self.user_url(self.target_superuser), **headers)
        self.assertEqual(r.status_code, 204, r.content)

    def assertAccountRefused(self, user, headers):
        message = _("You cannot change an account that has rights you do not hold yourself.")
        self.assertRefused(self.patch(self.user_url(user), {"username": "x"}, **headers), message)
        self.assertRefused(
            self.post(
                self.user_url(user, "/set-password"),
                {"new_password1": "noch-ein-langes-pw-7", "new_password2": "noch-ein-langes-pw-7"},
                **headers,
            ),
            message,
        )
        self.assertRefused(self.client.delete(self.user_url(user), **headers), message)
        user.refresh_from_db()
        self.assertNotEqual(user.username, "x")
        self.assertTrue(user.check_password("secret"))

    def test_an_account_with_a_permission_the_caller_lacks_is_refused(self):
        self.subject.user_permissions.add(self._some_permission())
        self.assertAccountRefused(
            self.subject,
            self.as_admin("logindata.change_logindatum", "logindata.delete_logindatum"),
        )

    def test_an_account_with_a_group_permission_the_caller_lacks_is_refused(self):
        self.group.permissions.add(self._some_permission())
        self.subject.groups.add(self.group)
        self.assertAccountRefused(
            self.subject,
            self.as_admin("logindata.change_logindatum", "logindata.delete_logindatum"),
        )

    def test_an_inactive_account_still_counts_its_permissions(self):
        # Setting its password and reactivating it would otherwise be a way in.
        self.subject.user_permissions.add(self._some_permission())
        self.subject.is_active = False
        self.subject.save()
        self.assertAccountRefused(
            self.subject,
            self.as_admin("logindata.change_logindatum", "logindata.delete_logindatum"),
        )

    def test_a_staff_account_is_refused_to_a_caller_without_kompass_access(self):
        # Such a caller does not get through the API at all; the rule still
        # holds for the Django admin and anything else that asks it.
        self.subject.is_staff = True
        self.subject.save()
        actor = User.objects.create_user("ohne-zugang", password="secret")
        self.assertEqual(account_refusal(actor, self.subject), STRONGER_ACCOUNT)
        actor.is_staff = True
        self.assertIsNone(account_refusal(actor, self.subject))

    def lead_a_group(self, user):
        member = Member.objects.create(
            prename="Jule", lastname="Leiter", gender=DIVERSE, email="j@example.org"
        )
        member.user = user
        member.save()
        MemberGroup.objects.create(name="Gemsen").leiters.add(member)

    def set_password(self, user, headers):
        return self.post(
            self.user_url(user, "/set-password"),
            {"new_password1": "noch-ein-langes-pw-7", "new_password2": "noch-ein-langes-pw-7"},
            **headers,
        )

    def test_the_credentials_of_an_account_with_member_rights_are_left_to_superusers(self):
        # Setting its password hands it over, and so does a rename: with
        # OIDC_LINK_EXISTING_BY_USERNAME on, a future sign-in through the
        # identity provider under the new name would link to this account.
        # A change that is neither, such as is_active, is unaffected.
        self.lead_a_group(self.subject)
        headers = self.as_admin("logindata.change_logindatum")
        self.assertRefused(
            self.set_password(self.subject, headers),
            MEMBER_RIGHTS,
        )
        self.subject.refresh_from_db()
        self.assertTrue(self.subject.check_password("secret"))
        self.assertRefused(
            self.patch(self.user_url(self.subject), {"username": "umbenannt"}, **headers),
            MEMBER_RIGHTS,
        )
        self.subject.refresh_from_db()
        self.assertEqual(self.subject.username, "subject")
        r = self.patch(self.user_url(self.subject), {"is_active": False}, **headers)
        self.assertEqual(r.status_code, 200, r.content)
        r = self.patch(
            self.user_url(self.subject), {"username": "umbenannt"}, **self.auth(self.superuser)
        )
        self.assertEqual(r.status_code, 200, r.content)
        r = self.set_password(self.subject, self.auth(self.superuser))
        self.assertEqual(r.status_code, 200, r.content)

    def assertRenameRefused(self, headers):
        # The guard holds either way: whether an OIDC sign-in under the new
        # name would link to the account is not for the API to guess, and a
        # deployment can turn the setting on after the account was renamed.
        self.lead_a_group(self.subject)
        r = self.patch(self.user_url(self.subject), {"username": "umbenannt"}, **headers)
        self.assertRefused(r, MEMBER_RIGHTS)
        self.subject.refresh_from_db()
        self.assertEqual(self.subject.username, "subject")

    @override_settings(OIDC_LINK_EXISTING_BY_USERNAME=True)
    def test_renaming_an_account_with_member_rights_is_refused_with_oidc_linking_on(self):
        self.assertRenameRefused(self.as_admin("logindata.change_logindatum"))

    @override_settings(OIDC_LINK_EXISTING_BY_USERNAME=False)
    def test_renaming_an_account_with_member_rights_is_refused_with_oidc_linking_off(self):
        self.assertRenameRefused(self.as_admin("logindata.change_logindatum"))

    def test_ones_own_password_may_be_set_despite_member_rights(self):
        self.lead_a_group(self.admin_user)
        headers = self.as_admin("logindata.change_logindatum")
        with self.settings(FRONTEND_OAUTH_CLIENT_ID=self.application.client_id):
            r = self.set_password(self.admin_user, headers)
        self.assertEqual(r.status_code, 200, r.content)

    def test_ones_own_password_is_set_only_from_the_frontends_sign_in(self):
        # A script's token that could set its account's password would hand over
        # the sign-in for good, outliving any revocation of the token.
        password = self.admin_user.password
        r = self.set_password(self.admin_user, self.as_admin("logindata.change_logindatum"))
        self.assertEqual(r.status_code, 403, r.content)
        self.admin_user.refresh_from_db()
        self.assertEqual(self.admin_user.password, password)

    def test_an_account_whose_permissions_the_caller_holds_may_be_changed(self):
        perm = self._some_permission()
        self.subject.user_permissions.add(perm)
        self.subject.is_staff = True
        self.subject.save()
        self.admin_user.user_permissions.add(perm)
        headers = self.as_admin("logindata.change_logindatum", "logindata.delete_logindatum")
        r = self.patch(self.user_url(self.subject), {"username": "umbenannt"}, **headers)
        self.assertEqual(r.status_code, 200, r.content)
        r = self.client.delete(self.user_url(self.subject), **headers)
        self.assertEqual(r.status_code, 204, r.content)

    def assertRolesRefused(self, user, headers, rights):
        with translation.override("de"):
            held = str(ACCOUNT_ROLES_NOT_HELD).split("%")[0]
            for response in (
                self.patch(self.user_url(user), {"username": "x"}, **headers),
                self.set_password(user, headers),
                self.post(self.user_url(user, "/reset-two-factor"), {}, **headers),
                self.client.delete(self.user_url(user), **headers),
            ):
                self.assertEqual(response.status_code, 403, response.content)
                self.assertIn(held, response.json()["detail"])
                self.assertIn(rights, response.json()["detail"])
        user.refresh_from_db()
        self.assertNotEqual(user.username, "x")
        self.assertTrue(user.check_password("secret"))

    def test_an_account_with_roles_the_caller_does_not_cover_is_refused(self):
        headers = self.as_admin("logindata.change_logindatum", "logindata.delete_logindatum")
        assign(make_role("events.manage", name="Termine"), user=self.subject)
        with translation.override("de"):
            events = str(capabilities.get("events.manage").label)
        self.assertRolesRefused(self.subject, headers, events)
        # Inactive, it holds them again once it is reactivated.
        self.subject.is_active = False
        self.subject.save()
        self.assertRolesRefused(self.subject, headers, events)
        self.subject.is_active = True
        self.subject.save()
        # Through its member's group too.
        RoleAssignment.objects.filter(user=self.subject).delete()
        self.lead_a_group(self.subject)
        self.subject.member.leited_groups.clear()
        group = MemberGroup.objects.create(name="Rollengruppe")
        self.subject.member.group.add(group)
        assign(make_role("ledgers.manage", name="Konten"), group=group)
        with translation.override("de"):
            ledgers = str(capabilities.get("ledgers.manage").label)
        self.assertRolesRefused(self.subject, headers, ledgers)

    def test_an_account_whose_roles_the_caller_covers_may_be_changed(self):
        headers = self.as_admin("logindata.change_logindatum", "logindata.delete_logindatum")
        assign(make_role("events.manage", name="Termine"), user=self.subject)
        assign(make_role("events.manage", name="Meine Termine"), user=self.admin_user)
        self.assertEqual(self.set_password(self.subject, headers).status_code, 200)
        r = self.post(self.user_url(self.subject, "/reset-two-factor"), {}, **headers)
        self.assertEqual(r.status_code, 200, r.content)
        r = self.patch(self.user_url(self.subject), {"username": "umbenannt"}, **headers)
        self.assertEqual(r.status_code, 200, r.content)
        r = self.client.delete(self.user_url(self.subject), **headers)
        self.assertEqual(r.status_code, 204, r.content)

    def test_the_cover_of_an_accounts_roles_must_last_as_long_as_they_do(self):
        today = timezone.localdate()
        headers = self.as_admin("logindata.change_logindatum")
        assign(make_role("events.manage", name="Termine"), user=self.subject)
        assign(make_role("events.manage", name="Befristet"), user=self.admin_user, valid_to=today)
        with translation.override("de"):
            r = self.set_password(self.subject, headers)
        self.assertEqual(r.status_code, 403, r.content)
        self.assertIn("Termine", r.json()["detail"])
        self.assertIn(today.strftime("%d.%m.%Y"), r.json()["detail"])
        RoleAssignment.objects.filter(user=self.subject).update(valid_to=today)
        self.assertEqual(self.set_password(self.subject, headers).status_code, 200)

    def test_a_superuser_may_change_a_stronger_account(self):
        self.subject.user_permissions.add(self._some_permission())
        r = self.patch(
            self.user_url(self.subject), {"username": "umbenannt"}, **self.auth(self.superuser)
        )
        self.assertEqual(r.status_code, 200, r.content)

    def test_kompass_access_is_granted_only_by_who_has_it(self):
        headers = self.as_admin("logindata.change_logindatum")
        self.admin_user.is_staff = False
        self.admin_user.save()
        r = self.patch(self.user_url(self.subject), {"is_staff": True}, **headers)
        self.assertRefused(r, NO_ACCESS)
        self.subject.refresh_from_db()
        self.assertFalse(self.subject.is_staff)

    def test_adding_a_group_with_permissions_the_caller_lacks_is_refused(self):
        perm = self._some_permission()
        self.group.permissions.add(perm)
        r = self.patch(
            self.user_url(self.admin_user),
            {"group_ids": [self.group.pk]},
            **self.as_admin("logindata.change_logindatum"),
        )
        self.assertRefused(r, self.missing_permission(perm))
        self.assertFalse(self.admin_user.groups.exists())

    def test_adding_a_group_with_held_permissions_is_accepted(self):
        perm = self._some_permission()
        self.group.permissions.add(perm)
        self.admin_user.user_permissions.add(perm)
        r = self.patch(
            self.user_url(self.subject),
            {"group_ids": [self.group.pk]},
            **self.as_admin("logindata.change_logindatum"),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(list(self.subject.groups.all()), [self.group])

    def test_a_superuser_may_add_any_group(self):
        self.group.permissions.add(self._some_permission())
        r = self.patch(
            self.user_url(self.subject), {"group_ids": [self.group.pk]}, **self.auth(self.superuser)
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(list(self.subject.groups.all()), [self.group])

    def test_a_group_cannot_be_given_permissions_the_caller_lacks(self):
        perm = self._some_permission()
        headers = self.as_admin("logindata.add_authgroup", "logindata.change_authgroup")
        message = self.missing_permission(perm)
        r = self.post(
            "/api/logindata/permission-groups",
            {"name": "Kassenwart", "permission_ids": [perm.pk]},
            **headers,
        )
        self.assertRefused(r, message)
        self.assertFalse(AuthGroup.objects.filter(name="Kassenwart").exists())

        r = self.patch(
            "/api/logindata/permission-groups/{}".format(self.group.pk),
            {"name": "Jugendleiter", "permission_ids": [perm.pk]},
            **headers,
        )
        self.assertRefused(r, message)
        self.assertFalse(self.group.permissions.exists())

    def test_a_group_keeps_permissions_the_caller_lacks_on_rename(self):
        perm = self._some_permission()
        self.group.permissions.add(perm)
        r = self.patch(
            "/api/logindata/permission-groups/{}".format(self.group.pk),
            {"name": "Betreuer", "permission_ids": [perm.pk]},
            **self.as_admin("logindata.change_authgroup"),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.group.refresh_from_db()
        self.assertEqual(self.group.name, "Betreuer")

    def test_a_superuser_may_give_a_group_any_permission(self):
        perm = self._some_permission()
        headers = self.auth(self.superuser)
        r = self.post(
            "/api/logindata/permission-groups",
            {"name": "Kassenwart", "permission_ids": [perm.pk]},
            **headers,
        )
        self.assertEqual(r.status_code, 201, r.content)
        r = self.patch(
            "/api/logindata/permission-groups/{}".format(self.group.pk),
            {"name": "Jugendleiter", "permission_ids": [perm.pk]},
            **headers,
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(list(self.group.permissions.all()), [perm])
