from django.conf import settings
from django.contrib.auth.models import User
from django.test import override_settings
from mailer.munge import parse
from mailer.routing import envelope_allowed
from mailer.routing import is_restricted
from mailer.routing import LIST
from mailer.routing import PERSONAL
from mailer.routing import resolve
from mailer.routing import sender_allowed
from mailer.routing import split_address
from mailer.routing import strip_detail
from members.models import Group

from .utils import BasicMailerTestCase


class SplitAddressTestCase(BasicMailerTestCase):
    def test_splits_and_lowercases(self):
        self.assertEqual(split_address("Info@Example.ORG"), ("info", "example.org"))

    def test_bare_local_part(self):
        self.assertEqual(split_address("info"), ("info", ""))

    def test_empty(self):
        self.assertEqual(split_address(None), ("", ""))

    def test_keeps_case_when_asked(self):
        """The bounce token travels in the local part and is case sensitive."""
        self.assertEqual(
            split_address("Bounce+AbC@Example.ORG", casefold=False), ("Bounce+AbC", "Example.ORG")
        )

    def test_strip_detail(self):
        self.assertEqual(strip_detail("bounce+abc123"), ("bounce", "abc123"))
        self.assertEqual(strip_detail("info"), ("info", ""))


class ResolveTestCase(BasicMailerTestCase):
    def test_list_address_collects_members_and_groups(self):
        route = resolve("foobar@{}".format(settings.DOMAIN))
        self.assertEqual(route.kind, LIST)
        self.assertEqual(set(route.targets), {"fritz@foo.com", "paul@foo.com"})
        self.assertEqual(route.address, "foobar@{}".format(settings.DOMAIN))

    def test_list_address_is_case_insensitive(self):
        self.assertIsNotNone(resolve("FooBar"))

    def test_personal_address_resolves_to_single_target(self):
        user = User.objects.create(username="fritz.wulter")
        self.fritz.user = user
        self.fritz.save()

        route = resolve("fritz.wulter")
        self.assertEqual(route.kind, PERSONAL)
        self.assertEqual(route.targets, ("fritz@foo.com",))

    def test_personal_and_list_use_the_same_shape(self):
        """A personal route is just a list route with one target."""
        user = User.objects.create(username="fritz.wulter")
        self.fritz.user = user
        self.fritz.save()

        personal = resolve("fritz.wulter")
        listed = resolve("foobar")
        self.assertEqual(type(personal), type(listed))
        self.assertEqual(len(personal.targets), 1)

    def test_configured_address_wins_over_personal(self):
        user = User.objects.create(username="foobar")
        self.paul.user = user
        self.paul.save()

        self.assertEqual(resolve("foobar").kind, LIST)

    def test_unknown_address(self):
        self.assertIsNone(resolve("nobody"))

    def test_empty_address(self):
        self.assertIsNone(resolve(""))

    def test_user_without_member_is_unknown(self):
        User.objects.create(username="orphan")
        self.assertIsNone(resolve("orphan"))

    def test_external_address_is_not_routed(self):
        # delivered by an external provider, even if forwards were left over
        self.em.external_email = "contact@example.com"
        self.em.save()
        with self.assertNoLogs("mailer.routing"):
            self.assertIsNone(resolve("foobar"))

    def test_list_address_collects_external_targets(self):
        self.em.to_external = ["jugend@example.net", "PAUL@foo.com"]
        self.em.save()
        route = resolve("foobar")
        # paul is a member already: the same mailbox gets one copy
        self.assertEqual(route.targets, ("fritz@foo.com", "jugend@example.net", "paul@foo.com"))

    def test_list_with_external_targets_only(self):
        self.em.to_groups.clear()
        self.em.to_members.clear()
        self.em.to_external = ["jugend@example.net"]
        self.em.save()
        self.assertEqual(resolve("foobar").targets, ("jugend@example.net",))

    def test_external_address_ignores_external_targets(self):
        self.em.external_email = "contact@example.com"
        self.em.to_external = ["jugend@example.net"]
        self.em.save()
        self.assertIsNone(resolve("foobar"))

    def test_list_without_targets_is_unknown(self):
        self.em.to_groups.clear()
        self.em.to_members.clear()
        self.assertIsNone(resolve("foobar"))


