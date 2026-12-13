from unittest import mock

from django.conf import settings
from django.core import mail
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from django.utils import translation
from django.utils.translation import gettext as _
from mailer.mailutils import NOT_SENT
from mailer.mailutils import PARTLY_SENT
from mailer.mailutils import SENT
from mailer.models import Attachment
from mailer.models import clean_external_targets
from mailer.models import EmailAddress
from mailer.models import EmailAddressForm
from mailer.models import MailTemplate
from mailer.models import Message
from mailer.models import MessageForm
from members.models import DIVERSE
from members.models import Freizeit
from members.models import GEMEINSCHAFTS_TOUR
from members.models import Member
from members.models import MemberNoteList
from members.models import MUSKELKRAFT_ANREISE

from .utils import BasicMailerTestCase


class EmailAddressTestCase(BasicMailerTestCase):
    def test_email(self):
        self.assertEqual(self.em.email, f"foobar@{settings.DOMAIN}")

    def test_str(self):
        self.assertEqual(self.em.email, str(self.em))

    def test_forwards(self):
        self.assertEqual(self.em.forwards, {"fritz@foo.com", "paul@foo.com"})

    def test_external_email_overrides_domain_email(self):
        em = EmailAddress.objects.create(name="external", external_email="contact@example.com")
        self.assertEqual(em.email, "contact@example.com")
        self.assertEqual(str(em), "contact@example.com")

    def test_external_email_does_not_forward(self):
        self.em.external_email = "contact@example.com"
        self.assertEqual(self.em.forwards, set())

    def test_group_contact_address_is_the_external_email(self):
        self.em.external_email = "contact@example.com"
        self.em.save()
        self.mygroup.contact_email = self.em
        self.mygroup.save()
        self.assertEqual(self.mygroup.contact_email.email, "contact@example.com")


class EmailAddressFormTestCase(BasicMailerTestCase):
    def test_clean(self):
        # instantiate form with only name field set
        form = EmailAddressForm(data={"name": "bar"})
        # validate the form - this should fail due to missing required recipients
        self.assertFalse(form.is_valid())

    def test_clean_external_email_valid(self):
        form = EmailAddressForm(data={"name": "ext", "external_email": "contact@example.com"})
        self.assertTrue(form.is_valid(), form.errors)

    def test_clean_external_email_with_members_invalid(self):
        form = EmailAddressForm(
            data={
                "name": "ext",
                "external_email": "contact@example.com",
                "to_members": [self.fritz.pk],
            }
        )
        self.assertFalse(form.is_valid())

    def test_clean_external_email_with_groups_invalid(self):
        form = EmailAddressForm(
            data={
                "name": "ext",
                "external_email": "contact@example.com",
                "to_groups": [self.mygroup.pk],
            }
        )
        self.assertFalse(form.is_valid())

    def test_clean_external_targets_only_valid(self):
        form = EmailAddressForm(data={"name": "ext", "to_external": '["jugend@example.net"]'})
        self.assertTrue(form.is_valid(), form.errors)

    def test_clean_external_targets_with_external_email_invalid(self):
        form = EmailAddressForm(
            data={
                "name": "ext",
                "external_email": "contact@example.com",
                "to_external": '["jugend@example.net"]',
            }
        )
        self.assertFalse(form.is_valid())

    @override_settings(ALLOWED_EMAIL_DOMAINS_FOR_INVITE_AS_USER=["inside.org"])
    def test_internal_only_help_text(self):
        # the model's help_text is exported into the OpenAPI schema, so it has
        # to read the same in every deployment - interpolating settings into it
        # would resolve it while the model is imported, which is what this
        # compares against the literal wording
        field = EmailAddress._meta.get_field("internal_only")
        with translation.override(None):
            self.assertEqual(
                str(field.help_text),
                "Only allow forwarding to this e-mail address from one of the internal domains.",
            )
        # only the form names the configured domains
        form = EmailAddressForm()
        self.assertIn("inside.org", form.fields["internal_only"].help_text)


