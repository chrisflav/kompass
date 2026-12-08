"""The member admin behaviour no API test asked for yet, asked of the REST API.

Removing the admin deletes its tests, so whatever they guarantee has to be
guaranteed through the API first. Most of ``members/tests/basic.py`` and
``members/tests/account_takeover.py`` already is (``api_field_view``,
``api_gaps``, ``account_takeover``, ``api_inlines_*``, ``api_validation``,
``api``); this module holds the cases nothing else asked.

Each admin test, and the API test here that now asks the same:

``basic.MemberAdminTestCase``
  - ``test_changelist_standard``, ``test_change_standard``:
    ``MemberViewScopeTestCase.test_a_listed_member_is_only_shown_where_viewable``,
    ``…test_a_viewable_member_is_not_changed_or_deleted``
  - ``test_changelist_materialwarden``:
    ``MemberViewScopeTestCase.test_the_material_warden_lists_everyone_and_views_only_themself``,
    ``…test_without_a_member_record_nobody_is_viewable``

``basic.MemberWaitingListAdminTestCase``
  - ``test_has_view_permission``:
    ``WaiterTestCase.test_a_waiter_out_of_scope_is_not_shown``,
    ``…test_the_leader_of_an_invited_group_sees_the_waiter``
  - ``test_age_eq_birth_date_delta``: ``WaiterTestCase.test_the_age_is_the_waiter_s_age``
  - ``invite_view`` with an unknown group:
    ``WaiterTestCase.test_an_invitation_to_an_unknown_group_is_refused``
  - ``request_required_mail_confirmation``:
    ``WaiterTestCase.test_rerequest_false_only_asks_for_unconfirmed_addresses``

``basic.FilteredMemberFieldMixinTestCase`` (on ``EmailAddressAdmin``, the
forwarding targets): ``ForwardingTargetsTestCase``

``account_takeover.AccountTakeoverAdminTestCase``
  - ``test_a_stronger_account_cannot_be_linked`` for ``MemberUnconfirmedProxy``:
    ``RegistrationAccountTestCase.test_a_stronger_account_cannot_be_linked``
  - the superuser half of ``test_a_record_with_rights_cannot_be_deleted``:
    ``RegistrationAccountTestCase.test_a_superuser_may_delete_a_member_with_rights``
"""

import datetime
import uuid

from django.conf import settings
from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.core import mail
from django.test import override_settings
from django.test import TestCase
from django.utils import timezone
from finance.tests.upgrade import says
from logindata.rights import SUPERUSER_ACCOUNT
from mailer.models import EmailAddress
from members.models import DIVERSE
from members.models import Group
from members.models import InvitationToGroup
from members.models import Member
from members.models import MemberWaitingList
from members.models import PermissionMember

from .account_takeover import DOMAIN
from .account_takeover import linked_member
from .api import AccessToken
from .api import Application
from .api import grant
from .api import make_member_user
from .utils import create_custom_user

NOT_SELECTABLE = "You may not select these members: %(ids)s"


class ParityApiTestCase(TestCase):
    def setUp(self):
        self.application = Application.objects.create(
            name="parity-client",
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_PASSWORD,
            client_secret="test-secret",
        )

    def auth(self, user):
        token = AccessToken.objects.create(
            user=user,
            application=self.application,
            token="tok-{}-{}".format(user.username, uuid.uuid4().hex[:8]),
            expires=timezone.now() + datetime.timedelta(days=1),
            scope="read write kompass-api",
        )
        return {"HTTP_AUTHORIZATION": "Bearer {}".format(token.token)}

    def get(self, path, user):
        return self.client.get(path, **self.auth(user))

    def send(self, method, path, user, payload):
        return getattr(self.client, method)(
            path, data=payload, content_type="application/json", **self.auth(user)
        )


def kid(prename, group):
    member = Member.objects.create(
        prename=prename,
        lastname="Walter",
        birth_date=timezone.now().date(),
        email=settings.TEST_MAIL,
        gender=DIVERSE,
    )
    member.group.add(group)
    return member


