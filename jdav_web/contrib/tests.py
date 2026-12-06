import difflib
import json
import os
import subprocess
import sys
import tempfile
from datetime import timedelta
from io import StringIO
from itertools import islice
from pathlib import Path
from unittest.mock import Mock
from unittest.mock import patch

import export_openapi
from contrib.admin import CommonAdminMixin
from contrib.models import CommonModel
from contrib.openapi import render_schema
from contrib.rules import has_global_perm
from contrib.testing import html_upload
from django.conf import settings
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import models
from django.test import RequestFactory
from django.test import TestCase
from django.utils import translation
from django.utils.translation import gettext_lazy as _
from members.models import Group
from members.models import Member
from ninja import ModelSchema
from rules.contrib.models import RulesModelBase
from rules.contrib.models import RulesModelMixin
from utils import file_size_validator
from utils import mondays_until_nth
from utils import RestrictedFileField

User = get_user_model()


class CommonModelTestCase(TestCase):
    def test_common_model_abstract_base(self):
        """Test that CommonModel provides the correct meta attributes"""
        meta = CommonModel._meta
        self.assertTrue(meta.abstract)
        expected_permissions = (
            "add_global",
            "change_global",
            "view_global",
            "delete_global",
            "list_global",
            "view",
        )
        self.assertEqual(meta.default_permissions, expected_permissions)

    def test_common_model_inheritance(self):
        """Test that CommonModel has rules mixin functionality"""
        # Test that CommonModel has the expected functionality
        # Since it's abstract, we can't instantiate it directly
        # but we can check its metaclass and mixins
        self.assertTrue(issubclass(CommonModel, RulesModelMixin))
        self.assertEqual(CommonModel.__class__, RulesModelBase)

    def test_filter_queryset_by_change_permissions_member(self):
        # `filter_queryset_by_change_permissions_member` is a no-op
        self.assertEqual(CommonModel.filter_queryset_by_change_permissions_member(None, 42), 42)


class GlobalPermissionRulesTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="testuser", email="test@example.com", password="testpass123"
        )

    def test_has_global_perm_predicate_creation(self):
        """Test that has_global_perm creates a predicate function"""
        # has_global_perm is a decorator factory, not a direct predicate
        predicate = has_global_perm("auth.add_user")
        self.assertTrue(callable(predicate))

    def test_has_global_perm_with_superuser(self):
        """Test that superusers have global permissions"""
        self.user.is_superuser = True
        self.user.save()

        predicate = has_global_perm("auth.add_user")
        result = predicate(self.user, None)
        self.assertTrue(result)

    def test_has_global_perm_with_regular_user(self):
        """Test that regular users don't automatically have global permissions"""
        predicate = has_global_perm("auth.add_user")
        result = predicate(self.user, None)
        self.assertFalse(result)


class CommonAdminMixinTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="testuser", password="testpass")

    def _make_test_admin(self, documentation_url=None):
        class TestModel:
            _meta = Mock()
            _meta.app_label = "test"

        class TestAdmin(CommonAdminMixin, admin.ModelAdmin):
            pass

        if documentation_url is not None:
            TestAdmin.documentation_url = documentation_url

        return TestAdmin(TestModel, admin.site)

    def test_formfield_for_dbfield_with_formfield_overrides(self):
        """Test formfield_for_dbfield when db_field class is in formfield_overrides"""

        # Create a test admin instance that inherits from Django's ModelAdmin
        class TestAdmin(CommonAdminMixin, admin.ModelAdmin):
            formfield_overrides = {models.ForeignKey: {"widget": Mock()}}

        # Create a mock model to use with the admin
        class TestModel:
            _meta = Mock()
            _meta.app_label = "test"

        admin_instance = TestAdmin(TestModel, admin.site)

        # Create a mock ForeignKey field to trigger the missing line 147
        db_field = models.ForeignKey(User, on_delete=models.CASCADE)

        # Create a test request
        request = RequestFactory().get("/")
        request.user = self.user

        # Call the method to test formfield_overrides usage
        result = admin_instance.formfield_for_dbfield(db_field, request, help_text="Test help text")

        # Verify that the formfield_overrides were used
        self.assertIsNotNone(result)

    def test_changelist_view_injects_documentation_url(self):
        admin_instance = self._make_test_admin(
            documentation_url="/static/docs/user_manual/members.html"
        )
        request = RequestFactory().get("/")
        request.user = self.user
        captured = {}

        def mock_changelist(self, request, extra_context=None):
            captured.update(extra_context or {})
            return Mock()

        with patch.object(admin.ModelAdmin, "changelist_view", mock_changelist):
            admin_instance.changelist_view(request)

        self.assertEqual(captured["documentation_url"], "/static/docs/user_manual/members.html")

    def test_changelist_view_no_documentation_url(self):
        admin_instance = self._make_test_admin()
        request = RequestFactory().get("/")
        request.user = self.user
        captured = {}

        def mock_changelist(self, request, extra_context=None):
            captured.update(extra_context or {})
            return Mock()

        with patch.object(admin.ModelAdmin, "changelist_view", mock_changelist):
            admin_instance.changelist_view(request)

        self.assertNotIn("documentation_url", captured)

    def test_change_view_injects_documentation_url(self):
        admin_instance = self._make_test_admin(
            documentation_url="/static/docs/user_manual/finance.html"
        )
        request = RequestFactory().get("/")
        request.user = self.user
        captured = {}

        def mock_change_view(self, request, object_id, form_url="", extra_context=None):
            captured.update(extra_context or {})
            return Mock()

        with patch.object(admin.ModelAdmin, "change_view", mock_change_view):
            admin_instance.change_view(request, "1")

        self.assertEqual(captured["documentation_url"], "/static/docs/user_manual/finance.html")

    def test_change_view_no_documentation_url(self):
        admin_instance = self._make_test_admin()
        request = RequestFactory().get("/")
        request.user = self.user
        captured = {}

        def mock_change_view(self, request, object_id, form_url="", extra_context=None):
            captured.update(extra_context or {})
            return Mock()

        with patch.object(admin.ModelAdmin, "change_view", mock_change_view):
            admin_instance.change_view(request, "1")

        self.assertNotIn("documentation_url", captured)


class UtilsTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="testuser", email="test@example.com", password="testpass123"
        )

    def test_file_size_validator_exceeds_limit(self):
        """Test file_size_validator when file exceeds size limit"""
        validator = file_size_validator(1)  # 1MB limit

        # Create a mock file that exceeds the limit (2MB)
        mock_file = Mock()
        mock_file.size = 2 * 1024 * 1024  # 2MB

        with self.assertRaises(ValidationError) as cm:
            validator(mock_file)

        # Check for the translated error message
        expected_message = str(
            _("Please keep filesize under {} MiB. Current filesize: {:10.2f} MiB.").format(1, 2.00)
        )
        self.assertIn(expected_message, str(cm.exception))

    def test_restricted_file_field_content_type_not_supported(self):
        """Test RestrictedFileField when the content is not of a supported type"""
        field = RestrictedFileField(content_types=["image/jpeg"])

        # A new upload whose content is no JPEG, whatever the browser claimed
        mock_data = Mock()
        mock_data._committed = False
        mock_data.file = html_upload("x.jpg", "image/jpeg")

        # Mock the super().clean() to return our mock data
        with patch.object(models.FileField, "clean", return_value=mock_data):
            with self.assertRaises(ValidationError) as cm:
                field.clean("dummy")

            # Check for the translated error message
            expected_message = str(_("Filetype not supported."))
            self.assertIn(expected_message, str(cm.exception))

    def test_restricted_file_field_size_exceeds_limit(self):
        """Test RestrictedFileField when file size exceeds limit"""
        field = RestrictedFileField(max_upload_size=1)  # 1 byte limit

        # Create mock data with file that exceeds size limit
        mock_data = Mock()
        mock_data.file = Mock()
        mock_data.file.content_type = "text/plain"
        mock_data.file._size = 2  # 2 bytes, exceeds limit

        # Mock the super().clean() to return our mock data
        with patch.object(models.FileField, "clean", return_value=mock_data):
            with self.assertRaises(ValidationError) as cm:
                field.clean("dummy")

            # Check for the translated error message
            expected_message = str(
                _("Please keep filesize under {}. Current filesize: {}").format(1, 2)
            )
            self.assertIn(expected_message, str(cm.exception))

    def test_mondays_until_nth(self):
        """Test mondays_until_nth function"""
        # Test with n=2 to get 3 Mondays (including the 0th)
        result = mondays_until_nth(2)

        # Should return a list of 3 dates
        self.assertEqual(len(result), 3)

        # All dates should be Mondays (weekday 0)
        for date in result:
            self.assertEqual(date.weekday(), 0)  # Monday is 0

        # Dates should be consecutive weeks
        self.assertEqual(result[1] - result[0], timedelta(days=7))
        self.assertEqual(result[2] - result[1], timedelta(days=7))