class CleanExternalTargetsTestCase(BasicMailerTestCase):
    def test_normalises(self):
        self.assertEqual(
            clean_external_targets([" a@example.net", "A@Example.net", "", "b@example.net "]),
            ["a@example.net", "b@example.net"],
        )
        self.assertEqual(clean_external_targets(None), [])

    def test_rejects_invalid_addresses(self):
        with self.assertRaises(ValidationError) as cm:
            clean_external_targets(["a@example.net", "nope", "also nope"])
        self.assertEqual(len(cm.exception.message_dict["to_external"]), 2)

    def test_rejects_non_strings(self):
        for value in ("a@example.net", [1], {"a": "b@example.net"}):
            with self.assertRaises(ValidationError):
                clean_external_targets(value)

    def test_rejects_own_domain(self):
        """Mail to our own domain comes straight back to the router."""
        with self.assertRaises(ValidationError):
            clean_external_targets(["foobar@{}".format(settings.DOMAIN.upper())])
        # a subdomain is somebody else's mail server
        self.assertEqual(
            clean_external_targets(["a@lists.{}".format(settings.DOMAIN)]),
            ["a@lists.{}".format(settings.DOMAIN)],
        )

    @override_settings(MAIL_MAX_EXTERNAL_FORWARDS=2)
    def test_cap(self):
        self.assertEqual(len(clean_external_targets(["a@x.org", "b@x.org", "A@x.org"])), 2)
        with self.assertRaises(ValidationError):
            clean_external_targets(["a@x.org", "b@x.org", "c@x.org"])

    def test_model_clean_normalises(self):
        self.em.to_external = [" jugend@example.net ", "JUGEND@example.net"]
        self.em.full_clean()
        self.assertEqual(self.em.to_external, ["jugend@example.net"])


class MessageFormTestCase(BasicMailerTestCase):
    def test_clean(self):
        # instantiate form with only subject and content fields set
        form = MessageForm(data={"subject": "Test Subject", "content": "Test content"})
        # validate the form - this should fail due to missing required recipients
        self.assertFalse(form.is_valid())


