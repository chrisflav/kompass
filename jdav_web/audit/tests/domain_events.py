"""Every domain event, recorded where it happens."""

import datetime
from decimal import Decimal

import audit
from audit.events import EVENTS
from audit.models import AuditEntry
from audit.testing import AuditTestMixin
from contrib.testing import ApiTestMixin
from contrib.testing import grant_permissions
from contrib.testing import make_member_user
from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import override_settings
from django.test import TestCase
from django.utils import timezone
from finance.models import Bill
from finance.models import Ledger
from finance.models import Statement
from finance.models import Transaction
from logindata import two_factor
from logindata.models import TOTPDevice
from mailer.models import MailDeliveryState
from mailer.models import MailTemplate
from mailer.models import Message
from members.api.public import _echo_member
from members.models import confirm_mail_by_key
from members.models import DIVERSE
from members.models import Group
from members.models import InvitationToGroup
from members.models import Member
from members.models import MemberWaitingList


class RegistryTestCase(AuditTestMixin, TestCase):
    def test_every_event_can_be_recorded(self):
        with self.recorded() as entries:
            for name in EVENTS:
                audit.event(name, actor="system")
        self.assertEqual([e.action for e in entries], list(EVENTS))
        self.assertTrue(all(str(event.label) for event in EVENTS.values()))


