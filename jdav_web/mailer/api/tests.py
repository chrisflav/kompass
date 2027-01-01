"""End-to-end tests for the mailer REST API.

Mirrors ``members/tests/api.py``: real OAuth2 bearer-token authentication and
the object/row-level permission model, exercised through the HTTP API. The
``send`` helper is mocked (as in ``mailer/tests/models.py``) so ``submit`` is
tested for its state/permission effects without touching a mail server.
"""

import datetime
from functools import partial
from unittest import mock

from contrib.testing import ApiTestMixin
from contrib.testing import grant_permissions
from contrib.testing import make_member_user
from django.conf import settings
from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from mailer import templating
from mailer.api import router as mailer_router
from mailer.mailutils import SENT
from mailer.models import Attachment
from mailer.models import DeliveryAttempt
from mailer.models import EmailAddress
from mailer.models import MailDeliveryState
from mailer.models import MailTemplate
from mailer.models import Message
from mailer.models import SUBJECT_MAX_LENGTH
from members.models import DIVERSE
from members.models import Freizeit
from members.models import GEMEINSCHAFTS_TOUR
from members.models import Group
from members.models import Member
from members.models import MemberNoteList
from members.models import MUSKELKRAFT_ANREISE
from members.models import PermissionGroup
from members.models import PermissionMember


def internal_email(local_part):
    """Build an address whose domain passes ``Member.has_internal_email``."""
    domains = settings.ALLOWED_EMAIL_DOMAINS_FOR_INVITE_AS_USER
    domain = next((d for d in domains if d != "*"), "example.org")
    return "{}@{}".format(local_part, domain)


grant = partial(grant_permissions, app_label="mailer")


