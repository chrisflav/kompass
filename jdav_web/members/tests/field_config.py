"""Hidden fields (``[fields] <model>_exclude``, issue #179): the check and ``/me``."""

from contrib.testing import ApiTestMixin
from contrib.testing import make_member_user
from django.core import checks
from django.test import override_settings
from django.test import SimpleTestCase
from django.test import TestCase
from members.checks import check_field_exclude
from members.field_config import excluded_fields
from members.field_config import hideable_fields

NONE = {"member": [], "excursion": [], "group": []}


def exclude(**models):
    return override_settings(FIELDS_EXCLUDE={**NONE, **models}, FIELDS_KEYS=[])


class HideableFieldsTestCase(SimpleTestCase):
    def test_required_and_essential_fields_are_not_hideable(self):
        hideable, required = hideable_fields("member")
        # no default and not blank
        self.assertIn("gender", required)
        # blank, but the Kompass needs them
        self.assertIn("email", required)
        self.assertIn("group", required)
        self.assertIn("dav_badge_no", hideable)
        # a default makes a field optional
        self.assertIn("has_key", hideable)
        self.assertFalse(hideable & required)

    def test_non_editable_and_reverse_fields_are_left_out(self):
        hideable, required = hideable_fields("member")
        for name in ("invite_as_user_key_expire", "id", "emergencycontact", "echo_key"):
            self.assertNotIn(name, hideable | required)

    @exclude(group=["description", "name", "nonsense"])
    def test_excluded_fields_keep_the_hideable_ones(self):
        self.assertEqual(excluded_fields("group"), ["description"])

    @exclude(member="dav_badge_no")
    def test_excluded_fields_ignore_a_value_that_is_no_list(self):
        self.assertEqual(excluded_fields("member"), [])


class CheckFieldExcludeTestCase(SimpleTestCase):
    def ids(self):
        return [error.id for error in check_field_exclude(None)]

    @exclude(member=["dav_badge_no", "ticket_no"], excursion=["postcode"], group=["description"])
    def test_hideable_fields_pass(self):
        self.assertEqual(check_field_exclude(None), [])

    @exclude()
    @override_settings(FIELDS_KEYS=["member_exclude", "members_exclude", "group_exlude"])
    def test_unknown_keys(self):
        errors = check_field_exclude(None)
        self.assertEqual([e.id for e in errors], ["members.E004"])
        self.assertIn("members_exclude, group_exlude", errors[0].msg)
        self.assertIn("member_exclude, excursion_exclude, group_exclude", errors[0].hint)

    @exclude(member="dav_badge_no", group=[1])
    def test_not_a_list_of_names(self):
        errors = check_field_exclude(None)
        self.assertEqual([e.id for e in errors], ["members.E001", "members.E001"])
        self.assertIn("[fields] member_exclude", errors[0].msg)
        self.assertIsInstance(errors[0], checks.Error)

    @exclude(member=["dav_badge_no", "shoe_size"])
    def test_unknown_field(self):
        (error,) = check_field_exclude(None)
        self.assertEqual(error.id, "members.E002")
        self.assertIn("shoe_size", error.msg)
        self.assertNotIn("dav_badge_no", error.msg)
        self.assertIn("dav_badge_no", error.hint)

    @exclude(excursion=["name", "postcode"])
    def test_required_field(self):
        (error,) = check_field_exclude(None)
        self.assertEqual(error.id, "members.E003")
        self.assertIn("name", error.msg)
        self.assertIn("Required fields cannot be hidden", error.hint)

    @exclude(member=["prename", "shoe_size"])
    def test_unknown_and_required(self):
        self.assertEqual(self.ids(), ["members.E002", "members.E003"])


class MeHiddenFieldsTestCase(ApiTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.user, cls.member = make_member_user("hilde")

    def me(self):
        response = self.client.get("/api/members/me", **self.auth(self.user))
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["hidden_fields"]

    def test_nothing_hidden_by_default(self):
        self.assertEqual(self.me(), NONE)

    @exclude(member=["ticket_no", "dav_badge_no"], group=["description"])
    def test_hidden_fields_are_sent(self):
        self.assertEqual(
            self.me(),
            {"member": ["dav_badge_no", "ticket_no"], "excursion": [], "group": ["description"]},
        )

    @exclude(member=["ticket_no"])
    def test_hidden_fields_stay_in_the_api(self):
        self.member.ticket_no = "T-1"
        self.member.save()
        self.user.is_superuser = True
        self.user.save()
        response = self.client.get(f"/api/members/{self.member.pk}", **self.auth(self.user))
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["ticket_no"], "T-1")
