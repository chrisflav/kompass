import tempfile
from unittest.mock import patch

from django.conf import settings
from django.core import mail
from django.test import override_settings
from mailer.mailutils import NOT_SENT
from mailer.mailutils import SENT
from mailer.models import MailDeliveryState
from mailer.outbox import NEWSLETTER
from mailer.outbox import NOTIFICATION
from mailer.outbox import send_personalised
from mailer.outbox import Template
from mailer.recipients import RecipientSet
from mailer.tasks import per_recipient
from mailer.tasks import send_personalised as send_personalised_task
from mailer.templating import TemplateError

from .utils import BasicMailerTestCase


@per_recipient
def personal_link(member, prefix):
    """A ``per_recipient`` function for the task, found by its dotted path."""
    return {"link": f"{prefix}{member.pk}"}


@override_settings(FRONTEND_BASE_URL="https://kompass.example")
class SendPersonalisedTestCase(BasicMailerTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.paul.alternative_email = "paul@bar.com"
        cls.paul.save()
        cls.fritz.gets_newsletter = False
        cls.fritz.save()

    def setUp(self):
        self.template = Template("Hallo {prename}", "Liebe*r {name}, {what}.")

    def send(self, recipients, kind=NEWSLETTER, **kwargs):
        kwargs.setdefault("sender", "sender@example.com")
        return send_personalised(
            self.template, recipients, {"what": "Ausfahrt"}, kind=kind, **kwargs
        )

    def mails_to(self):
        return {m.to[0]: m for m in mail.outbox}

    def test_newsletter(self):
        """Skips members without the newsletter, uses both addresses, keeps unsubscribing."""
        outcome = self.send([self.fritz, self.paul])
        self.assertEqual(
            outcome.as_dict(), {"status": SENT, "sent": 2, "skipped": 1, "suspended": 0}
        )
        mails = self.mails_to()
        self.assertEqual(set(mails), {"paul@foo.com", "paul@bar.com"})
        for m in mails.values():
            self.assertEqual(m.subject, "Hallo Paul")
            self.assertEqual(m.body, "Liebe*r Paul Wulter, Ausfahrt.")
            self.assertEqual(
                m.extra_headers["List-Unsubscribe"], "<https://kompass.example/abmelden>"
            )

    def test_notification(self):
        """Ignores ``gets_newsletter``, sends to ``email`` only, without ``List-Unsubscribe``."""
        outcome = self.send([self.fritz, self.paul], kind=NOTIFICATION)
        self.assertEqual(
            outcome.as_dict(), {"status": SENT, "sent": 2, "skipped": 0, "suspended": 0}
        )
        mails = self.mails_to()
        self.assertEqual(set(mails), {"fritz@foo.com", "paul@foo.com"})
        self.assertEqual(mails["fritz@foo.com"].subject, "Hallo Fritz")
        for m in mails.values():
            self.assertNotIn("List-Unsubscribe", m.extra_headers)

    def test_suspended_addresses_are_skipped(self):
        MailDeliveryState.objects.create(email="paul@bar.com", suspended=True)
        MailDeliveryState.objects.create(email="fritz@foo.com", suspended=True)
        MailDeliveryState.objects.create(email="paul@foo.com", hard_bounces=1)
        outcome = self.send([self.fritz, self.paul], kind=NOTIFICATION)
        self.assertEqual(outcome.sent, 1)
        self.assertEqual(outcome.suspended, 1)
        self.assertEqual(set(self.mails_to()), {"paul@foo.com"})

        mail.outbox = []
        outcome = self.send([self.paul])
        self.assertEqual((outcome.sent, outcome.suspended), (1, 1))
        self.assertEqual(set(self.mails_to()), {"paul@foo.com"})

    def test_recipient_set_and_per_recipient(self):
        recipients = RecipientSet(groups=[self.mygroup], members=[self.paul])
        self.template = Template("{link}", "{prename}: {link}")
        outcome = self.send(
            recipients, kind=NOTIFICATION, per_recipient=lambda m: {"link": f"/x/{m.pk}"}
        )
        self.assertEqual(outcome.sent, 2)
        mails = self.mails_to()
        self.assertEqual(mails["fritz@foo.com"].body, f"Fritz: /x/{self.fritz.pk}")
        self.assertEqual(mails["paul@foo.com"].subject, f"/x/{self.paul.pk}")

    def test_same_address_twice_gets_one_mail(self):
        self.paul.alternative_email = self.paul.email
        self.assertEqual(self.send([self.paul]).sent, 1)

    def test_member_without_address(self):
        self.paul.email = ""
        self.paul.alternative_email = None
        outcome = self.send([self.paul])
        self.assertEqual(
            outcome.as_dict(), {"status": NOT_SENT, "sent": 0, "skipped": 0, "suspended": 0}
        )
        self.assertEqual(mail.outbox, [])

    def test_line_break_in_subject_value(self):
        self.paul.prename = "Paul\nBcc: evil@example.com"
        self.send([self.paul], kind=NOTIFICATION)
        self.assertEqual(mail.outbox[0].subject, "Hallo Paul Bcc: evil@example.com")

    def test_missing_value_sends_nothing(self):
        self.template = Template("Hallo {prename}", "{unknown}")
        with self.assertRaises(TemplateError):
            self.send([self.paul, self.fritz], kind=NOTIFICATION)
        self.assertEqual(mail.outbox, [])

    def test_unknown_kind(self):
        with self.assertRaises(ValueError):
            self.send([self.paul], kind="spam")

    def test_nobody_to_send_to(self):
        with patch("mailer.mailutils.mail.get_connection") as connection:
            outcome = self.send([self.fritz])
        connection.assert_not_called()
        self.assertEqual(
            outcome.as_dict(), {"status": NOT_SENT, "sent": 0, "skipped": 1, "suspended": 0}
        )

    def test_backend_failure(self):
        with patch("mailer.mailutils.mail.get_connection") as connection:
            connection.return_value.send_messages.side_effect = Exception("down")
            outcome = self.send([self.paul])
        self.assertEqual((outcome.status, outcome.sent), (NOT_SENT, 0))

    def test_headers_sender_and_attachments(self):
        with tempfile.NamedTemporaryFile(suffix=".txt") as f:
            f.write(b"Packliste")
            f.flush()
            self.send(
                [self.paul],
                sender=settings.DEFAULT_SENDING_MAIL,
                reply_to=("leader@example.com",),
                message_id="<42@example.com>",
                attachments=[f.name],
            )
        self.assertEqual(len(mail.outbox), 2)
        for m in mail.outbox:
            self.assertIn(settings.DEFAULT_SENDING_NAME, m.from_email)
            self.assertEqual(m.reply_to, ["leader@example.com"])
            self.assertEqual(m.extra_headers["Message-ID"], "<42@example.com>")
            self.assertEqual(m.attachments[0][1], "Packliste")

    def test_reply_to_as_a_string(self):
        """A bare string is one address, not one per character."""
        self.send([self.paul], reply_to="leader@example.com")
        self.assertEqual(mail.outbox[0].reply_to, ["leader@example.com"])

    def test_message_id_per_mail_when_texts_differ(self):
        """The same text keeps the given id; different texts get one each, in its domain."""
        self.template = Template("Hallo", "{what}")
        self.send([self.fritz, self.paul], kind=NOTIFICATION, message_id="<42@example.com>")
        self.assertEqual({m.extra_headers["Message-ID"] for m in mail.outbox}, {"<42@example.com>"})
        mail.outbox.clear()
        self.send(
            [self.fritz, self.paul],
            kind=NOTIFICATION,
            message_id="<42@example.com>",
            per_recipient=lambda m: {"what": m.email},
        )
        ids = [m.extra_headers["Message-ID"] for m in mail.outbox]
        self.assertEqual(len(set(ids)), 2)
        self.assertNotIn("<42@example.com>", ids)
        self.assertTrue(all(i.endswith("@example.com>") for i in ids))


class SendPersonalisedTaskTestCase(BasicMailerTestCase):
    def test_task(self):
        result = send_personalised_task.apply(
            args=("Hi {prename}", "{link}", [self.fritz.pk, self.paul.pk], {}),
            kwargs={
                "kind": NOTIFICATION,
                "sender": "sender@example.com",
                "per_recipient": "mailer.tests.outbox.personal_link",
                "per_recipient_args": ["/r/"],
            },
        ).get()
        self.assertEqual(result, {"status": SENT, "sent": 2, "skipped": 0, "suspended": 0})
        bodies = {m.to[0]: m.body for m in mail.outbox}
        self.assertEqual(
            bodies, {"fritz@foo.com": f"/r/{self.fritz.pk}", "paul@foo.com": f"/r/{self.paul.pk}"}
        )

    def test_task_refuses_an_unregistered_function(self):
        with self.assertRaises(ValueError):
            send_personalised_task(
                "Hi",
                "Hi",
                [self.paul.pk],
                {},
                kind=NOTIFICATION,
                sender="sender@example.com",
                per_recipient="os.system",
            )
        self.assertEqual(mail.outbox, [])

    def test_task_without_per_recipient(self):
        result = send_personalised_task(
            "Hi {prename}",
            "{what}",
            [self.paul.pk],
            {"what": "Gruppenstunde"},
            kind=NEWSLETTER,
            sender="sender@example.com",
        )
        self.assertEqual(result["sent"], 1)
        self.assertEqual(mail.outbox[0].body, "Gruppenstunde")
