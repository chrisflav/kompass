from io import StringIO
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError
from django.test import override_settings
from logindata.models import LoginDatum
from mailer.addresses import collisions
from mailer.addresses import email_address_conflict
from mailer.addresses import is_reserved
from mailer.addresses import reserved_local_parts
from mailer.addresses import username_conflict
from mailer.checks import check_reserved_usernames
from mailer.lmtp import _deliver
from mailer.models import EmailAddress
from mailer.models import EmailAddressForm
from mailer.routing import resolve

from .lmtp import RAW
from .utils import BasicMailerTestCase


class AddressCollisionTestCase(BasicMailerTestCase):
    """Forwarding addresses and usernames share the local parts of the domain."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.user = User.objects.create_user(username="Fritz.Wulter", password="secret")

    def test_no_conflict_without_a_name(self):
        self.assertIsNone(username_conflict(""))
        self.assertIsNone(email_address_conflict(""))

    def test_no_conflict_for_unused_names(self):
        self.assertIsNone(username_conflict("kasse"))
        self.assertIsNone(email_address_conflict("kasse"))

    def test_email_address_named_like_a_username_is_rejected(self):
        # compared case-insensitively, as mail routing does
        address = EmailAddress(name="fritz.wulter")
        with self.assertRaises(ValidationError) as cm:
            address.full_clean()
        message = cm.exception.message_dict["name"][0]
        self.assertIn("fritz.wulter@{}".format(settings.DOMAIN), message)
        self.assertIn("Fritz.Wulter", message)

    def test_email_address_renamed_to_a_username_is_rejected(self):
        self.em.name = "FRITZ.WULTER"
        with self.assertRaises(ValidationError):
            self.em.full_clean()

    def test_email_address_with_a_free_name_is_valid(self):
        self.em.full_clean()

    def test_email_address_form_reports_the_conflict_on_the_name(self):
        form = EmailAddressForm(data={"name": "fritz.wulter", "to_members": [self.paul.pk]})
        self.assertFalse(form.is_valid())
        self.assertIn("name", form.errors)

    def test_username_used_by_an_email_address_is_rejected(self):
        user = LoginDatum(username="FooBar", password="x")
        with self.assertRaises(ValidationError) as cm:
            user.full_clean()
        message = cm.exception.message_dict["username"][0]
        self.assertIn("FooBar@{}".format(settings.DOMAIN), message)

    def test_login_renamed_to_an_email_address_is_rejected(self):
        user = LoginDatum.objects.get(pk=self.user.pk)
        user.username = self.em.name.upper()
        with self.assertRaises(ValidationError) as cm:
            user.full_clean()
        self.assertIn("username", cm.exception.message_dict)

    def test_existing_collisions_do_not_block_other_edits(self):
        # a pair from before the check; only changing the name is checked
        clash = EmailAddress.objects.create(name="FRITZ.WULTER")
        clash.internal_only = True
        clash.full_clean()
        user = LoginDatum.objects.get(pk=self.user.pk)
        user.is_active = False
        user.full_clean()
        # changing only the case keeps the same address
        clash.name = "fritz.wulter"
        clash.full_clean()

    def test_existing_collision_cannot_move_to_another_collision(self):
        EmailAddress.objects.create(name="fritz.wulter")
        user = LoginDatum.objects.get(pk=self.user.pk)
        user.username = "Foobar"
        with self.assertRaises(ValidationError) as cm:
            user.full_clean()
        self.assertIn("username", cm.exception.message_dict)

    def test_free_username_is_valid(self):
        LoginDatum(username="paul.wulter", password="x").full_clean()

    def test_collisions(self):
        self.assertEqual(collisions(), [])
        # existing data from before the check, created without validation
        clash = EmailAddress.objects.create(name="fritz.wulter")
        self.assertEqual(collisions(), [(clash, self.user)])

    def test_command_without_collisions(self):
        out = StringIO()
        call_command("check_address_collisions", stdout=out)
        self.assertIn("No collisions", out.getvalue())

    def test_command_reports_collisions_and_changes_nothing(self):
        clash = EmailAddress.objects.create(name="fritz.wulter")
        out = StringIO()
        with self.assertRaises(CommandError) as cm:
            call_command("check_address_collisions", stdout=out)
        self.assertIn("1 collision", str(cm.exception))
        self.assertIn(clash.email, out.getvalue())
        self.assertIn("Fritz.Wulter", out.getvalue())
        self.assertTrue(EmailAddress.objects.filter(pk=clash.pk, name="fritz.wulter").exists())
        self.assertTrue(User.objects.filter(pk=self.user.pk, username="Fritz.Wulter").exists())


@override_settings(DOMAIN="club.example")
class ReservedAddressTestCase(BasicMailerTestCase):
    """L10: some local parts belong to the operators, not to a login."""

    def test_default_list(self):
        for name in ("postmaster", "Abuse", "hostmaster", "webmaster", "noreply", "root", "admin"):
            with self.subTest(name=name):
                self.assertTrue(is_reserved(name))
        self.assertFalse(is_reserved("fritz.wulter"))
        self.assertFalse(is_reserved(""))

    @override_settings(MAIL_BOUNCE_LOCAL_PART="Rueckläufer")
    def test_bounce_local_part_is_reserved(self):
        self.assertTrue(is_reserved("rueckläufer"))

    @override_settings(
        MAIL_RESERVED_LOCAL_PARTS=["custom"],
        DEFAULT_SENDING_MAIL="kompass@club.example",
        SEKTION_CONTACT_MAIL="Info@Club.example",
        SEKTION_BOARD_MAIL="vorstand@elsewhere.example",
        SEKTION_FINANCE_MAIL="",
    )
    def test_configured_addresses_in_our_domain_are_reserved(self):
        reserved = reserved_local_parts()
        self.assertEqual(
            reserved & {"custom", "kompass", "info", "bounce"},
            {"custom", "kompass", "info", "bounce"},
        )
        # replaced, not extended
        self.assertNotIn("postmaster", reserved)
        # another domain's local part is none of ours
        self.assertNotIn("vorstand", reserved)

    def test_new_login_may_not_take_a_reserved_name(self):
        user = LoginDatum(username="HostMaster", password="x")
        with self.assertRaises(ValidationError) as cm:
            user.full_clean()
        self.assertIn("HostMaster@club.example", cm.exception.message_dict["username"][0])

    def test_existing_login_with_a_reserved_name_can_still_be_edited(self):
        existing = User.objects.create_user(username="root", password="secret")
        user = LoginDatum.objects.get(pk=existing.pk)
        user.is_active = False
        user.full_clean()

    def test_reserved_personal_address_is_not_forwarded(self):
        self.fritz.user = User.objects.create_user(username="webmaster", password="secret")
        self.fritz.save()
        self.assertIsNone(resolve("webmaster@club.example"))

    def test_forwarding_address_may_use_a_reserved_name(self):
        address = EmailAddress.objects.create(name="postmaster")
        address.to_members.add(self.paul)
        self.assertEqual(resolve("postmaster@club.example").targets, ("paul@foo.com",))

    @override_settings(SEKTION_CONTACT_MAIL="info@club.example")
    def test_configured_address_still_reaches_its_forwarding_address(self):
        """Only logins are kept off a configured address; its mail goes where it is configured."""
        address = EmailAddress(name="info")
        address.full_clean()
        address.save()
        address.to_members.add(self.paul)
        self.assertEqual(resolve("info@club.example").targets, ("paul@foo.com",))
        with mock.patch("mailer.delivery.Relay.send") as send_raw:
            reply = _deliver("info+web@club.example", "max@outside.example", RAW)
        self.assertTrue(reply.startswith("250 2.0.0 Forwarded"), reply)
        self.assertEqual(send_raw.call_args.args[1], "paul@foo.com")

        with self.assertRaises(ValidationError) as cm:
            LoginDatum(username="info", password="x").full_clean()
        self.assertIn("info@club.example", cm.exception.message_dict["username"][0])


@override_settings(DOMAIN="club.example")
class ReservedUsernameCheckTestCase(BasicMailerTestCase):
    def test_no_warning_without_such_logins(self):
        self.assertEqual(check_reserved_usernames(None, databases=["default"]), [])

    def test_existing_reserved_login_is_listed(self):
        User.objects.create_user(username="Admin", password="secret")
        User.objects.create_user(username="fritz.wulter", password="secret")
        warnings = check_reserved_usernames(None, databases=["default"])
        self.assertEqual(len(warnings), 1)
        self.assertEqual(warnings[0].id, "mailer.W001")
        self.assertIn("Admin", warnings[0].msg)
        self.assertNotIn("fritz.wulter", warnings[0].msg)

    def test_not_run_without_a_database(self):
        User.objects.create_user(username="admin", password="secret")
        self.assertEqual(check_reserved_usernames(None), [])

    def test_no_warning_before_the_tables_exist(self):
        User.objects.create_user(username="admin", password="secret")
        with mock.patch("mailer.checks.get_user_model", side_effect=DatabaseError):
            self.assertEqual(check_reserved_usernames(None, databases=["default"]), [])