class MemberViewScopeTestCase(ParityApiTestCase):
    """Listing a member is not viewing it: the admin's changelist rows without a link."""

    def setUp(self):
        super().setUp()
        # The admin tests' users: the default permission groups, as in production.
        self.standard = create_custom_user("standard", ["Standard"], "Paul", "Wulter")
        self.warden = create_custom_user("warden", ["Standard", "Material"], "Loro", "Lutte")
        cool = Group.objects.create(name="cool kids")
        great = Group.objects.create(name="super kids")
        mega = Group.objects.create(name="mega kids")
        self.cool_kid = kid("Fritz", cool)
        self.super_kid = kid("Lise", great)
        self.mega_kid = kid("Peter", mega)
        scope = PermissionMember.objects.create(member=self.standard.member)
        scope.view_groups.add(cool)
        scope.list_groups.add(great, cool)

    def listed(self, user):
        r = self.get("/api/members/", user)
        self.assertEqual(r.status_code, 200, r.content)
        return {row["id"] for row in r.json()}

    def detail(self, user, member):
        return self.get("/api/members/{}".format(member.pk), user)

    def test_a_listed_member_is_only_shown_where_viewable(self):
        listed = self.listed(self.standard)
        self.assertIn(self.cool_kid.pk, listed)
        self.assertIn(self.super_kid.pk, listed)
        self.assertNotIn(self.mega_kid.pk, listed)

        r = self.detail(self.standard, self.cool_kid)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["prename"], "Fritz")
        # Listed, but not viewable: the admin's row without a link.
        r = self.detail(self.standard, self.super_kid)
        self.assertEqual(r.status_code, 403, r.content)
        self.assertNotIn("Lise", r.content.decode())
        self.assertEqual(self.detail(self.standard, self.mega_kid).status_code, 403)

    def test_a_viewable_member_is_not_changed_or_deleted(self):
        path = "/api/members/{}".format(self.cool_kid.pk)
        r = self.send("patch", path, self.standard, {"prename": "Fritzi"})
        self.assertEqual(r.status_code, 403, r.content)
        self.assertEqual(self.client.delete(path, **self.auth(self.standard)).status_code, 403)
        self.cool_kid.refresh_from_db()
        self.assertEqual(self.cool_kid.prename, "Fritz")

    def test_the_material_warden_lists_everyone_and_views_only_themself(self):
        listed = self.listed(self.warden)
        everyone = {self.cool_kid.pk, self.super_kid.pk, self.mega_kid.pk, self.standard.member.pk}
        self.assertLessEqual(everyone, listed)
        for member in (self.cool_kid, self.super_kid, self.mega_kid, self.standard.member):
            with self.subTest(member=member.prename):
                self.assertEqual(self.detail(self.warden, member).status_code, 403)
        r = self.detail(self.warden, self.warden.member)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["prename"], "Loro")

    def test_without_a_member_record_nobody_is_viewable(self):
        own = self.warden.member
        own.user = None
        own.save()
        warden = User.objects.get(pk=self.warden.pk)
        for member in (self.cool_kid, own):
            with self.subTest(member=member.prename):
                self.assertEqual(self.detail(warden, member).status_code, 403)


