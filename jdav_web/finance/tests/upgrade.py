"""Upgrading from 2.0: who can confirm, and does the money still add up.

Two findings of the parity analysis for 2.1 (taxis #658):

* **S5.** The reference ruleset names its signers as members, so with no
  member holding ``finance.process_statementsubmitted`` — the treasurers are
  administrator accounts without a member record — nobody can confirm, where
  2.0 confirmed. ``confirm`` now says so instead of failing without a reason,
  and ``finance_upgrade_check`` finds it before the upgrade does.
* **S4.** A draft that 2.0 had rejected kept the ``settings_snapshot`` of its
  first submission, and ``0016`` pinned it to those numbers; ``0026`` gives it
  the section's numbers back.
"""

import uuid
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.conf import settings
from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django.utils import translation
from django.utils.translation import gettext as _
from finance.engine import import_from_directory
from finance.models import Bill
from finance.models import Ledger
from finance.models import Statement
from finance.tests.approval import a_user
from finance.tests.approval import ANGRY_FORBID
from finance.tests.approval import TWO_SIGNATURES
from finance.tests.migrations import MigrationTestCase
from members.models import MALE
from members.models import Member
from oauth2_provider.models import get_access_token_model
from oauth2_provider.models import get_application_model

NOBODY = (
    "Nobody may sign the approval step %(name)s: no member holds the permission "
    "to sign it, or the section's rules exclude everybody who does. Signers have to "
    "be members, so an administrator account needs a linked member record."
)
UNRESOLVED = (
    "The section's rules could not say who may sign the approval step "
    "%(name)s, so the statement cannot be confirmed."
)
RECORDED = (
    "Your signature on %(name)s is recorded. It is paid out once the remaining signatures are in."
)


def says(text, msgid, **params):
    """Whether ``text`` carries ``msgid``, in whichever language was active.

    Which one that is depends on what ran before in the same worker, and on
    the request, so both are accepted.
    """
    return any(_in(language, msgid, params) in str(text) for language in ("en", "de"))


def _in(language, msgid, params):
    with translation.override(language):
        return translation.gettext(msgid) % params


def a_payable_statement(payee, amount=Decimal("10.00")):
    """A submitted statement that is valid, so that only the signature is missing."""
    statement = Statement.objects.create(short_description="Seil")
    Bill.objects.create(
        statement=statement,
        short_description="Seil",
        amount=amount,
        costs_covered=True,
        paid_by=payee,
    )
    statement.submit(submitter=payee)
    statement.generate_transactions()
    statement.transaction_set.update(ledger=Ledger.objects.get_or_create(name="Konto")[0])
    return Statement.objects.get(pk=statement.pk)


def a_member(name):
    return Member.objects.create(
        prename=name, lastname="Test", email=f"{name.lower()}@localhost", gender=MALE
    )


class NobodyMaySignTestCase(TestCase):
    """The treasurer's account holds every finance permission but has no member record."""

    def setUp(self):
        self.admin = User.objects.create_user("kasse", password="secret", is_staff=True)
        self.admin.user_permissions.add(
            *Permission.objects.filter(content_type__app_label="finance")
        )
        self.admin = User.objects.get(pk=self.admin.pk)
        self.payee = a_member("Anna")
        self.statement = a_payable_statement(self.payee)

    def test_confirm_refuses_and_says_why(self):
        self.assertEqual(self.statement.approval_constraint_set.get().eligible_member_ids, [])
        self.assertFalse(self.statement.confirm(None, user=self.admin))
        self.assertTrue(says(self.statement.confirm_refusal(), NOBODY, name="Freigabe"))
        statement = Statement.objects.get(pk=self.statement.pk)
        self.assertFalse(statement.confirmed)
        self.assertFalse(statement.approval_set.exists(), "a signature that counts for nothing")

    def test_a_member_with_the_permission_is_what_it_takes(self):
        _user, treasurer = a_user("schatz", permitted=True)
        statement = Statement.objects.get(pk=self.statement.pk)
        # Eligibility is asked live, so the member appointed afterwards counts.
        self.assertIsNone(statement.confirm_refusal())
        self.assertTrue(statement.confirm(treasurer))

    def test_the_admin_says_why_rather_than_please_try_again(self):
        self.assertTrue(self.client.login(username="kasse", password="secret"))
        url = reverse("admin:finance_statement_overview", args=(self.statement.pk,))
        response = self.client.post(url, follow=True, data={"transaction_execution_confirm": ""})
        messages = [str(message) for message in get_messages(response.wsgi_request)]
        self.assertTrue(any(says(m, NOBODY, name="Freigabe") for m in messages), messages)
        self.assertFalse(Statement.objects.get(pk=self.statement.pk).confirmed)


