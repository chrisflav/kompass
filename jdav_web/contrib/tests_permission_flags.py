"""The ``permissions`` flags and ``capabilities`` against what the endpoints do.

For a matrix of roles (those of the UX permission audit) and objects, every
flag a response carries is checked against its endpoint: the action is called,
in a transaction that is rolled back, and a flag that is true must get a 2xx,
one that is false a refusal (403, 404, 409 or 422). Where the superuser's flag
is true, the object's stage and data allow the action, so a role whose flag is
false must be refused for its permissions: 403 or 404, not 409 or 422. The
same holds for each capability of ``GET /members/me``. A flag that drifts from
its endpoint fails here, whichever of the two changed.
"""

import datetime
from contextlib import contextmanager

from contrib.testing import ApiTestMixin
from contrib.testing import body
from contrib.testing import fake_renderer
from contrib.testing import grant_permissions
from contrib.testing import make_member_user
from contrib.testing import png_upload
from django.conf import settings
from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.test import TestCase
from django.utils import timezone
from finance.models import Bill
from finance.models import Ledger
from finance.models import Statement
from finance.models import Transaction
from mailer.models import MailTemplate
from mailer.models import Message
from members.models import DIVERSE
from members.models import Freizeit
from members.models import GEMEINSCHAFTS_TOUR
from members.models import Group
from members.models import InvitationToGroup
from members.models import Klettertreff
from members.models import LJPProposal
from members.models import Member
from members.models import MemberNoteList
from members.models import MemberTraining
from members.models import MemberWaitingList
from members.models import MUSKELKRAFT_ANREISE
from members.models import NewMemberOnList
from members.models import PermissionGroup
from members.models import PermissionMember
from members.models import TrainingCategory

INTERNAL_EMAIL = "flags@{}".format(settings.ALLOWED_EMAIL_DOMAINS_FOR_INVITE_AS_USER[0])
REFUSED = {403, 404, 409, 422}
FORBIDDEN = {403, 404}


class _Rollback(Exception):
    pass


def _all_permissions(*apps, prefixes=None):
    perms = Permission.objects.filter(content_type__app_label__in=apps)
    return [
        "{}.{}".format(p.content_type.app_label, p.codename)
        for p in perms.select_related("content_type")
        if prefixes is None or p.codename.startswith(prefixes)
    ]


