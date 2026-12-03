from io import StringIO

from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from logindata.models import LoginDatum
from mailer.addresses import collisions
from mailer.addresses import email_address_conflict
from mailer.addresses import username_conflict
from mailer.models import EmailAddress
from mailer.models import EmailAddressForm

from .utils import BasicMailerTestCase


class AddressCollisionTestCase(BasicMailerTestCase):
    """Forwarding addresses and usernames share the local parts of the domain."""

    def setUp(self):
        super().setUp()
        self.user = User.objects.create_user(username="Fritz.Wulter", password="secret")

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