class ExportOpenapiTest(TestCase):
    """The schema export must not depend on the ambient language."""

    def test_the_document_is_rendered_in_the_source_language(self):
        document = render_schema()
        schema = json.loads(document)
        self.assertIn("openapi", schema)

        # A title django-ninja leaves lazy: it only becomes text in the
        # encoder, so it used to come out translated even when the rest did
        # not, giving a document in two languages at once.
        intervention = schema["components"]["schemas"]["LJPInterventionOut"]["properties"]
        self.assertEqual(intervention["date_start"]["title"], "Starting time")
        self.assertNotIn("Zeitpunkt", document)

        # Casing is django-ninja's business — it title-cases a title it
        # resolved itself and leaves a lazy one alone — so assert the language,
        # which is ours, and not the capital D.
        properties = schema["components"]["schemas"]["GroupOut"]["properties"]
        self.assertEqual(properties["description"]["title"].lower(), "description")

    def test_it_renders_the_same_text_whatever_language_is_active(self):
        with translation.override("de"):
            under_german = render_schema()
        with translation.override(None):
            under_none = render_schema()
        self.assertEqual(under_german, under_none)

    def test_the_committed_document_is_up_to_date(self):
        """Re-exporting has to reproduce ``frontend/openapi.json`` byte for byte.

        These settings name their own domains, so a ``help_text`` that
        interpolates one fails here as loudly as a document nobody re-exported.

        The script gets its own interpreter on purpose: that is the documented
        recipe, and rendering inside the test process instead picks up the
        casing of the titles django-ninja resolved when the API was first
        imported, which happens before any test runs. The child reads
        ``DJANGO_SETTINGS_MODULE`` from the environment, so it exports under
        the deployment's settings rather than under a ``--settings`` flag.
        """
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "openapi.json"
            script = Path(settings.BASE_DIR) / "export_openapi.py"
            try:
                subprocess.run(
                    [sys.executable, str(script), "--output", str(output)],
                    cwd=settings.BASE_DIR,
                    capture_output=True,
                    check=True,
                )
            except subprocess.CalledProcessError as exc:  # pragma: no cover
                self.fail(exc.stderr.decode())
            exported = output.read_text(encoding="utf-8")
        committed = Path(settings.BASE_DIR).parent / "frontend" / "openapi.json"
        current = committed.read_text(encoding="utf-8")
        # Half a megabyte is past the length at which the assertions diff for
        # themselves, and the interesting failure is a line or two, so hand the
        # first lines that moved to the message. Diffing two equal documents
        # costs well under a tenth of a second.
        moved = "".join(
            islice(
                difflib.unified_diff(
                    current.splitlines(keepends=True),
                    exported.splitlines(keepends=True),
                    "committed",
                    "exported",
                ),
                40,
            )
        )
        self.assertEqual(
            exported,
            current,
            "frontend/openapi.json is stale, re-export it with export_openapi.py\n" + moved,
        )

    def test_the_served_schema_matches_the_committed_contract_under_german(self):
        """``/api/openapi.json`` must not drift just because a request is German.

        ``PublicPostBrief.detailed`` is the representative case: its
        ``verbose_name`` is the lowercase ``"detailed"``, which django-ninja
        title-cases eagerly into ``"Detailed"`` when the schema class is
        defined; under German that used to bake in ``"Detailliert"`` for good.
        Descriptions stay lazy translation proxies instead, resolving to
        whatever language the request happens to be in. Both must come out in
        the source language, like the committed export.
        """
        committed = json.loads(
            (Path(settings.BASE_DIR).parent / "frontend" / "openapi.json").read_text(
                encoding="utf-8"
            )
        )
        with translation.override("de"):
            response = self.client.get("/api/openapi.json")
        served = response.json()
        self.assertEqual(served, committed)
        self.assertEqual(
            served["components"]["schemas"]["PublicPostBrief"]["properties"]["detailed"]["title"],
            "Detailed",
        )

    def test_a_schema_defined_under_german_gets_source_language_titles(self):
        """Which language defines a ``ModelSchema`` must not change its titles.

        A test module or command can import a schema module before
        ``jdav_web.api`` does, under the default German. ``Group.name``'s
        verbose_name ``_("name")`` then read "Name", escaped django-ninja's
        title-casing as "not lowercase" and stayed lazy, so the served schema
        said ``name`` where the export says ``Name``.
        """
        with translation.override("de"):

            class GroupNameUnderGerman(ModelSchema):
                class Meta:
                    model = Group
                    fields = ["name", "description"]

        properties = GroupNameUnderGerman.json_schema()["properties"]
        self.assertEqual(properties["name"]["title"], "Name")
        self.assertIs(type(properties["name"]["title"]), str)
        self.assertEqual(properties["description"]["title"], "Description")

    def test_the_script_writes_the_document(self):
        active = translation.get_language()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                output = Path(tmp) / "openapi.json"
                with patch("builtins.print"):
                    self.assertEqual(export_openapi.main(["--output", str(output)]), 0)
                written = output.read_text(encoding="utf-8")
        finally:
            translation.activate(active)
        self.assertIn("openapi", json.loads(written))
        self.assertTrue(written.endswith("\n"))