class PermissionFlagParityTestCase(ApiTestMixin, TestCase):
    """Every flag and capability, for every role of the audit, against its endpoint."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.youth_leaders = Group.objects.get(name=settings.YOUTH_LEADER_GROUP)
        cls.group = Group.objects.create(name="Gemsen", year_from=2010, year_to=2015)
        cls.roles = {}
        cls.members = {}

        def role(name, *perms, youth_leader=False):
            # Short: the member's first name is the username, and it holds 20 characters.
            short = "fl-" + "".join(word[0] for word in name.split("_"))
            user, member = make_member_user(short + name[-1], email=INTERNAL_EMAIL)
            if youth_leader:
                member.group.add(cls.youth_leaders)
            cls.roles[name] = grant_permissions(user, *perms) if perms else user
            cls.members[name] = member
            return member

        # A youth leader whose group lists every group, and who leads nothing.
        role("youth_leader", youth_leader=True)
        PermissionGroup.objects.create(group=cls.youth_leaders).list_groups.set(
            [cls.group, cls.youth_leaders]
        )
        group_leader = role(
            "group_leader",
            "members.add_global_freizeit",
            "members.add_global_membertraining",
            "mailer.add_global_message",
            youth_leader=True,
        )
        cls.group.leiters.add(group_leader)
        access = PermissionMember.objects.create(member=group_leader)
        access.view_groups.set([cls.group])
        access.change_groups.set([cls.group])
        excursion_leader = role("excursion_leader", youth_leader=True)
        role("material_warden", *_all_permissions("equipment"))
        role("treasurer", *_all_permissions("finance"))
        template_manager = role(
            "template_manager", "mailer.add_global_message", "mailer.manage_mailtemplate"
        )
        role(
            "board",
            "members.may_see_qualities",
            *_all_permissions(
                "members", "finance", "mailer", "equipment", prefixes=("view_", "list_")
            ),
        )
        # Processing a submitted statement without changing it: generate,
        # bundle and reject, but not add, delete or edit its transactions.
        role(
            "finance_processor",
            "finance.process_statementsubmitted",
            "finance.view_global_statement",
            "finance.view_transaction",
        )
        # Adding, deleting and editing transactions, which needs the
        # statement's change permission, without processing it.
        role(
            "transaction_clerk",
            "finance.add_transaction",
            "finance.delete_transaction",
            "finance.change_transaction",
            "finance.change_global_statement",
            "finance.view_global_statement",
        )
        # Every object, globally, without being a superuser.
        role(
            "global_changer",
            *_all_permissions(
                "members", "finance", "mailer", prefixes=("change_global_", "view_global_")
            ),
        )
        # Confirms DAV memberships, but never their own (the four-eyes rule).
        role("dav_office", "members.confirm_dav_membership", "members.view_global_member")
        superuser = role("superuser")
        superuser.user.is_superuser = True
        superuser.user.save()
        cls.roles["no_member"] = User.objects.create_user(
            username="flags-no-member", password="secret", is_staff=True
        )

        # Members: one in the group, one with an account, one registration.
        def member(name, **fields):
            fields.setdefault("birth_date", datetime.date(2010, 5, 17))
            fields.setdefault("email", INTERNAL_EMAIL)
            created = Member.all_objects.create(
                prename=name, lastname="Ziel", gender=DIVERSE, **fields
            )
            created.group.add(cls.group)
            return created

        cls.target = member("Ohnekonto")
        cls.with_account = member(
            "Mitkonto", user=User.objects.create_user(username="flags-account", password="x")
        )
        cls.registration = member(
            "Anmeldung", confirmed=False, confirmed_mail=True, confirmed_alternative_mail=True
        )

        # An excursion led by the excursion leader, with an LJP proposal and a draft.
        cls.excursion = Freizeit.objects.create(
            name="Skitour",
            place="Alpen",
            tour_type=GEMEINSCHAFTS_TOUR,
            tour_approach=MUSKELKRAFT_ANREISE,
            kilometers_traveled=10,
            difficulty=1,
        )
        cls.excursion.groups.add(cls.group)
        cls.excursion.jugendleiter.add(excursion_leader)
        NewMemberOnList.objects.create(
            member=cls.target,
            content_type=ContentType.objects.get_for_model(Freizeit),
            object_id=cls.excursion.pk,
        )
        LJPProposal.objects.create(
            excursion=cls.excursion,
            title="Kletterkurs",
            category=LJPProposal.LJP_EDUCATIONAL,
            goal=LJPProposal.LJP_PARTICIPATION,
        )
        # One without a statement, for ``create_statement``.
        cls.bare_excursion = Freizeit.objects.create(
            name="Hochtour", place="Alpen", tour_type=GEMEINSCHAFTS_TOUR, difficulty=1
        )
        cls.bare_excursion.groups.add(cls.group)
        cls.bare_excursion.jugendleiter.add(excursion_leader)

        # Statements in every stage, each with a bill.
        def statement(description, status, **fields):
            created = Statement.objects.create(
                short_description=description, status=status, **fields
            )
            Bill.objects.create(
                statement=created, short_description="Bahn", amount=10, paid_by=cls.target
            )
            Transaction.objects.create(
                statement=created, member=cls.target, ledger=cls.ledger, amount=10, reference="x"
            )
            return created

        cls.ledger = Ledger.objects.create(name="Konto")

        cls.draft = statement(
            "Entwurf", Statement.UNSUBMITTED, excursion=cls.excursion, created_by=excursion_leader
        )
        cls.own_draft = statement("Eigener", Statement.UNSUBMITTED, created_by=group_leader)
        cls.submitted = statement(
            "Eingereicht", Statement.SUBMITTED, created_by=cls.members["youth_leader"]
        )
        cls.confirmed = statement(
            "Bestaetigt", Statement.CONFIRMED, created_by=cls.members["youth_leader"]
        )

        cls.message = Message.objects.create(subject="Hallo", content="x", created_by=group_leader)
        cls.message.to_groups.add(cls.group)
        cls.sent = Message.objects.create(
            subject="Weg", content="x", created_by=group_leader, sent=True
        )
        cls.sent.to_groups.add(cls.group)
        cls.templates = [
            MailTemplate.objects.create(
                name="Eigen", subject="x", body="x", created_by=group_leader
            ),
            MailTemplate.objects.create(
                name="Geteilt", subject="x", body="x", shared=True, created_by=template_manager
            ),
            MailTemplate.objects.create(
                name="Fremd", subject="x", body="x", created_by=cls.members["youth_leader"]
            ),
        ]

        cls.waiter = MemberWaitingList.objects.create(
            prename="Warte",
            lastname="Person",
            gender=DIVERSE,
            email=settings.TEST_MAIL,
            birth_date=timezone.now().date(),
        )
        InvitationToGroup.objects.create(waiter=cls.waiter, group=cls.group)
        cls.klettertreff = Klettertreff.objects.create(
            date=timezone.now().date(), location="Halle", topic="Knoten", group=cls.group
        )
        cls.note_list = MemberNoteList.objects.create(title="Liste")
        NewMemberOnList.objects.create(
            member=cls.target,
            content_type=ContentType.objects.get_for_model(MemberNoteList),
            object_id=cls.note_list.pk,
        )
        cls.category = TrainingCategory.objects.create(name="Kurs", permission_needed=False)
        cls.training = MemberTraining.objects.create(
            member=cls.target, title="Kletterschein", category=cls.category
        )
        cls.own_training = MemberTraining.objects.create(
            member=cls.members["youth_leader"], title="Erste Hilfe", category=cls.category
        )

    # --- calling the endpoints ----------------------------------------------

    def setUp(self):
        renderer = fake_renderer()
        renderer.start()
        self.addCleanup(renderer.stop)

    def call(self, user, method, path, payload=None, files=None):
        headers = self.auth(user)
        if files is not None:
            files = {name: make() for name, make in files.items()}
            return self.client.post(path, data={**(payload or {}), **files}, **headers)
        if method in ("post", "patch", "put"):
            return getattr(self.client, method)(
                path, data=payload or {}, content_type="application/json", **headers
            )
        return getattr(self.client, method)(path, **headers)

    @contextmanager
    def rolled_back(self):
        try:
            with transaction.atomic():
                yield
                raise _Rollback
        except _Rollback:
            pass

    def attempt(self, user, method, path, payload=None, files=None):
        """The status ``path`` answers, with everything it changed rolled back."""
        with self.rolled_back():
            response = self.call(user, method, path, payload, files)
        return response.status_code, response

    def assert_parity(self, role, subject, flag, value, actions, permitted=False):
        """``value`` against the endpoint(s) ``actions`` (one action or a list).

        ``permitted``: the stage and data allow the action (the superuser's flag
        is true), so a false flag must be a permission refusal.
        """
        for action in actions if isinstance(actions, list) else [actions]:
            status, response = self.attempt(self.roles[role], *action)
            with self.subTest(role=role, subject=subject, flag=flag, action=action[:2]):
                if value:
                    self.assertLess(status, 300, body(response))
                    self.assertGreaterEqual(status, 200, body(response))
                else:
                    self.assertIn(status, FORBIDDEN if permitted else REFUSED, body(response))

    def superuser_flags(self, path):
        response = self.call(self.roles["superuser"], "get", path)
        self.assertEqual(response.status_code, 200, path)
        return response.json()["permissions"]

    def check(self, path, actions, row_of=None, readable=None):
        """Every role's flags on ``path`` (or its row in the list ``row_of``) against ``actions``.

        ``readable`` collects the roles that could read the flags at all.
        """
        permitted = self.superuser_flags(path)
        for role, user in self.roles.items():
            response = self.call(user, "get", path)
            if response.status_code == 200:
                flags = response.json()["permissions"]
            else:
                self.assertIn(response.status_code, (403, 404), response.content)
                if row_of is None:
                    continue
                list_path, pk = row_of
                rows = self.call(user, "get", list_path).json()
                rows = [row for row in rows if row["id"] == pk]
                if not rows:
                    continue
                flags = rows[0]["permissions"]
                self.assertFalse(flags.get("view", False))
            if readable is not None:
                readable.add(role)
            self.assertEqual(set(flags), set(actions), path)
            for flag, value in flags.items():
                self.assert_parity(role, path, flag, value, actions[flag], permitted[flag])

    def check_rows(self, list_path, actions_of):
        """Every role's row flags in ``list_path`` against ``actions_of(id)``."""
        permitted = {
            row["id"]: row["permissions"]
            for row in self.call(self.roles["superuser"], "get", list_path).json()
        }
        for role, user in self.roles.items():
            response = self.call(user, "get", list_path)
            if response.status_code == 403:
                continue
            self.assertEqual(response.status_code, 200)
            for row in response.json():
                actions = actions_of(row["id"])
                self.assertEqual(set(row["permissions"]) - set(actions), set())
                for flag, value in row["permissions"].items():
                    self.assert_parity(
                        role, list_path, flag, value, actions[flag], permitted[row["id"]][flag]
                    )

    # --- members ------------------------------------------------------------

    def member_actions(self, pk):
        base = "/api/members/{}".format(pk)
        registration = "/api/members/registrations/{}".format(pk)
        return {
            "view": ("get", base),
            "change": ("patch", base, {}),
            "delete": ("delete", base),
            "request_echo": ("post", base + "/request-echo"),
            "unconfirm": ("post", base + "/unconfirm"),
            "invite_as_user": ("post", base + "/invite-as-user"),
            "request_password_reset": ("post", base + "/request-password-reset"),
            "request_registration_form": ("post", base + "/request-registration-form"),
            # Taking it back: confirming needs a number, which the flag leaves to the endpoint.
            "confirm_dav_membership": ("delete", base + "/dav-confirmation"),
            "confirm": ("post", base + "/confirm"),
            "demote_to_waiter": ("post", base + "/demote-to-waiter"),
            "view_history": ("get", "/api/audit/history/members.member/{}".format(pk)),
        }, {
            "change": ("patch", registration, {}),
            "delete": ("delete", registration),
        }

    def test_members(self):
        own = self.members["dav_office"]
        for member in (self.target, self.with_account, self.members["group_leader"], own):
            actions, _ = self.member_actions(member.pk)
            del actions["view"]
            self.check("/api/members/{}".format(member.pk), actions)

    def test_registrations(self):
        member_actions, registration_actions = self.member_actions(self.registration.pk)
        actions = {
            key: member_actions[key]
            for key in (
                "request_echo",
                "unconfirm",
                "invite_as_user",
                "request_password_reset",
                "request_registration_form",
                "confirm_dav_membership",
                "confirm",
                "demote_to_waiter",
                "view_history",
            )
        }
        self.check(
            "/api/members/registrations/{}".format(self.registration.pk),
            {**actions, **registration_actions},
        )

    def test_member_rows(self):
        self.check_rows("/api/members/", lambda pk: self.member_actions(pk)[0])

    # --- groups, Klettertreff, note lists -------------------------------------

    def group_actions(self, pk):
        path = "/api/members/groups/{}".format(pk)
        return {"view": ("get", path), "change": ("patch", path, {}), "delete": ("delete", path)}

    def test_groups(self):
        for group in (self.group, self.youth_leaders):
            self.check(
                "/api/members/groups/{}".format(group.pk),
                self.group_actions(group.pk),
                row_of=("/api/members/groups", group.pk),
            )
        self.check_rows("/api/members/groups", self.group_actions)

    def test_klettertreff(self):
        path = "/api/members/klettertreff/{}".format(self.klettertreff.pk)
        actions = {"change": ("patch", path, {}), "delete": ("delete", path)}
        self.check(path, actions)
        self.check_rows("/api/members/klettertreff", lambda pk: actions)

    def test_note_lists(self):
        path = "/api/members/note-lists/{}".format(self.note_list.pk)
        actions = {
            "change": ("patch", path, {}),
            "delete": ("delete", path),
            "summary": (
                "post",
                "/api/members/documents/note-lists/{}/summary".format(self.note_list.pk),
            ),
        }
        self.check(path, actions)
        self.check_rows("/api/members/note-lists", lambda pk: actions)

    # --- trainings and the waiting list ---------------------------------------

    def training_actions(self, pk):
        path = "/api/members/trainings/{}".format(pk)
        return {"view": ("get", path), "change": ("patch", path, {}), "delete": ("delete", path)}

    def test_trainings(self):
        for training in (self.training, self.own_training):
            self.check(
                "/api/members/trainings/{}".format(training.pk),
                self.training_actions(training.pk),
            )
        self.check_rows("/api/members/trainings", self.training_actions)

    def test_waiters(self):
        path = "/api/members/waiters/{}".format(self.waiter.pk)
        actions = {
            "change": ("patch", path, {}),
            "delete": ("delete", path),
            "invite": ("post", path + "/request-wait-confirmation"),
            "promote": ("post", path + "/promote", {"group_id": self.group.pk}),
        }
        self.check(path, actions)
        self.check_rows("/api/members/waiters", lambda pk: actions)

    def test_waiter_invitations(self):
        path = "/api/members/waiters/{}".format(self.waiter.pk)
        permitted = self.superuser_flags_of_invitations(path)
        for role, user in self.roles.items():
            response = self.call(user, "get", path)
            if response.status_code != 200:
                continue
            for invitation in response.json()["invitations"]:
                actions = {
                    "change": ("patch", "{}/invitations/{}".format(path, invitation["id"]), {})
                }
                self.assertEqual(set(invitation["permissions"]), set(actions))
                for flag, value in invitation["permissions"].items():
                    self.assert_parity(
                        role, path, flag, value, actions[flag], permitted[invitation["id"]][flag]
                    )

    def superuser_flags_of_invitations(self, path):
        response = self.call(self.roles["superuser"], "get", path)
        self.assertEqual(response.status_code, 200, path)
        return {i["id"]: i["permissions"] for i in response.json()["invitations"]}

    # --- excursions -----------------------------------------------------------

    def excursion_actions(self, excursion):
        path = "/api/members/excursions/{}".format(excursion.pk)
        documents = "/api/members/documents/excursions/{}".format(excursion.pk)
        return {
            "view_history": ("get", "/api/audit/history/members.freizeit/{}".format(excursion.pk)),
            "change": ("patch", path, {}),
            "delete": ("delete", path),
            "documents": ("post", documents + "/crisis-intervention-list"),
            "ljp_documents": ("post", documents + "/seminar-report-costs"),
            "ljp_proofs": ("post", documents + "/ljp-proofs"),
            "create_statement": (
                "post",
                "/api/finance/statements",
                {"short_description": "Neu", "excursion_id": excursion.pk},
            ),
        }

    def test_excursions(self):
        for excursion in (self.excursion, self.bare_excursion):
            self.check(
                "/api/members/excursions/{}".format(excursion.pk),
                self.excursion_actions(excursion),
            )

    # --- statements and bills -------------------------------------------------

    def statement_actions(self, pk):
        path = "/api/finance/statements/{}".format(pk)
        transaction = "/api/finance/transactions/{}".format(
            Transaction.objects.get(statement_id=pk).pk
        )
        return {
            "view": ("get", path),
            "change": ("patch", path, {}),
            "delete": ("delete", path),
            "submit": ("post", path + "/submit"),
            "add_bill": (
                "post",
                "/api/finance/bills",
                {"statement_id": pk, "short_description": "Neu"},
                {},
            ),
            "process": [
                ("post", path + "/reject"),
                ("post", path + "/reduce-transactions"),
            ],
            "add_transactions": (
                "post",
                path + "/transactions",
                {
                    "amount": 5,
                    "reference": "Neu",
                    "member_id": self.target.pk,
                    "ledger_id": self.ledger.pk,
                },
            ),
            "delete_transactions": [("delete", path + "/transactions"), ("delete", transaction)],
            "edit_transactions": ("patch", transaction, {"amount": 5}),
            "confirm": ("post", path + "/confirm"),
            "unconfirm": ("post", path + "/unconfirm"),
            "summary": ("get", "/api/finance/documents/statements/{}/summary".format(pk)),
            "view_history": ("get", "/api/audit/history/finance.statement/{}".format(pk)),
        }

    def test_statements(self):
        readable = set()
        for statement in (self.draft, self.own_draft, self.submitted, self.confirmed):
            self.check(
                "/api/finance/statements/{}".format(statement.pk),
                self.statement_actions(statement.pk),
                row_of=("/api/finance/statements", statement.pk),
                readable=readable,
            )
        self.assertIn("treasurer", readable)
        self.check_rows("/api/finance/statements", self.statement_actions)

    def test_bills(self):
        for statement in (self.draft, self.own_draft, self.submitted, self.confirmed):
            bill = statement.bill_set.get()
            path = "/api/finance/bills/{}".format(bill.pk)
            self.check(
                path,
                {
                    "change": ("patch", path, {}),
                    "delete": ("delete", path),
                    "upload_proof": ("post", path + "/proof", {}, {"proof": png_upload}),
                },
            )

    # --- messages -------------------------------------------------------------

    def test_messages(self):
        for message in (self.message, self.sent):
            path = "/api/mailer/messages/{}".format(message.pk)
            payload = {"subject": "Neu", "content": "x", "to_groups": [self.group.pk]}
            self.check(
                path,
                {
                    "change": ("put", path, payload),
                    "delete": ("delete", path),
                    "send": ("post", path + "/submit"),
                    "view_history": (
                        "get",
                        "/api/audit/history/mailer.message/{}".format(message.pk),
                    ),
                },
            )

    def test_templates(self):
        for template in self.templates:
            path = "/api/mailer/templates/{}".format(template.pk)
            payload = {"name": "Neu", "subject": "x", "body": "x", "shared": template.shared}
            self.check(path, {"change": ("put", path, payload), "delete": ("delete", path)})

    # --- capabilities ---------------------------------------------------------

    CAPABILITIES = {
        "create_member": (
            "post",
            "/api/members/",
            {"prename": "Neu", "lastname": "Person", "gender": DIVERSE},
        ),
        "create_group": (
            "post",
            "/api/members/groups",
            {"name": "Neu", "year_from": 2010, "year_to": 2012, "leiter_ids": []},
        ),
        "create_excursion": (
            "post",
            "/api/members/excursions",
            {"name": "Neu", "difficulty": 1, "tour_type": GEMEINSCHAFTS_TOUR},
        ),
        "create_note_list": ("post", "/api/members/note-lists", {"title": "Neu"}),
        "create_statement": ("post", "/api/finance/statements", {"short_description": "Neu"}),
        "view_klettertreff": ("get", "/api/members/klettertreff"),
        "view_note_lists": ("get", "/api/members/note-lists"),
        "view_activity_categories": ("get", "/api/members/activity-categories"),
        "view_training_categories": ("get", "/api/members/training-categories"),
        "view_transactions": ("get", "/api/finance/transactions"),
        "view_audit": ("get", "/api/audit/entries"),
        "manage_notification_rules": ("get", "/api/notify/rules"),
    }

    def capability_action(self, name, member=None):
        if name == "create_training":
            return (
                "post",
                "/api/members/trainings",
                {"title": "Neu", "member_id": self.target.pk, "category_id": self.category.pk},
            )
        if name == "create_klettertreff":
            return ("post", "/api/members/klettertreff", {"group_id": self.group.pk})
        if name == "confirm_dav_membership":
            return ("delete", "/api/members/{}/dav-confirmation".format(self.target.pk))
        if name == "manage_mail_templates":
            return (
                "post",
                "/api/mailer/templates",
                {"name": "Neu", "subject": "Neu", "body": "x", "shared": True},
            )
        if name == "create_message":
            # The flag says who may compose; which groups one may address is the
            # endpoint's (``check_group_choices``), so a member writes to
            # themselves, whom they may always address.
            recipients = (
                {"to_groups": [self.group.pk]} if member is None else {"to_members": [member.pk]}
            )
            return (
                "post",
                "/api/mailer/messages",
                {"subject": "Neu", "content": "x", **recipients},
            )
        return self.CAPABILITIES[name]

    def test_capabilities(self):
        permitted = self.call(self.roles["superuser"], "get", "/api/members/me").json()
        permitted = permitted["capabilities"]
        for role, user in self.roles.items():
            response = self.call(user, "get", "/api/members/me")
            capabilities = response.json()["capabilities"]
            member = self.members.get(role)
            self.assertEqual(capabilities.pop("has_member"), member is not None)
            send = capabilities.pop("send_messages")
            for name, value in capabilities.items():
                self.assert_parity(
                    role, "me", name, value, self.capability_action(name, member), permitted[name]
                )
            # Sending needs a message the caller may change: their own.
            if member is None:
                self.assertFalse(send)
                continue
            with self.rolled_back():
                own = Message.objects.create(subject="Eigen", content="x", created_by=member)
                own.to_groups.add(self.group)
                status = self.call(
                    user, "post", "/api/mailer/messages/{}/submit".format(own.pk)
                ).status_code
            self.assertEqual(send, status == 200, role)

    def test_no_request_no_flags(self):
        """Serialised without a request, a schema claims nothing."""
        from members.api.schemas import GroupOut

        self.assertEqual(
            GroupOut.from_orm(self.group).permissions.dict(),
            {"view": False, "change": False, "delete": False},
        )

    def test_flags_leave_the_record_to_the_endpoint(self):
        """A flag says who may act; whether the record holds what the action needs, the endpoint."""
        superuser = self.roles["superuser"]
        external = Member.objects.create(
            prename="Extern", lastname="Ziel", gender=DIVERSE, email=settings.TEST_MAIL
        )
        with_account = Member.objects.create(
            prename="Extern", lastname="Konto", gender=DIVERSE, email=settings.TEST_MAIL
        )
        with_account.user = User.objects.create_user(username="flags-external", password="x")
        with_account.save()
        for member, flag, action in (
            (external, "invite_as_user", "invite-as-user"),
            (with_account, "request_password_reset", "request-password-reset"),
        ):
            path = "/api/members/{}".format(member.pk)
            flags = self.call(superuser, "get", path).json()["permissions"]
            self.assertTrue(flags[flag])
            status, response = self.attempt(superuser, "post", "{}/{}".format(path, action))
            self.assertEqual(status, 422, response.content)