class ConfirmRefusalTestCase(TestCase):
    """The other reasons a confirm gets nowhere, in words."""

    def setUp(self):
        self.user, self.treasurer = a_user("kasse", permitted=True)
        self.payee = a_member("Anna")

    def test_a_draft_or_a_paid_statement(self):
        draft = Statement.objects.create(short_description="Entwurf")
        only = _("Only submitted, unconfirmed statements can be confirmed.")
        self.assertEqual(draft.confirm_refusal(), only)
        self.assertFalse(draft.confirm(self.treasurer))
        statement = a_payable_statement(self.payee)
        self.assertTrue(statement.confirm(self.treasurer))
        self.assertEqual(Statement.objects.get(pk=statement.pk).confirm_refusal(), only)

    def test_a_statement_that_is_not_valid(self):
        statement = a_payable_statement(self.payee)
        statement.transaction_set.update(ledger=None)
        statement = Statement.objects.get(pk=statement.pk)
        self.assertEqual(statement.confirm_refusal(), statement.validity_display)
        self.assertFalse(statement.confirm(self.treasurer))

    def test_rules_that_cannot_say_who_signs(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / "__init__.py").write_text(ANGRY_FORBID, encoding="utf-8")
            _row, problems = import_from_directory(Path(directory), name="angry-forbid")
        self.assertEqual(problems, [])
        statement = a_payable_statement(self.payee)
        self.assertTrue(says(statement.confirm_refusal(), UNRESOLVED, name="Kasse"))
        self.assertFalse(statement.confirm(self.treasurer))
        # And the API answers with that, rather than with "not ready".
        self.user.is_staff = True
        self.user.save()
        application = get_application_model().objects.create(
            name="test-client",
            client_type="confidential",
            authorization_grant_type="password",
            client_secret="test-secret",
        )
        token = get_access_token_model().objects.create(
            user=self.user,
            application=application,
            token=f"tok-{uuid.uuid4().hex}",
            expires=timezone.now() + timedelta(days=1),
            scope="read write kompass-api",
        )
        response = self.client.post(
            f"/api/finance/statements/{statement.pk}/confirm",
            HTTP_AUTHORIZATION=f"Bearer {token.token}",
        )
        self.assertEqual(response.status_code, 422, response.content)
        self.assertTrue(says(response.json()["detail"], UNRESOLVED, name="Kasse"))

    def test_the_admin_tells_a_signer_that_more_signatures_are_due(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / "__init__.py").write_text(TWO_SIGNATURES, encoding="utf-8")
            _row, problems = import_from_directory(Path(directory), name="two-signatures")
        self.assertEqual(problems, [])
        a_user("bernd", permitted=True)
        self.user.is_staff = True
        self.user.is_superuser = True
        self.user.save()
        statement = a_payable_statement(self.payee, Decimal("1200.00"))
        self.assertTrue(self.client.login(username="kasse", password="secret"))
        url = reverse("admin:finance_statement_overview", args=(statement.pk,))
        response = self.client.post(url, follow=True, data={"transaction_execution_confirm": ""})
        messages = [str(message) for message in get_messages(response.wsgi_request)]
        self.assertTrue(any(says(m, RECORDED, name=str(statement)) for m in messages), messages)
        statement = Statement.objects.get(pk=statement.pk)
        self.assertFalse(statement.confirmed)
        self.assertEqual(statement.approval_set.get().member, self.treasurer)


class UpgradeCheckCommandTestCase(TestCase):
    """``finance_upgrade_check`` over statements it agrees and disagrees with."""

    def setUp(self):
        _user, self.treasurer = a_user("kasse", permitted=True)
        self.payee = a_member("Anna")

    def test_nothing_to_report(self):
        Statement.objects.create(short_description="Entwurf")
        a_payable_statement(self.payee)
        paid = a_payable_statement(self.payee)
        self.assertTrue(paid.confirm(self.treasurer))
        out = StringIO()
        call_command("finance_upgrade_check", stdout=out)
        self.assertIn("2 submitted and paid statements settle as on 2.0", out.getvalue())

    def test_a_statement_that_moved_is_reported_with_both_figures(self):
        statement = a_payable_statement(self.payee)
        # A receipt changed behind the statement's back after it was handed
        # in: 2.0 read the receipts live, the engine reads what was frozen.
        Bill.objects.filter(statement=statement).update(amount=Decimal("12.00"))
        err = StringIO()
        with self.assertRaisesMessage(CommandError, "1 finance problems"):
            call_command("finance_upgrade_check", stderr=err)
        self.assertIn(f"statement {statement.pk}", err.getvalue())
        self.assertIn("total was 12.00 on 2.0, is 10.00 now", err.getvalue())

    def test_nobody_who_may_sign_is_reported(self):
        Member.objects.filter(pk=self.treasurer.pk).update(user=None)
        User.objects.create_superuser("admin", password="secret")
        err = StringIO()
        with self.assertRaisesMessage(CommandError, "1 finance problems"):
            call_command("finance_upgrade_check", stderr=err)
        self.assertIn("no member holds finance.process_statementsubmitted", err.getvalue())


