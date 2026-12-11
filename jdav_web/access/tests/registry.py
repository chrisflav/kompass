from django.apps import apps
from django.contrib.auth.models import Permission
from django.test import SimpleTestCase
from django.test import TestCase

from .. import adapters
from .. import capabilities
from .. import legacy
from .. import role_templates
from ..adapters import _multivalued
from ..scopes import covers
from ..scopes import Scope
from ..scopes import ScopeGrant


class RegistryTestCase(SimpleTestCase):
    def test_names_are_unique(self):
        names = [capability.name for capability in capabilities.CAPABILITIES]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(len(capabilities.choices()), len(names))

    def test_every_scoped_capability_has_an_adapter_for_each_scope(self):
        for capability in capabilities.CAPABILITIES:
            with self.subTest(capability.name):
                if not capability.scoped:
                    self.assertEqual((capability.model, capability.adapter), ("", ""))
                    continue
                adapter = adapters.ADAPTERS[capability.adapter or capability.model]
                self.assertEqual(adapter.model, capability.model)
                for scope in capability.scopes:
                    self.assertTrue(adapter.supports(scope), scope)

    def test_adapter_paths_exist(self):
        for key, adapter in adapters.ADAPTERS.items():
            model = apps.get_model(adapter.model)
            for relation, path in adapter.paths.items():
                if path:
                    with self.subTest(key, relation=relation):
                        # Walks every field of the path, or raises.
                        _multivalued(model, path)

    def test_implications_are_view_implies_list(self):
        for capability in capabilities.CAPABILITIES:
            for other in capability.implied_by:
                with self.subTest(capability.name):
                    self.assertTrue(capability.name.endswith(".list"))
                    implying = capabilities.get(other)
                    self.assertEqual(implying.area, capability.area)
                    self.assertEqual(implying.model, capability.model)
                    self.assertEqual(implying.scopes, capability.scopes)

    def test_unknown_capability(self):
        with self.assertRaisesMessage(KeyError, "members.fly"):
            capabilities.get("members.fly")

    def test_capability_properties(self):
        capability = capabilities.get("mail.addresses.manage")
        self.assertEqual(capability.area, "mail.addresses")
        self.assertEqual(str(capability), "mail.addresses.manage")
        self.assertFalse(capability.scoped)
        self.assertTrue(capabilities.get("members.view").scoped)

    def test_templates_reference_known_capabilities_and_scopes(self):
        keys = [template.key for template in role_templates.TEMPLATES]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(set(role_templates.BY_KEY), set(keys))
        for template in role_templates.TEMPLATES:
            self.assertEqual(len(template.grants), len(set(template.grants)), template.key)
            for name, scope in template.grants:
                with self.subTest(template.key, capability=name):
                    capability = capabilities.get(name)
                    if capability.scoped:
                        self.assertIn(scope, capability.scopes)
                        self.assertNotIn(scope, {Scope.GROUPS, Scope.MEMBERS})
                    else:
                        self.assertEqual(scope, "")

    def test_base_template_has_no_self_delete(self):
        # D9: members no longer delete their own record.
        self.assertNotIn(("members.delete", "self"), role_templates.BY_KEY["kompass"].grants)

    def test_every_capability_has_a_legacy_answer(self):
        self.assertEqual(set(legacy.LEGACY), set(capabilities.REGISTRY))
        for name, old in legacy.LEGACY.items():
            with self.subTest(name):
                capability = capabilities.get(name)
                # A capability without scopes is a set of codenames today.
                if not capability.scoped and name != "kompass.use":
                    self.assertTrue(old.codenames)
                    self.assertIsNone(old.rule)


class LegacyCodenamesTestCase(TestCase):
    def test_every_codename_exists(self):
        known = {
            f"{app}.{codename}"
            for app, codename in Permission.objects.values_list(
                "content_type__app_label", "codename"
            )
        }
        for name, old in legacy.LEGACY.items():
            with self.subTest(name):
                self.assertLessEqual(set(old.codenames), known)
                if isinstance(old.rule, str):
                    app, codename = old.rule.split(".")
                    self.assertIn("_obj_", codename)

    def test_access_models_have_no_codenames(self):
        self.assertFalse(Permission.objects.filter(content_type__app_label="access").exists())


class ScopeTestCase(SimpleTestCase):
    def test_all_covers_everything(self):
        held = ScopeGrant(Scope.ALL)
        for scope in Scope:
            self.assertTrue(covers(held, ScopeGrant(scope, frozenset({1}), frozenset({2}))))

    def test_scopes_cover_only_themselves(self):
        for held in Scope:
            for wanted in Scope:
                if held == Scope.ALL:
                    continue
                with self.subTest(held=held, wanted=wanted):
                    self.assertEqual(covers(ScopeGrant(held), ScopeGrant(wanted)), held == wanted)

    def test_named_scopes_cover_subsets(self):
        for scope, field in ((Scope.GROUPS, "group_ids"), (Scope.MEMBERS, "member_ids")):
            wide = ScopeGrant(scope, **{field: frozenset({1, 2})})
            narrow = ScopeGrant(scope, **{field: frozenset({1})})
            self.assertTrue(covers(wide, narrow))
            self.assertFalse(covers(narrow, wide))

    def test_str(self):
        self.assertEqual(str(ScopeGrant(Scope.OWN)), "own")
        self.assertEqual(str(ScopeGrant(Scope.GROUPS, group_ids=frozenset({3, 1}))), "groups(1,3)")
        self.assertEqual(str(ScopeGrant(Scope.MEMBERS, member_ids=frozenset({2}))), "members(2)")
