"""Create/update/delete coverage for the members REST API.

The read paths and the interesting permission gates are covered by
:mod:`members.tests.api`, :mod:`members.tests.api_gaps` and
:mod:`members.tests.api_parity`. What was left untested is the plainer half of
each resource: the POST that creates it, the PATCH that edits it and the DELETE
that removes it, plus the handful of ``request-*`` actions that just send a
mail.

Each resource gets the same three questions — does the write happen, does it
come back as the right status, and is it refused without the permission — so
the file reads as one table rather than thirty unrelated cases.
"""

import datetime
import uuid
from types import SimpleNamespace

from contrib.testing import ApiTestMixin
from contrib.testing import make_member_user
from django.conf import settings
from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase
from django.utils import timezone
from mailer.models import EmailAddress
from members.api.schemas import MemberOut
from members.models import ActivityCategory
from members.models import DIVERSE
from members.models import Freizeit
from members.models import GEMEINSCHAFTS_TOUR
from members.models import Group
from members.models import InvitationToGroup
from members.models import Klettertreff
from members.models import MALE
from members.models import Member
from members.models import MemberNoteList
from members.models import MemberTraining
from members.models import MemberUnconfirmedProxy
from members.models import MemberWaitingList
from members.models import MUSKELKRAFT_ANREISE
from members.models import PermissionGroup
from members.models import TrainingCategory
from members.tests.utils import INTERNAL_EMAIL
from oauth2_provider.models import get_access_token_model

from .api import grant

AccessToken = get_access_token_model()