class RebindRejectedDraftsMigrationTestCase(MigrationTestCase):
    """What ``0016`` followed by ``0026`` does to a database from 2.0."""

    migrate_from = [("finance", "0015_ruleset_store")]
    migrate_to = [("finance", "0026_rebind_rejected_drafts")]

    def setUp(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_from)
        apps = executor.loader.project_state(self.migrate_from).apps
        Statement = apps.get_model("finance", "Statement")
        stale = {"ALLOWANCE_PER_DAY": 17.0, "captured_at": "2020-01-01T00:00:00"}
        # Handed in under 17 € a day, rejected, and a draft again since.
        self.rejected = Statement.objects.create(
            short_description="Abgelehnt", status=0, settings_snapshot=stale
        )
        self.draft = Statement.objects.create(short_description="Entwurf", status=0)
        self.submitted = Statement.objects.create(
            short_description="Eingereicht", status=1, settings_snapshot=stale
        )

    def test_a_rejected_draft_settles_with_the_sections_numbers(self):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(self.migrate_to)
        apps = executor.loader.project_state(self.migrate_to).apps
        Statement = apps.get_model("finance", "Statement")
        current = str(settings.ALLOWANCE_PER_DAY)
        rejected = Statement.objects.get(pk=self.rejected.pk)
        self.assertEqual(rejected.ruleset_snapshot["params"], rejected.ruleset.params)
        self.assertEqual(rejected.ruleset_snapshot["params"]["ALLOWANCE_PER_DAY"], current)
        # The old snapshot itself is left alone: nothing reads it for a draft.
        self.assertEqual(rejected.settings_snapshot["ALLOWANCE_PER_DAY"], 17.0)
        draft = Statement.objects.get(pk=self.draft.pk)
        self.assertEqual(draft.ruleset_snapshot["params"]["ALLOWANCE_PER_DAY"], current)
        # A submitted statement keeps what it was submitted with.
        submitted = Statement.objects.get(pk=self.submitted.pk)
        self.assertEqual(submitted.ruleset_snapshot["params"]["ALLOWANCE_PER_DAY"], "17.0")

    def test_a_draft_bound_since_and_rejected_since_is_left_alone(self):
        """Bound at creation, its snapshot already holds its version's numbers."""
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate([("finance", "0025_approval_constraint_override_withdrawn")])
        apps = executor.loader.project_state(
            [("finance", "0025_approval_constraint_override_withdrawn")]
        ).apps
        Statement = apps.get_model("finance", "Statement")
        RuleSet = apps.get_model("finance", "RuleSet")
        version = RuleSet.objects.get()
        later = Statement.objects.create(
            short_description="Neu",
            status=0,
            settings_snapshot={"ALLOWANCE_PER_DAY": 23.0},
            ruleset=version,
            ruleset_hash=version.hash,
            ruleset_snapshot={"hash": version.hash, "params": dict(version.params)},
        )
        # And one bound to a snapshot from somewhere else: not 0016's doing.
        foreign = Statement.objects.create(
            short_description="Fremd",
            status=0,
            settings_snapshot={"ALLOWANCE_PER_DAY": 23.0},
            ruleset=version,
            ruleset_hash="f" * 64,
            ruleset_snapshot={"hash": "f" * 64, "params": {"ALLOWANCE_PER_DAY": "5"}},
        )
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(self.migrate_to)
        apps = executor.loader.project_state(self.migrate_to).apps
        Statement = apps.get_model("finance", "Statement")
        self.assertEqual(
            Statement.objects.get(pk=later.pk).ruleset_snapshot,
            {"hash": version.hash, "params": dict(version.params)},
        )
        self.assertEqual(
            Statement.objects.get(pk=foreign.pk).ruleset_snapshot["params"],
            {"ALLOWANCE_PER_DAY": "5"},
        )
