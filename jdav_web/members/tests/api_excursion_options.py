"""The selection lists an excursion is described with (Kursstufe, Technik, …).

One table holds all six lists, told apart by ``kind``. The tests cover what
the categories page relies on: entries come back in their list's order, a new
one goes to the end, the order can be rearranged as a whole, and each write is
refused without its permission.
"""

import datetime
import importlib
import uuid

from contrib.testing import API_SCOPE
from django.apps import apps
from django.contrib.contenttypes.models import ContentType
from django.test import TestCase
from django.utils import timezone
from django.utils.translation import gettext as _
from members.models import ActivityCategory
from members.models import ExcursionOption
from members.models import ExcursionTextBlock
from members.models import Freizeit
from members.models import GEMEINSCHAFTS_TOUR
from members.models import NewMemberOnList
from oauth2_provider.models import get_access_token_model
from oauth2_provider.models import get_application_model

from .api_documents import grant
from .api_documents import make_member_user

AccessToken = get_access_token_model()
Application = get_application_model()

URL = "/api/members/excursion-options"
TECHNIQUE = ExcursionOption.TECHNIQUE
FITNESS = ExcursionOption.FITNESS


class ExcursionOptionsApiTestCase(TestCase):
    def setUp(self):
        # The lists start with the DAV's values (migration 0061); these tests
        # build their own.
        ExcursionOption.objects.all().delete()
        self.application = Application.objects.create(
            name="options-client",
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_PASSWORD,
            client_secret="test-secret",
        )
        self.user, _member = make_member_user("optionsadmin")

    def auth(self, *codenames):
        user = grant(self.user, *codenames)
        token = AccessToken.objects.create(
            user=user,
            application=self.application,
            token="tok-{}".format(uuid.uuid4().hex[:12]),
            expires=timezone.now() + datetime.timedelta(days=1),
            scope=API_SCOPE,
        )
        return {"HTTP_AUTHORIZATION": "Bearer {}".format(token.token)}

    def post(self, path, payload, **headers):
        return self.client.post(path, data=payload, content_type="application/json", **headers)

    def patch(self, path, payload, **headers):
        return self.client.patch(path, data=payload, content_type="application/json", **headers)

    def entries(self, kind):
        return list(ExcursionOption.objects.filter(kind=kind).values_list("name", flat=True))

    def test_list_in_order_and_by_kind(self):
        ExcursionOption.objects.create(kind=TECHNIQUE, name="schwer", position=2)
        ExcursionOption.objects.create(kind=TECHNIQUE, name="leicht", position=0)
        ExcursionOption.objects.create(kind=FITNESS, name="gut", position=0)
        headers = self.auth("view_excursionoption")

        everything = self.client.get(URL, **headers)
        self.assertEqual(everything.status_code, 200, everything.content)
        self.assertEqual(len(everything.json()), 3)

        technique = self.client.get(URL, {"kind": TECHNIQUE}, **headers)
        self.assertEqual([o["name"] for o in technique.json()], ["leicht", "schwer"])
        self.assertEqual(technique.json()[0]["active"], True)

    def test_an_entry_reads_as_its_name(self):
        self.assertEqual(str(ExcursionOption(kind=TECHNIQUE, name="leicht")), "leicht")

    def test_list_is_open_to_everyone_signed_in(self):
        # Leaders choose from the lists when they describe an excursion.
        ExcursionOption.objects.create(kind=TECHNIQUE, name="leicht")
        r = self.client.get(URL, **self.auth())
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(len(r.json()), 1)
        self.assertEqual(self.client.get(URL).status_code, 401)

    def test_create_goes_to_the_end_of_its_list(self):
        ExcursionOption.objects.create(kind=TECHNIQUE, name="leicht", position=4)
        ExcursionOption.objects.create(kind=FITNESS, name="gut", position=9)
        headers = self.auth("add_excursionoption")

        r = self.post(URL, {"kind": TECHNIQUE, "name": "  mittel  "}, **headers)
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["name"], "mittel")
        self.assertEqual(r.json()["position"], 5)

        first = self.post(URL, {"kind": ExcursionOption.VENUE, "name": "Halle"}, **headers)
        self.assertEqual(first.json()["position"], 0)

    def test_create_refuses_duplicates_unknown_lists_and_empty_names(self):
        ExcursionOption.objects.create(kind=TECHNIQUE, name="leicht")
        headers = self.auth("add_excursionoption")

        def status(kind, name):
            return self.post(URL, {"kind": kind, "name": name}, **headers).status_code

        self.assertEqual(status(TECHNIQUE, "leicht"), 422)
        self.assertEqual(status("colour", "rot"), 422)
        self.assertEqual(status(TECHNIQUE, "  "), 422)
        # The same name in another list is a different entry.
        self.assertEqual(status(FITNESS, "leicht"), 201)

    def test_create_needs_permission(self):
        headers = self.auth("view_excursionoption")
        r = self.post(URL, {"kind": TECHNIQUE, "name": "leicht"}, **headers)
        self.assertEqual(r.status_code, 403, r.content)
        self.assertFalse(ExcursionOption.objects.exists())

    def test_rename_and_deactivate(self):
        option = ExcursionOption.objects.create(kind=TECHNIQUE, name="leicht")
        headers = self.auth("change_excursionoption")

        r = self.patch(
            "{}/{}".format(URL, option.pk), {"name": "einfach", "active": False}, **headers
        )
        self.assertEqual(r.status_code, 200, r.content)
        option.refresh_from_db()
        self.assertEqual((option.name, option.active, option.kind), ("einfach", False, TECHNIQUE))

    def test_a_venue_keeps_its_postcode_and_place(self):
        headers = self.auth("add_excursionoption", "change_excursionoption")
        r = self.post(
            URL,
            {
                "kind": ExcursionOption.VENUE,
                "name": "Kletterzentrum",
                "place": " Stuttgart ",
                "postcode": "70376",
            },
            **headers,
        )
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual((r.json()["place"], r.json()["postcode"]), ("Stuttgart", "70376"))

        r = self.patch("{}/{}".format(URL, r.json()["id"]), {"place": "Bad Cannstatt"}, **headers)
        self.assertEqual(r.status_code, 200, r.content)
        option = ExcursionOption.objects.get(name="Kletterzentrum")
        self.assertEqual((option.place, option.postcode), ("Bad Cannstatt", "70376"))

    def test_update_needs_permission(self):
        option = ExcursionOption.objects.create(kind=TECHNIQUE, name="leicht")
        headers = self.auth("view_excursionoption")
        r = self.patch("{}/{}".format(URL, option.pk), {"name": "x"}, **headers)
        self.assertEqual(r.status_code, 403, r.content)

    def test_order(self):
        a = ExcursionOption.objects.create(kind=TECHNIQUE, name="a", position=0)
        b = ExcursionOption.objects.create(kind=TECHNIQUE, name="b", position=1)
        c = ExcursionOption.objects.create(kind=TECHNIQUE, name="c", position=2)
        other = ExcursionOption.objects.create(kind=FITNESS, name="z", position=0)
        headers = self.auth("change_excursionoption")

        r = self.post(URL + "/order", {"kind": TECHNIQUE, "ids": [c.pk, a.pk, b.pk]}, **headers)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual([o["name"] for o in r.json()], ["c", "a", "b"])
        self.assertEqual(self.entries(TECHNIQUE), ["c", "a", "b"])
        other.refresh_from_db()
        self.assertEqual(other.position, 0)

    def test_order_refuses_a_stale_list(self):
        a = ExcursionOption.objects.create(kind=TECHNIQUE, name="a", position=0)
        b = ExcursionOption.objects.create(kind=TECHNIQUE, name="b", position=1)
        other = ExcursionOption.objects.create(kind=FITNESS, name="z")
        headers = self.auth("change_excursionoption")

        for ids in ([b.pk], [b.pk, a.pk, a.pk], [b.pk, a.pk, other.pk]):
            r = self.post(URL + "/order", {"kind": TECHNIQUE, "ids": ids}, **headers)
            self.assertEqual(r.status_code, 422, ids)
        self.assertEqual(self.entries(TECHNIQUE), ["a", "b"])

    def test_order_needs_permission(self):
        a = ExcursionOption.objects.create(kind=TECHNIQUE, name="a")
        headers = self.auth("view_excursionoption")
        r = self.post(URL + "/order", {"kind": TECHNIQUE, "ids": [a.pk]}, **headers)
        self.assertEqual(r.status_code, 403, r.content)

    def test_delete(self):
        option = ExcursionOption.objects.create(kind=TECHNIQUE, name="leicht")
        path = "{}/{}".format(URL, option.pk)
        refused = self.client.delete(path, **self.auth("change_excursionoption"))
        self.assertEqual(refused.status_code, 403, refused.content)

        r = self.client.delete(path, **self.auth("delete_excursionoption"))
        self.assertEqual(r.status_code, 204, r.content)
        self.assertFalse(ExcursionOption.objects.exists())


