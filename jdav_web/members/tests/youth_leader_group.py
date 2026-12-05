"""The youth leader group named by ``settings.YOUTH_LEADER_GROUP``.

It is created by the migrations (and again after every ``migrate``), it cannot
be deleted or renamed, and every lookup of "the youth leaders" follows the
setting rather than a hardcoded name.
"""

from django.apps import apps
from django.conf import settings
from django.core.exceptions import ValidationError
from django.test import override_settings
from django.test import TestCase
from django.utils import timezone
from members.admin import FreizeitAdminForm
from members.admin import KlettertreffAdminForm
from members.models import DIVERSE
from members.models import Group
from members.models import Member
from members.models.group import YouthLeaderGroupProtected
from members.signals import ensure_youth_leader_group


class YouthLeaderGroupTestCase(TestCase):
    def setUp(self):
        self.jl = Group.objects.get(name=settings.YOUTH_LEADER_GROUP)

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

    def setUp(self):
        self.leitende = Group.objects.create(name="Leitende")
        self.jugendleiter, _ = Group.objects.get_or_create(name="Jugendleiter")
        self.leader = self.make_member("Lena", "Leiterin", self.leitende)
        self.other = self.make_member("Otto", "Ohneamt", self.jugendleiter)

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