class MessageTestCase(BasicMailerTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.message = Message.objects.create(
            subject="Test Message", content="This is a test message"
        )
        cls.freizeit = Freizeit.objects.create(
            name="Test Freizeit",
            kilometers_traveled=120,
            tour_type=GEMEINSCHAFTS_TOUR,
            tour_approach=MUSKELKRAFT_ANREISE,
            difficulty=1,
        )
        cls.notelist = MemberNoteList.objects.create(title="Test Note List")

        # Set up message with multiple recipient types
        cls.message.to_groups.add(cls.mygroup)
        cls.message.to_freizeit = cls.freizeit
        cls.message.to_notelist = cls.notelist
        cls.message.to_members.add(cls.fritz)
        cls.message.save()

        # Create a sender member for submit tests
        cls.sender = Member.objects.create(
            prename="Sender",
            lastname="Test",
            birth_date=timezone.now().date(),
            email="sender@test.com",
            gender=DIVERSE,
        )

    def test_str(self):
        self.assertEqual(str(self.message), "Test Message")

    def test_get_dropdown_display(self):
        """Test get_dropdown_display returns the subject."""
        self.assertEqual(self.message.get_dropdown_display(), "Test Message")

    def test_get_recipients(self):
        recipients = self.message.get_recipients()
        self.assertIn("My Group", recipients)
        self.assertIn("Test Freizeit", recipients)
        self.assertIn("Test Note List", recipients)
        self.assertIn("Fritz Wulter", recipients)

    def test_get_recipients_with_many_members(self):
        # Add additional members to test the "Some other members" case
        for i in range(3):
            member = Member.objects.create(
                prename=f"Member{i}",
                lastname="Test",
                birth_date=timezone.now().date(),
                email=f"member{i}@test.com",
                gender=DIVERSE,
            )
            self.message.to_members.add(member)

        recipients = self.message.get_recipients()
        self.assertIn(_("Some other members"), recipients)

    @mock.patch("mailer.models.send")
    def test_submit_successful(self, mock_send):
        # Mock successful email sending
        mock_send.return_value = SENT

        # Test submit method
        result = self.message.submit(sender=self.sender)

        # Verify the message was marked as sent
        self.message.refresh_from_db()
        self.assertTrue(self.message.sent)
        self.assertEqual(self.message.send_state, Message.SENT)
        self.assertEqual(result, SENT)

        # Verify send was called
        self.assertTrue(mock_send.called)

    @mock.patch("mailer.models.send")
    def test_submit_failed(self, mock_send):
        # Mock failed email sending
        mock_send.return_value = NOT_SENT

        # Test submit method
        result = self.message.submit(sender=self.sender)

        # Verify the message was not marked as sent, and says so (#662)
        self.message.refresh_from_db()
        self.assertFalse(self.message.sent)
        self.assertEqual(self.message.send_state, Message.FAILED)
        self.assertEqual(result, NOT_SENT)

    @mock.patch("mailer.models.send")
    def test_submit_without_sender(self, mock_send):
        # Mock successful email sending
        mock_send.return_value = SENT

        # Test submit method without sender
        result = self.message.submit()

        # Verify the message was marked as sent
        self.message.refresh_from_db()
        self.assertTrue(self.message.sent)
        self.assertEqual(result, SENT)

    @mock.patch("mailer.models.send")
    def test_submit_subject_cleaning(self, mock_send):
        # Mock successful email sending
        mock_send.return_value = SENT

        # Create message with underscores in subject
        message_with_underscores = Message.objects.create(
            subject="Test_Message_With_Underscores", content="Test content"
        )
        message_with_underscores.to_members.add(self.fritz)

        # Test submit method
        message_with_underscores.submit()

        # Verify underscores were removed from subject
        message_with_underscores.refresh_from_db()
        self.assertEqual(message_with_underscores.subject, "Test Message With Underscores")

    @mock.patch("mailer.models.send")
    def test_submit_exception_handling(self, mock_send):
        # Mock an exception during email sending
        mock_send.side_effect = Exception("Email sending failed")

        # Test submit method
        result = self.message.submit(sender=self.sender)

        # Verify the message was not marked as sent
        self.message.refresh_from_db()
        self.assertFalse(self.message.sent)
        self.assertEqual(self.message.send_state, Message.FAILED)
        # When exception occurs, it should return NOT_SENT
        self.assertEqual(result, NOT_SENT)

    @mock.patch("mailer.models.send", return_value=SENT)
    @mock.patch("os.remove", side_effect=OSError)
    def test_submit_sent_even_if_cleaning_up_fails(self, _remove, _send):
        """Mails handed over are sent: a failure afterwards must not offer to send them again."""
        Attachment.objects.create(
            msg=self.message, f=SimpleUploadedFile("a.pdf", b"x", content_type="application/pdf")
        )
        self.assertEqual(self.message.submit(sender=self.sender), SENT)
        self.message.refresh_from_db()
        self.assertTrue(self.message.sent)
        self.assertEqual(self.message.send_state, Message.SENT)

    @mock.patch("mailer.models.send")
    @override_settings(SEND_FROM_ASSOCIATION_EMAIL=False)
    def test_submit_with_sender_no_association_email(self, mock_send):
        # Mock successful email sending
        mock_send.return_value = PARTLY_SENT

        # Test submit method with sender but SEND_FROM_ASSOCIATION_EMAIL disabled
        result = self.message.submit(sender=self.sender)

        # Verify the message was marked as sent, and the partial result reported
        self.message.refresh_from_db()
        self.assertTrue(self.message.sent)
        self.assertEqual(result, PARTLY_SENT)

    @mock.patch("mailer.models.send")
    @override_settings(SEND_FROM_ASSOCIATION_EMAIL=False)
    def test_submit_with_reply_to_logic(self, mock_send):
        # Mock successful email sending
        mock_send.return_value = SENT

        # Create a sender with internal email capability
        sender_with_internal = Member.objects.create(
            prename="Internal",
            lastname="Sender",
            birth_date=timezone.now().date(),
            email="internal@test.com",
            gender=DIVERSE,
        )

        # Mock has_internal_email to return True
        with mock.patch.object(sender_with_internal, "has_internal_email", return_value=True):
            # Test submit method
            result = self.message.submit(sender=sender_with_internal)

        # Verify the message was marked as sent
        self.message.refresh_from_db()
        self.assertTrue(self.message.sent)
        self.assertEqual(result, SENT)

    @mock.patch("mailer.models.send")
    @mock.patch("os.remove")
    def test_submit_with_attachments(self, mock_os_remove, mock_send):
        # Mock successful email sending
        mock_send.return_value = SENT

        # Create an attachment with a file
        test_file = SimpleUploadedFile(
            "test_file.pdf", b"file_content", content_type="application/pdf"
        )
        attachment = Attachment.objects.create(msg=self.message, f=test_file)

        # Test submit method
        result = self.message.submit()

        # Verify the message was marked as sent
        self.message.refresh_from_db()
        self.assertTrue(self.message.sent)
        self.assertEqual(result, SENT)

        # Verify file removal was attempted (the path will be the actual file path)
        mock_os_remove.assert_called()
        # Attachment should be deleted
        with self.assertRaises(Attachment.DoesNotExist):
            attachment.refresh_from_db()

    @mock.patch("mailer.models.send")
    @mock.patch("os.remove")
    def test_attachments_stay_with_a_message_that_was_not_sent(self, mock_os_remove, mock_send):
        """It stays a draft and can be sent again, attachments included (#662)."""
        mock_send.return_value = NOT_SENT
        test_file = SimpleUploadedFile(
            "test_file.pdf", b"file_content", content_type="application/pdf"
        )
        attachment = Attachment.objects.create(msg=self.message, f=test_file)

        self.assertEqual(self.message.submit(), NOT_SENT)

        mock_os_remove.assert_not_called()
        attachment.refresh_from_db()
        self.message.refresh_from_db()
        self.assertFalse(self.message.sent)

    @mock.patch("mailer.models.send")
    def test_submit_with_association_email_enabled(self, mock_send):
        """Test submit method when SEND_FROM_ASSOCIATION_EMAIL is True and sender has association_email"""
        mock_send.return_value = SENT

        with override_settings(SEND_FROM_ASSOCIATION_EMAIL=True):
            self.message.submit(sender=self.sender)

        # Check that send was called with sender's association email
        self.assertTrue(mock_send.called)
        call_args = mock_send.call_args
        from_addr = call_args[0][2]  # from_addr is the 3rd positional argument
        expected_from = f"{self.sender.name} <{self.sender.association_email}>"
        self.assertEqual(from_addr, expected_from)

    def test_filter_queryset_by_change_permissions_member(self):
        """Test filter_queryset_by_change_permissions_member filters by creator"""
        filtered = Message.filter_queryset_by_change_permissions_member(
            self.sender, Message.objects.all()
        )
        self.assertEqual(filtered.count(), 0)


class PersonalisedSubmitTestCase(BasicMailerTestCase):
    """D-T2: a message from a template that names {prename} or {name} is personalised."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.template = MailTemplate.objects.create(name="T", subject="S", body="B")
        cls.fritz.alternative_email = "eltern@foo.com"
        cls.fritz.save()

    def message(self, subject, content, **kwargs):
        message = Message.objects.create(subject=subject, content=content, **kwargs)
        message.to_members.add(self.fritz, self.paul)
        return message

    def mails(self):
        return sorted((m.to[0], m.subject, m.body) for m in mail.outbox)

    def test_personalised(self):
        message = self.message(
            "Hallo_{prename}",
            "Liebe*r {name}, {excursion} und { bleiben }.",
            template=self.template,
            personalised=True,
        )
        self.assertEqual(message.submit(), SENT)
        self.assertEqual(
            self.mails(),
            [
                (
                    "eltern@foo.com",
                    "Hallo Fritz",
                    "Liebe*r Fritz Wulter, {excursion} und { bleiben }.",
                ),
                (
                    "fritz@foo.com",
                    "Hallo Fritz",
                    "Liebe*r Fritz Wulter, {excursion} und { bleiben }.",
                ),
                ("paul@foo.com", "Hallo Paul", "Liebe*r Paul Wulter, {excursion} und { bleiben }."),
            ],
        )
        ids = {m.extra_headers["Message-ID"] for m in mail.outbox}
        self.assertEqual(len(ids), 3)
        self.assertTrue(all("List-Unsubscribe" in m.extra_headers for m in mail.outbox))
        message.refresh_from_db()
        self.assertTrue(message.sent)

    def test_not_personalised_is_sent_as_written(self):
        """Parity: without ``personalised`` the text goes out byte for byte, as before T3.

        A message typed by hand is never personalised, whatever the flag said.
        """
        for kwargs in ({}, {"personalised": True}):
            mail.outbox = []
            message = self.message("Hallo {prename}", "Text {name} {{ }", **kwargs)
            self.assertEqual(message.submit(), SENT)
            self.assertEqual(
                self.mails(),
                [
                    (address, "Hallo {prename}", "Text {name} {{ }")
                    for address in ("eltern@foo.com", "fritz@foo.com", "paul@foo.com")
                ],
            )
            ids = {m.extra_headers["Message-ID"] for m in mail.outbox}
            self.assertEqual(ids, {f"<{message.pk}@{settings.DOMAIN}>"})

    def test_personalised_decided_on_save(self):
        """Every save decides ``personalised``, so an edit in the admin keeps it right."""
        message = self.message("Hallo {prename}", "Text", template=self.template)
        self.assertTrue(message.personalised)
        message.subject = "Hallo"
        message.save()
        message.refresh_from_db()
        self.assertFalse(message.personalised)
        message.content = "Liebe*r {name}"
        message.save()
        self.assertTrue(message.personalised)
        message.template = None
        message.save()
        self.assertFalse(message.personalised)

    @mock.patch("mailer.mailutils.mail.get_connection", side_effect=OSError)
    def test_personalised_not_sent(self, _connection):
        message = self.message("{prename}", "B", template=self.template, personalised=True)
        self.assertEqual(message.submit(), NOT_SENT)
        message.refresh_from_db()
        self.assertFalse(message.sent)


class AttachmentTestCase(BasicMailerTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.message = Message.objects.create(subject="Test Message", content="Test content")
        cls.attachment = Attachment.objects.create(msg=cls.message)

    def test_str_with_file(self):
        # Simulate a file name
        self.attachment.f.name = "attachments/test_document.pdf"
        self.assertEqual(str(self.attachment), "test_document.pdf")

    def test_str_without_file(self):
        self.assertEqual(str(self.attachment), _("Empty"))