class ExcursionAnnouncementApiTestCase(ExcursionOptionsApiTestCase):
    """The fields that describe an excursion the way the DAV website lists it."""

    URL = "/api/members/excursions"

    def option(self, kind, name="x"):
        return ExcursionOption.objects.create(kind=kind, name=name)

    def test_create_with_the_announcement(self):
        level = self.option(ExcursionOption.COURSE_LEVEL, "Einsteiger")
        season = self.option(ExcursionOption.SEASON, "Sommer")
        headers = self.auth("add_global_freizeit")
        r = self.post(
            self.URL,
            {
                "name": "Kletterkurs",
                "difficulty": 1,
                "tour_type": GEMEINSCHAFTS_TOUR,
                "kind": Freizeit.KIND_COURSE,
                "subtitle": "Vom Toprope zum Vorstieg",
                "with_time": False,
                "course_level_id": level.pk,
                "season_id": season.pk,
                "course_goal": "**Sicher** vorsteigen",
                "max_participants": 8,
                "elevation_gain": 350,
                "public_transport": True,
            },
            **headers,
        )
        self.assertEqual(r.status_code, 201, r.content)
        body = r.json()
        self.assertEqual(body["kind"], "course")
        self.assertEqual(body["course_level_id"], level.pk)
        self.assertEqual(body["season_id"], season.pk)
        self.assertIsNone(body["technique_id"])
        self.assertEqual(body["elevation_gain"], 350)
        self.assertIsNone(body["distance"])
        self.assertEqual(body["with_time"], False)
        self.assertEqual(body["public_transport"], True)
        excursion = Freizeit.objects.get(pk=body["id"])
        self.assertEqual(excursion.course_level, level)
        self.assertEqual(excursion.course_goal, "**Sicher** vorsteigen")
        self.assertEqual(excursion.max_participants, 8)

    def test_an_existing_excursion_has_an_empty_announcement(self):
        excursion = Freizeit.objects.create(name="Alt", difficulty=1, tour_type=GEMEINSCHAFTS_TOUR)
        r = self.client.get(
            "{}/{}".format(self.URL, excursion.pk), **self.auth("view_global_freizeit")
        )
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertEqual((body["kind"], body["subtitle"], body["with_time"]), ("", "", True))
        self.assertIsNone(body["public_transport"])
        self.assertIsNone(body["max_participants"])
        self.assertEqual(body["booking_status"], "")

    def test_ljp_category_is_chosen_per_excursion(self):
        sport = ActivityCategory.objects.create(
            name="Hallenklettern", ljp_category="Klettern", description=""
        )
        excursion = Freizeit.objects.create(name="LJP", difficulty=1, tour_type=GEMEINSCHAFTS_TOUR)
        excursion.activity.add(sport)
        # Without its own, the excursion counts as its sport's.
        self.assertEqual(excursion.get_ljp_activity_category(), "Klettern")
        url = "{}/{}".format(self.URL, excursion.pk)
        headers = self.auth("change_global_freizeit", "view_global_freizeit")
        r = self.patch(url, {"ljp_category": "Theorie"}, **headers)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["ljp_category"], "Theorie")
        excursion.refresh_from_db()
        self.assertEqual(excursion.get_ljp_activity_category(), "Theorie")
        r = self.patch(url, {"ljp_category": "Radfahren"}, **headers)
        self.assertEqual(r.status_code, 422, r.content)

    def test_a_sport_may_be_free_text(self):
        excursion = Freizeit.objects.create(
            name="Slack", difficulty=1, tour_type=GEMEINSCHAFTS_TOUR
        )
        url = "{}/{}".format(self.URL, excursion.pk)
        headers = self.auth("change_global_freizeit", "view_global_freizeit")
        r = self.patch(url, {"activity_ids": [], "sport_text": "Slackline"}, **headers)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["sport_text"], "Slackline")
        excursion.refresh_from_db()
        # Without a category of its own, a free-text sport counts as Sonstiges.
        self.assertEqual(excursion.get_ljp_activity_category(), "Sonstiges")
        excursion.ljp_category = "Theorie"
        self.assertEqual(excursion.get_ljp_activity_category(), "Theorie")

    def test_a_draft_may_leave_the_place_open(self):
        excursion = Freizeit.objects.create(
            name="Entwurf", place="Tirol", difficulty=1, tour_type=GEMEINSCHAFTS_TOUR
        )
        r = self.patch(
            "{}/{}".format(self.URL, excursion.pk),
            {"place": ""},
            **self.auth("change_global_freizeit", "view_global_freizeit"),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["place"], "")

    def test_booking_status_follows_the_participants(self):
        excursion = Freizeit.objects.create(
            name="Voll", difficulty=1, tour_type=GEMEINSCHAFTS_TOUR, max_participants=5
        )
        content_type = ContentType.objects.get_for_model(Freizeit)
        statuses = []
        for i in range(6):
            statuses.append(excursion.booking_status)
            _user, member = make_member_user("teilnehmer{}".format(i))
            NewMemberOnList.objects.create(
                member=member, content_type=content_type, object_id=excursion.pk
            )
        statuses.append(excursion.booking_status)
        # Five places: free up to three taken, few with one left, then full.
        self.assertEqual(statuses, ["free"] * 4 + ["few", "full", "full"])
        # A leader on the list takes no place.
        excursion.jugendleiter.add(member)
        self.assertEqual(excursion.booking_status, "full")
        r = self.client.get(
            "{}/{}".format(self.URL, excursion.pk), **self.auth("view_global_freizeit")
        )
        self.assertEqual(r.json()["booking_status"], "full")

    def test_update_sets_and_clears_the_announcement(self):
        technique = self.option(ExcursionOption.TECHNIQUE, "mittel")
        excursion = Freizeit.objects.create(
            name="Tour", difficulty=1, tour_type=GEMEINSCHAFTS_TOUR, distance=12
        )
        headers = self.auth("change_global_freizeit")
        path = "{}/{}".format(self.URL, excursion.pk)

        r = self.patch(
            path,
            {"kind": "tour", "technique_id": technique.pk, "stage_duration": 4.5},
            **headers,
        )
        self.assertEqual(r.status_code, 200, r.content)
        excursion.refresh_from_db()
        self.assertEqual(excursion.technique, technique)
        self.assertEqual(float(excursion.stage_duration), 4.5)

        r = self.patch(path, {"technique_id": None, "distance": None}, **headers)
        self.assertEqual(r.status_code, 200, r.content)
        excursion.refresh_from_db()
        self.assertIsNone(excursion.technique)
        self.assertIsNone(excursion.distance)
        # Only what was sent changes.
        self.assertEqual(excursion.kind, "tour")

    def test_refuses_an_entry_from_another_list_and_unknown_values(self):
        fitness = self.option(ExcursionOption.FITNESS, "gut")
        excursion = Freizeit.objects.create(name="Tour", difficulty=1, tour_type=GEMEINSCHAFTS_TOUR)
        headers = self.auth("change_global_freizeit")
        path = "{}/{}".format(self.URL, excursion.pk)

        for payload in (
            {"technique_id": fitness.pk},
            {"kind": "party"},
            {"distance": 1.25},
            {"max_participants": -1},
        ):
            r = self.patch(path, payload, **headers)
            self.assertEqual(r.status_code, 422, payload)
        excursion.refresh_from_db()
        self.assertIsNone(excursion.technique)

    def test_an_entry_in_use_cannot_be_deleted(self):
        venue = self.option(ExcursionOption.VENUE, "Halle")
        Freizeit.objects.create(
            name="Tour", difficulty=1, tour_type=GEMEINSCHAFTS_TOUR, venue=venue
        )
        r = self.client.delete(
            "/api/members/excursion-options/{}".format(venue.pk),
            **self.auth("delete_excursionoption"),
        )
        self.assertEqual(r.status_code, 422, r.content)
        # In whatever language the API answers in.
        message = _(
            "Excursions still use this entry. Deactivate it instead, so it is no longer offered."
        )
        self.assertEqual(r.json()["detail"][0], message)
        self.assertTrue(ExcursionOption.objects.filter(pk=venue.pk).exists())