class WaiterTestCase(ParityApiTestCase):
    def setUp(self):
        super().setUp()
        self.standard = create_custom_user("standard", ["Standard"], "Paul", "Wulter")
        self.manager, _member = make_member_user("wlmanager")
        self.manager = grant(
            self.manager,
            "list_global_memberwaitinglist",
            "view_global_memberwaitinglist",
            "change_global_memberwaitinglist",
        )
        today = timezone.now().date()
        self.waiter = MemberWaitingList.objects.create(
            prename="Warte",
            lastname="Person",
            gender=DIVERSE,
            email=settings.TEST_MAIL,
            birth_date=datetime.date(today.year - 20, 1, 1),
        )

    def waiter_path(self, suffix=""):
        return "/api/members/waiters/{}{}".format(self.waiter.pk, suffix)

    def test_a_waiter_out_of_scope_is_not_shown(self):
        # The admin lets a standard user open the list but not this waiter.
        r = self.get("/api/members/waiters", self.standard)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertNotIn(self.waiter.pk, {row["id"] for row in r.json()})
        r = self.get(self.waiter_path(), self.standard)
        self.assertEqual(r.status_code, 403, r.content)
        self.assertNotIn("Warte", r.content.decode())

    def test_the_leader_of_an_invited_group_sees_the_waiter(self):
        group = Group.objects.create(name="Gemsen")
        group.leiters.add(self.standard.member)
        InvitationToGroup.objects.create(waiter=self.waiter, group=group, key="parity-key")
        r = self.get(self.waiter_path(), self.standard)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["prename"], "Warte")

    def test_the_age_is_the_waiter_s_age(self):
        unknown = MemberWaitingList.objects.create(
            prename="Ohne", lastname="Datum", gender=DIVERSE, email=settings.TEST_MAIL
        )
        r = self.get(self.waiter_path(), self.manager)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["age"], 20)
        self.assertEqual(r.json()["age"], self.waiter.age())
        rows = {row["id"]: row for row in self.get("/api/members/waiters", self.manager).json()}
        self.assertEqual(rows[self.waiter.pk]["age"], 20)
        self.assertIsNone(rows[unknown.pk]["age"])

    def test_an_invitation_to_an_unknown_group_is_refused(self):
        mail.outbox = []
        r = self.send("post", self.waiter_path("/invite"), self.manager, {"group_id": 987654})
        self.assertEqual(r.status_code, 404, r.content)
        self.assertFalse(InvitationToGroup.objects.filter(waiter=self.waiter).exists())
        self.assertEqual(mail.outbox, [])

    def request_mail_confirmation(self, query=""):
        mail.outbox = []
        r = self.client.post(
            self.waiter_path("/request-mail-confirmation" + query), **self.auth(self.manager)
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.waiter.refresh_from_db()
        return r.json()

    def test_rerequest_false_only_asks_for_unconfirmed_addresses(self):
        self.waiter.confirmed_mail = True
        self.waiter.confirm_mail_key = "old-key"
        self.waiter.save()
        body = self.request_mail_confirmation("?rerequest=false")
        self.assertEqual(mail.outbox, [])
        self.assertTrue(body["confirmed_mail"])
        self.assertTrue(self.waiter.confirmed_mail)
        self.assertEqual(self.waiter.confirm_mail_key, "old-key")

        # An address that is still unconfirmed is asked for again.
        self.waiter.confirmed_mail = False
        self.waiter.save()
        self.request_mail_confirmation("?rerequest=false")
        self.assertEqual([m.to for m in mail.outbox], [[settings.TEST_MAIL]])
        self.assertNotEqual(self.waiter.confirm_mail_key, "old-key")

    def test_rerequest_by_default_asks_for_a_confirmed_address_again(self):
        self.waiter.confirmed_mail = True
        self.waiter.save()
        body = self.request_mail_confirmation()
        self.assertEqual(len(mail.outbox), 1)
        self.assertFalse(body["confirmed_mail"])
        self.assertFalse(self.waiter.confirmed_mail)


class ForwardingTargetsTestCase(ParityApiTestCase):
    """An alias forwards only to members its editor may list, as in the admin's form."""

    def setUp(self):
        super().setUp()
        self.editor, editor_member = make_member_user("editor")
        self.editor.user_permissions.add(
            *Permission.objects.filter(
                content_type__app_label="mailer",
                codename__in=("view_emailaddress", "add_emailaddress", "change_emailaddress"),
            )
        )
        self.editor = User.objects.get(pk=self.editor.pk)
        listed = Group.objects.create(name="Gemsen")
        self.listed = kid("Gerda", listed)
        self.hidden = kid("Hans", Group.objects.create(name="Steinboecke"))
        scope = PermissionMember.objects.create(member=editor_member)
        scope.list_groups.add(listed)

    def create(self, user, *members, name="weiter"):
        return self.send(
            "post",
            "/api/mailer/email-addresses",
            user,
            {"name": name, "to_members": [m.pk for m in members]},
        )

    def assertRefused(self, response, *members):
        self.assertEqual(response.status_code, 422, response.content)
        ids = ", ".join(str(m.pk) for m in sorted(members, key=lambda m: m.pk))
        (message,) = response.json()["errors"]["to_members"]
        self.assertTrue(says(message, NOT_SELECTABLE, ids=ids), message)

    def test_a_listable_member_is_a_target(self):
        r = self.create(self.editor, self.listed)
        self.assertEqual(r.status_code, 200, r.content)
        address = EmailAddress.objects.get(name="weiter")
        self.assertEqual(list(address.to_members.all()), [self.listed])

    def test_a_member_out_of_scope_is_refused(self):
        self.assertRefused(self.create(self.editor, self.listed, self.hidden), self.hidden)
        self.assertFalse(EmailAddress.objects.filter(name="weiter").exists())

    def test_without_a_member_record_nobody_is_a_target(self):
        self.editor.member.delete()
        editor = User.objects.get(pk=self.editor.pk)
        self.assertRefused(self.create(editor, self.listed), self.listed)
        self.assertFalse(EmailAddress.objects.exists())

    def test_the_global_list_permission_allows_anyone(self):
        editor = grant(self.editor, "list_global_member")
        r = self.create(editor, self.listed, self.hidden)
        self.assertEqual(r.status_code, 200, r.content)
        address = EmailAddress.objects.get(name="weiter")
        self.assertEqual(set(address.to_members.all()), {self.listed, self.hidden})

    def test_targets_already_on_the_alias_stay_valid(self):
        # Somebody with a wider scope set them up; editing the name keeps them.
        address = EmailAddress.objects.create(name="weiter")
        address.to_members.set([self.hidden])
        r = self.send(
            "put",
            "/api/mailer/email-addresses/{}".format(address.pk),
            self.editor,
            {"name": "weiter2", "to_members": [self.hidden.pk]},
        )
        self.assertEqual(r.status_code, 200, r.content)
        address.refresh_from_db()
        self.assertEqual(address.name, "weiter2")
        self.assertEqual(list(address.to_members.all()), [self.hidden])


@override_settings(ALLOWED_EMAIL_DOMAINS_FOR_INVITE_AS_USER=[DOMAIN])
class RegistrationAccountTestCase(ParityApiTestCase):
    def setUp(self):
        super().setUp()
        self.actor, _member = make_member_user("verwalter")
        self.actor = grant(
            self.actor,
            "change_global_member",
            "view_global_member",
            "may_set_auth_user",
            "may_manage_all_registrations",
        )
        self.superuser = User.objects.create_superuser("root", password="secret")
        self.chef, self.chef_member = linked_member("chef", is_superuser=True)
        self.target = Member.objects.create(
            prename="Ohne", lastname="Konto", gender=DIVERSE, email="ohne@{}".format(DOMAIN)
        )

    def test_a_stronger_account_cannot_be_linked(self):
        self.chef_member.user = None
        self.chef_member.save()
        self.target.unconfirm()
        r = self.send(
            "patch",
            "/api/members/registrations/{}".format(self.target.pk),
            self.actor,
            {"user_id": self.chef.pk},
        )
        self.assertEqual(r.status_code, 403, r.content)
        self.assertEqual(r.json()["detail"], str(SUPERUSER_ACCOUNT))
        self.target.refresh_from_db()
        self.assertIsNone(self.target.user)
        self.assertFalse(hasattr(User.objects.get(pk=self.chef.pk), "member"))

    def test_a_superuser_may_delete_a_member_with_rights(self):
        Group.objects.create(name="Gemsen").leiters.add(self.chef_member)
        r = self.client.delete(
            "/api/members/{}".format(self.chef_member.pk), **self.auth(self.superuser)
        )
        self.assertEqual(r.status_code, 204, r.content)
        self.assertFalse(Member.all_objects.filter(pk=self.chef_member.pk).exists())
        # The account outlives its record.
        self.assertTrue(User.objects.filter(pk=self.chef.pk).exists())
