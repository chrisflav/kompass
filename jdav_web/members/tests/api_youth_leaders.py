"""Tests for the youth leader search by qualification (GitHub issue #105)."""

import datetime
import uuid
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase
from django.utils import timezone
from mailer.mailutils import NOT_SENT
from members.models import ActivityCategory
from members.models import DIVERSE
from members.models import Group
from members.models import Member
from members.models import MemberTraining
from members.models import TrainingCategory
from oauth2_provider.models import get_access_token_model

from .api import Application
from .api import grant
from .api import make_member_user

AccessToken = get_access_token_model()

SEARCH = "/api/members/youth-leaders/search"
OPTIONS = "/api/members/youth-leaders/search-options"


def contact_url(member):
    return "/api/members/youth-leaders/{}/contact".format(member.pk)


class YouthLeaderSearchTestCase(TestCase):
    def setUp(self):
        self.application = Application.objects.create(
            name="youth-leader-client",
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_PASSWORD,
            client_secret="test-secret",
        )
        searcher_user, self.searcher = make_member_user("searcher")
        self.searcher_user = grant(searcher_user, "may_see_qualities")
        self.plain_user, _ = make_member_user("plain")

        self.basic = TrainingCategory.objects.create(
            name="Grundausbildung", permission_needed=False
        )
        self.module = TrainingCategory.objects.create(name="Aufbaumodul", permission_needed=False)
        self.climbing = ActivityCategory.objects.create(
            name="Klettern", ljp_category="Klettern", description=""
        )
        self.hiking = ActivityCategory.objects.create(
            name="Wandern", ljp_category="Wandern", description=""
        )

        self.group = Group.objects.create(name="Gipfelstuermer", year_from=2010, year_to=2015)
        self.greta = self._member("Greta", "Berg", leads=True)
        self._training(self.greta, self.basic, [self.climbing], passed=True)
        self.hans = self._member("Hans", "Alpin", leads=True)
        self._training(self.hans, self.module, [self.hiking], passed=True)
        # Attended, but not passed: does not count.
        self._training(self.hans, self.basic, [self.climbing], passed=False)
        # Qualified, but leads no group.
        self.nora = self._member("Nora", "Ohnegruppe", leads=False)
        self._training(self.nora, self.basic, [self.climbing], passed=True)

    def _member(self, prename, lastname, leads):
        member = Member.objects.create(
            prename=prename,
            lastname=lastname,
            birth_date=timezone.now().date(),
            email=settings.TEST_MAIL,
            gender=DIVERSE,
        )
        if leads:
            self.group.leiters.add(member)
        return member

    def _training(self, member, category, activities, passed):
        training = MemberTraining.objects.create(
            member=member,
            title="{} {}".format(category.name, member.prename),
            date=datetime.date(2025, 5, 1),
            category=category,
            passed=passed,
        )
        training.activity.set(activities)
        return training

    def auth(self, user):
        token = AccessToken.objects.create(
            user=user,
            application=self.application,
            token="tok-{}-{}".format(user.username, uuid.uuid4().hex[:8]),
            expires=timezone.now() + datetime.timedelta(days=1),
            scope="read write kompass-api",
        )
        return {"HTTP_AUTHORIZATION": "Bearer {}".format(token.token)}

    def search(self, **params):
        r = self.client.get(SEARCH, params, **self.auth(self.searcher_user))
        self.assertEqual(r.status_code, 200, r.content)
        return [entry["member"]["id"] for entry in r.json()]

    def send(self, user, member, **payload):
        data = {"subject": "Anfrage", "content": "Hallo!"}
        data.update(payload)
        return self.client.post(
            contact_url(member), data, content_type="application/json", **self.auth(user)
        )

    # --- permission -------------------------------------------------------

    def test_without_permission_everything_is_refused(self):
        headers = self.auth(self.plain_user)
        self.assertEqual(self.client.get(OPTIONS, **headers).status_code, 403)
        self.assertEqual(self.client.get(SEARCH, **headers).status_code, 403)
        self.assertEqual(self.client.get(contact_url(self.greta), **headers).status_code, 403)
        self.assertEqual(self.send(self.plain_user, self.greta).status_code, 403)
        self.assertEqual(mail.outbox, [])

    def test_superuser_may_search(self):
        superuser = User.objects.create_superuser("root", "root@example.org", "secret")
        r = self.client.get(SEARCH, **self.auth(superuser))
        self.assertEqual(r.status_code, 200, r.content)

    # --- options ----------------------------------------------------------

    def test_options_list_the_categories(self):
        r = self.client.get(OPTIONS, **self.auth(self.searcher_user))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(
            r.json(),
            {
                "training_categories": [
                    {"id": self.module.pk, "name": "Aufbaumodul"},
                    {"id": self.basic.pk, "name": "Grundausbildung"},
                ],
                "activity_categories": [
                    {"id": self.climbing.pk, "name": "Klettern"},
                    {"id": self.hiking.pk, "name": "Wandern"},
                ],
            },
        )

    # --- search -----------------------------------------------------------

    def test_without_filters_every_youth_leader_is_listed(self):
        self.assertEqual(self.search(), [self.hans.pk, self.greta.pk])

    def test_a_member_leading_several_groups_is_listed_once(self):
        Group.objects.create(name="Kletterkids", year_from=2012, year_to=2016).leiters.add(
            self.greta
        )
        self.assertEqual(self.search(), [self.hans.pk, self.greta.pk])

    def test_only_passed_trainings_count(self):
        self.assertEqual(self.search(training_category=self.basic.pk), [self.greta.pk])
        self.assertEqual(self.search(activity_category=self.climbing.pk), [self.greta.pk])

    def test_several_values_of_one_filter_match_any(self):
        self.assertEqual(
            self.search(training_category=[self.basic.pk, self.module.pk]),
            [self.hans.pk, self.greta.pk],
        )
        self.assertEqual(
            self.search(activity_category=[self.climbing.pk, self.hiking.pk]),
            [self.hans.pk, self.greta.pk],
        )

    def test_both_filters_must_be_met(self):
        self.assertEqual(
            self.search(training_category=self.module.pk, activity_category=self.hiking.pk),
            [self.hans.pk],
        )
        self.assertEqual(
            self.search(training_category=self.module.pk, activity_category=self.climbing.pk),
            [],
        )

    def test_result_names_the_member_and_lists_groups_and_passed_trainings(self):
        r = self.client.get(
            SEARCH, {"training_category": self.module.pk}, **self.auth(self.searcher_user)
        )
        self.assertEqual(
            r.json(),
            [
                {
                    # Identity only: the permission does not cover the record.
                    "member": {"id": self.hans.pk, "name": "Hans Alpin"},
                    "groups": ["Gipfelstuermer"],
                    "trainings": [
                        {
                            "title": "Aufbaumodul Hans",
                            "date": "2025-05-01",
                            "category": "Aufbaumodul",
                            "activities": ["Wandern"],
                        }
                    ],
                }
            ],
        )

    # --- contact draft ----------------------------------------------------

    def test_draft_names_the_recipient_sender_and_qualifications(self):
        r = self.client.get(
            contact_url(self.greta),
            {"training_category": self.basic.pk, "activity_category": self.climbing.pk},
            **self.auth(self.searcher_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        draft = r.json()
        self.assertEqual(draft["recipient"], {"id": self.greta.pk, "name": "Greta Berg"})
        self.assertTrue(draft["subject"])
        self.assertIn("Greta", draft["content"])
        self.assertIn("Grundausbildung, Klettern", draft["content"])
        self.assertIn(self.searcher.name, draft["content"])

    def test_draft_without_qualifications(self):
        r = self.client.get(contact_url(self.greta), **self.auth(self.searcher_user))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertNotIn("Grundausbildung", r.json()["content"])
        self.assertIn(self.searcher.name, r.json()["content"])

    def test_draft_for_an_account_without_member_signs_with_the_user(self):
        user = User.objects.create_user(
            "nomember", password="secret", is_staff=True, first_name="Ute", last_name="Konto"
        )
        user = grant(user, "may_see_qualities")
        r = self.client.get(contact_url(self.greta), **self.auth(user))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIn("Ute Konto", r.json()["content"])

    def test_only_youth_leaders_can_be_contacted(self):
        headers = self.auth(self.searcher_user)
        self.assertEqual(self.client.get(contact_url(self.nora), **headers).status_code, 404)
        self.assertEqual(self.send(self.searcher_user, self.nora).status_code, 404)
        self.assertEqual(mail.outbox, [])

    # --- sending ----------------------------------------------------------

    def test_mail_goes_to_the_youth_leader_with_the_sender_as_reply_to_and_cc(self):
        self.searcher.email = "searcher@example.org"
        self.searcher.save()
        r = self.send(self.searcher_user, self.greta, subject=" Anfrage ", content="Hallo Greta")
        self.assertEqual(r.status_code, 204, r.content)
        self.assertEqual(len(mail.outbox), 1)
        sent = mail.outbox[0]
        self.assertEqual(sent.to, [self.greta.email])
        self.assertEqual(sent.cc, ["searcher@example.org"])
        self.assertEqual(sent.reply_to, ["searcher@example.org"])
        self.assertEqual(sent.subject, "Anfrage")
        self.assertEqual(sent.body, "Hallo Greta")

    def test_an_account_without_member_uses_the_user_address(self):
        user = User.objects.create_user(
            "nomember", email="konto@example.org", password="secret", is_staff=True
        )
        user = grant(user, "may_see_qualities")
        self.assertEqual(self.send(user, self.greta).status_code, 204)
        self.assertEqual(mail.outbox[0].reply_to, ["konto@example.org"])

    def test_subject_and_content_are_required(self):
        r = self.send(self.searcher_user, self.greta, subject=" ", content="")
        self.assertEqual(r.status_code, 422, r.content)
        self.assertEqual(set(r.json()["errors"]), {"subject", "content"})
        self.assertEqual(mail.outbox, [])

    def test_subject_is_limited(self):
        r = self.send(self.searcher_user, self.greta, subject="x" * 201)
        self.assertEqual(r.status_code, 422, r.content)
        self.assertEqual(set(r.json()["errors"]), {"subject"})

    def test_sender_without_address_is_refused(self):
        self.searcher.email = ""
        self.searcher.save()
        r = self.send(self.searcher_user, self.greta)
        self.assertEqual(r.status_code, 422, r.content)
        self.assertEqual(mail.outbox, [])

    def test_recipient_without_address_is_reported(self):
        Member.objects.filter(pk=self.greta.pk).update(email="", alternative_email=None)
        r = self.send(self.searcher_user, self.greta)
        self.assertEqual(r.status_code, 422, r.content)
        self.assertEqual(mail.outbox, [])

    def test_failed_delivery_is_reported(self):
        with mock.patch("members.models.base.send_mail", return_value=NOT_SENT):
            r = self.send(self.searcher_user, self.greta)
        self.assertEqual(r.status_code, 422, r.content)