class ExcursionTextBlocksApiTestCase(TestCase):
    """The text blocks for Voraussetzungen, Ausrüstung, Preise, Anreisehinweise."""

    BLOCKS = "/api/members/excursion-text-blocks"
    PRICES = ExcursionTextBlock.PRICES

    setUp = ExcursionOptionsApiTestCase.setUp
    auth = ExcursionOptionsApiTestCase.auth
    post = ExcursionOptionsApiTestCase.post
    patch = ExcursionOptionsApiTestCase.patch

    def block(self, title, **fields):
        fields.setdefault("field", self.PRICES)
        return ExcursionTextBlock.objects.create(title=title, text=title + " text", **fields)

    def test_list_is_open_to_everyone_signed_in(self):
        self.block("Kinder", position=1)
        self.block("Mitglieder", position=0)
        r = self.client.get(self.BLOCKS, **self.auth())
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual([b["title"] for b in r.json()], ["Mitglieder", "Kinder"])
        self.assertEqual(str(ExcursionTextBlock(title="Mitglieder")), "Mitglieder")

    def test_create_goes_to_the_end_of_its_field(self):
        headers = self.auth("add_excursionoption")
        payload = {
            "field": self.PRICES,
            "title": " Mitglieder ",
            "text": " 10 € ",
            "required": True,
        }
        r = self.post(self.BLOCKS, payload, **headers)
        self.assertEqual(r.status_code, 201, r.content)
        body = r.json()
        self.assertEqual((body["title"], body["text"], body["position"]), ("Mitglieder", "10 €", 0))
        self.assertEqual((body["required"], body["active"]), (True, True))
        r = self.post(
            self.BLOCKS, {"field": self.PRICES, "title": "Kinder", "text": "frei"}, **headers
        )
        self.assertEqual(r.json()["position"], 1)
        # The same title twice in one field, an unknown field and an empty text are refused.
        for refused in (
            {"field": self.PRICES, "title": "Kinder", "text": "x"},
            {"field": "colour", "title": "Rot", "text": "x"},
            {"field": self.PRICES, "title": "Leer", "text": "  "},
        ):
            self.assertEqual(self.post(self.BLOCKS, refused, **headers).status_code, 422)

    def test_change_order_and_delete(self):
        first = self.block("Mitglieder", position=0)
        second = self.block("Kinder", position=1)
        headers = self.auth("change_excursionoption", "delete_excursionoption")

        r = self.patch(
            "{}/{}".format(self.BLOCKS, first.pk),
            {"title": " Mitgliedspreise ", "text": "12 € ", "active": False},
            **headers,
        )
        self.assertEqual(r.status_code, 200, r.content)
        first.refresh_from_db()
        self.assertEqual(
            (first.title, first.text, first.active), ("Mitgliedspreise", "12 €", False)
        )
        r = self.patch("{}/{}".format(self.BLOCKS, first.pk), {"required": True}, **headers)
        self.assertTrue(r.json()["required"])

        order = "{}/order".format(self.BLOCKS)
        r = self.post(order, {"field": self.PRICES, "ids": [second.pk, first.pk]}, **headers)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual([b["title"] for b in r.json()], ["Kinder", "Mitgliedspreise"])
        r = self.post(order, {"field": self.PRICES, "ids": [second.pk]}, **headers)
        self.assertEqual(r.status_code, 422, r.content)

        r = self.client.delete("{}/{}".format(self.BLOCKS, first.pk), **headers)
        self.assertEqual(r.status_code, 204, r.content)
        self.assertFalse(ExcursionTextBlock.objects.filter(pk=first.pk).exists())

    def test_changes_need_the_list_permissions(self):
        block = self.block("Mitglieder")
        headers = self.auth("view_excursionoption")
        url = "{}/{}".format(self.BLOCKS, block.pk)
        payload = {"field": self.PRICES, "title": "Neu", "text": "x"}
        self.assertEqual(self.post(self.BLOCKS, payload, **headers).status_code, 403)
        self.assertEqual(self.patch(url, {"title": "x"}, **headers).status_code, 403)
        order = {"field": self.PRICES, "ids": [block.pk]}
        self.assertEqual(self.post(self.BLOCKS + "/order", order, **headers).status_code, 403)
        self.assertEqual(self.client.delete(url, **headers).status_code, 403)


