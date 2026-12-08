"""The youth leader group named by ``settings.YOUTH_LEADER_GROUP``.

It is created by the migrations (and again after every ``migrate``), it cannot
be deleted or renamed, and every lookup of "the youth leaders" follows the
setting rather than a hardcoded name.
"""

from importlib import import_module

from contrib.testing import hybridmethod
from django.apps import apps
from django.conf import settings
from django.core.exceptions import ValidationError
from django.forms import modelform_factory
from django.test import override_settings
from django.test import TestCase
from django.utils import timezone
from members.admin import FreizeitAdminForm
from members.admin import GroupAdminForm
from members.admin import KlettertreffAdminForm
from members.models import DIVERSE
from members.models import Group
from members.models import Member
from members.models.group import YouthLeaderGroupProtected
from members.signals import ensure_youth_leader_group

create_youth_leader_group = import_module(
    "members.migrations.0053_create_youth_leader_group"
).create_youth_leader_group


class YouthLeaderGroupTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.jl = Group.objects.get(name=settings.YOUTH_LEADER_GROUP)

    def test_created_by_migrations(self):
        self.assertTrue(self.jl.is_youth_leader_group)
        self.assertFalse(Group.objects.create(name="J1").is_youth_leader_group)

    def test_delete_refused(self):
        with self.assertRaises(YouthLeaderGroupProtected):
            self.jl.delete()
        self.assertTrue(Group.objects.filter(pk=self.jl.pk).exists())

    def test_queryset_delete_refused(self):
        other = Group.objects.create(name="J1")
        with self.assertRaises(YouthLeaderGroupProtected):
            Group.objects.all().delete()
        # Nothing is deleted, not just the protected row kept.
        self.assertTrue(Group.objects.filter(pk=other.pk).exists())
        self.assertTrue(Group.objects.filter(pk=self.jl.pk).exists())

    def test_other_group_can_be_deleted(self):
        other = Group.objects.create(name="J1")
        other.delete()
        self.assertFalse(Group.objects.filter(name="J1").exists())

    def test_rename_refused(self):
        self.jl.name = "Leitende"
        with self.assertRaises(ValidationError) as ctx:
            self.jl.full_clean()
        self.assertIn("name", ctx.exception.message_dict)

    def test_other_changes_and_renames_allowed(self):
        self.jl.description = "Ausgebildete Jugendleiter*innen"
        self.jl.full_clean()
        other = Group.objects.create(name="J1")
        other.name = "J2"
        other.full_clean()

    def test_new_group_cannot_take_the_name(self):
        group = Group(name=settings.YOUTH_LEADER_GROUP)
        with self.assertRaises(ValidationError) as ctx:
            group.full_clean()
        self.assertIn("name", ctx.exception.message_dict)

    def test_other_group_cannot_be_renamed_to_the_name(self):
        other = Group.objects.create(name="J1")
        other.name = settings.YOUTH_LEADER_GROUP
        with self.assertRaises(ValidationError) as ctx:
            other.full_clean()
        self.assertIn("name", ctx.exception.message_dict)

    def test_first_group_may_take_the_name(self):
        # E.g. after the setting changed and before ``migrate`` created it.
        with override_settings(YOUTH_LEADER_GROUP="Leitende"):
            Group(name="Leitende").full_clean()
            other = Group.objects.create(name="J1")
            other.name = "Leitende"
            other.full_clean()

    def test_migration_creates_missing_group(self):
        with override_settings(YOUTH_LEADER_GROUP="Leitende"):
            create_youth_leader_group(apps, None)
            create_youth_leader_group(apps, None)
            self.assertEqual(Group.objects.filter(name="Leitende").count(), 1)

    def test_migration_and_post_migrate_with_duplicate_names(self):
        # ``Group.name`` isn't unique; two groups of the name must not crash
        # ``migrate`` (and with it every start of the master container).
        Group.objects.create(name=settings.YOUTH_LEADER_GROUP)
        create_youth_leader_group(apps, None)
        ensure_youth_leader_group(sender=apps.get_app_config("members"), using="default")
        self.assertEqual(Group.objects.filter(name=settings.YOUTH_LEADER_GROUP).count(), 2)

    def test_post_migrate_creates_missing_group(self):
        with override_settings(YOUTH_LEADER_GROUP="Leitende"):
            self.assertFalse(Group.objects.filter(name="Leitende").exists())
            ensure_youth_leader_group(
                sender=apps.get_app_config("members"), apps=apps, using="default"
            )
            self.assertTrue(Group.objects.filter(name="Leitende").exists())
            # Running it again doesn't create a second one.
            ensure_youth_leader_group(sender=apps.get_app_config("members"), using="default")
            self.assertEqual(Group.objects.filter(name="Leitende").count(), 1)

    def test_post_migrate_without_members_models(self):
        class NoModels:
            def get_model(self, app_label, model_name):
                raise LookupError(model_name)

        with override_settings(YOUTH_LEADER_GROUP="Leitende"):
            ensure_youth_leader_group(
                sender=apps.get_app_config("members"), apps=NoModels(), using="default"
            )
            self.assertFalse(Group.objects.filter(name="Leitende").exists())