class MembersCrudApiTestCase(ApiTestMixin, TestCase):
    """One authenticated caller, granted exactly the permission under test."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.user, cls.member = make_member_user("crudadmin")
        cls.plain_user, cls.plain = make_member_user("crudplain")
        cls.group = Group.objects.create(name="Steinboecke", year_from=2010, year_to=2015)
        # Leaders must be youth leaders (see ``api_validation``).
        youth_leaders = Group.objects.get(name=settings.YOUTH_LEADER_GROUP)
        cls.member.group.add(youth_leaders)
        cls.plain.group.add(youth_leaders)

    def as_admin(self, *codenames):
        return self.auth(grant(self.user, *codenames))

    def post(self, path, payload, **headers):
        return self.client.post(path, data=payload, content_type="application/json", **headers)

    def patch(self, path, payload, **headers):
        return self.client.patch(path, data=payload, content_type="application/json", **headers)

    # --- groups -----------------------------------------------------------

    def test_create_group(self):
        r = self.post(
            "/api/members/groups",
            {"name": "Gemsen", "year_from": 2012, "year_to": 2016, "leiter_ids": []},
            **self.as_admin("add_group"),
        )
        self.assertEqual(r.status_code, 201, r.content)
        group = Group.objects.get(name="Gemsen")
        self.assertEqual(group.year_from, 2012)

    def test_create_group_applies_leiters(self):
        r = self.post(
            "/api/members/groups",
            {"name": "Murmeltiere", "leiter_ids": [self.member.pk]},
            **self.as_admin("add_group"),
        )
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(list(Group.objects.get(name="Murmeltiere").leiters.all()), [self.member])

    def test_create_group_forbidden(self):
        r = self.post("/api/members/groups", {"name": "Nope"}, **self.auth(self.plain_user))
        self.assertEqual(r.status_code, 403)
        self.assertFalse(Group.objects.filter(name="Nope").exists())

    def test_update_group(self):
        r = self.patch(
            "/api/members/groups/{}".format(self.group.pk),
            {"description": "Klettern", "leiter_ids": [self.member.pk]},
            **self.as_admin("change_group"),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.group.refresh_from_db()
        self.assertEqual(self.group.description, "Klettern")
        self.assertEqual(list(self.group.leiters.all()), [self.member])

    def test_delete_group(self):
        r = self.client.delete(
            "/api/members/groups/{}".format(self.group.pk), **self.as_admin("delete_group")
        )
        self.assertEqual(r.status_code, 204, r.content)
        self.assertFalse(Group.objects.filter(pk=self.group.pk).exists())

    def test_delete_youth_leader_group_refused(self):
        group = Group.objects.get(name=settings.YOUTH_LEADER_GROUP)
        r = self.client.delete(
            "/api/members/groups/{}".format(group.pk), **self.as_admin("delete_group")
        )
        self.assertEqual(r.status_code, 409, r.content)
        self.assertEqual(
            r.json(),
            {
                "detail": "Die Jugendleitergruppe {} kann nicht gelöscht werden.".format(
                    settings.YOUTH_LEADER_GROUP
                )
            },
        )
        self.assertTrue(Group.objects.filter(pk=group.pk).exists())

    def test_rename_youth_leader_group_refused(self):
        group = Group.objects.get(name=settings.YOUTH_LEADER_GROUP)
        r = self.patch(
            "/api/members/groups/{}".format(group.pk),
            {"name": "Leitende"},
            **self.as_admin("change_group"),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("name", r.json()["errors"])
        group.refresh_from_db()
        self.assertEqual(group.name, settings.YOUTH_LEADER_GROUP)

    def test_delete_group_forbidden(self):
        r = self.client.delete(
            "/api/members/groups/{}".format(self.group.pk), **self.auth(self.plain_user)
        )
        self.assertEqual(r.status_code, 403)
        self.assertTrue(Group.objects.filter(pk=self.group.pk).exists())

    # --- members ----------------------------------------------------------

    def test_create_member(self):
        r = self.post(
            "/api/members/",
            {
                "prename": "Neue",
                "lastname": "Person",
                "gender": MALE,
                "email": settings.TEST_MAIL,
                "group_ids": [self.group.pk],
            },
            **self.as_admin("add_global_member", "may_change_member_group"),
        )
        self.assertEqual(r.status_code, 201, r.content)
        created = Member.objects.get(prename="Neue", lastname="Person")
        self.assertEqual(list(created.group.all()), [self.group])

    def test_create_member_with_groups_needs_may_change_member_group(self):
        # The admin's add form shows the groups read-only without it.
        payload = {"prename": "Neue", "lastname": "Person", "gender": MALE}
        headers = self.as_admin("add_global_member")
        r = self.post("/api/members/", {**payload, "group_ids": [self.group.pk]}, **headers)
        self.assertEqual(r.status_code, 403, r.content)
        self.assertFalse(Member.objects.filter(prename="Neue", lastname="Person").exists())
        # Without groups the add permission is enough.
        r = self.post("/api/members/", {**payload, "group_ids": []}, **headers)
        self.assertEqual(r.status_code, 201, r.content)
        self.assertFalse(Member.objects.get(prename="Neue", lastname="Person").group.exists())

    def test_create_member_forbidden(self):
        r = self.post(
            "/api/members/",
            {"prename": "Nicht", "lastname": "Erlaubt", "gender": DIVERSE},
            **self.auth(self.plain_user),
        )
        self.assertEqual(r.status_code, 403)

    def test_delete_member(self):
        victim = Member.objects.create(
            prename="Weg", lastname="Damit", gender=DIVERSE, email=settings.TEST_MAIL
        )
        r = self.client.delete(
            "/api/members/{}".format(victim.pk), **self.as_admin("delete_global_member")
        )
        self.assertEqual(r.status_code, 204, r.content)
        self.assertFalse(Member.objects.filter(pk=victim.pk).exists())

    def test_retrieve_me(self):
        r = self.client.get("/api/members/me", **self.auth(self.user))
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertEqual(body["member_id"], self.member.pk)
        self.assertEqual(body["user_id"], self.user.pk)

    # --- excursions -------------------------------------------------------

    def _excursion(self):
        return Freizeit.objects.create(
            name="Hochtour",
            difficulty=1,
            tour_type=GEMEINSCHAFTS_TOUR,
            tour_approach=MUSKELKRAFT_ANREISE,
            date=timezone.localtime(),
        )

    def test_create_excursion(self):
        r = self.post(
            "/api/members/excursions",
            {
                "name": "Skitour",
                "difficulty": 2,
                "tour_type": GEMEINSCHAFTS_TOUR,
                "tour_approach": MUSKELKRAFT_ANREISE,
                "group_ids": [self.group.pk],
                "jugendleiter_ids": [self.member.pk],
            },
            **self.as_admin("add_global_freizeit"),
        )
        self.assertEqual(r.status_code, 201, r.content)
        excursion = Freizeit.objects.get(name="Skitour")
        self.assertEqual(list(excursion.groups.all()), [self.group])
        self.assertEqual(list(excursion.jugendleiter.all()), [self.member])

    def test_create_excursion_forbidden(self):
        r = self.post(
            "/api/members/excursions",
            {"name": "Nope", "difficulty": 1, "tour_type": GEMEINSCHAFTS_TOUR},
            **self.auth(self.plain_user),
        )
        self.assertEqual(r.status_code, 403)

    def test_update_excursion(self):
        excursion = self._excursion()
        excursion.jugendleiter.add(self.member)
        r = self.patch(
            "/api/members/excursions/{}".format(excursion.pk),
            {"place": "Zillertal", "kilometers_traveled": 120},
            **self.auth(self.user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        excursion.refresh_from_db()
        self.assertEqual(excursion.place, "Zillertal")
        self.assertEqual(excursion.kilometers_traveled, 120)

    def test_leader_marks_excursion_without_costs(self):
        excursion = self._excursion()
        excursion.jugendleiter.add(self.member)
        r = self.patch(
            "/api/members/excursions/{}".format(excursion.pk),
            {"no_costs": True},
            **self.auth(self.user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["no_costs"])
        excursion.refresh_from_db()
        self.assertTrue(excursion.no_costs)

    def test_no_costs_needs_the_change_permission(self):
        excursion = self._excursion()
        r = self.patch(
            "/api/members/excursions/{}".format(excursion.pk),
            {"no_costs": True},
            **self.auth(self.plain_user),
        )
        self.assertIn(r.status_code, (403, 404))
        excursion.refresh_from_db()
        self.assertFalse(excursion.no_costs)

    def test_delete_excursion(self):
        excursion = self._excursion()
        r = self.client.delete(
            "/api/members/excursions/{}".format(excursion.pk),
            **self.as_admin("delete_global_freizeit"),
        )
        self.assertEqual(r.status_code, 204, r.content)
        self.assertFalse(Freizeit.objects.filter(pk=excursion.pk).exists())

    # --- trainings --------------------------------------------------------

    def _category(self, permission_needed=False):
        return TrainingCategory.objects.create(
            name="Kategorie {}".format(uuid.uuid4().hex[:6]),
            permission_needed=permission_needed,
        )

    def test_create_training(self):
        category = self._category()
        r = self.post(
            "/api/members/trainings",
            {
                "title": "Kletterschein",
                "member_id": self.member.pk,
                "category_id": category.pk,
            },
            **self.as_admin("add_global_membertraining"),
        )
        self.assertEqual(r.status_code, 201, r.content)
        self.assertTrue(
            MemberTraining.objects.filter(member=self.member, title="Kletterschein").exists()
        )

    def test_create_training_for_someone_else_forbidden(self):
        category = self._category()
        r = self.post(
            "/api/members/trainings",
            {"title": "Fremd", "member_id": self.plain.pk, "category_id": category.pk},
            **self.auth(self.user),
        )
        self.assertEqual(r.status_code, 403)
        self.assertFalse(MemberTraining.objects.filter(title="Fremd").exists())

    def test_list_trainings(self):
        MemberTraining.objects.create(
            member=self.member, title="Eigenes", category=self._category()
        )
        r = self.client.get("/api/members/trainings", **self.auth(self.user))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIn("Eigenes", {t["title"] for t in r.json()})

    def test_list_trainings_filtered_by_member(self):
        category = self._category()
        MemberTraining.objects.create(member=self.member, title="Eigenes", category=category)
        MemberTraining.objects.create(member=self.plain, title="Fremdes", category=category)
        headers = self.as_admin("list_global_membertraining", "view_global_membertraining")
        unfiltered = self.client.get("/api/members/trainings", **headers)
        self.assertEqual({t["title"] for t in unfiltered.json()}, {"Eigenes", "Fremdes"})
        r = self.client.get("/api/members/trainings", {"member": self.plain.pk}, **headers)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual([t["title"] for t in r.json()], ["Fremdes"])
        self.assertEqual({t["member_id"] for t in r.json()}, {self.plain.pk})

    def test_list_trainings_member_filter_keeps_permission_scope(self):
        category = self._category()
        MemberTraining.objects.create(member=self.member, title="Eigenes", category=category)
        MemberTraining.objects.create(member=self.plain, title="Fremdes", category=category)
        # Without the global list permission the filter narrows, never widens.
        own = self.client.get(
            "/api/members/trainings", {"member": self.member.pk}, **self.auth(self.user)
        )
        self.assertEqual([t["title"] for t in own.json()], ["Eigenes"])
        other = self.client.get(
            "/api/members/trainings", {"member": self.plain.pk}, **self.auth(self.user)
        )
        self.assertEqual(other.status_code, 200, other.content)
        self.assertEqual(other.json(), [])

    def test_list_trainings_leaves_out_certificates_the_caller_may_not_open(self):
        category = self._category()
        MemberTraining.objects.create(
            member=self.member,
            title="Eigenes",
            category=category,
            certificate="training_forms/e.pdf",
        )
        MemberTraining.objects.create(
            member=self.plain,
            title="Fremdes",
            category=category,
            certificate="training_forms/f.pdf",
        )
        # Listing every training does not mean viewing every member's.
        r = self.client.get("/api/members/trainings", **self.as_admin("list_global_membertraining"))
        self.assertEqual(r.status_code, 200, r.content)
        certificates = {t["title"]: t["certificate"] for t in r.json()}
        self.assertTrue(certificates["Eigenes"].endswith("training_forms/e.pdf"))
        self.assertIsNone(certificates["Fremdes"])

    def test_delete_training(self):
        training = MemberTraining.objects.create(
            member=self.member, title="Weg", category=self._category()
        )
        r = self.client.delete(
            "/api/members/trainings/{}".format(training.pk), **self.auth(self.user)
        )
        self.assertEqual(r.status_code, 204, r.content)
        self.assertFalse(MemberTraining.objects.filter(pk=training.pk).exists())

    # --- categories -------------------------------------------------------

    def test_activity_category_crud(self):
        headers = self.as_admin(
            "add_activitycategory",
            "view_activitycategory",
            "change_activitycategory",
            "delete_activitycategory",
        )
        created = self.post(
            "/api/members/activity-categories",
            {"name": "Kletterabend", "ljp_category": "Klettern", "description": "Halle"},
            **headers,
        )
        self.assertEqual(created.status_code, 201, created.content)
        category_id = created.json()["id"]

        fetched = self.client.get(
            "/api/members/activity-categories/{}".format(category_id), **headers
        )
        self.assertEqual(fetched.status_code, 200, fetched.content)
        self.assertEqual(fetched.json()["name"], "Kletterabend")

        updated = self.patch(
            "/api/members/activity-categories/{}".format(category_id),
            {"description": "Fels"},
            **headers,
        )
        self.assertEqual(updated.status_code, 200, updated.content)
        self.assertEqual(ActivityCategory.objects.get(pk=category_id).description, "Fels")

        removed = self.client.delete(
            "/api/members/activity-categories/{}".format(category_id), **headers
        )
        self.assertEqual(removed.status_code, 204, removed.content)
        self.assertFalse(ActivityCategory.objects.filter(pk=category_id).exists())

    def test_training_category_crud(self):
        headers = self.as_admin(
            "add_trainingcategory",
            "view_trainingcategory",
            "change_trainingcategory",
            "delete_trainingcategory",
        )
        created = self.post(
            "/api/members/training-categories",
            {"name": "Grundkurs", "permission_needed": False},
            **headers,
        )
        self.assertEqual(created.status_code, 201, created.content)
        category_id = created.json()["id"]

        fetched = self.client.get(
            "/api/members/training-categories/{}".format(category_id), **headers
        )
        self.assertEqual(fetched.status_code, 200, fetched.content)

        updated = self.patch(
            "/api/members/training-categories/{}".format(category_id),
            {"permission_needed": True},
            **headers,
        )
        self.assertEqual(updated.status_code, 200, updated.content)
        self.assertTrue(TrainingCategory.objects.get(pk=category_id).permission_needed)

        removed = self.client.delete(
            "/api/members/training-categories/{}".format(category_id), **headers
        )
        self.assertEqual(removed.status_code, 204, removed.content)

    # --- Klettertreff -----------------------------------------------------

    def test_klettertreff_crud(self):
        headers = self.as_admin(
            "add_klettertreff",
            "change_klettertreff",
            "delete_klettertreff",
            "view_klettertreff",
            "view_group",
        )
        created = self.post(
            "/api/members/klettertreff",
            {"group_id": self.group.pk, "location": "Halle", "topic": "Vorstieg"},
            **headers,
        )
        self.assertEqual(created.status_code, 201, created.content)
        treff_id = created.json()["id"]

        updated = self.patch(
            "/api/members/klettertreff/{}".format(treff_id), {"topic": "Toprope"}, **headers
        )
        self.assertEqual(updated.status_code, 200, updated.content)
        self.assertEqual(Klettertreff.objects.get(pk=treff_id).topic, "Toprope")

        removed = self.client.delete("/api/members/klettertreff/{}".format(treff_id), **headers)
        self.assertEqual(removed.status_code, 204, removed.content)
        self.assertFalse(Klettertreff.objects.filter(pk=treff_id).exists())

    def test_create_klettertreff_for_unled_group_refused(self):
        # Without ``view_group`` only the groups one leads may be picked, as
        # ``GET /groups`` offers them.
        r = self.post(
            "/api/members/klettertreff",
            {"group_id": self.group.pk, "location": "Halle"},
            **self.as_admin("add_klettertreff"),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("group_id", r.json()["errors"])
        self.assertFalse(Klettertreff.objects.exists())

    def test_create_klettertreff_for_led_group(self):
        self.group.leiters.add(self.member)
        r = self.post(
            "/api/members/klettertreff",
            {"group_id": self.group.pk, "location": "Halle"},
            **self.as_admin("add_klettertreff"),
        )
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(Klettertreff.objects.get().group, self.group)

    def test_update_klettertreff_to_unled_group_refused(self):
        led = Group.objects.create(name="Gemsen", year_from=2012, year_to=2016)
        led.leiters.add(self.member)
        treff = Klettertreff.objects.create(group=led, location="Halle")
        headers = self.as_admin("change_klettertreff")
        # Editing a Klettertreff keeps its group valid ...
        r = self.patch(
            "/api/members/klettertreff/{}".format(treff.pk),
            {"group_id": led.pk, "topic": "Toprope"},
            **headers,
        )
        self.assertEqual(r.status_code, 200, r.content)
        # ... and its current group stays valid even when one does not lead it.
        led.leiters.remove(self.member)
        r = self.patch(
            "/api/members/klettertreff/{}".format(treff.pk), {"group_id": led.pk}, **headers
        )
        self.assertEqual(r.status_code, 200, r.content)
        # Moving it to a group one may not pick is refused.
        r = self.patch(
            "/api/members/klettertreff/{}".format(treff.pk),
            {"group_id": self.group.pk},
            **headers,
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("group_id", r.json()["errors"])
        treff.refresh_from_db()
        self.assertEqual(treff.group, led)

    # --- note lists -------------------------------------------------------

    def test_note_list_crud(self):
        headers = self.as_admin(
            "add_membernotelist", "delete_membernotelist", "view_membernotelist"
        )
        created = self.post("/api/members/note-lists", {"title": "Ausfahrt"}, **headers)
        self.assertEqual(created.status_code, 201, created.content)
        list_id = created.json()["id"]
        self.assertEqual(MemberNoteList.objects.get(pk=list_id).title, "Ausfahrt")

        removed = self.client.delete("/api/members/note-lists/{}".format(list_id), **headers)
        self.assertEqual(removed.status_code, 204, removed.content)
        self.assertFalse(MemberNoteList.objects.filter(pk=list_id).exists())

    # --- registrations ----------------------------------------------------

    def _registration(self):
        member = Member.objects.create(
            prename="Neu",
            lastname="Angemeldet",
            gender=DIVERSE,
            email=settings.TEST_MAIL,
            confirmed=False,
        )
        member.group.add(self.group)
        return MemberUnconfirmedProxy.objects.get(pk=member.pk)

    def test_list_and_retrieve_registration(self):
        registration = self._registration()
        headers = self.as_admin("may_manage_all_registrations")
        listed = self.client.get("/api/members/registrations", **headers)
        self.assertEqual(listed.status_code, 200, listed.content)
        self.assertIn(registration.pk, {row["id"] for row in listed.json()})

        fetched = self.client.get(
            "/api/members/registrations/{}".format(registration.pk), **headers
        )
        self.assertEqual(fetched.status_code, 200, fetched.content)

    def test_update_registration(self):
        registration = self._registration()
        r = self.patch(
            "/api/members/registrations/{}".format(registration.pk),
            {"town": "Ludwigsburg"},
            **self.as_admin("may_manage_all_registrations"),
        )
        self.assertEqual(r.status_code, 200, r.content)
        registration.refresh_from_db()
        self.assertEqual(registration.town, "Ludwigsburg")

    def test_delete_registration(self):
        registration = self._registration()
        r = self.client.delete(
            "/api/members/registrations/{}".format(registration.pk),
            **self.as_admin("delete_global_member", "may_manage_all_registrations"),
        )
        self.assertEqual(r.status_code, 204, r.content)
        self.assertFalse(Member.objects.filter(pk=registration.pk).exists())

    # --- waiters ----------------------------------------------------------

    def _waiter(self):
        return MemberWaitingList.objects.create(
            prename="Warte",
            lastname="Person",
            gender=DIVERSE,
            email=settings.TEST_MAIL,
            birth_date=timezone.now().date(),
        )

    def test_list_and_retrieve_waiter(self):
        waiter = self._waiter()
        headers = self.as_admin("list_global_memberwaitinglist", "view_global_memberwaitinglist")
        listed = self.client.get("/api/members/waiters", **headers)
        self.assertEqual(listed.status_code, 200, listed.content)
        self.assertIn(waiter.pk, {row["id"] for row in listed.json()})

        fetched = self.client.get("/api/members/waiters/{}".format(waiter.pk), **headers)
        self.assertEqual(fetched.status_code, 200, fetched.content)

    def test_delete_waiter(self):
        waiter = self._waiter()
        r = self.client.delete(
            "/api/members/waiters/{}".format(waiter.pk),
            **self.as_admin("delete_global_memberwaitinglist"),
        )
        self.assertEqual(r.status_code, 204, r.content)
        self.assertFalse(MemberWaitingList.objects.filter(pk=waiter.pk).exists())

    def promote(self, waiter, group, *codenames):
        return self.post(
            "/api/members/waiters/{}/promote".format(waiter.pk),
            {"group_id": group.pk},
            **self.as_admin(*codenames),
        )

    def test_promote_waiter(self):
        waiter = self._waiter()
        waiter.comments = "Kennt schon Knoten"
        waiter.application_text = "Ich klettere gern"
        waiter.confirmed_mail = True
        waiter.save()
        applied = waiter.application_date
        invitation = InvitationToGroup.objects.create(waiter=waiter, group=self.group)
        mail.outbox = []
        r = self.promote(
            waiter, self.group, "change_global_memberwaitinglist", "delete_global_memberwaitinglist"
        )
        self.assertEqual(r.status_code, 201, r.content)
        registration = MemberUnconfirmedProxy.objects.get(pk=r.json()["id"])
        self.assertFalse(registration.confirmed)
        self.assertEqual(
            (registration.prename, registration.lastname, registration.email),
            ("Warte", "Person", settings.TEST_MAIL),
        )
        self.assertEqual(registration.birth_date, waiter.birth_date)
        self.assertEqual(registration.gender, DIVERSE)
        self.assertTrue(registration.confirmed_mail)
        self.assertEqual(registration.waitinglist_application_date, applied)
        self.assertEqual(list(registration.group.all()), [self.group])
        self.assertTrue(registration.comments.startswith("Kennt schon Knoten\n\n"))
        self.assertTrue(registration.comments.endswith("\nIch klettere gern"))
        # What the waiting list does not collect stays for the registration to fill in.
        self.assertEqual((registration.street, registration.plz, registration.town), ("", "", ""))
        self.assertFalse(registration.registration_form)
        self.assertFalse(MemberWaitingList.objects.filter(pk=waiter.pk).exists())
        self.assertFalse(InvitationToGroup.objects.filter(pk=invitation.pk).exists())
        # Skipping the registration also skips its mails.
        self.assertEqual(mail.outbox, [])
        # Demoting it again restores the original application date.
        registration.demote_to_waiter()
        self.assertEqual(MemberWaitingList.objects.get(lastname="Person").application_date, applied)

    def test_promote_waiter_application_text_only(self):
        waiter = self._waiter()
        waiter.application_text = "Ich klettere gern"
        waiter.save()
        r = self.promote(
            waiter, self.group, "change_global_memberwaitinglist", "delete_global_memberwaitinglist"
        )
        self.assertEqual(r.status_code, 201, r.content)
        comments = MemberUnconfirmedProxy.objects.get(pk=r.json()["id"]).comments
        self.assertTrue(comments.endswith("\nIch klettere gern"))
        self.assertNotIn("\n\n", comments)

    def test_promote_waiter_keeps_invitation_notes(self):
        """The invitation notes survive the waiter and its invitations (taxis #684)."""
        waiter = self._waiter()
        waiter.application_text = "Ich klettere gern"
        waiter.save()
        other = Group.objects.create(name="Dienstagsgruppe")
        InvitationToGroup.objects.create(
            waiter=waiter,
            group=other,
            date=datetime.date(2026, 3, 2),
            rejected=True,
            note="Dienstag passt nicht",
        )
        InvitationToGroup.objects.create(
            waiter=waiter, group=self.group, date=datetime.date(2026, 5, 4), note="  "
        )
        r = self.promote(
            waiter, self.group, "change_global_memberwaitinglist", "delete_global_memberwaitinglist"
        )
        self.assertEqual(r.status_code, 201, r.content)
        comments = MemberUnconfirmedProxy.objects.get(pk=r.json()["id"]).comments
        application, notes = comments.split("\n\n")
        self.assertTrue(application.endswith("\nIch klettere gern"))
        # A heading, then one line per non-empty note with group and date; the
        # blank note of the second invitation is left out.
        self.assertEqual(len(notes.splitlines()), 2, notes)
        self.assertRegex(
            notes.splitlines()[1], r"^Dienstagsgruppe \(.*2026\): Dienstag passt nicht$"
        )
        self.assertFalse(InvitationToGroup.objects.filter(waiter=waiter.pk).exists())

    def test_promote_waiter_refused(self):
        """Viewing the waiting list is not enough: promoting changes and removes
        the entry (``waitinglist.manage``, which any of its codenames grants)."""
        waiter = self._waiter()
        for username, codename in (
            ("promoview", "view_global_memberwaitinglist"),
            ("promolist", "list_global_memberwaitinglist"),
        ):
            user, _ = make_member_user(username)
            r = self.post(
                "/api/members/waiters/{}/promote".format(waiter.pk),
                {"group_id": self.group.pk},
                **self.auth(grant(user, codename)),
            )
            self.assertEqual(r.status_code, 403, r.content)
        self.assertTrue(MemberWaitingList.objects.filter(pk=waiter.pk).exists())
        self.assertFalse(MemberUnconfirmedProxy.objects.exists())

    def test_promote_waiter_into_a_group_with_access_rights(self):
        """The registration joins the group, so its rights need the right to grant them."""
        waiter = self._waiter()
        rights = Group.objects.create(name="Leiterrunde")
        PermissionGroup.objects.create(group=rights).list_groups.add(self.group)
        codenames = ("change_global_memberwaitinglist", "delete_global_memberwaitinglist")
        r = self.promote(waiter, rights, *codenames)
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn(str(rights.pk), r.json()["errors"]["group_id"][0])
        self.assertTrue(MemberWaitingList.objects.filter(pk=waiter.pk).exists())
        self.assertFalse(MemberUnconfirmedProxy.objects.exists())
        # Editing the access lists is not enough: the list grants ``members.list``.
        r = self.promote(waiter, rights, *codenames, "change_permissiongroup")
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("Mitglieder auflisten", r.json()["errors"]["group_id"][0])
        r = self.promote(waiter, rights, *codenames, "change_permissiongroup", "list_global_member")
        self.assertEqual(r.status_code, 201, r.content)

    def test_promote_waiter_unknown_group(self):
        waiter = self._waiter()
        r = self.post(
            "/api/members/waiters/{}/promote".format(waiter.pk),
            {"group_id": 999999},
            **self.as_admin("change_global_memberwaitinglist", "delete_global_memberwaitinglist"),
        )
        self.assertEqual(r.status_code, 404, r.content)
        self.assertTrue(MemberWaitingList.objects.filter(pk=waiter.pk).exists())

    def test_request_wait_confirmation_sends_mail(self):
        waiter = self._waiter()
        mail.outbox = []
        r = self.post(
            "/api/members/waiters/{}/request-wait-confirmation".format(waiter.pk),
            {},
            **self.as_admin("change_global_memberwaitinglist", "view_global_memberwaitinglist"),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(len(mail.outbox), 1)

    def test_request_waiter_mail_confirmation_sends_mail(self):
        waiter = self._waiter()
        waiter.mail_confirmed = False
        waiter.save()
        mail.outbox = []
        r = self.post(
            "/api/members/waiters/{}/request-mail-confirmation".format(waiter.pk),
            {},
            **self.as_admin("change_global_memberwaitinglist", "view_global_memberwaitinglist"),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(len(mail.outbox), 1)

    # --- member-scoped mail actions ---------------------------------------

    def test_request_echo_sends_mail(self):
        mail.outbox = []
        r = self.post(
            "/api/members/{}/request-echo".format(self.member.pk),
            {},
            **self.as_admin("change_global_member", "view_global_member"),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(len(mail.outbox), 1)

    def test_request_registration_form_sends_mail(self):
        mail.outbox = []
        r = self.post(
            "/api/members/{}/request-registration-form".format(self.member.pk),
            {},
            **self.as_admin("change_global_member", "view_global_member"),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(len(mail.outbox), 1)

    # --- the relation half of each update ---------------------------------
    #
    # Scalars and relations take different paths through these endpoints, and
    # the relation half was the untested one.

    def test_update_excursion_replaces_its_relations(self):
        excursion = self._excursion()
        excursion.jugendleiter.add(self.member)
        category = ActivityCategory.objects.create(
            name="Klettern", ljp_category="Klettern", description="Halle"
        )
        r = self.patch(
            "/api/members/excursions/{}".format(excursion.pk),
            {
                "group_ids": [self.group.pk],
                "jugendleiter_ids": [self.member.pk, self.plain.pk],
                "activity_ids": [category.pk],
            },
            **self.auth(self.user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(list(excursion.groups.all()), [self.group])
        self.assertEqual(set(excursion.jugendleiter.all()), {self.member, self.plain})
        self.assertEqual(list(excursion.activity.all()), [category])

    def test_update_group_sets_its_contact_email(self):
        address = EmailAddress.objects.create(name="jugend")
        r = self.patch(
            "/api/members/groups/{}".format(self.group.pk),
            {"contact_email_id": address.pk},
            **self.as_admin("change_group"),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.group.refresh_from_db()
        self.assertEqual(self.group.contact_email, address)

    def test_update_klettertreff_moves_it_and_replaces_its_leaders(self):
        headers = self.as_admin(
            "add_klettertreff", "change_klettertreff", "view_klettertreff", "view_group"
        )
        other_group = Group.objects.create(name="Gemsen", year_from=2012, year_to=2016)
        created = self.post(
            "/api/members/klettertreff",
            {"group_id": self.group.pk, "location": "Halle"},
            **headers,
        )
        self.assertEqual(created.status_code, 201, created.content)
        treff_id = created.json()["id"]

        r = self.patch(
            "/api/members/klettertreff/{}".format(treff_id),
            {"group_id": other_group.pk, "jugendleiter_ids": [self.member.pk]},
            **headers,
        )
        self.assertEqual(r.status_code, 200, r.content)
        treff = Klettertreff.objects.get(pk=treff_id)
        self.assertEqual(treff.group, other_group)
        self.assertEqual(list(treff.jugendleiter.all()), [self.member])
        # The response reflects the change, naming the new leader by id and name.
        body = r.json()
        self.assertEqual(body["group"]["id"], other_group.pk)
        self.assertEqual(body["jugendleiter"], [{"id": self.member.pk, "name": self.member.name}])
        self.assertEqual(body["attendees"], [])

    def test_update_training_moves_it_and_replaces_its_activities(self):
        category = self._category()
        other_category = self._category()
        activity = ActivityCategory.objects.create(
            name="Theorieabend", ljp_category="Theorie", description="Raum"
        )
        training = MemberTraining.objects.create(
            member=self.member, title="Kurs", category=category
        )
        r = self.patch(
            "/api/members/trainings/{}".format(training.pk),
            {
                "member_id": self.member.pk,
                "category_id": other_category.pk,
                "activity_ids": [activity.pk],
            },
            **self.auth(self.user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        training.refresh_from_db()
        self.assertEqual(training.category, other_category)
        self.assertEqual(list(training.activity.all()), [activity])

    def test_setting_a_members_login_account_needs_its_own_permission(self):
        # Linking a Django account to a member is an escalation step, so it is
        # gated separately from ordinary member edits.
        # A free account: `Member.user` is one-to-one, so one already linked to
        # another member would fail on uniqueness before reaching the gate.
        account = User.objects.create_user("ohne-mitglied", password="secret")
        refused = self.patch(
            "/api/members/{}".format(self.member.pk),
            {"user_id": account.pk},
            **self.as_admin("change_global_member", "view_global_member"),
        )
        self.assertEqual(refused.status_code, 403, refused.content)

        allowed = self.patch(
            "/api/members/{}".format(self.member.pk),
            {"user_id": account.pk},
            **self.as_admin("may_set_auth_user"),
        )
        self.assertEqual(allowed.status_code, 200, allowed.content)
        self.member.refresh_from_db()
        self.assertEqual(self.member.user, account)

    def test_clearing_a_members_login_account(self):
        # The relation is nullable, so the picker's "no account" option sends an
        # explicit null — which must unlink rather than be silently ignored.
        r = self.patch(
            "/api/members/{}".format(self.member.pk),
            {"user_id": None},
            **self.as_admin("may_set_auth_user"),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(r.json()["user_id"])
        self.member.refresh_from_db()
        self.assertIsNone(self.member.user)

    def test_login_account_options_need_the_field_permission(self):
        # The options behind the member's "Nutzer" field are gated on the very
        # permission that lets one change it, not on logindata.view_logindatum: the admin
        # renders the select for exactly those users.
        free = User.objects.create_user("ohne-mitglied-3", password="secret")
        registration = self._registration()
        taken_by_registration = User.objects.create_user("noch-unbestaetigt", password="secret")
        registration.user = taken_by_registration
        registration.save()
        refused = self.client.get("/api/members/auth-users", **self.as_admin("view_global_member"))
        self.assertEqual(refused.status_code, 403, refused.content)

        allowed = self.client.get("/api/members/auth-users", **self.as_admin("may_set_auth_user"))
        self.assertEqual(allowed.status_code, 200, allowed.content)
        options = {o["username"]: o for o in allowed.json()}
        self.assertEqual(
            options[free.username], {"id": free.pk, "username": free.username, "taken": False}
        )
        # An account already taken still shows up (as in the admin) but only
        # says so — an unconfirmed registration holds it just as firmly.
        self.assertTrue(options[self.user.username]["taken"])
        self.assertTrue(options[taken_by_registration.username]["taken"])

    def test_login_account_options_name_no_member(self):
        # may_set_auth_user says one may *write* the link; it says nothing about
        # who a member is. Member.may_view is this app's whole permission model,
        # so the picker must not route around it: a member the caller may
        # neither list nor retrieve must not surface here by name either.
        stranger_user, stranger = make_member_user("fremde-anmeldung")
        stranger.prename = "Geheime"
        stranger.lastname = "Person"
        stranger.save()
        headers = self.as_admin("may_set_auth_user")
        refused = self.client.get("/api/members/{}".format(stranger.pk), **headers)
        self.assertEqual(refused.status_code, 403, refused.content)

        r = self.client.get("/api/members/auth-users", **headers)
        self.assertEqual(r.status_code, 200, r.content)
        body = r.content.decode()
        self.assertNotIn("Geheime", body)
        self.assertNotIn("Person", body)
        # ...while the option still warns that the account is spoken for.
        options = {o["username"]: o for o in r.json()}
        self.assertTrue(options[stranger_user.username]["taken"])

    def test_registrations_are_empty_for_an_account_without_a_member(self):
        # The list is scoped by the caller's led groups; with no member behind
        # the account there is nothing to scope by, so it must show nothing
        # rather than everything.
        self._registration()
        account = User.objects.create_user("ohne-mitglied-2", password="secret", is_staff=True)
        token = AccessToken.objects.create(
            user=account,
            application=self.application,
            token="tok-none-{}".format(uuid.uuid4().hex[:8]),
            expires=timezone.now() + datetime.timedelta(days=1),
            scope="read write kompass-api",
        )
        r = self.client.get(
            "/api/members/registrations",
            HTTP_AUTHORIZATION="Bearer {}".format(token.token),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json(), [])

    def test_request_echo_needs_a_birth_date(self):
        member = Member.objects.create(
            prename="Ohne", lastname="Geburtstag", gender=DIVERSE, email=settings.TEST_MAIL
        )
        headers = self.as_admin("change_global_member", "view_global_member")

        member.birth_date = None
        member.save()
        no_birthday = self.post("/api/members/{}/request-echo".format(member.pk), {}, **headers)
        self.assertEqual(no_birthday.status_code, 422, no_birthday.content)

    def test_request_password_reset_without_a_linked_account(self):
        member = Member.objects.create(
            prename="Ohne", lastname="Konto", gender=DIVERSE, email=settings.TEST_MAIL
        )
        r = self.post(
            "/api/members/{}/request-password-reset".format(member.pk),
            {},
            **self.as_admin("may_invite_as_user", "view_global_member"),
        )
        self.assertEqual(r.status_code, 422, r.content)

    def test_activity_score_is_computed_when_not_annotated(self):
        # The list route annotates the score; the detail route has to compute it
        # for the single row instead.
        r = self.client.get(
            "/api/members/{}".format(self.member.pk),
            **self.as_admin("view_global_member"),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIn("activity_score", r.json())

    def test_member_out_prefers_an_annotation_over_recomputing(self):
        # `MemberOut` is served by the detail routes, none of which annotate, so
        # it recomputes — but it takes an annotation when one is there. Pinned
        # directly: no route reaches the fast path today, and if one starts
        # annotating, this is the behaviour it will get.
        annotated = SimpleNamespace(_activity_score=7)
        self.assertEqual(MemberOut.resolve_activity_score(annotated), 7)

        # Without one it falls back to a query for this member alone.
        self.assertIsNotNone(MemberOut.resolve_activity_score(self.member))

    def test_activity_score_comes_from_the_annotation_on_the_list(self):
        # The list route annotates the score in one query; the resolver has to
        # use that rather than recomputing per row.
        excursion = self._excursion()
        excursion.jugendleiter.add(self.member)
        r = self.client.get("/api/members/", **self.as_admin("list_global_member"))
        self.assertEqual(r.status_code, 200, r.content)
        row = next(m for m in r.json() if m["id"] == self.member.pk)
        self.assertIsNotNone(row["activity_score"])

    def test_request_password_reset_for_a_member_with_an_account(self):
        account = User.objects.create_user("mit-konto", password="secret")
        member = Member.objects.create(
            prename="Mit",
            lastname="Konto",
            gender=DIVERSE,
            email=INTERNAL_EMAIL,
        )
        member.user = account
        member.save()
        mail.outbox = []
        r = self.post(
            "/api/members/{}/request-password-reset".format(member.pk),
            {},
            **self.as_admin("may_invite_as_user", "view_global_member"),
        )
        self.assertEqual(r.status_code, 204, r.content)
        self.assertEqual(len(mail.outbox), 1)

    def test_a_member_with_no_address_at_all_is_not_mailed(self):
        # `send_mail` addresses only the fields that hold an address; with none
        # set there is no recipient and the mailer must not be handed a None.
        member = Member.objects.create(prename="Ohne", lastname="Adresse", gender=DIVERSE, email="")
        mail.outbox = []
        member.send_mail("Betreff", "Inhalt")
        self.assertEqual(mail.outbox, [])