class DavValuesTestCase(TestCase):
    """Migration 0061 fills the lists with what the DAV website offers."""

    migration = importlib.import_module("members.migrations.0061_excursion_dav_values")

    def names(self, kind):
        return list(ExcursionOption.objects.filter(kind=kind).values_list("name", flat=True))

    def test_the_lists_start_with_the_dav_values(self):
        self.assertEqual(
            self.names(ExcursionOption.SEASON), ["Sommer", "Winter", "Ganzjährig", "Indoor"]
        )
        self.assertEqual(self.names(ExcursionOption.TECHNIQUE)[0], "leicht")
        self.assertIn("Wochenendevent", self.names(ExcursionOption.EVENT_TYPE))

    def test_adds_only_what_a_list_does_not_have_yet(self):
        ExcursionOption.objects.all().delete()
        ExcursionOption.objects.create(kind=ExcursionOption.SEASON, name="Winter", position=0)
        self.migration.add_dav_values(apps, None)
        self.assertEqual(
            self.names(ExcursionOption.SEASON), ["Winter", "Sommer", "Ganzjährig", "Indoor"]
        )


class DavSportsTestCase(TestCase):
    """Migration 0061 also adds the DAV website's sports as activity categories."""

    migration = importlib.import_module("members.migrations.0061_excursion_dav_values")

    def test_the_sports_come_with_their_ljp_category(self):
        skitour = ActivityCategory.objects.get(name="Skitour")
        self.assertEqual(skitour.ljp_category, "Skibergsteigen")
        self.assertEqual(ActivityCategory.objects.get(name="Bouldern").ljp_category, "Klettern")
        self.assertEqual(ActivityCategory.objects.count(), 15)

    def test_keeps_the_categories_a_section_has(self):
        ActivityCategory.objects.all().delete()
        ActivityCategory.objects.create(
            name="Klettern", ljp_category="Theorie", description="eigen"
        )
        self.migration.add_dav_sports(apps, None)
        self.assertEqual(ActivityCategory.objects.filter(name="Klettern").count(), 1)
        self.assertEqual(ActivityCategory.objects.get(name="Klettern").description, "eigen")
        self.assertEqual(ActivityCategory.objects.count(), 15)