@override_settings(YOUTH_LEADER_GROUP="Leitende")
class ConfiguredYouthLeaderGroupTestCase(TestCase):
    """With a non-default name, the lookups use that group, not "Jugendleiter"."""

    @classmethod
    def setUpTestData(cls):
        cls.leitende = Group.objects.create(name="Leitende")
        cls.jugendleiter, _ = Group.objects.get_or_create(name="Jugendleiter")
        cls.leader = cls.make_member("Lena", "Leiterin", cls.leitende)
        cls.other = cls.make_member("Otto", "Ohneamt", cls.jugendleiter)

    @hybridmethod
    def make_member(self, prename, lastname, group):
        member = Member.objects.create(
            prename=prename,
            lastname=lastname,
            birth_date=timezone.now().date(),
            email="{}@example.org".format(prename.lower()),
            gender=DIVERSE,
        )
        member.group.add(group)
        return member

    def test_admin_forms(self):
        for form in (FreizeitAdminForm(), KlettertreffAdminForm()):
            self.assertQuerySetEqual(form.fields["jugendleiter"].queryset, [self.leader])

    def test_protection_follows_setting(self):
        self.assertTrue(self.leitende.is_youth_leader_group)
        self.jugendleiter.delete()
        with self.assertRaises(YouthLeaderGroupProtected):
            self.leitende.delete()


class DuplicateYouthLeaderGroupTestCase(TestCase):
    """Two groups with the youth leader name: lookups neither crash nor repeat."""

    @classmethod
    def setUpTestData(cls):
        cls.jl = Group.objects.get(name=settings.YOUTH_LEADER_GROUP)
        cls.jl2 = Group.objects.create(name=settings.YOUTH_LEADER_GROUP)
        cls.leader = Member.objects.create(
            prename="Lena",
            lastname="Leiterin",
            birth_date=timezone.now().date(),
            email="lena@example.org",
            gender=DIVERSE,
        )
        cls.leader.group.add(cls.jl, cls.jl2)

    def test_admin_forms_list_leader_once(self):
        group_form = modelform_factory(Group, form=GroupAdminForm, fields=["leiters"])()
        for field in (
            group_form.fields["leiters"],
            FreizeitAdminForm().fields["jugendleiter"],
            KlettertreffAdminForm().fields["jugendleiter"],
        ):
            self.assertQuerySetEqual(field.queryset, [self.leader])
            # The submitted pk resolves to one member.
            self.assertQuerySetEqual(field.clean([self.leader.pk]), [self.leader])

    def test_both_groups_protected(self):
        for group in (self.jl, self.jl2):
            with self.assertRaises(YouthLeaderGroupProtected):
                group.delete()
        with self.assertRaises(YouthLeaderGroupProtected):
            Group.objects.filter(pk=self.jl2.pk).delete()