class EnsureSuperuserTestCase(TestCase):
    """The account a new instance starts with, and the member row it needs.

    Permissions are held by ``User``s; everything a section's finance rules
    reason about is a ``Member``. An account with no member row therefore
    holds every capability and is nobody the rules can name — and since the
    rules engine refuses a payout whose eligible group comes out empty, the
    documented bootstrap account could not approve anything through the
    ordinary path. This command is where that is fixed, because this command
    is what every new deployment runs.
    """

    environment = {
        "DJANGO_SUPERUSER_USERNAME": "kompass",
        "DJANGO_SUPERUSER_PASSWORD": "secret",
        "DJANGO_SUPERUSER_EMAIL": "admin@localhost",
    }

    def run_it(self, **overrides):
        out = StringIO()
        with patch.dict(os.environ, {**self.environment, **overrides}):
            call_command("ensuresuperuser", stdout=out)
        return out.getvalue()

    def test_without_the_environment_it_does_nothing(self):
        output = self.run_it(DJANGO_SUPERUSER_USERNAME="", DJANGO_SUPERUSER_PASSWORD="")
        self.assertIn("was not set", output)
        self.assertFalse(User.objects.exists())
        self.assertFalse(Member.objects.exists())

    def test_the_account_comes_with_a_member_record(self):
        output = self.run_it()
        user = User.objects.get(username="kompass")
        self.assertTrue(user.is_superuser)
        member = Member.objects.get(user=user)
        self.assertEqual(member.email, "admin@localhost")
        self.assertIn("kompass", member.name)
        self.assertIn("member record", output)

    def test_running_it_again_changes_nothing(self):
        self.run_it()
        output = self.run_it()
        self.assertIn("already exists", output)
        self.assertEqual(Member.objects.count(), 1)

    def test_an_account_that_predates_this_gets_its_record_on_the_next_run(self):
        """Which is what makes running it by hand a repair rather than a no-op."""
        User.objects.create_superuser(username="kompass", password="secret")
        self.assertFalse(Member.objects.exists())
        self.run_it()
        self.assertEqual(Member.objects.get(user__username="kompass").lastname, "(Administration)")