class MemberEventTestCase(AuditTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.group = Group.objects.create(name="Gemsen")
        cls.member = Member.objects.create(
            prename="Eva",
            lastname="Echo",
            birth_date=datetime.date(2010, 1, 1),
            email=settings.TEST_MAIL,
            gender=DIVERSE,
        )

    def test_echo(self):
        with self.recorded() as entries:
            self.member.request_echo()
        self.assertEvent(entries, "member.echo_requested", self.member)
        with self.recorded() as entries:
            self.member.record_echo_password_failure()
        self.assertEqual(
            self.assertEvent(entries, "member.echo_failed", self.member).data,
            {"reason": "wrong_password"},
        )

    def test_echo_with_an_expired_or_locked_key(self):
        self.member.echo_key = "k" * 32
        self.member.echo_expire = timezone.now() - datetime.timedelta(days=1)
        self.member.save()
        with self.recorded() as entries, self.assertRaises(ValidationError):
            _echo_member(self.member.echo_key, "")
        self.assertEqual(entries[-1].data, {"reason": "expired"})
        self.member.echo_expire = timezone.now() + datetime.timedelta(days=1)
        self.member.echo_password_failures = 100
        self.member.save()
        with self.recorded() as entries, self.assertRaises(ValidationError):
            _echo_member(self.member.echo_key, "")
        self.assertEqual(entries[-1].data, {"reason": "locked"})

    def test_registration_and_confirmation(self):
        with self.recorded() as entries:
            self.member.create_from_registration(None, self.group)
        self.assertEvent(entries, "member.registration_submitted", self.member)
        self.member.confirmed_mail = self.member.confirmed_alternative_mail = True
        with self.recorded() as entries:
            self.member.confirm()
            self.member.unconfirm()
            self.member.force_confirm()
        self.assertEqual(
            [(e.action, e.data) for e in entries if e.kind == AuditEntry.EVENT],
            [
                ("member.confirmed", {}),
                ("member.unconfirmed", {}),
                ("member.confirmed", {"forced": True}),
            ],
        )

    def test_unsubscribe(self):
        self.member.unsubscribe_key = "u" * 32
        self.member.unsubscribe_expire = timezone.now() + datetime.timedelta(days=1)
        self.member.save()
        with self.recorded() as entries:
            self.assertTrue(self.member.unsubscribe("u" * 32))
        self.assertEvent(entries, "member.unsubscribed", self.member)

    @override_settings(ALLOWED_EMAIL_DOMAINS_FOR_INVITE_AS_USER=["*"])
    def test_account_invitation_and_password_reset(self):
        issuer = User.objects.create_user("issuer", password="x")
        with self.recorded() as entries:
            self.assertTrue(self.member.invite_as_user(issuer))
        self.assertEvent(entries, "member.account_invited", self.member)
        self.member.user = User.objects.create_user("eva", password="x")
        self.member.save()
        with self.recorded() as entries:
            self.assertTrue(self.member.request_password_reset(issuer))
        self.assertEvent(entries, "member.password_reset_requested", self.member)

    def test_demotion(self):
        pk = self.member.pk
        with self.recorded() as entries:
            self.member.demote_to_waiter()
        entry = self.assertEvent(entries, "member.demoted_to_waiter")
        self.assertEqual(entry.object_id, str(pk))
        self.assertNotStored(entry, str(self.member))


class WaitingListEventTestCase(AuditTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.group = Group.objects.create(name="Steinböcke")
        cls.waiter = MemberWaitingList.objects.create(
            prename="Wanda",
            lastname="Warte",
            gender=DIVERSE,
            email=settings.TEST_MAIL,
            birth_date=datetime.date(2012, 1, 1),
            confirm_mail_key="c" * 32,
        )

    def test_mail_confirmation(self):
        with self.recorded() as entries:
            confirm_mail_by_key("c" * 32)
        entry = self.assertEvent(entries, "member.email_confirmed", self.waiter)
        # Not the address: only that it was confirmed.
        self.assertEqual(entry.data, {})

    def test_waiting(self):
        with self.recorded() as entries:
            self.waiter.ask_for_wait_confirmation()
            key = self.waiter.generate_wait_confirmation_key()
            self.waiter.confirm_waiting(key)
        self.assertEqual(
            self.assertEvent(entries, "waiter.wait_confirmation_requested", self.waiter).data,
            {"reminder": 1},
        )
        self.assertEvent(entries, "waiter.wait_confirmed", self.waiter)
        with self.recorded() as entries:
            self.waiter.unregister()
        self.assertEvent(entries, "waiter.unregistered")

    def test_invitations(self):
        with self.recorded() as entries:
            self.waiter.invite_to_group(self.group)
        invitation = InvitationToGroup.objects.get()
        entry = self.assertEvent(entries, "invitation.sent", invitation)
        self.assertEqual(entry.data, {"waiter": self.waiter.pk, "group": self.group.pk})
        with self.recorded() as entries:
            invitation.confirm()
            invitation.reject()
        self.assertEvent(entries, "invitation.accepted", invitation)
        self.assertEvent(entries, "invitation.rejected", invitation)


class AccountEventTestCase(AuditTestMixin, TestCase):
    def test_second_factor_events(self):
        user = User.objects.create_user("faktor", password="x")
        device = TOTPDevice.objects.create(user=user, name="Handy", encrypted_secret="s")
        with self.recorded() as entries:
            two_factor.factor_added(user, device, first=True)
            two_factor.attempt_failed(user, 1)
        added = self.assertEvent(entries, "auth.two_factor_added", device)
        self.assertEqual((added.actor_id, added.data), (user.pk, {"first": True}))
        # Not the factor's name.
        self.assertNotStored(added, "Handy")
        failed = self.assertEvent(entries, "auth.login_failed", user)
        self.assertEqual(failed.data, {"reason": "second_factor"})


class MailEventTestCase(AuditTestMixin, ApiTestMixin, TestCase):
    def test_message_sent(self):
        message = Message.objects.create(subject="Hallo", content="Text")
        with self.recorded() as entries:
            result = message.submit()
        entry = self.assertEvent(entries, "message.sent", message)
        self.assertEqual(entry.data, {"result": result, "recipients": 0})

    def test_message_sent_from_template(self):
        template = MailTemplate.objects.create(name="Vorlage", subject="Hallo", body="Text")
        self.assertEqual(str(template), "Vorlage")
        message = Message.objects.create(subject="Hallo", content="Text", template=template)
        with self.recorded() as entries:
            result = message.submit()
        entry = self.assertEvent(entries, "message.sent", message)
        self.assertEqual(entry.data, {"result": result, "recipients": 0, "template": template.pk})

    def test_message_sent_counts_the_mails_sent(self):
        """``recipients`` is what went out, plain and personalised (T3 review)."""
        template = MailTemplate.objects.create(name="Vorlage", subject="Hallo", body="Text")

        def member(prename, email, **kwargs):
            return Member.objects.create(
                prename=prename,
                lastname="Muster",
                birth_date=datetime.date(2000, 1, 1),
                email=email,
                gender=DIVERSE,
                **kwargs,
            )

        members = [
            member("Ana", "ana@example.org", alternative_email="eltern@example.org"),
            member("Bo", "bo@example.org", gets_newsletter=False),
            member("Cy", "weg@example.org"),
        ]
        MailDeliveryState.objects.create(email="weg@example.org", suspended=True)
        for content, kwargs, sent in (
            ("Text", {}, 3),
            ("Hallo {prename}", {"template": template}, 2),
        ):
            message = Message.objects.create(subject="Hallo", content=content, **kwargs)
            message.to_members.add(*members)
            with self.recorded() as entries:
                message.submit()
            entry = self.assertEvent(entries, "message.sent", message)
            self.assertEqual(entry.data["recipients"], sent)

    @override_settings(MAIL_HARD_BOUNCE_LIMIT=2)
    def test_suspended_by_bounces(self):
        state = MailDeliveryState.objects.create(email="weg@example.org")
        with self.recorded() as entries:
            for _ in range(3):
                state.record_bounce(True, status="5.1.1")
        entry = self.assertEvent(entries, "delivery.suspended", state)
        self.assertEqual(entry.data, {"reason": "bounces"})
        # Neither the address nor the bounce status.
        self.assertNotStored(entry, "weg@example.org", "5.1.1")

    def test_suspended_and_reactivated_by_hand(self):
        user = grant_permissions(
            User.objects.create_user("post", password="x", is_staff=True),
            "mailer.change_maildeliverystate",
            "mailer.add_maildeliverystate",
        )
        with self.recorded() as entries:
            r = self.client.post(
                "/api/mailer/delivery-states/suspend",
                {"email": "hand@example.org"},
                content_type="application/json",
                **self.auth(user),
            )
            state = MailDeliveryState.objects.get(email="hand@example.org")
            self.client.post(
                "/api/mailer/delivery-states/reactivate",
                {"ids": [state.pk]},
                content_type="application/json",
                **self.auth(user),
            )
        self.assertEqual(r.status_code, 200, r.content)
        suspended = self.assertEvent(entries, "delivery.suspended", state)
        self.assertEqual((suspended.data, suspended.actor_id), ({"reason": "manual"}, user.pk))
        self.assertEqual(
            self.assertEvent(entries, "delivery.reactivated").data, {"ids": [state.pk], "count": 1}
        )


class StatementEventTestCase(AuditTestMixin, ApiTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.owner_user, cls.owner = make_member_user("sowner")
        cls.manager_user, cls.manager = make_member_user("smanager")
        cls.manager_user = grant_permissions(
            cls.manager_user,
            "list_global_statement",
            "view_global_statement",
            "change_global_statement",
            "process_statementsubmitted",
            "may_manage_confirmed_statements",
            app_label="finance",
        )
        cls.ledger = Ledger.objects.create(name="Bank")

    def post(self, statement, action):
        return self.client.post(
            f"/api/finance/statements/{statement.pk}/{action}", **self.auth(self.manager_user)
        )

    def test_the_life_of_a_statement(self):
        statement = Statement.objects.create(short_description="Tour", created_by=self.owner)
        with self.recorded() as entries:
            statement.submit(self.owner)
            self.assertEqual(self.post(statement, "reject").status_code, 200)
            statement.refresh_from_db()
            statement.submit(self.owner)
        self.assertEqual(
            [e.action for e in entries if e.kind == AuditEntry.EVENT],
            ["statement.submitted", "statement.rejected", "statement.submitted"],
        )
        Bill.objects.create(
            statement=statement,
            short_description="Seil",
            amount=Decimal("3.00"),
            paid_by=self.owner,
            costs_covered=True,
        )
        Transaction.objects.create(
            reference="Seil",
            amount=Decimal("3.00"),
            member=self.owner,
            ledger=self.ledger,
            statement=statement,
        )
        statement = Statement.objects.get(pk=statement.pk)
        with self.recorded() as entries:
            self.assertTrue(statement.confirm(self.manager))
            self.assertEqual(self.post(statement, "unconfirm").status_code, 200)
        self.assertEqual(
            [e.action for e in entries if e.kind == AuditEntry.EVENT],
            ["statement.approved", "statement.confirmed", "statement.unconfirmed"],
        )
        self.assertEqual(entries[-1].actor_id, self.manager_user.pk)


class NoValuesTestCase(AuditTestMixin, TestCase):
    """An object is named by its model and id; ``str()`` of it is never stored."""

    def test_deletes_keep_no_repr(self):
        from logindata.models import OIDCAccount
        from logindata.models import RegistrationPassword
        from members.models import RegistrationPassword as GroupPassword

        user = User.objects.create_user("geheim", password="x")
        objects = [
            RegistrationPassword.objects.create(password="Sesam-oeffne-dich"),
            GroupPassword.objects.create(
                group=Group.objects.create(name="Gemsen"), password="Gemsenpasswort"
            ),
            MailDeliveryState.objects.create(email="privat@example.org"),
            OIDCAccount.objects.create(user=user, sub="extern-sub-4711"),
            Member.objects.create(
                prename="Gerda",
                lastname="Geheim",
                birth_date=datetime.date(2010, 1, 1),
                email=settings.TEST_MAIL,
                gender=DIVERSE,
            ),
        ]
        values = ["Sesam", "Gemsenpasswort", "privat@", "extern-sub", "Gerda", "Geheim"]
        with self.recorded() as entries:
            for obj in objects:
                obj.delete()
        deletes = [e for e in entries if e.action == "delete"]
        self.assertEqual(len(deletes), len(objects))
        for entry in entries:
            self.assertNotStored(entry, *values)
