"""The leaders' side of the registration for an excursion by a personal link
(#120): settings, inviting, resending and revoking, and the task mailing the
invitations."""

import datetime
from importlib import import_module
from unittest import mock

from audit.testing import AuditTestMixin
from contrib.testing import ApiTestMixin
from contrib.testing import grant_permissions
from contrib.testing import make_member_user
from django.apps import apps
from django.conf import settings
from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.test import override_settings
from django.test import TestCase
from django.utils import timezone
from mailer.models import MailTemplate
from members.models import ExcursionInvitation
from members.models import ExcursionRegistrationSettings
from members.models import Group
from members.models import MemberNoteList
from members.models import NewMemberOnList
from members.tasks import send_excursion_invitations

from .excursion_registrations import registration_excursion
from .excursion_registrations import registration_member

QUEUE = "members.api.excursion_registration.send_excursion_invitations"


class RegistrationApiTestCase(AuditTestMixin, ApiTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.leader_user, cls.leader = make_member_user("leader", email="leader@localhost")
        cls.other_user, cls.other = make_member_user("other")
        cls.excursion = registration_excursion()
        cls.excursion.jugendleiter.add(cls.leader)
        cls.group = Group.objects.create(name="J1")
        cls.mia = registration_member("Mia", alternative_email="mia@localhost")
        cls.ben = registration_member("Ben")
        cls.quiet = registration_member("Quiet", gets_newsletter=False)
        cls.nomail = registration_member("Nomail")
        cls.nomail.email = ""
        cls.nomail.save()
        for member in (cls.mia, cls.ben, cls.quiet, cls.nomail, cls.leader):
            member.group.add(cls.group)
        # Groups are those the leader may address (``listable_groups``).
        cls.group.leiters.add(cls.leader)
        cls.template = MailTemplate.objects.get(
            context_kind=MailTemplate.EXCURSION_INVITATION, shared=True
        )

    def setUp(self):
        cache.clear()
        queue = mock.patch(QUEUE)
        self.queue = queue.start()
        self.addCleanup(queue.stop)
        # The worker, run right away.
        self.queue.delay.side_effect = send_excursion_invitations

    def url(self, path=""):
        return "/api/members/excursions/{}/{}".format(self.excursion.pk, path)

    def get(self, url, user=None):
        return self.client.get(url, **self.auth(user or self.leader_user))

    def send(self, method, url, payload=None, user=None):
        return getattr(self.client, method)(
            url,
            data=payload,
            content_type="application/json",
            **self.auth(user or self.leader_user),
        )

    def open(self, **fields):
        return ExcursionRegistrationSettings.objects.update_or_create(
            excursion=self.excursion, defaults={"open": True, **fields}
        )[0]

    def invite(self, recipients=None, user=None, **payload):
        payload["recipients"] = recipients or {"groups": [self.group.pk]}
        with self.recorded() as entries:
            r = self.send("post", self.url("invitations"), payload, user)
        self.entries = entries
        return r

    # --- settings -----------------------------------------------------------

    def test_the_settings_are_the_defaults_until_saved(self):
        r = self.get(self.url("registration"))
        self.assertEqual(r.status_code, 200, r.content)
        data = r.json()
        self.assertFalse(data["open"])
        self.assertIsNone(data["deadline"])
        self.assertIsNone(data["capacity"])
        self.assertEqual(data["question"], "")
        self.assertEqual(data["consent_text"], "")
        self.assertEqual(data["registered"], 0)
        self.assertFalse(data["full"])
        begin = datetime.datetime.fromisoformat(data["effective_deadline"])
        self.assertLess(abs(begin - self.excursion.date), datetime.timedelta(milliseconds=1))
        self.assertFalse(ExcursionRegistrationSettings.objects.exists())

    def test_saving_the_settings(self):
        deadline = self.excursion.date - datetime.timedelta(days=2)
        payload = {
            "open": True,
            "deadline": deadline.isoformat(),
            "capacity": 0,
            "question": "Abfahrtsort?",
            "consent_text": "Meine Eltern sind einverstanden.",
        }
        r = self.send("put", self.url("registration"), payload)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["full"])
        self.assertEqual(r.json()["consent_text"], "Meine Eltern sind einverstanden.")
        registration = self.excursion.registration_settings
        self.assertTrue(registration.open)
        self.assertEqual(registration.deadline, deadline)
        self.assertEqual(registration.question, "Abfahrtsort?")
        self.assertEqual(registration.consent_text, "Meine Eltern sind einverstanden.")
        payload["capacity"] = None
        r = self.send("put", self.url("registration"), payload)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(ExcursionRegistrationSettings.objects.count(), 1)
        self.assertIsNone(r.json()["capacity"])

    def test_a_deadline_after_the_end_or_a_negative_capacity_is_refused(self):
        late = (self.excursion.end + datetime.timedelta(days=1)).isoformat()
        r = self.send("put", self.url("registration"), {"deadline": late})
        self.assertEqual(r.status_code, 422, r.content)
        r = self.send("put", self.url("registration"), {"capacity": -1})
        self.assertEqual(r.status_code, 422, r.content)
        self.assertFalse(ExcursionRegistrationSettings.objects.exists())

    def test_only_who_may_edit_the_excursion(self):
        invitation = ExcursionInvitation.objects.create(excursion=self.excursion, member=self.mia)
        for method, url in [
            ("get", self.url("registration")),
            ("put", self.url("registration")),
            ("get", self.url("invitations")),
            ("post", self.url("invitations")),
            ("post", f"/api/members/excursion-invitations/{invitation.pk}/resend"),
            ("delete", f"/api/members/excursion-invitations/{invitation.pk}"),
        ]:
            with self.subTest(method=method, url=url):
                payload = {"recipients": {}} if url.endswith("invitations") else {}
                r = self.send(method, url, payload, user=self.other_user)
                self.assertEqual(r.status_code, 403, r.content)
        self.assertTrue(ExcursionInvitation.objects.filter(pk=invitation.pk).exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_the_global_permission_is_enough(self):
        user = grant_permissions(self.other_user, "members.change_global_freizeit")
        self.assertEqual(self.get(self.url("registration"), user).status_code, 200)

    # --- inviting -----------------------------------------------------------

    def test_inviting_needs_an_open_registration(self):
        r = self.invite()
        self.assertEqual(r.status_code, 422, r.content)
        self.open(open=False)
        self.assertEqual(self.invite().status_code, 422)
        self.open(deadline=timezone.now() - datetime.timedelta(minutes=1))
        self.assertEqual(self.invite().status_code, 422)
        self.assertFalse(ExcursionInvitation.objects.exists())

    def test_a_dry_run_counts_and_sends_nothing(self):
        self.open()
        r = self.invite(dry_run=True)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(
            r.json(),
            {
                "invited": 2,
                "already_invited": 0,
                "skipped": 2,
                "skipped_members": [
                    {"id": self.nomail.pk, "name": "Nomail Tester"},
                    {"id": self.quiet.pk, "name": "Quiet Tester"},
                ],
                "dry_run": True,
            },
        )
        self.assertFalse(ExcursionInvitation.objects.exists())
        self.assertEqual(self.entries, [])
        self.assertEqual(len(mail.outbox), 0)

    def test_inviting_mails_each_member_their_own_link(self):
        self.open(deadline=self.excursion.date - datetime.timedelta(days=1))
        r = self.invite()
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["invited"], 2)
        self.assertEqual(r.json()["skipped"], 2)
        invitations = ExcursionInvitation.objects.filter(excursion=self.excursion)
        self.assertEqual({i.member for i in invitations}, {self.mia, self.ben})
        for invitation in invitations:
            self.assertEqual(invitation.created_by, self.leader)
            self.assertIsNotNone(invitation.sent_at)
        # Mia gets it at both of her addresses.
        self.assertEqual(len(mail.outbox), 3)
        mia = ExcursionInvitation.objects.get(member=self.mia)
        to_mia = [m for m in mail.outbox if mia.key in m.body]
        self.assertEqual(
            sorted(m.to[0] for m in to_mia), sorted([settings.TEST_MAIL, "mia@localhost"])
        )
        message = to_mia[0]
        self.assertIn("/freizeit/anmelden?key=" + mia.key, message.body)
        self.assertIn("Hallo Mia,", message.body)
        self.assertIn("Allgäu", message.body)
        self.assertIn("Leader Test", message.body)
        self.assertEqual(message.subject, "Anmeldung: Hüttentour")
        self.assertIn(settings.DEFAULT_SENDING_MAIL, message.from_email)
        self.assertEqual(message.reply_to, ["leader@localhost"])
        self.assertIn("List-Unsubscribe", message.extra_headers)
        deadline = timezone.localtime(self.excursion.registration_settings.deadline)
        self.assertIn(deadline.strftime("%d.%m.%Y %H:%M"), message.body)
        event = self.assertEvent(self.entries, "excursion.invitations_sent", self.excursion)
        self.assertEqual(event.data, {"count": 2})

    def test_inviting_again_sends_nothing_again(self):
        self.open()
        self.invite()
        mail.outbox = []
        keys = set(ExcursionInvitation.objects.values_list("key", flat=True))
        r = self.invite()
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["invited"], 0)
        self.assertEqual(r.json()["already_invited"], 2)
        self.assertEqual(set(ExcursionInvitation.objects.values_list("key", flat=True)), keys)
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(self.entries, [])
        self.queue.delay.assert_called_once()

    def test_members_and_note_lists(self):
        self.open()
        notelist = MemberNoteList.objects.create(title="Interessierte")
        NewMemberOnList.objects.create(memberlist=notelist, member=self.ben)
        user = grant_permissions(self.leader_user, "members.view_membernotelist")
        r = self.invite(
            {"members": [self.mia.pk, self.leader.pk], "notelist": notelist.pk}, user=user
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["invited"], 2)
        self.assertEqual(r.json()["skipped"], 0)

    def test_a_note_list_needs_the_permission_to_view_it(self):
        self.open()
        notelist = MemberNoteList.objects.create(title="Interessierte")
        NewMemberOnList.objects.create(memberlist=notelist, member=self.nomail)
        for dry_run in (True, False):
            with self.subTest(dry_run=dry_run):
                r = self.invite({"notelist": notelist.pk}, dry_run=dry_run)
                self.assertEqual(r.status_code, 403, r.content)
                self.assertNotIn(b"Nomail", r.content)
        self.assertFalse(ExcursionInvitation.objects.exists())
        self.assertNotIn("excursion.invitations_sent", [e.action for e in self.entries])
        self.assertEqual(len(mail.outbox), 0)

    def test_unknown_recipients_are_refused(self):
        self.open()
        user = grant_permissions(self.leader_user, "members.view_membernotelist")
        for recipients in [{"groups": [0]}, {"members": [0]}, {"notelist": 0}]:
            with self.subTest(recipients=recipients):
                self.assertEqual(self.invite(recipients, user=user).status_code, 422)
        self.assertFalse(ExcursionInvitation.objects.exists())

    def test_groups_are_those_the_caller_may_address(self):
        self.open()
        other_group = Group.objects.create(name="J2")
        other_group.leiters.add(self.other)
        self.quiet.group.add(other_group)
        for dry_run in (True, False):
            with self.subTest(dry_run=dry_run):
                r = self.invite({"groups": [self.group.pk, other_group.pk]}, dry_run=dry_run)
                self.assertEqual(r.status_code, 422, r.content)
                self.assertIn(str(other_group.pk), r.json()["errors"]["groups"][0])
                self.assertNotIn(b"Quiet", r.content)
        self.assertFalse(ExcursionInvitation.objects.exists())
        self.assertEqual(len(mail.outbox), 0)
        # Single members stay open, as for participants.
        r = self.invite({"members": [self.quiet.pk, self.mia.pk]})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["invited"], 1)
        # The groups whose members one may list may be addressed.
        user = grant_permissions(self.leader_user, "members.list_global_member")
        r = self.invite({"groups": [other_group.pk]}, user=user, dry_run=True)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["skipped"], 1)

    def test_a_user_without_a_member_invites_as_nobody(self):
        self.open()
        admin = User.objects.create_superuser("admin", password="secret")
        r = self.invite(user=admin)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(ExcursionInvitation.objects.exclude(created_by=None).exists())

    @override_settings(API_INVITATION_THROTTLE_RATE="1/h")
    def test_inviting_is_rate_limited(self):
        self.open()
        self.assertEqual(self.invite(dry_run=True).status_code, 200)
        self.assertEqual(self.invite().status_code, 429)
        self.assertFalse(ExcursionInvitation.objects.exists())

    # --- templates ----------------------------------------------------------

    def personal(self, creator, **fields):
        fields = {
            "name": "Meine",
            "subject": "Komm mit",
            "body": "Hier: {registration_link}",
            "context_kind": MailTemplate.EXCURSION_INVITATION,
            **fields,
        }
        return MailTemplate.objects.create(created_by=creator, **fields)

    def test_the_own_template(self):
        self.open()
        template = self.personal(self.leader)
        r = self.invite({"members": [self.ben.pk]}, template_id=template.pk)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(mail.outbox[0].subject, "Komm mit")

    def test_templates_that_may_not_be_used(self):
        self.open()
        refused = [
            self.personal(self.other),
            self.personal(self.leader, archived=True),
            self.personal(self.leader, context_kind=MailTemplate.EXCURSION),
            # Saved around its checks.
            self.personal(self.leader, body="Kein Link"),
        ]
        for template in refused:
            with self.subTest(template=template.body):
                r = self.invite(template_id=template.pk)
                self.assertEqual(r.status_code, 422, r.content)
                self.assertIn("template_id", r.json()["errors"])
        admin = User.objects.create_superuser("admin", password="secret")
        r = self.invite(user=admin, template_id=refused[0].pk)
        self.assertEqual(r.status_code, 422, r.content)
        self.assertFalse(ExcursionInvitation.objects.exists())

    def test_without_a_default_template(self):
        self.open()
        self.template.archived = True
        self.template.save()
        r = self.invite()
        self.assertEqual(r.status_code, 422, r.content)

    def test_the_default_template_and_its_migration(self):
        self.template.full_clean()
        migration = import_module("mailer.migrations.0017_default_excursion_invitation_template")
        self.assertEqual(self.template.body, migration.BODY)
        migration.remove_template(apps, None)
        self.assertFalse(MailTemplate.objects.exists())
        migration.create_template(apps, None)
        migration.create_template(apps, None)
        template = MailTemplate.objects.get()
        self.assertTrue(template.shared)
        # Kept once changed.
        template.body += "Bis bald!"
        template.save()
        migration.remove_template(apps, None)
        self.assertTrue(MailTemplate.objects.exists())

    # --- list, resend, revoke -----------------------------------------------

    def test_the_list_of_invitations(self):
        self.open(question="Essen?")
        self.invite()
        ExcursionInvitation.objects.get(member=self.ben).respond(True, "vegetarisch")
        r = self.get(self.url("invitations"))
        self.assertEqual(r.status_code, 200, r.content)
        data = r.json()
        self.assertEqual([row["member"]["name"] for row in data], ["Ben Tester", "Mia Tester"])
        self.assertEqual(data[0]["status"], "registered")
        self.assertEqual(data[0]["answer"], "vegetarisch")
        self.assertIsNone(data[0]["consent_at"])
        self.assertEqual(data[0]["created_by"]["id"], self.leader.pk)
        self.assertEqual(data[1]["status"], "pending")

    def test_the_list_shows_when_the_consent_was_given(self):
        self.open(consent_text="Einverstanden.")
        self.invite()
        invitation = ExcursionInvitation.objects.get(member=self.ben)
        invitation.respond(True, consent=True)
        data = self.get(self.url("invitations")).json()
        given = datetime.datetime.fromisoformat(data[0]["consent_at"])
        self.assertLess(abs(given - invitation.consent_at), datetime.timedelta(milliseconds=1))

    def test_resending_mails_the_same_link(self):
        self.open()
        invitation = ExcursionInvitation.objects.create(excursion=self.excursion, member=self.ben)
        url = f"/api/members/excursion-invitations/{invitation.pk}/resend"
        with self.recorded() as entries:
            r = self.send("post", url, {})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["id"], invitation.pk)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(invitation.key, mail.outbox[0].body)
        event = self.assertEvent(entries, "excursion.invitations_sent", self.excursion)
        self.assertEqual(event.data, {"count": 1, "member": self.ben.pk})
        invitation.refresh_from_db()
        self.assertIsNotNone(invitation.sent_at)

    def test_resending_is_refused_when_closed_or_unwanted(self):
        invitation = ExcursionInvitation.objects.create(excursion=self.excursion, member=self.quiet)
        url = f"/api/members/excursion-invitations/{invitation.pk}/resend"
        self.assertEqual(self.send("post", url, {}).status_code, 422)
        self.open()
        r = self.send("post", url, {})
        self.assertEqual(r.status_code, 422, r.content)
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(self.send("post", url + "x", {}).status_code, 404)

    def test_revoking(self):
        invitation = ExcursionInvitation.objects.create(excursion=self.excursion, member=self.ben)
        url = f"/api/members/excursion-invitations/{invitation.pk}"
        self.assertEqual(self.send("delete", url).status_code, 204)
        self.assertFalse(ExcursionInvitation.objects.exists())
        self.assertEqual(
            self.client.get(
                f"/api/members/public/excursion-registration/{invitation.key}"
            ).status_code,
            404,
        )
        self.assertEqual(self.send("delete", url).status_code, 404)


class SendInvitationsTaskTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.excursion = registration_excursion()
        ExcursionRegistrationSettings.objects.create(excursion=cls.excursion, open=True)
        cls.invitation = ExcursionInvitation.objects.create(
            excursion=cls.excursion, member=registration_member("Mia")
        )

    def send(self, ids):
        return send_excursion_invitations(ids, "Hallo {prename}", "{registration_link}")

    def test_nothing_to_send(self):
        self.assertEqual(self.send([])["sent"], 0)
        self.invitation.key = ""
        self.invitation.save()
        self.assertEqual(self.send([self.invitation.pk])["sent"], 0)
        self.assertEqual(len(mail.outbox), 0)

    def test_without_leaders_nobody_is_reply_to(self):
        self.assertEqual(self.send([self.invitation.pk])["sent"], 1)
        self.assertEqual(mail.outbox[0].reply_to, [])
        self.assertEqual(mail.outbox[0].subject, "Hallo Mia")

    def test_nothing_is_sent_once_registration_has_closed(self):
        ExcursionRegistrationSettings.objects.filter(excursion=self.excursion).update(open=False)
        with self.assertLogs("members.tasks", "INFO") as logs:
            self.assertEqual(self.send([self.invitation.pk])["sent"], 0)
        self.assertIn("registration is closed", logs.output[0])
        self.assertEqual(len(mail.outbox), 0)
        self.invitation.refresh_from_db()
        self.assertIsNone(self.invitation.sent_at)

    def test_a_failed_send_records_no_time(self):
        with mock.patch("mailer.outbox.send_all", return_value=0):
            self.assertEqual(self.send([self.invitation.pk])["sent"], 0)
        self.invitation.refresh_from_db()
        self.assertIsNone(self.invitation.sent_at)