class MailerApiTestCase(ApiTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        # Owner has an internal email so it may compose/submit; it becomes the
        # creator of its own messages (the ``is_creator`` predicate).
        cls.owner_user, cls.owner = make_member_user("owner", internal_email("owner"))
        cls.owner_user = grant(cls.owner_user, "add_global_message")
        cls.other_user, cls.other = make_member_user("other")
        cls.admin_user, cls.admin = make_member_user("admin")
        cls.admin_user = grant(
            cls.admin_user,
            "list_global_message",
            "view_global_message",
            "change_global_message",
            "delete_global_message",
            "view_emailaddress",
            "add_emailaddress",
            "change_emailaddress",
            "delete_emailaddress",
        )
        # As in the admin, choosing arbitrary members as recipients needs the
        # global member list permission.
        cls.admin_user.user_permissions.add(
            Permission.objects.get(content_type__app_label="members", codename="list_global_member")
        )
        cls.admin_user = User.objects.get(pk=cls.admin_user.pk)
        cls.group = Group.objects.create(name="Alpenfuechse", year_from=2010, year_to=2015)

    def make_message(self, creator):
        message = Message.objects.create(subject="Hello", content="Body", created_by=creator)
        message.to_members.add(creator)
        return message

    # --- email addresses (standard perms, no scoping) ---------------------

    def test_email_addresses_forbidden_without_permission(self):
        r = self.client.get("/api/mailer/email-addresses", **self.auth(self.other_user))
        self.assertEqual(r.status_code, 403)

    def test_email_addresses_listed_with_permission(self):
        address = EmailAddress.objects.create(name="vorstand")
        address.to_members.add(self.owner)
        r = self.client.get("/api/mailer/email-addresses", **self.auth(self.admin_user))
        self.assertEqual(r.status_code, 200)
        rows = {row["name"]: row for row in r.json()}
        self.assertIn("vorstand", rows)
        self.assertEqual(rows["vorstand"]["email"], address.email)

    def test_email_address_create_and_computed_fields(self):
        r = self.client.post(
            "/api/mailer/email-addresses",
            data={"name": "kasse", "to_members": [self.owner.pk]},
            content_type="application/json",
            **self.auth(self.admin_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertEqual(body["email"], "kasse@{}".format(settings.DOMAIN))
        self.assertEqual(body["to_members"], [{"id": self.owner.pk, "name": self.owner.name}])
        self.assertNotIn("forwards", body)
        self.assertTrue(EmailAddress.objects.filter(name="kasse").exists())

    def test_email_address_detail_names_recipients_without_their_emails(self):
        # The admin never showed the resolved forward list; a plain viewer of
        # aliases must not learn the recipients' private addresses.
        _, grouped = make_member_user("grouped", "grouped-private@example.org")
        grouped.group.add(self.group)
        address = EmailAddress.objects.create(name="jugend")
        address.to_members.add(self.owner)
        address.to_groups.add(self.group)
        viewer = grant(self.other_user, "view_emailaddress")
        for url in (
            "/api/mailer/email-addresses/{}".format(address.pk),
            "/api/mailer/email-addresses",
        ):
            r = self.client.get(url, **self.auth(viewer))
            self.assertEqual(r.status_code, 200, r.content)
            self.assertNotIn(self.owner.email, r.content.decode())
            self.assertNotIn(grouped.email, r.content.decode())
        body = self.client.get(
            "/api/mailer/email-addresses/{}".format(address.pk), **self.auth(viewer)
        ).json()
        self.assertNotIn("forwards", body)
        self.assertEqual(body["to_groups"][0]["name"], self.group.name)

    def test_email_address_create_requires_recipient(self):
        r = self.client.post(
            "/api/mailer/email-addresses",
            data={"name": "empty"},
            content_type="application/json",
            **self.auth(self.admin_user),
        )
        self.assertEqual(r.status_code, 422)
        self.assertFalse(EmailAddress.objects.filter(name="empty").exists())

    def test_email_address_create_rejects_a_username(self):
        # mail to it would never reach the alias, see ``mailer.addresses``
        r = self.client.post(
            "/api/mailer/email-addresses",
            data={"name": self.admin_user.username.upper(), "to_members": [self.owner.pk]},
            content_type="application/json",
            **self.auth(self.admin_user),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("name", r.json()["errors"])
        self.assertFalse(EmailAddress.objects.exists())

    def test_email_address_rename_to_a_username_rejected(self):
        address = EmailAddress.objects.create(name="old")
        address.to_members.add(self.owner)
        r = self.client.put(
            "/api/mailer/email-addresses/{}".format(address.pk),
            data={"name": self.admin_user.username, "to_members": [self.owner.pk]},
            content_type="application/json",
            **self.auth(self.admin_user),
        )
        self.assertEqual(r.status_code, 422, r.content)
        address.refresh_from_db()
        self.assertEqual(address.name, "old")

    def test_email_address_that_already_collides_can_still_be_edited(self):
        # created before the check existed
        address = EmailAddress.objects.create(name=self.admin_user.username)
        r = self.client.put(
            "/api/mailer/email-addresses/{}".format(address.pk),
            data={
                "name": self.admin_user.username,
                "to_members": [self.owner.pk],
                "internal_only": True,
            },
            content_type="application/json",
            **self.auth(self.admin_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        address.refresh_from_db()
        self.assertTrue(address.internal_only)
        self.assertEqual(list(address.to_members.all()), [self.owner])

    def test_email_address_create_forbidden_without_permission(self):
        r = self.client.post(
            "/api/mailer/email-addresses",
            data={"name": "nope", "to_members": [self.owner.pk]},
            content_type="application/json",
            **self.auth(self.other_user),
        )
        self.assertEqual(r.status_code, 403)

    def test_email_address_update(self):
        address = EmailAddress.objects.create(name="old")
        address.to_members.add(self.owner)
        r = self.client.put(
            "/api/mailer/email-addresses/{}".format(address.pk),
            data={"name": "new", "internal_only": True, "to_members": [self.owner.pk]},
            content_type="application/json",
            **self.auth(self.admin_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        address.refresh_from_db()
        self.assertEqual(address.name, "new")
        self.assertTrue(address.internal_only)

    def test_email_address_create_external(self):
        r = self.client.post(
            "/api/mailer/email-addresses",
            data={"name": "kontakt", "external_email": " kontakt@example.com "},
            content_type="application/json",
            **self.auth(self.admin_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertEqual(body["external_email"], "kontakt@example.com")
        self.assertEqual(body["email"], "kontakt@example.com")
        self.assertEqual(body["to_members"], [])
        address = EmailAddress.objects.get(name="kontakt")
        self.assertEqual(address.external_email, "kontakt@example.com")

    def test_email_address_external_with_recipients_rejected(self):
        for data in (
            {"to_members": [self.owner.pk]},
            {"to_groups": [self.group.pk]},
        ):
            r = self.client.post(
                "/api/mailer/email-addresses",
                data={"name": "kontakt", "external_email": "kontakt@example.com", **data},
                content_type="application/json",
                **self.auth(self.admin_user),
            )
            self.assertEqual(r.status_code, 422, r.content)
            self.assertIn("external_email", r.json()["errors"])
        self.assertFalse(EmailAddress.objects.filter(name="kontakt").exists())

    def test_email_address_external_must_be_an_email(self):
        r = self.client.post(
            "/api/mailer/email-addresses",
            data={"name": "kontakt", "external_email": "no-address"},
            content_type="application/json",
            **self.auth(self.admin_user),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("external_email", r.json()["errors"])
        self.assertFalse(EmailAddress.objects.filter(name="kontakt").exists())

    def test_email_address_switch_between_external_and_forwarding(self):
        address = EmailAddress.objects.create(name="kontakt")
        address.to_members.add(self.owner)
        url = "/api/mailer/email-addresses/{}".format(address.pk)
        r = self.client.put(
            url,
            data={"name": "kontakt", "external_email": "kontakt@example.com"},
            content_type="application/json",
            **self.auth(self.admin_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        address.refresh_from_db()
        self.assertEqual(address.email, "kontakt@example.com")
        self.assertFalse(address.to_members.exists())
        r = self.client.put(
            url,
            data={"name": "kontakt", "to_groups": [self.group.pk]},
            content_type="application/json",
            **self.auth(self.admin_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        address.refresh_from_db()
        self.assertEqual(address.external_email, "")
        self.assertEqual(address.email, "kontakt@{}".format(settings.DOMAIN))

    def test_email_address_external_shown_to_viewers(self):
        address = EmailAddress.objects.create(name="kontakt", external_email="kontakt@example.com")
        viewer = grant(self.other_user, "view_emailaddress")
        rows = self.client.get("/api/mailer/email-addresses", **self.auth(viewer)).json()
        self.assertEqual(rows[0]["external_email"], "kontakt@example.com")
        self.assertEqual(rows[0]["email"], "kontakt@example.com")
        body = self.client.get(
            "/api/mailer/email-addresses/{}".format(address.pk), **self.auth(viewer)
        ).json()
        self.assertEqual(body["external_email"], "kontakt@example.com")

    def test_email_address_external_change_needs_change_permission(self):
        # The delivery states and the addresses are one capability each: a
        # part of their codenames grants all of it, so only none refuses.
        address = EmailAddress.objects.create(name="kontakt")
        address.to_members.add(self.owner)
        viewer = self.other_user
        r = self.client.put(
            "/api/mailer/email-addresses/{}".format(address.pk),
            data={"name": "kontakt", "external_email": "kontakt@example.com"},
            content_type="application/json",
            **self.auth(viewer),
        )
        self.assertEqual(r.status_code, 403)
        address.refresh_from_db()
        self.assertEqual(address.external_email, "")

    def test_email_address_external_create_needs_add_permission(self):
        # The delivery states and the addresses are one capability each: a
        # part of their codenames grants all of it, so only none refuses.
        viewer = self.other_user
        r = self.client.post(
            "/api/mailer/email-addresses",
            data={"name": "kontakt", "external_email": "kontakt@example.com"},
            content_type="application/json",
            **self.auth(viewer),
        )
        self.assertEqual(r.status_code, 403)
        self.assertFalse(EmailAddress.objects.exists())

    def test_email_address_external_targets(self):
        r = self.client.post(
            "/api/mailer/email-addresses",
            data={
                "name": "anmeldung",
                "to_external": [" Jugend@Example.com ", "jugend@example.com", "", "b@example.net"],
            },
            content_type="application/json",
            **self.auth(self.admin_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["to_external"], ["Jugend@Example.com", "b@example.net"])
        address = EmailAddress.objects.get(name="anmeldung")
        self.assertEqual(address.to_external, ["Jugend@Example.com", "b@example.net"])
        self.assertEqual(address.forwards, {"Jugend@Example.com", "b@example.net"})

    def test_email_address_external_targets_rejected(self):
        for targets in (
            ["no-address"],
            ["info@{}".format(settings.DOMAIN)],
            ["INFO@{}".format(settings.DOMAIN.upper())],
            ["a{}@example.com".format(i) for i in range(settings.MAIL_MAX_EXTERNAL_FORWARDS + 1)],
        ):
            r = self.client.post(
                "/api/mailer/email-addresses",
                data={"name": "anmeldung", "to_external": targets},
                content_type="application/json",
                **self.auth(self.admin_user),
            )
            self.assertEqual(r.status_code, 422, r.content)
            self.assertIn("to_external", r.json()["errors"])
        self.assertFalse(EmailAddress.objects.filter(name="anmeldung").exists())

    def test_email_address_external_targets_not_on_external_address(self):
        r = self.client.post(
            "/api/mailer/email-addresses",
            data={
                "name": "kontakt",
                "external_email": "kontakt@example.com",
                "to_external": ["b@example.net"],
            },
            content_type="application/json",
            **self.auth(self.admin_user),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("external_email", r.json()["errors"])

    def test_email_address_external_targets_shown_to_viewers(self):
        address = EmailAddress.objects.create(name="anmeldung", to_external=["b@example.net"])
        viewer = grant(self.other_user, "view_emailaddress")
        body = self.client.get(
            "/api/mailer/email-addresses/{}".format(address.pk), **self.auth(viewer)
        ).json()
        self.assertEqual(body["to_external"], ["b@example.net"])

    def test_email_address_external_targets_need_change_permission(self):
        # The delivery states and the addresses are one capability each: a
        # part of their codenames grants all of it, so only none refuses.
        address = EmailAddress.objects.create(name="anmeldung")
        address.to_members.add(self.owner)
        viewer = self.other_user
        r = self.client.put(
            "/api/mailer/email-addresses/{}".format(address.pk),
            data={
                "name": "anmeldung",
                "to_members": [self.owner.pk],
                "to_external": ["b@example.net"],
            },
            content_type="application/json",
            **self.auth(viewer),
        )
        self.assertEqual(r.status_code, 403)
        address.refresh_from_db()
        self.assertEqual(address.to_external, [])
        editor = grant(self.other_user, "change_emailaddress")
        r = self.client.put(
            "/api/mailer/email-addresses/{}".format(address.pk),
            data={
                "name": "anmeldung",
                "to_members": [self.owner.pk],
                "to_external": ["b@example.net"],
            },
            content_type="application/json",
            **self.auth(editor),
        )
        self.assertEqual(r.status_code, 200, r.content)
        address.refresh_from_db()
        self.assertEqual(address.to_external, ["b@example.net"])

    def test_email_address_delete(self):
        address = EmailAddress.objects.create(name="gone")
        address.to_members.add(self.owner)
        r = self.client.delete(
            "/api/mailer/email-addresses/{}".format(address.pk), **self.auth(self.admin_user)
        )
        self.assertEqual(r.status_code, 204)
        self.assertFalse(EmailAddress.objects.filter(pk=address.pk).exists())

    # --- message list scoping ---------------------------------------------

    def test_messages_scoped_to_creator(self):
        mine = self.make_message(self.owner)
        self.make_message(self.admin)

        r = self.client.get("/api/mailer/messages", **self.auth(self.owner_user))
        self.assertEqual(r.status_code, 200)
        self.assertEqual({m["id"] for m in r.json()}, {mine.pk})

    def test_messages_empty_for_unrelated_member(self):
        self.make_message(self.owner)
        r = self.client.get("/api/mailer/messages", **self.auth(self.other_user))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), [])

    def test_messages_all_with_global_permission(self):
        a = self.make_message(self.owner)
        b = self.make_message(self.admin)
        r = self.client.get("/api/mailer/messages", **self.auth(self.admin_user))
        self.assertEqual(r.status_code, 200)
        self.assertEqual({m["id"] for m in r.json()}, {a.pk, b.pk})

    def make_recipient_messages(self, count, creator):
        """Messages touching every relation ``get_recipients`` reads.

        Every message names a group, an excursion and a note list, and they
        alternate between few members (listed by name) and many members
        (summarised), so both branches of the recipient summary are serialized.
        """
        freizeit = Freizeit.objects.create(
            name="Hüttentour",
            kilometers_traveled=120,
            tour_type=GEMEINSCHAFTS_TOUR,
            tour_approach=MUSKELKRAFT_ANREISE,
            difficulty=1,
        )
        notelist = MemberNoteList.objects.create(title="Kletterliste")
        for i in range(count):
            message = Message.objects.create(
                subject="Hello {}".format(i),
                content="Body",
                created_by=creator,
                to_freizeit=freizeit,
                to_notelist=notelist,
            )
            message.to_groups.add(self.group)
            if i % 2:
                message.to_members.add(self.owner, self.other, self.admin)
            else:
                message.to_members.add(self.owner)

    def list_messages_counting_queries(self, headers, path):
        # Content types are cached for the whole process, so whichever request
        # comes first would otherwise count a lookup the next one skips.
        ContentType.objects.clear_cache()
        with CaptureQueriesContext(connection) as queries:
            r = self.client.get(path, **headers)
        self.assertEqual(r.status_code, 200)
        return r.json(), len(queries)

    def assert_list_queries_do_not_grow(self, user, creator, path="/api/mailer/messages"):
        headers = self.auth(user)
        self.make_recipient_messages(2, creator)
        few, few_queries = self.list_messages_counting_queries(headers, path)
        self.make_recipient_messages(4, creator)
        many, many_queries = self.list_messages_counting_queries(headers, path)

        self.assertEqual(len(few), 2)
        self.assertEqual(len(many), 6)
        self.assertEqual(many_queries, few_queries)

    def test_message_list_queries_do_not_grow_with_messages(self):
        # global permissions: every message is listed
        self.assert_list_queries_do_not_grow(self.admin_user, self.admin)

    def test_creator_message_list_queries_do_not_grow_with_messages(self):
        # no global permissions: the list is scoped to the creator
        self.assert_list_queries_do_not_grow(self.owner_user, self.owner)

    def test_recent_message_list_queries_do_not_grow_with_messages(self):
        since = timezone.localdate() - datetime.timedelta(days=365)
        path = "/api/mailer/messages?since={}".format(since.isoformat())
        self.assert_list_queries_do_not_grow(self.admin_user, self.admin, path)

    def test_message_list_recipients_as_each_message_names_them(self):
        # The list loads the groups and members in bulk; each row must read as
        # the message itself would without them.
        self.make_recipient_messages(4, self.admin)
        r = self.client.get("/api/mailer/messages", **self.auth(self.admin_user))
        self.assertEqual(r.status_code, 200)
        listed = {m["id"]: m["recipients"] for m in r.json()}
        self.assertEqual(
            listed, {m.pk: m.get_recipients() for m in Message.objects.filter(pk__in=listed)}
        )

    def test_email_address_list_queries_do_not_grow_with_addresses(self):
        def grow(n):
            for _address in range(n):
                address = EmailAddress.objects.create(
                    name="liste{}".format(EmailAddress.objects.count())
                )
                address.to_groups.add(self.group)
                self.add_members_with_groups(address.to_members, 1)

        body = self.assert_detail_queries_do_not_grow("/api/mailer/email-addresses", grow)
        self.assertEqual(len(body), 6)

    def add_members_with_groups(self, manager, n):
        """Add ``n`` new members, each in a group of its own, to ``manager``."""
        for _member in range(n):
            member = Member.objects.create(
                prename="Empfänger",
                lastname="Test",
                birth_date=timezone.now().date(),
                email=settings.TEST_MAIL,
                gender=DIVERSE,
            )
            member.group.add(Group.objects.create(name="Gruppe {}".format(member.pk)))
            manager.add(member)

    def assert_detail_queries_do_not_grow(self, path, grow):
        headers = self.auth(self.admin_user)
        grow(2)
        few, few_queries = self.list_messages_counting_queries(headers, path)
        grow(4)
        many, many_queries = self.list_messages_counting_queries(headers, path)
        self.assertEqual(many_queries, few_queries)
        return many

    def test_message_detail_queries_do_not_grow_with_recipients(self):
        self.make_recipient_messages(1, self.owner)
        message = Message.objects.get()
        message.reply_to_email_address.add(EmailAddress.objects.create(name="antwort"))

        def grow(n):
            self.add_members_with_groups(message.to_members, n)
            self.add_members_with_groups(message.reply_to, n)

        body = self.assert_detail_queries_do_not_grow(
            "/api/mailer/messages/{}".format(message.pk), grow
        )
        self.assertEqual(len(body["to_members"]), 1 + 6)
        self.assertEqual(len(body["reply_to"]), 6)
        # Named, not described: the admin showed recipients and the author by
        # name, and reading a message gives no access to their contact data.
        self.assertTrue(
            all(set(m) == {"id", "name"} for m in body["reply_to"] + body["to_members"])
        )
        self.assertEqual(body["created_by"], {"id": self.owner.pk, "name": self.owner.name})
        self.assertEqual(body["to_freizeit"]["name"], "Hüttentour")
        self.assertEqual(len(body["reply_to_email_address"]), 1)
        self.assertEqual(body["recipients"], message.get_recipients())

    def test_email_address_detail_queries_do_not_grow_with_recipients(self):
        address = EmailAddress.objects.create(name="verteiler")
        address.to_groups.add(self.group)
        address.allowed_senders.add(self.group)

        body = self.assert_detail_queries_do_not_grow(
            "/api/mailer/email-addresses/{}".format(address.pk),
            lambda n: self.add_members_with_groups(address.to_members, n),
        )
        self.assertEqual(len(body["to_members"]), 6)
        self.assertTrue(all(set(m) == {"id", "name"} for m in body["to_members"]))
        self.assertEqual([g["id"] for g in body["to_groups"]], [self.group.pk])
        self.assertEqual([g["id"] for g in body["allowed_senders"]], [self.group.pk])

    # --- message list window ----------------------------------------------

    def make_dated_message(self, subject, created_at, sent=True):
        message = Message.objects.create(
            subject=subject, content="Body", created_by=self.admin, sent=sent
        )
        message.to_members.add(self.owner)
        # ``created_at`` is set on creation, so date the message afterwards
        Message.objects.filter(pk=message.pk).update(created_at=created_at)
        return message

    def list_subjects(self, user, query=""):
        r = self.client.get("/api/mailer/messages" + query, **self.auth(user))
        self.assertEqual(r.status_code, 200, r.content)
        return {row["subject"] for row in r.json()}

    def test_message_list_since_hides_older_sent_messages(self):
        now = timezone.now()
        self.make_dated_message("old", now - datetime.timedelta(days=500))
        self.make_dated_message("recent", now - datetime.timedelta(days=30))
        self.make_dated_message("old draft", now - datetime.timedelta(days=500), sent=False)
        since = (timezone.localdate() - datetime.timedelta(days=365)).isoformat()

        # unsent drafts are listed however old they are
        self.assertEqual(
            self.list_subjects(self.admin_user, "?since=" + since), {"recent", "old draft"}
        )
        # without ``since``, every message is listed
        self.assertEqual(self.list_subjects(self.admin_user), {"old", "recent", "old draft"})

    def test_message_list_since_starts_at_local_midnight(self):
        since = datetime.date(2025, 3, 1)
        start = timezone.make_aware(datetime.datetime(2025, 3, 1))
        self.make_dated_message("at midnight", start)
        self.make_dated_message("just before", start - datetime.timedelta(microseconds=1))
        # the day starts at midnight in the local time zone, not in UTC
        self.assertEqual(
            self.list_subjects(self.admin_user, "?since=" + since.isoformat()), {"at midnight"}
        )

    def test_message_list_since_keeps_creator_scope(self):
        now = timezone.now()
        mine = self.make_dated_message("mine", now)
        Message.objects.filter(pk=mine.pk).update(created_by=self.owner)
        self.make_dated_message("theirs", now)
        since = timezone.localdate().isoformat()
        self.assertEqual(self.list_subjects(self.owner_user, "?since=" + since), {"mine"})

    def test_message_list_rejects_invalid_since(self):
        r = self.client.get("/api/mailer/messages?since=yesterday", **self.auth(self.admin_user))
        self.assertEqual(r.status_code, 422)

    def test_message_created_at_is_set_on_creation(self):
        before = timezone.now()
        message = self.make_message(self.owner)
        self.assertGreaterEqual(message.created_at, before)
        self.assertLessEqual(message.created_at, timezone.now())

    def test_message_list_recipients(self):
        freizeit = Freizeit.objects.create(
            name="Hüttentour",
            kilometers_traveled=120,
            tour_type=GEMEINSCHAFTS_TOUR,
            tour_approach=MUSKELKRAFT_ANREISE,
            difficulty=1,
        )
        notelist = MemberNoteList.objects.create(title="Kletterliste")
        unconfirmed = Member.objects.create(
            prename="Unconfirmed",
            lastname="Test",
            birth_date=timezone.now().date(),
            email=settings.TEST_MAIL,
            gender=DIVERSE,
            confirmed=False,
        )
        members_by_subject = {
            "none": [],
            "two": [self.owner, self.other],
            # unconfirmed members are not recipients, so this still lists names
            "two and unconfirmed": [self.owner, self.other, unconfirmed],
            "three": [self.owner, self.other, self.admin],
        }
        for subject, members in members_by_subject.items():
            message = Message.objects.create(
                subject=subject,
                content="Body",
                created_by=self.admin,
                to_freizeit=freizeit,
                to_notelist=notelist,
            )
            message.to_groups.add(self.group)
            message.to_members.add(*members)
        bare = Message.objects.create(subject="bare", content="Body", created_by=self.admin)
        bare.to_members.add(self.owner)

        r = self.client.get("/api/mailer/messages", **self.auth(self.admin_user))
        self.assertEqual(r.status_code, 200)
        rows = r.json()
        self.assertEqual(
            [row["subject"] for row in rows],
            ["bare", "three", "two and unconfirmed", "two", "none"],
        )
        for row in rows:
            self.assertEqual(
                set(row), {"id", "subject", "sent", "send_state", "created_at", "recipients"}
            )
            self.assertFalse(row["sent"])
        recipients = {row["subject"]: row["recipients"].split(", ") for row in rows}
        shared = ["Alpenfuechse", "Hüttentour", "Kletterliste"]
        self.assertEqual(recipients["none"], shared)
        self.assertCountEqual(recipients["two"], shared + ["Owner Test", "Other Test"])
        self.assertCountEqual(
            recipients["two and unconfirmed"], shared + ["Owner Test", "Other Test"]
        )
        self.assertEqual(recipients["three"], shared + [str(_("Some other members"))])
        self.assertEqual(recipients["bare"], ["Owner Test"])

    # --- message retrieval -------------------------------------------------

    def test_retrieve_own_message_allowed(self):
        message = self.make_message(self.owner)
        r = self.client.get(
            "/api/mailer/messages/{}".format(message.pk), **self.auth(self.owner_user)
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["subject"], "Hello")

    def test_retrieve_other_message_forbidden(self):
        message = self.make_message(self.owner)
        r = self.client.get(
            "/api/mailer/messages/{}".format(message.pk), **self.auth(self.other_user)
        )
        self.assertEqual(r.status_code, 403)

    def test_retrieve_other_message_allowed_with_global_permission(self):
        message = self.make_message(self.owner)
        r = self.client.get(
            "/api/mailer/messages/{}".format(message.pk), **self.auth(self.admin_user)
        )
        self.assertEqual(r.status_code, 200)

    # --- message create ----------------------------------------------------

    def test_create_message_sets_creator(self):
        r = self.client.post(
            "/api/mailer/messages",
            data={"subject": "Hi", "content": "there", "to_members": [self.owner.pk]},
            content_type="application/json",
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        message = Message.objects.get(pk=r.json()["id"])
        self.assertEqual(message.created_by, self.owner)
        self.assertEqual(list(message.to_members.all()), [self.owner])

    def test_create_message_forbidden_without_permission(self):
        r = self.client.post(
            "/api/mailer/messages",
            data={"subject": "Hi", "content": "there", "to_members": [self.other.pk]},
            content_type="application/json",
            **self.auth(self.other_user),
        )
        self.assertEqual(r.status_code, 403)

    def test_create_message_requires_recipient(self):
        r = self.client.post(
            "/api/mailer/messages",
            data={"subject": "Hi", "content": "there"},
            content_type="application/json",
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 422)

    def create_message(self, subject, content="there"):
        return self.client.post(
            "/api/mailer/messages",
            data={"subject": subject, "content": content, "to_members": [self.owner.pk]},
            content_type="application/json",
            **self.auth(self.owner_user),
        )

    def test_create_message_with_a_long_subject_and_punctuation(self):
        # taxis #679: brackets were suspected; mail subjects are often past 50 characters.
        subject = (
            "[Jugend] Ausfahrt (Allgäu): Treffpunkt, Ausrüstung & Fragen? – bitte bis Freitag!"
        )
        self.assertGreater(len(subject), 50)
        r = self.create_message(subject)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(Message.objects.get(pk=r.json()["id"]).subject, subject)

    def test_create_message_subject_over_the_limit_refused_on_the_field(self):
        r = self.create_message("x" * (SUBJECT_MAX_LENGTH + 1))
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("subject", r.json()["errors"])
        self.assertFalse(Message.objects.exists())

    def test_create_message_non_ascii(self):
        # taxis #680: an arrow and an emoji in subject and body.
        subject, content = "Tour → Gipfel 👍", "Treffpunkt → Bahnhof 👍"
        r = self.create_message(subject, content)
        self.assertEqual(r.status_code, 200, r.content)
        r = self.client.get(
            "/api/mailer/messages/{}".format(r.json()["id"]), **self.auth(self.owner_user)
        )
        self.assertEqual((r.json()["subject"], r.json()["content"]), (subject, content))

    # --- message update ----------------------------------------------------

    def test_update_message_subject_over_the_limit_refused(self):
        message = self.make_message(self.owner)
        r = self.client.put(
            "/api/mailer/messages/{}".format(message.pk),
            data={
                "subject": "x" * (SUBJECT_MAX_LENGTH + 1),
                "content": "x",
                "to_members": [self.owner.pk],
            },
            content_type="application/json",
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("subject", r.json()["errors"])
        message.refresh_from_db()
        self.assertEqual(message.subject, "Hello")

    def test_update_own_message_allowed(self):
        message = self.make_message(self.owner)
        r = self.client.put(
            "/api/mailer/messages/{}".format(message.pk),
            data={"subject": "Changed", "content": "x", "to_members": [self.owner.pk]},
            content_type="application/json",
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        message.refresh_from_db()
        self.assertEqual(message.subject, "Changed")

    def test_update_other_message_forbidden(self):
        message = self.make_message(self.owner)
        r = self.client.put(
            "/api/mailer/messages/{}".format(message.pk),
            data={"subject": "Nope", "content": "x", "to_members": [self.other.pk]},
            content_type="application/json",
            **self.auth(self.other_user),
        )
        self.assertEqual(r.status_code, 403)

    def test_update_sent_message_forbidden(self):
        message = self.make_message(self.owner)
        message.sent = True
        message.save()
        r = self.client.put(
            "/api/mailer/messages/{}".format(message.pk),
            data={"subject": "Nope", "content": "x", "to_members": [self.owner.pk]},
            content_type="application/json",
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 403)

    # --- message delete ----------------------------------------------------

    def test_delete_own_message(self):
        message = self.make_message(self.owner)
        r = self.client.delete(
            "/api/mailer/messages/{}".format(message.pk), **self.auth(self.owner_user)
        )
        self.assertEqual(r.status_code, 204)
        self.assertFalse(Message.objects.filter(pk=message.pk).exists())

    # --- submit action -----------------------------------------------------

    def submit(self, message, user=None):
        """Submit ``message`` and run the task it queued, as the worker would."""
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(
                "/api/mailer/messages/{}/submit".format(message.pk),
                **self.auth(user or self.owner_user),
            )

    @mock.patch("mailer.models.send")
    def test_submit_sends_and_marks_sent(self, mock_send):
        mock_send.return_value = SENT
        message = self.make_message(self.owner)
        r = self.submit(message)
        self.assertEqual(r.status_code, 200, r.content)
        # D-T3: the answer comes before the task: the message is on its way out.
        self.assertEqual(r.json()["send_state"], "queued")
        self.assertFalse(r.json()["sent"])
        self.assertFalse(r.json()["permissions"]["send"])
        self.assertFalse(r.json()["permissions"]["change"])
        self.assertTrue(mock_send.called)
        message.refresh_from_db()
        self.assertTrue(message.sent)
        self.assertEqual(message.send_state, Message.SENT)
        r = self.client.get(
            "/api/mailer/messages/{}".format(message.pk), **self.auth(self.owner_user)
        )
        self.assertEqual(r.json()["send_state"], "sent")

    @mock.patch("mailer.models.send")
    def test_submit_reports_failure(self, mock_send):
        # The admin said "Failed to send message"; the API says ``failed`` and
        # the message stays a draft that can be sent again.
        mock_send.side_effect = RuntimeError("smtp down")
        message = self.make_message(self.owner)
        r = self.submit(message)
        self.assertEqual(r.status_code, 200, r.content)
        message.refresh_from_db()
        self.assertFalse(message.sent)
        self.assertEqual(message.send_state, Message.FAILED)
        r = self.client.get(
            "/api/mailer/messages/{}".format(message.pk), **self.auth(self.owner_user)
        )
        self.assertEqual(r.json()["send_state"], "failed")
        self.assertTrue(r.json()["permissions"]["send"])
        mock_send.side_effect = None
        mock_send.return_value = SENT
        self.assertEqual(self.submit(message).status_code, 200)
        message.refresh_from_db()
        self.assertEqual(message.send_state, Message.SENT)

    def test_a_message_being_sent_is_left_alone(self):
        """Nothing is sent twice: while queued or sending it is not sent, changed or deleted."""
        message = self.make_message(self.owner)
        url = "/api/mailer/messages/{}".format(message.pk)
        payload = {"subject": "Neu", "content": "Body", "to_members": [self.owner.pk]}
        for state in Message.BUSY:
            Message.objects.filter(pk=message.pk).update(send_state=state)
            with mock.patch("mailer.tasks.send_message.delay") as delay:
                r = self.submit(message)
            self.assertEqual(r.status_code, 403)
            self.assertEqual(r.json()["detail"], str(_("This message is being sent.")))
            delay.assert_not_called()
            r = self.client.put(
                url, payload, content_type="application/json", **self.auth(self.owner_user)
            )
            self.assertEqual(r.status_code, 403)
            self.assertEqual(self.client.delete(url, **self.auth(self.owner_user)).status_code, 403)
            flags = self.client.get(url, **self.auth(self.owner_user)).json()["permissions"]
            self.assertFalse(flags["send"] or flags["change"] or flags["delete"])
        message.refresh_from_db()
        self.assertEqual(message.subject, "Hello")

    def test_attachments_of_a_message_being_sent_are_kept(self):
        message = self.make_message(self.owner)
        attachment = Attachment.objects.create(
            msg=message, f=SimpleUploadedFile("a.txt", b"x", content_type="text/plain")
        )
        Message.objects.filter(pk=message.pk).update(send_state=Message.SENDING)
        r = self.client.delete(
            "/api/mailer/attachments/{}".format(attachment.pk), **self.auth(self.owner_user)
        )
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()["detail"], str(_("This message is being sent.")))
        self.assertTrue(Attachment.objects.filter(pk=attachment.pk).exists())

    def test_a_stale_edit_keeps_the_message_queued(self):
        """An edit loaded before the message was queued does not undo that (no double send)."""
        message = self.make_message(self.owner)
        url = "/api/mailer/messages/{}".format(message.pk)
        payload = {"subject": "Neu", "content": "Body", "to_members": [self.owner.pk]}
        real_guard = mailer_router.guard_change_message

        def queue_meanwhile(request, loaded):
            real_guard(request, loaded)
            with self.captureOnCommitCallbacks():
                self.assertTrue(Message.objects.get(pk=loaded.pk).enqueue(self.owner))

        with mock.patch.object(mailer_router, "guard_change_message", queue_meanwhile):
            r = self.client.put(
                url, payload, content_type="application/json", **self.auth(self.owner_user)
            )
        self.assertEqual(r.status_code, 200, r.content)
        message.refresh_from_db()
        self.assertEqual(message.subject, "Neu")
        self.assertEqual(message.send_state, Message.QUEUED)
        self.assertIsNotNone(message.send_state_changed_at)

    def test_submit_refused_when_queued_meanwhile(self):
        """Two requests at once: the one that does not queue the message is refused."""
        message = self.make_message(self.owner)
        with mock.patch("mailer.models.Message.enqueue", return_value=False):
            r = self.submit(message)
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()["detail"], str(_("This message is being sent.")))

    @mock.patch("mailer.models.send")
    def test_submit_forbidden_without_internal_email(self, mock_send):
        mock_send.return_value = SENT
        # A creator whose email is not internal may not submit.
        external_user, external = make_member_user("external", "external@localhost")
        external_user = grant(external_user, "add_global_message")
        message = self.make_message(external)
        r = self.client.post(
            "/api/mailer/messages/{}/submit".format(message.pk), **self.auth(external_user)
        )
        self.assertEqual(r.status_code, 403)
        # The reason is the only thing that makes this 403 actionable: it is a
        # rule about the sender's address, not a missing permission, so being an
        # admin does not help and the client must be able to print it.
        self.assertTrue(r.json()["displayable"])
        # Compared against the translated string, not an English fragment of it:
        # the refusal is shown to the user, so it is German in a German session.
        self.assertEqual(
            r.json()["detail"],
            str(
                _("Your email address is not an internal email address and may not send messages.")
            ),
        )
        self.assertFalse(mock_send.called)
        message.refresh_from_db()
        self.assertFalse(message.sent)

    @mock.patch("mailer.models.send")
    def test_submit_other_message_forbidden(self, mock_send):
        mock_send.return_value = SENT
        message = self.make_message(self.owner)
        r = self.client.post(
            "/api/mailer/messages/{}/submit".format(message.pk), **self.auth(self.other_user)
        )
        self.assertEqual(r.status_code, 403)
        # A permission refusal carries a codename, which the client must not
        # print — the opposite case to the one above.
        self.assertFalse(r.json()["displayable"])
        self.assertFalse(mock_send.called)

    # --- attachments -------------------------------------------------------

    def test_attachment_upload_list_and_delete(self):
        message = self.make_message(self.owner)
        upload = SimpleUploadedFile("note.txt", b"hello", content_type="text/plain")
        r = self.client.post(
            "/api/mailer/messages/{}/attachments".format(message.pk),
            data={"f": upload},
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        attachment_id = r.json()["id"]
        self.assertTrue(Attachment.objects.filter(pk=attachment_id).exists())

        r = self.client.get(
            "/api/mailer/messages/{}/attachments".format(message.pk),
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual({a["id"] for a in r.json()}, {attachment_id})

        r = self.client.delete(
            "/api/mailer/attachments/{}".format(attachment_id), **self.auth(self.owner_user)
        )
        self.assertEqual(r.status_code, 204)
        self.assertFalse(Attachment.objects.filter(pk=attachment_id).exists())

    def test_attachment_upload_forbidden_for_other(self):
        message = self.make_message(self.owner)
        upload = SimpleUploadedFile("note.txt", b"hello", content_type="text/plain")
        r = self.client.post(
            "/api/mailer/messages/{}/attachments".format(message.pk),
            data={"f": upload},
            **self.auth(self.other_user),
        )
        self.assertEqual(r.status_code, 403)

    def test_attachment_upload_rejects_oversized_file(self):
        message = self.make_message(self.owner)
        oversized = SimpleUploadedFile(
            "big.bin", b"x" * (10 * 1024 * 1024 + 1), content_type="application/octet-stream"
        )
        r = self.client.post(
            "/api/mailer/messages/{}/attachments".format(message.pk),
            data={"f": oversized},
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 422)
        self.assertFalse(Attachment.objects.filter(msg=message).exists())

    def test_retrieve_email_address(self):
        address = EmailAddress.objects.create(name="vorstand")
        r = self.client.get(
            "/api/mailer/email-addresses/{}".format(address.pk), **self.auth(self.admin_user)
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["name"], "vorstand")

    def test_retrieve_email_address_forbidden(self):
        address = EmailAddress.objects.create(name="vorstand")
        r = self.client.get(
            "/api/mailer/email-addresses/{}".format(address.pk), **self.auth(self.other_user)
        )
        self.assertEqual(r.status_code, 403)

    @mock.patch("mailer.models.send")
    def test_attaching_to_a_sent_message_is_refused(self, mock_send):
        # The attachment would never go out, so the refusal has to be readable
        # rather than a generic permission error.
        mock_send.return_value = SENT
        message = self.make_message(self.owner)
        message.sent = True
        message.save()
        r = self.client.post(
            "/api/mailer/messages/{}/attachments".format(message.pk),
            data={
                "f": SimpleUploadedFile("anhang.pdf", b"fakepdf", content_type="application/pdf")
            },
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 403, r.content)
        self.assertTrue(r.json()["displayable"])

    # --- member recipients are limited to the members one may list ----------
    # (the admin's ``FilteredMemberFieldMixin``, members/admin.py)

    def make_youth_leader(self):
        """``owner`` may list a group with one member; ``other`` is outside it."""
        child = Member.objects.create(
            prename="Kind",
            lastname="Test",
            birth_date=timezone.now().date(),
            email=settings.TEST_MAIL,
            gender=DIVERSE,
        )
        child.group.add(self.group)
        permissions, _created = PermissionMember.objects.get_or_create(member=self.owner)
        permissions.list_groups.add(self.group)
        return child

    def post_message(self, user, **recipients):
        return self.client.post(
            "/api/mailer/messages",
            data={"subject": "Hi", "content": "there", **recipients},
            content_type="application/json",
            **self.auth(user),
        )

    def test_create_message_to_listable_members(self):
        child = self.make_youth_leader()
        r = self.post_message(
            self.owner_user, to_members=[child.pk, self.owner.pk], reply_to=[child.pk]
        )
        self.assertEqual(r.status_code, 200, r.content)
        message = Message.objects.get(pk=r.json()["id"])
        self.assertEqual(set(message.to_members.all()), {child, self.owner})
        self.assertEqual(list(message.reply_to.all()), [child])

    def test_create_message_to_unlistable_member_refused(self):
        self.make_youth_leader()
        r = self.post_message(self.owner_user, to_members=[self.owner.pk, self.other.pk])
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn(str(self.other.pk), r.json()["errors"]["to_members"][0])
        self.assertFalse(Message.objects.exists())

    def test_create_message_reply_to_unlistable_member_refused(self):
        r = self.post_message(self.owner_user, to_members=[self.owner.pk], reply_to=[self.other.pk])
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("reply_to", r.json()["errors"])
        self.assertNotIn("to_members", r.json()["errors"])
        self.assertFalse(Message.objects.exists())

    def test_create_message_to_unknown_member_refused(self):
        r = self.post_message(self.owner_user, to_members=[self.other.pk + 1000])
        self.assertEqual(r.status_code, 422, r.content)

    def test_create_message_to_any_member_with_global_list_permission(self):
        self.owner_user.user_permissions.add(
            Permission.objects.get(content_type__app_label="members", codename="list_global_member")
        )
        owner_user = User.objects.get(pk=self.owner_user.pk)
        r = self.post_message(owner_user, to_members=[self.other.pk], reply_to=[self.other.pk])
        self.assertEqual(r.status_code, 200, r.content)
        message = Message.objects.get(pk=r.json()["id"])
        self.assertEqual(list(message.to_members.all()), [self.other])
        self.assertEqual(list(message.reply_to.all()), [self.other])

    def test_update_message_to_unlistable_member_refused(self):
        message = self.make_message(self.owner)
        r = self.client.put(
            "/api/mailer/messages/{}".format(message.pk),
            data={"subject": "Hi", "content": "x", "to_members": [self.other.pk]},
            content_type="application/json",
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertEqual(list(message.to_members.all()), [self.owner])

    def test_update_message_keeps_recipients_already_set(self):
        # Someone with a wider scope addressed ``other``; the creator may still
        # edit the message without dropping that recipient.
        message = self.make_message(self.owner)
        message.to_members.add(self.other)
        message.reply_to.add(self.other)
        r = self.client.put(
            "/api/mailer/messages/{}".format(message.pk),
            data={
                "subject": "Changed",
                "content": "x",
                "to_members": [self.owner.pk, self.other.pk],
                "reply_to": [self.other.pk],
            },
            content_type="application/json",
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(set(message.to_members.all()), {self.owner, self.other})

    # --- group recipients are limited to the groups whose members one may list
    # (``listable_groups``; ``GET /api/mailer/recipient-groups`` offers them)

    def grant_members(self, user, *codenames):
        user.user_permissions.add(
            *Permission.objects.filter(content_type__app_label="members", codename__in=codenames)
        )
        return User.objects.get(pk=user.pk)

    def recipient_group_ids(self, user):
        r = self.client.get("/api/mailer/recipient-groups", **self.auth(user))
        self.assertEqual(r.status_code, 200, r.content)
        return [row["id"] for row in r.json()]

    def test_create_message_to_any_group_with_global_list_permission(self):
        owner_user = self.grant_members(self.owner_user, "list_global_member")
        r = self.post_message(owner_user, to_groups=[self.group.pk])
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(
            self.recipient_group_ids(owner_user),
            list(Group.objects.order_by("name").values_list("pk", flat=True)),
        )

    def test_create_message_to_group_named_in_list_groups(self):
        permissions, _created = PermissionMember.objects.get_or_create(member=self.owner)
        permissions.list_groups.add(self.group)
        r = self.post_message(self.owner_user, to_groups=[self.group.pk])
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.recipient_group_ids(self.owner_user), [self.group.pk])

    def test_create_message_to_group_named_by_own_group_permissions(self):
        # A "Jugendleiter" group whose members may list the group, granted on
        # a group the caller belongs to.
        leaders = Group.objects.create(name="Leiterrunde")
        self.owner.group.add(leaders)
        PermissionGroup.objects.create(group=leaders).list_groups.add(self.group)
        r = self.post_message(self.owner_user, to_groups=[self.group.pk])
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.recipient_group_ids(self.owner_user), [self.group.pk])

    def test_create_message_to_group_named_in_other_member_rights_refused(self):
        # Changing the members of a group does not list them, and neither do
        # the list rights of a group the caller is not in. (Viewing them does:
        # ``members.view`` implies ``members.list``.)
        permissions, _created = PermissionMember.objects.get_or_create(member=self.owner)
        permissions.change_groups.add(self.group)
        permissions.list_members.add(self.other)
        foreign = Group.objects.create(name="Fremde")
        PermissionGroup.objects.create(group=foreign).list_groups.add(self.group)
        r = self.post_message(self.owner_user, to_groups=[self.group.pk])
        self.assertEqual(r.status_code, 422, r.content)
        self.assertEqual(self.recipient_group_ids(self.owner_user), [])

    def test_recipient_groups_without_member(self):
        user = User.objects.create_user("nomember", is_staff=True)
        self.assertEqual(self.recipient_group_ids(user), [])
        user = self.grant_members(user, "list_global_member")
        self.assertIn(self.group.pk, self.recipient_group_ids(user))

    def test_recipient_groups_match_what_a_message_accepts(self):
        led = Group.objects.create(name="Gefuehrte")
        led.leiters.add(self.owner)
        listed = Group.objects.create(name="Gelistete")
        PermissionMember.objects.create(member=self.owner).list_groups.add(listed)
        offered = set(self.recipient_group_ids(self.owner_user))
        self.assertEqual(offered, {led.pk, listed.pk})
        for group in Group.objects.all():
            r = self.post_message(self.owner_user, to_groups=[group.pk])
            self.assertEqual(r.status_code, 200 if group.pk in offered else 422, group.name)

    def test_create_message_to_unled_group_refused(self):
        r = self.post_message(self.owner_user, to_groups=[self.group.pk])
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn(str(self.group.pk), r.json()["errors"]["to_groups"][0])
        self.assertFalse(Message.objects.exists())
        self.assertEqual(self.recipient_group_ids(self.owner_user), [])

    def test_create_message_to_excursion_one_may_not_see_refused(self):
        excursion = Freizeit.objects.create(
            name="Fremde Tour",
            place="Hütte",
            tour_type=GEMEINSCHAFTS_TOUR,
            tour_approach=MUSKELKRAFT_ANREISE,
            difficulty=1,
        )
        r = self.post_message(self.owner_user, to_freizeit=excursion.pk)
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("to_freizeit", r.json()["errors"])
        self.assertNotIn("Fremde Tour", r.content.decode())
        self.assertFalse(Message.objects.exists())
        r = self.post_message(self.owner_user, to_freizeit=excursion.pk + 1000)
        self.assertEqual(r.status_code, 422, r.content)
        excursion.jugendleiter.add(self.owner)
        r = self.post_message(self.owner_user, to_freizeit=excursion.pk)
        self.assertEqual(r.status_code, 200, r.content)
        # Kept as it is by whoever edits the message later, as with the groups.
        message = Message.objects.get()
        excursion.jugendleiter.remove(self.owner)
        r = self.client.put(
            "/api/mailer/messages/{}".format(message.pk),
            data={"subject": "Changed", "content": "x", "to_freizeit": excursion.pk},
            content_type="application/json",
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 200, r.content)

    def test_create_message_to_unknown_group_refused(self):
        r = self.post_message(self.owner_user, to_groups=[self.group.pk + 1000])
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("to_groups", r.json()["errors"])

    def test_create_message_to_led_group(self):
        self.group.leiters.add(self.owner)
        r = self.post_message(self.owner_user, to_groups=[self.group.pk])
        self.assertEqual(r.status_code, 200, r.content)
        message = Message.objects.get(pk=r.json()["id"])
        self.assertEqual(list(message.to_groups.all()), [self.group])
        self.assertEqual(self.recipient_group_ids(self.owner_user), [self.group.pk])

    def test_create_message_to_any_group_with_view_group(self):
        owner_user = self.grant_members(self.owner_user, "view_group")
        r = self.post_message(owner_user, to_groups=[self.group.pk])
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(
            self.recipient_group_ids(owner_user),
            list(Group.objects.order_by("name").values_list("pk", flat=True)),
        )

    def test_update_message_to_unled_group_refused(self):
        message = self.make_message(self.owner)
        r = self.client.put(
            "/api/mailer/messages/{}".format(message.pk),
            data={"subject": "Hi", "content": "x", "to_groups": [self.group.pk]},
            content_type="application/json",
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("to_groups", r.json()["errors"])
        self.assertFalse(message.to_groups.exists())

    def test_update_message_keeps_groups_already_set(self):
        # Someone with a wider scope addressed the group; the creator may still
        # edit the message without dropping it.
        message = self.make_message(self.owner)
        message.to_groups.add(self.group)
        r = self.client.put(
            "/api/mailer/messages/{}".format(message.pk),
            data={"subject": "Changed", "content": "x", "to_groups": [self.group.pk]},
            content_type="application/json",
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(list(message.to_groups.all()), [self.group])

    # --- Reply-To aliases are limited to those ``GET /email-addresses`` offers

    def test_create_message_reply_to_address_refused_without_view_permission(self):
        address = EmailAddress.objects.create(name="vorstand")
        r = self.post_message(
            self.owner_user, to_members=[self.owner.pk], reply_to_email_address=[address.pk]
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn(str(address.pk), r.json()["errors"]["reply_to_email_address"][0])
        self.assertFalse(Message.objects.exists())

    def test_create_message_reply_to_address_with_view_permission(self):
        address = EmailAddress.objects.create(name="vorstand")
        owner_user = grant(self.owner_user, "view_emailaddress")
        r = self.client.get("/api/mailer/email-addresses", **self.auth(owner_user))
        self.assertIn(address.pk, [row["id"] for row in r.json()])
        r = self.post_message(
            owner_user, to_members=[self.owner.pk], reply_to_email_address=[address.pk]
        )
        self.assertEqual(r.status_code, 200, r.content)
        message = Message.objects.get(pk=r.json()["id"])
        self.assertEqual(list(message.reply_to_email_address.all()), [address])

    def test_create_message_reply_to_unknown_address_refused(self):
        owner_user = grant(self.owner_user, "view_emailaddress")
        r = self.post_message(owner_user, to_members=[self.owner.pk], reply_to_email_address=[999])
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("999", r.json()["errors"]["reply_to_email_address"][0])

    def test_update_message_keeps_reply_to_addresses_already_set(self):
        # Someone who may list the aliases chose one; the creator may still
        # edit the message without dropping it, but not add another.
        kept = EmailAddress.objects.create(name="vorstand")
        added = EmailAddress.objects.create(name="kasse")
        message = self.make_message(self.owner)
        message.reply_to_email_address.add(kept)
        data = {"subject": "Changed", "content": "x", "to_members": [self.owner.pk]}
        r = self.client.put(
            "/api/mailer/messages/{}".format(message.pk),
            data={**data, "reply_to_email_address": [kept.pk, added.pk]},
            content_type="application/json",
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn(str(added.pk), r.json()["errors"]["reply_to_email_address"][0])
        self.assertNotIn(str(kept.pk), r.json()["errors"]["reply_to_email_address"][0])
        r = self.client.put(
            "/api/mailer/messages/{}".format(message.pk),
            data={**data, "reply_to_email_address": [kept.pk]},
            content_type="application/json",
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(list(message.reply_to_email_address.all()), [kept])

    def test_email_address_to_unlistable_member_refused(self):
        self.other_user = grant(self.other_user, "add_emailaddress", "change_emailaddress")
        r = self.client.post(
            "/api/mailer/email-addresses",
            data={"name": "geheim", "to_members": [self.owner.pk]},
            content_type="application/json",
            **self.auth(self.other_user),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("to_members", r.json()["errors"])
        self.assertFalse(EmailAddress.objects.filter(name="geheim").exists())

        address = EmailAddress.objects.create(name="offen")
        address.to_members.add(self.other)
        r = self.client.put(
            "/api/mailer/email-addresses/{}".format(address.pk),
            data={"name": "offen", "to_members": [self.other.pk, self.owner.pk]},
            content_type="application/json",
            **self.auth(self.other_user),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertEqual(list(address.to_members.all()), [self.other])

    def test_email_address_to_listable_member_allowed(self):
        self.other_user = grant(self.other_user, "add_emailaddress")
        r = self.client.post(
            "/api/mailer/email-addresses",
            data={"name": "selbst", "to_members": [self.other.pk]},
            content_type="application/json",
            **self.auth(self.other_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        address = EmailAddress.objects.get(name="selbst")
        self.assertEqual(list(address.to_members.all()), [self.other])


class DeliveryApiTestCase(ApiTestMixin, TestCase):
    """Delivery health (``MailDeliveryState``) and the audit trail (``DeliveryAttempt``).

    Ports ``MailDeliveryStateAdminTestCase`` and ``DeliveryAttemptAdminTestCase``.
    """

    auth = MailerApiTestCase.auth

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.other_user, cls.other = make_member_user("other")
        cls.suspended = MailDeliveryState.objects.create(
            email="gone@foo.com", suspended=True, hard_bounces=5, soft_bounces=2
        )
        cls.healthy = MailDeliveryState.objects.create(email="ok@foo.com", soft_bounces=1)

    def attempt(self, n, **kwargs):
        fields = {
            "token": "tok{}".format(n),
            "message_id": "<m{}@example.org>".format(n),
            "address": "jugend@example.org",
            "recipient": "r{}@foo.com".format(n),
            "subject": "Nachricht {}".format(n),
        }
        fields.update(kwargs)
        return DeliveryAttempt.objects.create(**fields)

    def reactivate(self, user, ids):
        return self.client.post(
            "/api/mailer/delivery-states/reactivate",
            data={"ids": ids},
            content_type="application/json",
            **self.auth(user),
        )

    # --- delivery states ----------------------------------------------------

    def test_delivery_states_need_view_or_change(self):
        r = self.client.get("/api/mailer/delivery-states", **self.auth(self.other_user))
        self.assertEqual(r.status_code, 403)
        for codename in ("view_maildeliverystate", "change_maildeliverystate"):
            user, _member = make_member_user(f"states{codename[:2]}")
            user = grant(user, codename)
            r = self.client.get("/api/mailer/delivery-states", **self.auth(user))
            self.assertEqual(r.status_code, 200, r.content)
            self.assertEqual([row["email"] for row in r.json()], ["gone@foo.com", "ok@foo.com"])
        row = r.json()[0]
        self.assertTrue(row["suspended"])
        self.assertEqual((row["hard_bounces"], row["soft_bounces"]), (5, 2))

    def test_reactivate_clears_suspension_and_counters(self):
        user = grant(self.other_user, "change_maildeliverystate")
        r = self.reactivate(user, [self.suspended.pk, self.healthy.pk, 999999])
        self.assertEqual(r.status_code, 200, r.content)
        # The admin reported how many it reactivated; unknown ids do not count.
        self.assertEqual(r.json(), {"count": 2})
        self.suspended.refresh_from_db()
        self.assertFalse(self.suspended.suspended)
        self.assertEqual(self.suspended.hard_bounces, 0)
        self.assertEqual(self.suspended.soft_bounces, 0)

    def test_reactivate_only_touches_the_selection(self):
        user = grant(self.other_user, "change_maildeliverystate")
        r = self.reactivate(user, [self.healthy.pk])
        self.assertEqual(r.json(), {"count": 1})
        self.suspended.refresh_from_db()
        self.assertTrue(self.suspended.suspended)
        self.assertEqual(self.suspended.hard_bounces, 5)

    def test_reactivate_refused_without_permission(self):
        r = self.reactivate(self.other_user, [self.suspended.pk])
        self.assertEqual(r.status_code, 403)
        self.suspended.refresh_from_db()
        self.assertTrue(self.suspended.suspended)

    def test_reactivate_refused_with_view_only(self):
        # The delivery states and the addresses are one capability each: a
        # part of their codenames grants all of it, so only none refuses.
        # Looking at the list is not enough to write to it.
        user = self.other_user
        r = self.reactivate(user, [self.suspended.pk])
        self.assertEqual(r.status_code, 403)
        self.suspended.refresh_from_db()
        self.assertTrue(self.suspended.suspended)

    def suspend(self, user, email):
        return self.client.post(
            "/api/mailer/delivery-states/suspend",
            data={"email": email},
            content_type="application/json",
            **self.auth(user),
        )

    def test_suspend_an_address_with_a_record(self):
        """#662: the admin's change form could suspend an address by hand."""
        user = grant(self.other_user, "change_maildeliverystate")
        r = self.suspend(user, " OK@foo.com ")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["suspended"])
        self.healthy.refresh_from_db()
        self.assertTrue(self.healthy.suspended)
        self.assertEqual(MailDeliveryState.objects.count(), 2)

    def test_suspend_a_new_address_needs_add(self):
        # The delivery states and the addresses are one capability each: a
        # part of their codenames grants all of it, so only none refuses.
        changer = self.other_user
        r = self.suspend(changer, "new@foo.com")
        self.assertEqual(r.status_code, 403)
        self.assertFalse(MailDeliveryState.objects.filter(email="new@foo.com").exists())

        adder, _member = make_member_user("adder")
        adder = grant(adder, "change_maildeliverystate", "add_maildeliverystate")
        r = self.suspend(adder, "new@foo.com")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(MailDeliveryState.objects.get(email="new@foo.com").suspended)
        self.assertEqual(MailDeliveryState.suspended_addresses(["new@foo.com"]), {"new@foo.com"})

    def test_suspend_refuses_an_invalid_address(self):
        user = grant(self.other_user, "change_maildeliverystate", "add_maildeliverystate")
        r = self.suspend(user, "not an address")
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("email", r.json()["errors"])

    def test_suspend_refused_without_permission(self):
        # The delivery states and the addresses are one capability each: a
        # part of their codenames grants all of it, so only none refuses.
        viewer = self.other_user
        r = self.suspend(viewer, "ok@foo.com")
        self.assertEqual(r.status_code, 403)
        self.healthy.refresh_from_db()
        self.assertFalse(self.healthy.suspended)

    def test_delete_delivery_state(self):
        # The delivery states and the addresses are one capability each: a
        # part of their codenames grants all of it, so only none refuses.
        url = "/api/mailer/delivery-states/{}".format(self.suspended.pk)
        viewer = self.other_user
        r = self.client.delete(url, **self.auth(viewer))
        self.assertEqual(r.status_code, 403)
        self.assertTrue(MailDeliveryState.objects.filter(pk=self.suspended.pk).exists())

        deleter, _member = make_member_user("deleter")
        deleter = grant(deleter, "delete_maildeliverystate")
        r = self.client.delete(url, **self.auth(deleter))
        self.assertEqual(r.status_code, 204)
        self.assertFalse(MailDeliveryState.objects.filter(pk=self.suspended.pk).exists())
        r = self.client.delete(url, **self.auth(deleter))
        self.assertEqual(r.status_code, 404)

    # --- delivery attempts --------------------------------------------------

    def test_delivery_attempts_need_view_or_change(self):
        self.attempt(1)
        r = self.client.get("/api/mailer/delivery-attempts", **self.auth(self.other_user))
        self.assertEqual(r.status_code, 403)
        for codename in ("view_deliveryattempt", "change_deliveryattempt"):
            user, _member = make_member_user(f"attempts{codename[:2]}")
            user = grant(user, codename)
            r = self.client.get("/api/mailer/delivery-attempts", **self.auth(user))
            self.assertEqual(r.status_code, 200, r.content)
            self.assertEqual(r.json()["total"], 1)
            self.assertEqual(r.json()["items"][0]["recipient"], "r1@foo.com")

    def test_delivery_attempts_are_read_only(self):
        # The admin offered no add form and every field read-only; the API has
        # no write route for the trail at all.
        user = grant(self.other_user, "view_deliveryattempt", "change_deliveryattempt")
        r = self.client.post(
            "/api/mailer/delivery-attempts",
            data={},
            content_type="application/json",
            **self.auth(user),
        )
        self.assertEqual(r.status_code, 405)

    def test_delivery_attempts_search_filter_and_page(self):
        user = grant(self.other_user, "view_deliveryattempt")
        for n in range(1, 6):
            self.attempt(n)
        self.attempt(
            6, address="vorstand@example.org", subject="Sitzung", envelope_from="chef@foo.com"
        )

        r = self.client.get("/api/mailer/delivery-attempts", **self.auth(user))
        data = r.json()
        self.assertEqual(data["total"], 6)
        self.assertEqual(data["addresses"], ["jugend@example.org", "vorstand@example.org"])
        # Newest first.
        self.assertEqual(data["items"][0]["recipient"], "r6@foo.com")

        r = self.client.get(
            "/api/mailer/delivery-attempts",
            {"address": "jugend@example.org", "offset": 1, "limit": 2},
            **self.auth(user),
        )
        data = r.json()
        self.assertEqual(data["total"], 5)
        self.assertEqual([a["recipient"] for a in data["items"]], ["r4@foo.com", "r3@foo.com"])

        # Every search term has to match one of the searched fields.
        for q, expected in (
            ("chef", ["r6@foo.com"]),
            ("<m2@", ["r2@foo.com"]),
            ("Nachricht r3", ["r3@foo.com"]),
            ("nirgends", []),
        ):
            r = self.client.get("/api/mailer/delivery-attempts", {"q": q}, **self.auth(user))
            self.assertEqual([a["recipient"] for a in r.json()["items"]], expected, q)

    def test_delivery_attempts_page_bounds_are_clamped(self):
        user = grant(self.other_user, "view_deliveryattempt")
        self.attempt(1)
        self.attempt(2)
        r = self.client.get(
            "/api/mailer/delivery-attempts", {"offset": -5, "limit": 0}, **self.auth(user)
        )
        self.assertEqual(len(r.json()["items"]), 1)
        self.assertEqual(r.json()["items"][0]["recipient"], "r2@foo.com")


class TemplateApiTestCase(ApiTestMixin, TestCase):
    """Mail templates: personal ones for message writers, shared ones for managers."""

    auth = MailerApiTestCase.auth

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.writer_user, cls.writer = make_member_user("writer")
        cls.writer_user = grant(cls.writer_user, "add_global_message")
        cls.colleague_user, cls.colleague = make_member_user("colleague")
        cls.colleague_user = grant(cls.colleague_user, "add_global_message")
        cls.manager_user, cls.manager = make_member_user("manager")
        # Without the default invitation template of the migration, so the lists are these.
        MailTemplate.objects.all().delete()
        cls.manager_user = grant(cls.manager_user, "add_global_message", "manage_mailtemplate")
        cls.other_user, cls.other = make_member_user("other")
        cls.own = MailTemplate.objects.create(
            name="Eigen", subject="Hallo {prename}", body="Text", created_by=cls.writer
        )
        cls.foreign = MailTemplate.objects.create(
            name="Fremd", subject="Fremd", body="Text", created_by=cls.colleague
        )
        cls.shared = MailTemplate.objects.create(
            name="Geteilt",
            subject="{excursion}",
            body="Hallo {prename}, wir fahren nach {place}.",
            context_kind=MailTemplate.EXCURSION,
            shared=True,
            created_by=cls.manager,
        )
        cls.archived = MailTemplate.objects.create(
            name="Alt", subject="Alt", body="Text", shared=True, archived=True
        )
        cls.excursion = Freizeit.objects.create(
            name="Hüttentour",
            place="Hütte",
            tour_type=GEMEINSCHAFTS_TOUR,
            tour_approach=MUSKELKRAFT_ANREISE,
            difficulty=1,
        )
        cls.group = Group.objects.create(name="Gemsen", year_from=2010, year_to=2015)

    def get(self, user, path):
        return self.client.get("/api/mailer/templates" + path, **self.auth(user))

    def send(self, user, method, path, data=None):
        return getattr(self.client, method)(
            "/api/mailer/templates" + path,
            data=data or {},
            content_type="application/json",
            **self.auth(user),
        )

    def names(self, response):
        self.assertEqual(response.status_code, 200, response.content)
        return [row["name"] for row in response.json()]

    # --- reading --------------------------------------------------------------

    def test_list_shared_and_own(self):
        self.assertEqual(self.names(self.get(self.writer_user, "")), ["Eigen", "Geteilt"])
        self.assertEqual(
            self.names(self.get(self.writer_user, "?archived=1")), ["Alt", "Eigen", "Geteilt"]
        )
        self.assertEqual(
            self.names(self.get(self.writer_user, "?context_kind=excursion")), ["Geteilt"]
        )

    def test_list_needs_message_writers(self):
        self.assertEqual(self.get(self.other_user, "").status_code, 403)
        self.assertEqual(self.get(self.other_user, "/placeholders").status_code, 403)

    def test_list_others_only_for_managers(self):
        self.assertEqual(self.get(self.writer_user, "?others=1").status_code, 403)
        self.assertEqual(
            self.names(self.get(self.manager_user, "?others=1")), ["Eigen", "Fremd", "Geteilt"]
        )

    def test_list_queries_do_not_grow_with_templates(self):
        def count(path):
            ContentType.objects.clear_cache()
            with CaptureQueriesContext(connection) as queries:
                r = self.get(self.manager_user, path)
            self.assertEqual(r.status_code, 200)
            return len(r.json()), len(queries)

        def grow(n):
            for author in [self.writer, self.colleague, self.manager][:n]:
                MailTemplate.objects.create(name="Mehr", subject="S", body="B", created_by=author)
                MailTemplate.objects.create(
                    name="Mehr geteilt", subject="S", body="B", shared=True, created_by=author
                )

        grow(1)
        # Warms the per-process caches, so the first count includes no lookup the second skips.
        count("?others=1")
        few, few_queries = count("?others=1")
        grow(3)
        many, many_queries = count("?others=1")
        self.assertEqual((few, many), (5, 11))
        self.assertEqual(many_queries, few_queries)

    def test_retrieve(self):
        r = self.get(self.writer_user, "/{}".format(self.own.pk))
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertEqual(body["created_by"], {"id": self.writer.pk, "name": self.writer.name})
        self.assertEqual(body["context_kind"], "none")
        self.assertEqual(body["permissions"], {"change": True, "delete": True})
        r = self.get(self.writer_user, "/{}".format(self.shared.pk))
        self.assertEqual(r.json()["permissions"], {"change": False, "delete": False})
        self.assertEqual(self.get(self.writer_user, "/{}".format(self.foreign.pk)).status_code, 403)
        r = self.get(self.manager_user, "/{}".format(self.foreign.pk))
        self.assertEqual(r.json()["permissions"], {"change": True, "delete": True})

    def test_placeholders(self):
        r = self.get(self.writer_user, "/placeholders")
        self.assertEqual(r.status_code, 200, r.content)
        kinds = {kind["context_kind"]: kind for kind in r.json()}
        self.assertEqual(list(kinds), ["none", "excursion", "group", "excursion_invitation"])
        names = {kind: [p["name"] for p in kinds[kind]["placeholders"]] for kind in kinds}
        self.assertEqual(names["none"], ["prename", "name"])
        self.assertIn("place", names["excursion"])
        self.assertIn("registration_link", names["excursion_invitation"])
        self.assertIn("group_time", names["group"])
        self.assertNotIn("group", names["excursion"])

    # --- writing --------------------------------------------------------------

    def test_create_personal(self):
        data = {"name": "Neu", "subject": "Hallo {prename}", "body": "Gruppe {group}"}
        data["context_kind"] = "group"
        r = self.send(self.writer_user, "post", "", data)
        self.assertEqual(r.status_code, 200, r.content)
        template = MailTemplate.objects.get(pk=r.json()["id"])
        self.assertEqual(template.created_by, self.writer)
        self.assertFalse(template.shared)
        self.assertEqual(template.context_kind, MailTemplate.GROUP)

    def test_create_subject_over_the_limit_refused(self):
        data = {"name": "Lang", "subject": "x" * (SUBJECT_MAX_LENGTH + 1), "body": "B"}
        r = self.send(self.writer_user, "post", "", data)
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("subject", r.json()["errors"])

    def test_create_needs_message_writers(self):
        r = self.send(self.other_user, "post", "", {"name": "N", "subject": "S", "body": "B"})
        self.assertEqual(r.status_code, 403)

    def test_shared_needs_manage(self):
        data = {"name": "Neu", "subject": "S", "body": "B", "shared": True}
        self.assertEqual(self.send(self.writer_user, "post", "", data).status_code, 403)
        path = "/{}".format(self.own.pk)
        self.assertEqual(self.send(self.writer_user, "put", path, data).status_code, 403)
        self.own.refresh_from_db()
        self.assertFalse(self.own.shared)
        r = self.send(self.manager_user, "post", "", data)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["shared"])

    def test_update(self):
        data = {"name": "Umbenannt", "subject": "S", "body": "B"}
        path = "/{}".format(self.own.pk)
        r = self.send(self.writer_user, "put", path, data)
        self.assertEqual(r.status_code, 200, r.content)
        self.own.refresh_from_db()
        self.assertEqual(self.own.name, "Umbenannt")
        for template in (self.shared, self.foreign):
            path = "/{}".format(template.pk)
            self.assertEqual(self.send(self.writer_user, "put", path, data).status_code, 403)
        r = self.send(self.manager_user, "put", "/{}".format(self.foreign.pk), data)
        self.assertEqual(r.status_code, 200, r.content)

    def test_unknown_placeholders_are_refused(self):
        data = {"name": "N", "subject": "{prenme}", "body": "{place}"}
        r = self.send(self.writer_user, "post", "", data)
        self.assertEqual(r.status_code, 422, r.content)
        content = r.content.decode()
        self.assertIn("prenme", content)
        self.assertIn("place", content)
        data = {"name": "N", "subject": "S", "body": "{member.user.password}"}
        self.assertEqual(self.send(self.writer_user, "post", "", data).status_code, 422)
        data = {"name": "N", "subject": "S", "body": "{place}", "context_kind": "excursion"}
        self.assertEqual(self.send(self.writer_user, "post", "", data).status_code, 200)
        self.assertFalse(MailTemplate.objects.filter(subject="{prenme}").exists())

    def test_invitation_needs_registration_link(self):
        data = {"name": "N", "subject": "S", "body": "{excursion}"}
        data["context_kind"] = "excursion_invitation"
        r = self.send(self.writer_user, "post", "", data)
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("registration_link", r.content.decode())
        data["body"] = "Hier anmelden: {registration_link}"
        self.assertEqual(self.send(self.writer_user, "post", "", data).status_code, 200)

    def test_delete(self):
        path = "/{}".format(self.foreign.pk)
        self.assertEqual(self.send(self.writer_user, "delete", path).status_code, 403)
        self.assertEqual(
            self.send(self.writer_user, "delete", "/{}".format(self.own.pk)).status_code, 204
        )
        self.assertFalse(MailTemplate.objects.filter(pk=self.own.pk).exists())

    def test_delete_archives_a_used_template(self):
        Message.objects.create(subject="S", content="C", template=self.shared)
        r = self.send(self.manager_user, "delete", "/{}".format(self.shared.pk))
        self.assertEqual(r.status_code, 204)
        self.shared.refresh_from_db()
        self.assertTrue(self.shared.archived)

    # --- rendering ------------------------------------------------------------

    def render(self, user, template, data=None):
        return self.send(user, "post", "/{}/render".format(template.pk), data)

    def test_render_excursion(self):
        viewer = grant(self.writer_user, "members.view_global_freizeit", app_label=None)
        r = self.render(viewer, self.shared, {"excursion_id": self.excursion.pk})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(
            r.json(),
            {"subject": "Hüttentour", "body": "Hallo {prename}, wir fahren nach Hütte."},
        )

    def test_render_excursion_needs_view(self):
        r = self.render(self.writer_user, self.shared, {"excursion_id": self.excursion.pk})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.render(self.writer_user, self.shared).status_code, 422)

    # Group templates render for the groups one may address: the composer's
    # recipient groups (``listable_groups``).

    def group_template(self):
        return MailTemplate.objects.create(
            name="G",
            subject="{group}",
            body="{prename} {name}: {group_time} {contact_email}",
            context_kind="group",
            created_by=self.writer,
        )

    def assert_renders_group(self, user, group=None):
        group = group or self.group
        r = self.render(user, self.group_template(), {"group_id": group.pk})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["subject"], group.name)
        return r.json()

    def test_render_group_needs_group(self):
        self.assertEqual(self.render(self.writer_user, self.group_template()).status_code, 422)

    def test_render_group_refused_without_rights(self):
        data = {"group_id": self.group.pk}
        r = self.render(self.writer_user, self.group_template(), data)
        self.assertEqual(r.status_code, 403, r.content)
        # Changing the members of a group does not list them. (Viewing them
        # does: ``members.view`` implies ``members.list``.)
        permissions = PermissionMember.objects.create(member=self.writer)
        permissions.change_groups.add(self.group)
        r = self.render(self.writer_user, self.group_template(), data)
        self.assertEqual(r.status_code, 403, r.content)

    def test_render_group_unknown(self):
        r = self.render(self.writer_user, self.group_template(), {"group_id": 99999})
        self.assertEqual(r.status_code, 404, r.content)

    def test_render_group_for_leader(self):
        self.group.leiters.add(self.writer)
        self.assert_renders_group(self.writer_user)

    def test_render_group_with_list_rights(self):
        PermissionMember.objects.create(member=self.writer).list_groups.add(self.group)
        self.assert_renders_group(self.writer_user)

    def test_render_group_with_list_rights_of_own_group(self):
        leaders = Group.objects.create(name="Leiterrunde")
        self.writer.group.add(leaders)
        PermissionGroup.objects.create(group=leaders).list_groups.add(self.group)
        self.assert_renders_group(self.writer_user)

    def test_render_group_with_view_group(self):
        viewer = grant(self.writer_user, "members.view_group", app_label=None)
        self.assert_renders_group(viewer)

    def test_render_group_accepts_the_recipient_groups(self):
        led = Group.objects.create(name="Gefuehrte")
        led.leiters.add(self.writer)
        listed = Group.objects.create(name="Gelistete")
        PermissionMember.objects.create(member=self.writer).list_groups.add(listed)
        r = self.client.get("/api/mailer/recipient-groups", **self.auth(self.writer_user))
        offered = {row["id"] for row in r.json()}
        self.assertEqual(offered, {led.pk, listed.pk})
        for group in Group.objects.all():
            r = self.render(self.writer_user, self.group_template(), {"group_id": group.pk})
            self.assertEqual(r.status_code, 200 if group.pk in offered else 403, group.name)

    def test_render_group_fills_no_member_data(self):
        # A group template fills in the group's own data only; the recipient's
        # name stays a placeholder until the message is sent, so list rights
        # are enough for every field it may use.
        address = EmailAddress.objects.create(name="gemsen")
        self.group.contact_email = address
        self.group.save()
        member = Member.objects.create(
            prename="Mia",
            lastname="Muster",
            birth_date=timezone.now().date(),
            email="mia@example.org",
            gender=DIVERSE,
        )
        member.group.add(self.group)
        self.group.leiters.add(self.writer)
        body = self.assert_renders_group(self.writer_user)["body"]
        self.assertTrue(body.startswith("{prename} {name}: "), body)
        self.assertIn(address.email, body)
        self.assertNotIn("Mia", body)
        self.assertNotIn("Muster", body)
        group_names = {p.name for p in templating.KINDS["group"].placeholders}
        self.assertEqual(group_names, {"group", "group_time", "contact_email"})

    def test_render_without_object(self):
        r = self.render(self.writer_user, self.own)
        self.assertEqual(r.json(), {"subject": "Hallo {prename}", "body": "Text"})
        self.assertEqual(self.render(self.writer_user, self.foreign).status_code, 403)

    def test_render_stale_template(self):
        # Saved before a placeholder was removed from the registry.
        template = MailTemplate.objects.create(
            name="Alt", subject="S", body="{gone}", created_by=self.writer
        )
        self.assertEqual(self.render(self.writer_user, template).status_code, 422)

    # --- messages -------------------------------------------------------------

    def test_message_records_its_template(self):
        data = {"subject": "S", "content": "C", "to_members": [self.writer.pk]}
        r = self.client.post(
            "/api/mailer/messages",
            data={**data, "template": self.shared.pk},
            content_type="application/json",
            **self.auth(self.writer_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["template"], {"id": self.shared.pk, "name": "Geteilt"})
        message = Message.objects.get(pk=r.json()["id"])
        self.assertEqual(message.template, self.shared)
        # A template the writer may not see is refused, an unknown one too.
        for pk in (self.foreign.pk, 0):
            r = self.client.post(
                "/api/mailer/messages",
                data={**data, "template": pk},
                content_type="application/json",
                **self.auth(self.writer_user),
            )
            self.assertEqual(r.status_code, 422, r.content)
        # Keeping a template the writer may no longer see is fine.
        self.shared.shared = False
        self.shared.save()
        r = self.client.put(
            "/api/mailer/messages/{}".format(message.pk),
            data={**data, "template": self.shared.pk},
            content_type="application/json",
            **self.auth(self.writer_user),
        )
        self.assertEqual(r.status_code, 200, r.content)

    def test_message_from_a_template_is_personalised(self):
        def save(data, message=None):
            data = {"subject": "S", "content": "C", "to_members": [self.writer.pk], **data}
            path = "/api/mailer/messages" + (f"/{message}" if message else "")
            r = getattr(self.client, "put" if message else "post")(
                path, data=data, content_type="application/json", **self.auth(self.writer_user)
            )
            self.assertEqual(r.status_code, 200, r.content)
            return r.json()

        r = save({"content": "Hallo {prename}", "template": self.own.pk})
        self.assertTrue(r["personalised"])
        self.assertTrue(Message.objects.get(pk=r["id"]).personalised)
        self.assertTrue(save({"subject": "{name}", "template": self.own.pk})["personalised"])
        # Without a recipient placeholder, or typed by hand, a message stays as written.
        self.assertFalse(
            save({"content": "Hallo", "template": self.own.pk}, r["id"])["personalised"]
        )
        self.assertFalse(save({"content": "Hallo {prename}"}, r["id"])["personalised"])
        self.assertFalse(Message.objects.get(pk=r["id"]).personalised)

    def test_message_names_a_personal_template_to_its_owner_only(self):
        message = Message.objects.create(subject="S", content="C", template=self.own)
        visible = {}
        for user in (self.writer_user, self.colleague_user, self.manager_user):
            user = grant(user, "view_global_message")
            r = self.client.get(f"/api/mailer/messages/{message.pk}", **self.auth(user))
            self.assertEqual(r.status_code, 200, r.content)
            visible[user.username] = r.json()["template"]
        self.assertEqual(visible[self.writer_user.username], {"id": self.own.pk, "name": "Eigen"})
        self.assertEqual(visible[self.manager_user.username], {"id": self.own.pk, "name": "Eigen"})
        # The id is kept, so saving the message keeps the template and its personalisation.
        self.assertEqual(visible[self.colleague_user.username], {"id": self.own.pk, "name": None})
        # A shared template is named to everybody.
        message.template = self.shared
        message.save()
        colleague = grant(self.colleague_user, "view_global_message")
        r = self.client.get(f"/api/mailer/messages/{message.pk}", **self.auth(colleague))
        self.assertEqual(r.json()["template"], {"id": self.shared.pk, "name": "Geteilt"})

    def test_template_name_without_request(self):
        from mailer.api.schemas import MailTemplateBrief

        self.assertIsNone(MailTemplateBrief.from_orm(self.shared).name)