class EnvelopeAllowedTestCase(BasicMailerTestCase):
    def test_personal_route_is_unrestricted(self):
        user = User.objects.create(username="fritz.wulter")
        self.fritz.user = user
        self.fritz.save()

        allowed, _reason = envelope_allowed(resolve("fritz.wulter"), "stranger@elsewhere.com")
        self.assertTrue(allowed)

    def test_unrestricted_list_accepts_anyone(self):
        allowed, _reason = envelope_allowed(resolve("foobar"), "stranger@elsewhere.com")
        self.assertTrue(allowed)

    def test_unrestricted_list_accepts_the_null_sender(self):
        allowed, _reason = envelope_allowed(resolve("foobar"), "")
        self.assertTrue(allowed)

    @override_settings(ALLOWED_EMAIL_DOMAINS_FOR_INVITE_AS_USER=["inside.org"])
    def test_internal_only_rejects_outsiders(self):
        self.em.internal_only = True
        self.em.save()

        allowed, reason = envelope_allowed(resolve("foobar"), "stranger@elsewhere.com")
        self.assertFalse(allowed)
        self.assertIn("internal", reason)

    @override_settings(ALLOWED_EMAIL_DOMAINS_FOR_INVITE_AS_USER=["inside.org"])
    def test_internal_only_accepts_internal_domain(self):
        self.em.internal_only = True
        self.em.save()

        allowed, _reason = envelope_allowed(resolve("foobar"), "someone@inside.org")
        self.assertTrue(allowed)

    @override_settings(ALLOWED_EMAIL_DOMAINS_FOR_INVITE_AS_USER=["*"])
    def test_internal_only_rejects_the_null_sender(self):
        self.em.internal_only = True
        self.em.save()

        allowed, reason = envelope_allowed(resolve("foobar"), "")
        self.assertFalse(allowed)
        self.assertIn("null sender", reason)

    def test_allowed_senders_restricts_to_group_members(self):
        senders = Group.objects.create(name="Board")
        self.em.allowed_senders.add(senders)

        allowed, reason = envelope_allowed(resolve("foobar"), "paul@foo.com")
        self.assertFalse(allowed)
        self.assertIn("group", reason)

        self.paul.group.add(senders)
        allowed, _reason = envelope_allowed(resolve("foobar"), "paul@foo.com")
        self.assertTrue(allowed)

    def test_null_sender_does_not_match_members_without_address(self):
        """email defaults to empty, so MAIL FROM:<> used to match such members."""
        senders = Group.objects.create(name="Board")
        self.em.allowed_senders.add(senders)
        self.paul.email = ""
        self.paul.save()
        self.paul.group.add(senders)

        allowed, reason = envelope_allowed(resolve("foobar"), "")
        self.assertFalse(allowed)
        self.assertIn("null sender", reason)


class AllowedSendersAddressTestCase(BasicMailerTestCase):
    def test_alternative_email_counts_as_the_member(self):
        """Rejecting here is permanent, so both registered addresses count."""
        senders = Group.objects.create(name="Board")
        self.em.allowed_senders.add(senders)
        self.paul.group.add(senders)
        self.paul.alternative_email = "paul.private@elsewhere.com"
        self.paul.save()

        allowed, _reason = envelope_allowed(resolve("foobar"), "paul.private@elsewhere.com")
        self.assertTrue(allowed)

    def test_unrelated_address_is_still_refused(self):
        senders = Group.objects.create(name="Board")
        self.em.allowed_senders.add(senders)
        self.paul.group.add(senders)

        allowed, _reason = envelope_allowed(resolve("foobar"), "stranger@elsewhere.com")
        self.assertFalse(allowed)


def message(sender, results=""):
    """A message from ``sender`` with an Authentication-Results value ``results``."""
    headers = "From: Paul <{}>\nSubject: Hallo\n".format(sender)
    if results:
        headers = "Authentication-Results: {}\n".format(results) + headers
    return parse((headers + "\nInhalt\n").encode())


@override_settings(MAIL_AUTHSERV_ID="mx.club.example")
class SenderAllowedTestCase(BasicMailerTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        senders = Group.objects.create(name="Board")
        cls.em.allowed_senders.add(senders)
        cls.paul.group.add(senders)

    def test_is_restricted(self):
        self.assertTrue(is_restricted(resolve("foobar")))
        self.em.allowed_senders.clear()
        self.assertFalse(is_restricted(resolve("foobar")))

    def test_personal_route_is_not_restricted(self):
        user = User.objects.create(username="fritz.wulter")
        self.fritz.user = user
        self.fritz.save()

        route = resolve("fritz.wulter")
        self.assertFalse(is_restricted(route))
        allowed, _reason = sender_allowed(route, "stranger@elsewhere.com", message("x@y.example"))
        self.assertTrue(allowed)

    def test_unrestricted_list_needs_no_authentication(self):
        self.em.allowed_senders.clear()
        allowed, _reason = sender_allowed(
            resolve("foobar"), "stranger@elsewhere.com", message("stranger@elsewhere.com")
        )
        self.assertTrue(allowed)

    def test_authenticated_member_is_allowed(self):
        mail = message("paul@foo.com", "mx.club.example; spf=pass smtp.mailfrom=paul@foo.com")
        allowed, reason = sender_allowed(resolve("foobar"), "paul@foo.com", mail)
        self.assertTrue(allowed, reason)

    def test_spoofed_member_is_refused(self):
        """H3: MAIL FROM naming a member is not enough on its own."""
        allowed, reason = sender_allowed(resolve("foobar"), "paul@foo.com", message("paul@foo.com"))
        self.assertFalse(allowed)
        self.assertIn("authenticated", reason)

    def test_envelope_restrictions_still_apply(self):
        mail = message(
            "stranger@elsewhere.com",
            "mx.club.example; spf=pass smtp.mailfrom=stranger@elsewhere.com",
        )
        allowed, reason = sender_allowed(resolve("foobar"), "stranger@elsewhere.com", mail)
        self.assertFalse(allowed)
        self.assertIn("group", reason)
