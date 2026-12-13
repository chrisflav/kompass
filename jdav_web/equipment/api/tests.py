"""End-to-end tests for the material REST API, through real OAuth2 bearer tokens."""

import datetime
from datetime import timedelta
from functools import partial
from unittest.mock import patch

from contrib.testing import ApiTestMixin
from contrib.testing import grant_permissions
from contrib.testing import html_upload
from contrib.testing import pdf_upload
from contrib.testing import png_upload
from django.conf import settings
from django.contrib.auth.models import User
from django.core import mail
from django.db import connection
from django.http import HttpResponse
from django.template.loader import render_to_string
from django.test import TestCase
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from django.utils import translation
from equipment import services
from equipment.models import CustodyEvent
from equipment.models import Deficit
from equipment.models import Inspection
from equipment.models import Loan
from equipment.models import Part
from equipment.models import ProductType
from equipment.models import SetEntry
from equipment.models import Size
from equipment.models import Tag
from equipment.services import Line
from equipment.testing import is_open
from equipment.testing import MaterialFixture
from members.models import Group

BASE = "/api/material"


def site_text(message, **values):
    """``message`` as the API says it: in the site's language, which /api/ is pinned to."""
    with translation.override(settings.LANGUAGE_CODE):
        return translation.gettext(message) % values if values else translation.gettext(message)


def today():
    """Today, read when the test runs: a date taken at import goes stale for a run past midnight."""
    return timezone.localdate()


def day(n):
    return today() + timedelta(days=n)


def days(n):
    return day(n).isoformat()


grant = partial(grant_permissions, app_label="equipment")


class ApiMixin(ApiTestMixin, MaterialFixture):
    """The fixture, with users and bearer tokens to call the API as each member."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.tag = Tag.objects.create(name="Hochtour")
        cls.crampon_type.tags.add(cls.tag)
        cls.users = {}
        for member in (cls.alice, cls.bob, cls.carol):
            user = User.objects.create(username=member.prename.lower(), is_staff=True)
            member.user = user
            member.save()
            cls.users[member.prename.lower()] = user
        cls.inventory = cls.make_member("Ida")
        cls.inventory.user = grant(
            User.objects.create(username="ida", is_staff=True), "manage_inventory"
        )
        cls.inventory.save()
        cls.desk = cls.make_member("Dirk")
        cls.desk.user = grant(User.objects.create(username="dirk", is_staff=True), "manage_lending")
        cls.desk.save()
        cls.users["ida"] = cls.inventory.user
        cls.users["dirk"] = cls.desk.user
        cls.users["nomember"] = User.objects.create(username="nomember", is_staff=True)

    def auth(self, name):
        return super().auth(self.users[name])

    def get(self, name, path, **params):
        return self.client.get(BASE + path, params, **self.auth(name))

    def post(self, name, path, data=None):
        return self.client.post(
            BASE + path, data=data or {}, content_type="application/json", **self.auth(name)
        )

    def upload(self, name, path, data):
        return self.client.post(BASE + path, data=data, **self.auth(name))

    def patch(self, name, path, data):
        return self.client.patch(
            BASE + path, data=data, content_type="application/json", **self.auth(name)
        )

    def put(self, name, path, data):
        return self.client.put(
            BASE + path, data=data, content_type="application/json", **self.auth(name)
        )

    def delete(self, name, path):
        return self.client.delete(BASE + path, **self.auth(name))

    def image(self, name="a.png", content_type="image/png"):
        return png_upload(name, content_type)


class MaterialApiTestCase(ApiMixin, TestCase):
    # --- access ----------------------------------------------------------

    def test_requires_a_member(self):
        self.assertEqual(self.client.get(BASE + "/types").status_code, 401)
        self.assertEqual(self.get("nomember", "/types").status_code, 403)

    # --- tags and locations ----------------------------------------------

    def test_tags(self):
        r = self.get("alice", "/categories")
        self.assertEqual(
            r.json(),
            [
                {
                    "id": self.tag.pk,
                    "name": "Hochtour",
                    "product_types": [{"id": self.crampon_type.pk, "name": "Steigeisen"}],
                }
            ],
        )
        r = self.get("alice", "/categories/{}".format(self.tag.pk))
        self.assertEqual(
            r.json()["product_types"], [{"id": self.crampon_type.pk, "name": "Steigeisen"}]
        )
        self.assertEqual(self.post("alice", "/categories", {"name": "Höhle"}).status_code, 403)
        r = self.post("ida", "/categories", {"name": "Höhle"})
        self.assertEqual(r.status_code, 200)
        tag_id = r.json()["id"]
        r = self.put("ida", "/categories/{}".format(tag_id), {"name": "Höhlen"})
        self.assertEqual(r.json()["name"], "Höhlen")
        self.assertEqual(self.delete("ida", "/categories/{}".format(tag_id)).status_code, 200)
        self.assertFalse(Tag.objects.filter(pk=tag_id).exists())

    def test_untag_a_type(self):
        """The tags overview takes a tag off a type (taxis #694)."""
        path = "/categories/{}/types/{}".format(self.tag.pk, self.crampon_type.pk)
        self.assertEqual(self.delete("alice", path).status_code, 403)
        self.assertEqual(self.delete("dirk", path).status_code, 403)
        r = self.delete("ida", path)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["product_types"], [])
        self.assertFalse(self.crampon_type.tags.exists())
        self.assertTrue(Tag.objects.filter(pk=self.tag.pk).exists())
        r = self.delete("ida", "/categories/{}/types/0".format(self.tag.pk))
        self.assertEqual(r.status_code, 404)

    def test_locations(self):
        r = self.get("alice", "/locations")
        self.assertEqual([loc["name"] for loc in r.json()], ["Griffwerk"])
        r = self.post("ida", "/locations", {"name": "Hessigheim"})
        location_id = r.json()["id"]
        r = self.put(
            "ida", "/locations/{}".format(location_id), {"name": "Hessigheim", "address": "Fels"}
        )
        self.assertEqual(r.json()["address"], "Fels")
        self.assertEqual(self.delete("ida", "/locations/{}".format(location_id)).status_code, 200)
        self.assertEqual(self.post("alice", "/locations", {"name": "X"}).status_code, 403)

    def test_recipients_are_all_members(self):
        names = [m["name"] for m in self.get("alice", "/recipients").json()]
        self.assertIn(self.carol.name, names)
        self.assertIn(self.bob.name, names)

    # --- catalogue -------------------------------------------------------

    def test_catalogue(self):
        services.reserve(self.carol, today(), today(), [Line(self.crampon_type, 1)])
        r = self.get("alice", "/types")
        cards = {c["name"]: c for c in r.json()}
        self.assertEqual(cards["Steigeisen"]["available"], 1)
        self.assertEqual(cards["Steigeisen"]["available_direct"], 0)
        self.assertEqual(
            cards["Steigeisen"]["groups"],
            [{"id": self.hochtour.pk, "name": "Hochtour", "available": 1, "needs_approval": True}],
        )
        self.assertEqual(cards["Bandschlinge 120 cm"]["groups"][0]["id"], None)
        r = self.get("alice", "/types", start=days(1), end=days(2))
        self.assertEqual({c["name"]: c for c in r.json()}["Steigeisen"]["available"], 2)
        self.assertEqual(
            [c["name"] for c in self.get("alice", "/types", q="hochtour").json()], ["Steigeisen"]
        )
        self.assertEqual(
            [c["name"] for c in self.get("alice", "/types", tag=self.tag.pk).json()], ["Steigeisen"]
        )
        r = self.get("alice", "/types", group=self.jugend.pk)
        self.assertEqual([c["name"] for c in r.json()], ["Gurt"])

    def test_catalogue_hides_types_without_active_pieces_from_members(self):
        ProductType.objects.create(name="Leer")
        retired_type = ProductType.objects.create(name="Ausgesondert")
        self.make_part(retired_type, status=Part.RETIRED)
        due_type = ProductType.objects.create(name="Prüfung fällig")
        self.make_part(due_type, status=Part.INSPECTION_DUE)
        built_in_type = ProductType.objects.create(name="Karabiner")
        self.make_part(built_in_type, parent=self.slings[0])
        hidden = {"Leer", "Ausgesondert", "Prüfung fällig", "Karabiner"}
        names = {c["name"] for c in self.get("alice", "/types").json()}
        self.assertEqual(names & hidden, set())
        self.assertIn("Gurt", names)
        # The material team still sees them all, to look after them; a type
        # whose pieces are all retired is marked so.
        for manager in ("ida", "dirk"):
            cards = {c["name"]: c for c in self.get(manager, "/types").json()}
            self.assertLessEqual(hidden, set(cards))
            self.assertTrue(cards["Ausgesondert"]["retired"])
            self.assertFalse(cards["Leer"]["retired"])
            self.assertFalse(cards["Gurt"]["retired"])
        retired_detail = self.get("ida", "/types/{}".format(retired_type.pk)).json()
        self.assertTrue(retired_detail["retired"])
        self.assertFalse(self.get("ida", "/types/{}".format(due_type.pk)).json()["retired"])
        # A type whose last active piece is retired leaves the catalogue.
        self.harness.status = Part.RETIRED
        self.harness.save()
        self.assertNotIn("Gurt", {c["name"] for c in self.get("alice", "/types").json()})

    def test_catalogue_counts_what_one_keeps_only_for_oneself(self):
        # Bob holds a sling (the fixture). His own catalogue does not offer it,
        # the stock and set pages (no ``mine``) count it as free.
        def free(**params):
            cards = self.get("bob", "/types", **params).json()
            return {c["name"]: c for c in cards}["Bandschlinge 120 cm"]["available"]

        self.assertEqual(free(mine=True), 3)
        self.assertEqual(free(), 4)
        path = "/types/{}".format(self.sling_type.pk)
        self.assertEqual(self.get("bob", path, mine=True).json()["available"], 3)
        self.assertEqual(self.get("bob", path).json()["available"], 4)

    def test_groups_with_material(self):
        # Material the catalogue would not lend does not count.
        Group.objects.create(name="Ohne Material")
        retired = Group.objects.create(name="Ausgesondert")
        self.make_part(self.sling_type, group=retired, status=Part.RETIRED)
        built_in = Group.objects.create(name="Verbaut")
        self.make_part(self.sling_type, group=built_in, parent=self.slings[0])
        # A plain member sees every owner group, not only the ones they lead.
        r = self.get("alice", "/groups")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(
            r.json(),
            [
                {"id": self.hochtour.pk, "name": "Hochtour"},
                {"id": self.jugend.pk, "name": "Jugend"},
            ],
        )
        self.assertEqual(self.get("nomember", "/groups").status_code, 403)

    def test_type_detail(self):
        services.reserve(self.carol, day(1), day(2), [Line(self.crampon_type, 1)])
        r = self.get("alice", "/types/{}".format(self.crampon_type.pk))
        data = r.json()
        self.assertIsNone(data["parts"])
        self.assertEqual(data["calendar"][0]["count"], 1)
        self.assertEqual(data["calendar"][0]["borrower"]["name"], "Carol Test")
        r = self.get("ida", "/types/{}".format(self.crampon_type.pk), start=days(1))
        self.assertEqual(len(r.json()["parts"]), 2)
        self.assertEqual(r.json()["available"], 1)

    def test_type_editing(self):
        r = self.post(
            "ida", "/types", {"name": "Pickel", "tags": [self.tag.pk], "daily_rate": "2.50"}
        )
        self.assertEqual(r.status_code, 200)
        type_id = r.json()["id"]
        self.assertEqual(r.json()["tags"], [{"id": self.tag.pk, "name": "Hochtour"}])
        r = self.patch("ida", "/types/{}".format(type_id), {"manufacturer": "Grivel", "tags": []})
        self.assertEqual((r.json()["manufacturer"], r.json()["tags"]), ("Grivel", []))
        r = self.upload("ida", "/types/{}/photo".format(type_id), {"photo": self.image()})
        self.assertTrue(r.json()["photo"])
        pdf = pdf_upload("m.pdf")
        r = self.upload("ida", "/types/{}/manual".format(type_id), {"manual": pdf})
        self.assertTrue(r.json()["manual"])
        r = self.upload("ida", "/types/{}/manual".format(type_id), {"manual": self.image()})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(self.delete("ida", "/types/{}".format(type_id)).status_code, 200)
        r = self.delete("ida", "/types/{}".format(self.sling_type.pk))
        self.assertEqual(r.status_code, 403)
        self.assertTrue(r.json()["displayable"])
        self.assertEqual(self.post("alice", "/types", {"name": "X"}).status_code, 403)

    def test_a_type_with_only_retired_pieces_is_deleted_with_them(self):
        # The knife from the feedback: its last piece was retired, which hid it
        # from the type page, yet it still held the type back from deletion.
        knife_type = ProductType.objects.create(name="Messer")
        retired = self.make_part(knife_type, location=self.cupboard)
        services.inspect(retired, Inspection.RETIRED, by=self.inventory, comment="Klinge stumpf")
        active = self.make_part(knife_type, location=self.cupboard)
        path = "/types/{}".format(knife_type.pk)

        # The material team sees the retired piece apart from the stock.
        data = self.get("ida", path).json()
        self.assertEqual([p["id"] for p in data["parts"]], [active.pk])
        self.assertEqual([p["id"] for p in data["retired_parts"]], [retired.pk])
        self.assertIsNone(self.get("alice", path).json()["retired_parts"])

        # A piece still in the stock holds the type back...
        r = self.delete("ida", path)
        self.assertEqual(r.status_code, 403)
        self.assertTrue(Part.objects.filter(pk=retired.pk).exists())
        # ...a retired one does not, and goes with it, its record included.
        services.delete_part(active)
        self.assertEqual(self.delete("ida", path).status_code, 200)
        self.assertFalse(ProductType.objects.filter(pk=knife_type.pk).exists())
        self.assertFalse(Part.objects.filter(pk=retired.pk).exists())
        self.assertFalse(Inspection.objects.filter(part_id=retired.pk).exists())

    def test_a_retired_piece_out_on_loan_holds_its_type_back(self):
        # Retiring does not wait for the loan to end; the piece has to come back
        # first, and the refusal says which one and who has it.
        knife_type = ProductType.objects.create(name="Messer")
        knife = self.make_part(knife_type, location=self.cupboard, home_location=self.cupboard)
        services.lend(self.alice, [knife], self.alice, due=day(3))
        services.inspect(knife, Inspection.RETIRED, by=self.inventory)
        r = self.delete("ida", "/types/{}".format(knife_type.pk))
        self.assertEqual(r.status_code, 422)
        self.assertIn("#{} (Alice Test)".format(knife.pk), r.json()["detail"][0])
        self.assertTrue(Part.objects.filter(pk=knife.pk).exists())

    def test_deleting_a_type_rolls_back_when_a_size_is_reserved(self):
        self.setUpSizes()
        retired = self.make_part(self.friends_type, location=self.cupboard)
        services.inspect(retired, Inspection.RETIRED, by=self.inventory)
        services.reserve(self.bob, day(1), day(1), [Line(size=self.size2, quantity=2)])
        r = self.delete("ida", "/types/{}".format(self.friends_type.pk))
        self.assertEqual(r.status_code, 422)
        # The retired piece deleted before the size refused is back.
        self.assertTrue(Part.objects.filter(pk=retired.pk).exists())

    def test_a_type_of_retired_assemblies_is_deleted_without_their_other_parts(self):
        set_type = ProductType.objects.create(name="Expressset")
        other_type = ProductType.objects.create(name="Karabiner")
        assembly = self.make_part(set_type, location=self.cupboard)
        component = self.make_part(set_type, location=self.cupboard)
        foreign = self.make_part(other_type, location=self.cupboard)
        services.assemble(component, assembly, self.inventory)
        services.assemble(foreign, assembly, self.inventory)
        for piece in (component, assembly):
            piece.refresh_from_db()
            services.inspect(piece, Inspection.RETIRED, by=self.inventory)
        self.assertEqual(self.delete("ida", "/types/{}".format(set_type.pk)).status_code, 200)
        self.assertFalse(Part.objects.filter(product_type=set_type).exists())
        # A component of another type stays, now on its own.
        foreign.refresh_from_db()
        self.assertIsNone(foreign.parent_id)

    def test_upload_limits(self):
        path = "/types/{}/photo".format(self.sling_type.pk)
        # An HTML page sent as a PNG is no photo.
        r = self.upload("ida", path, {"photo": html_upload("a.png")})
        self.assertEqual(r.status_code, 422)
        with patch("equipment.api.router.MAX_PHOTO_SIZE", 5):
            self.assertEqual(self.upload("ida", path, {"photo": self.image()}).status_code, 422)
        with patch("equipment.api.router.MAX_MANUAL_SIZE", 2):
            pdf = pdf_upload("m.pdf")
            r = self.upload("ida", "/types/{}/manual".format(self.sling_type.pk), {"manual": pdf})
            self.assertEqual(r.status_code, 422)

    def test_catalogue_search_finds_types_by_their_pieces(self):
        # Feedback #33: an ID printed on a piece finds its type, in any case.
        self.assertEqual([c["name"] for c in self.get("alice", "/types", q="g1").json()], ["Gurt"])
        self.slings[0].serial_number = "SN-4711"
        self.slings[0].save()
        self.slings[1].serial_number = "SN-4712"
        self.slings[1].save()
        r = self.get("alice", "/types", q="sn-47")
        self.assertEqual([c["name"] for c in r.json()], ["Bandschlinge 120 cm"])
        self.assertEqual(self.get("alice", "/types", q="X99").json(), [])
        # A retired piece no longer brings up its type.
        self.harness.status = Part.RETIRED
        self.harness.save()
        self.assertEqual(self.get("alice", "/types", q="g1").json(), [])

    def test_catalogue_search_finds_types_by_description_and_article_number(self):
        # taxis #685: what people call a piece may only be in its description.
        self.sling_type.description = "Eisschraube mit Abalakov-Fädler"
        self.sling_type.article_number = "PZ-0815"
        self.sling_type.save()
        for q in ("abalakov", "pz-08"):
            r = self.get("alice", "/types", q=q)
            self.assertEqual([c["name"] for c in r.json()], ["Bandschlinge 120 cm"])

    def test_catalogue_search_finds_the_type_of_a_piece_not_its_sets(self):
        self.setUpSet()
        r = self.get("alice", "/types", q="c05-1")
        self.assertEqual([c["name"] for c in r.json()], ["CAM 0.5"])

    def test_match_parts(self):
        r = self.get("alice", "/parts/match", code=" g1 ")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(
            [(p["id"], p["psa_id"], p["product_type"]["name"]) for p in r.json()],
            [(self.harness.pk, "G1", "Petzl Gurt")],
        )
        self.assertEqual((r.json()[0]["exact"], r.json()[0]["matched"]), (True, None))
        # A serial number, or the middle of an ID, does not match.
        self.harness.serial_number = "B77"
        self.harness.save()
        self.assertEqual(self.get("alice", "/parts/match", code="b77").json(), [])
        self.assertEqual(self.get("alice", "/parts/match", code="1").json(), [])
        self.assertEqual(self.get("alice", "/parts/match", code=" ").json(), [])
        self.assertEqual(self.get("nomember", "/parts/match", code="G1").status_code, 403)
        # A retired piece is not offered, nor one built into a retired piece, for anyone.
        k1 = self.make_part(self.harness_type, psa_id="K1", parent=self.slings[0])
        self.slings[0].status = Part.RETIRED
        self.slings[0].save()
        self.harness.status = Part.RETIRED
        self.harness.save()
        for name in ("alice", "ida"):
            self.assertEqual(self.get(name, "/parts/match", code="G1").json(), [])
            self.assertEqual(self.get(name, "/parts/match", code="K1").json(), [])
        # A retired piece built into an assembly in use does not bring up the assembly.
        k1.parent = self.slings[1]
        k1.status = Part.RETIRED
        k1.save()
        self.assertEqual(self.get("alice", "/parts/match", code="K1").json(), [])

    def test_match_parts_by_the_start_of_an_id(self):
        # "K10" may be K10 or an ID still being typed: K10 first, then the longer ones.
        k10x = self.make_part(self.harness_type, psa_id="K10x")
        k10 = self.make_part(self.harness_type, psa_id="K10")
        k100 = self.make_part(self.harness_type, psa_id="K100")
        r = self.get("alice", "/parts/match", code="k10")
        self.assertEqual(
            [(p["id"], p["exact"]) for p in r.json()],
            [(k10.pk, True), (k100.pk, False), (k10x.pk, False)],
        )
        # A piece built into another is offered as the assembly, which is what is lent.
        k100.parent = self.harness
        k100.save()
        r = self.get("alice", "/parts/match", code="K100")
        self.assertEqual(
            [(p["id"], p["matched"], p["exact"]) for p in r.json()],
            [(self.harness.pk, "K100", True)],
        )
        # The assembly comes once, by its best match.
        k10x.parent = self.harness
        k10x.save()
        r = self.get("alice", "/parts/match", code="K10")
        self.assertEqual(
            [(p["id"], p["matched"]) for p in r.json()],
            [(k10.pk, None), (self.harness.pk, "K100")],
        )

    def test_match_parts_ignores_padding_zeros(self):
        # IDs are written B01 on the material and typed B1.
        b01 = self.make_part(self.harness_type, psa_id="B01")
        b10 = self.make_part(self.harness_type, psa_id="B10")
        b2 = self.make_part(self.harness_type, psa_id="B2")

        def match(code):
            r = self.get("alice", "/parts/match", code=code)
            return [(p["id"], p["exact"]) for p in r.json()]

        self.assertEqual(match("b1"), [(b01.pk, True), (b10.pk, False)])
        # Typed as written, on the way to B01.
        self.assertEqual(match("B0"), [(b01.pk, False)])
        self.assertEqual(match("B01"), [(b01.pk, True)])
        self.assertEqual(match("B02"), [(b2.pk, True)])
        # A zero that is the number, or part of it, counts.
        self.assertEqual(match("B10"), [(b10.pk, True)])
        # Should B1 exist too, the ID as typed is the one direct hit.
        b1 = self.make_part(self.harness_type, psa_id="B1")
        self.assertEqual(match("B1")[:2], [(b1.pk, True), (b01.pk, False)])
        self.assertEqual(match("B01")[:2], [(b01.pk, True), (b1.pk, False)])

    def test_lookup_ignores_padding_zeros(self):
        b01 = self.make_part(self.harness_type, psa_id="B01")
        r = self.get("alice", "/parts/lookup", code="b1")
        self.assertEqual(r.json()["id"], b01.pk)
        # Two IDs that differ only by padding: "B1" is then not one piece.
        self.make_part(self.harness_type, psa_id="B001")
        self.assertEqual(self.get("alice", "/parts/lookup", code="b1").status_code, 422)
        self.assertEqual(self.get("alice", "/parts/lookup", code="B01").json()["id"], b01.pk)

    # --- pieces ----------------------------------------------------------

    def test_part_list_is_for_the_material_team(self):
        self.assertEqual(self.get("alice", "/parts").status_code, 403)
        services.lend(self.alice, [self.slings[0]], self.alice, due=today())
        r = self.get("dirk", "/parts", product_type=self.sling_type.pk)
        rows = {row["id"]: row for row in r.json()}
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[self.slings[0].pk]["lent_until"], today().isoformat())
        self.assertEqual(len(self.get("ida", "/parts", q="G1").json()), 1)
        self.slings[1].status = Part.RETIRED
        self.slings[1].save()
        self.assertEqual(len(self.get("ida", "/parts", product_type=self.sling_type.pk).json()), 3)
        self.assertEqual(len(self.get("ida", "/parts", status="retired").json()), 1)
        # Only what is not built into another piece.
        self.slings[2].parent = self.slings[3]
        self.slings[2].save()
        r = self.get("ida", "/parts", product_type=self.sling_type.pk, top_level=True)
        self.assertEqual({row["id"] for row in r.json()}, {self.slings[0].pk, self.slings[3].pk})

    def test_lookup(self):
        self.slings[1].serial_number = "B77"
        self.slings[1].parent = self.slings[0]
        self.slings[1].save()
        r = self.get("alice", "/parts/lookup", code=" g1 ")
        self.assertEqual(r.json()["id"], self.harness.pk)
        self.assertIsNone(r.json()["custody"])
        self.assertIsNone(r.json()["history"])
        r = self.get("alice", "/parts/lookup", code="b77")
        self.assertEqual(r.json()["id"], self.slings[0].pk)
        self.assertEqual(r.json()["components"][0]["label"], "B77")
        r = self.get("alice", "/parts/lookup", code="#{}".format(self.slings[2].pk))
        self.assertEqual(r.json()["holder"]["name"], "Bob Test")
        self.assertEqual(self.get("alice", "/parts/lookup", code="nope").status_code, 422)

    def test_part_detail(self):
        services.reserve(self.alice, day(1), day(2), [Line(part=self.harness)])
        services.inspect(self.harness, Inspection.OK, self.inventory)
        services.transfer([self.harness], self.inventory, member=self.bob)
        CustodyEvent.objects.create(part=self.harness, kind=CustodyEvent.TRANSFER)
        r = self.get("ida", "/parts/{}".format(self.harness.pk))
        data = r.json()
        self.assertEqual(data["custody"][0]["to_name"], None)
        self.assertEqual(
            (data["custody"][1]["from_name"], data["custody"][1]["to_name"]),
            ("Griffwerk", "Bob Test"),
        )
        self.assertEqual(data["reservations"][0]["borrower"]["name"], "Alice Test")
        self.assertEqual(data["inspections"][0]["result"], "ok")
        self.assertEqual(data["inspections"][0]["inspector"]["name"], "Ida Test")
        self.assertEqual(data["next_inspection"], (today() + timedelta(days=365)).isoformat())
        self.assertEqual(
            data["history"], {"loans": 0, "reservations": 0, "inspections": 1, "handovers": 1}
        )
        self.slings[2].parent = self.slings[0]
        self.slings[2].save()
        r = self.get("ida", "/parts/{}".format(self.slings[2].pk))
        self.assertEqual(r.json()["parent"]["id"], self.slings[0].pk)

    def test_delete_part(self):
        services.lend(self.alice, [self.harness], self.inventory, due=today())
        services.inspect(self.harness, Inspection.OK, self.inventory)
        path = "/parts/{}".format(self.harness.pk)
        self.assertEqual(self.delete("alice", path).status_code, 403)
        self.assertEqual(self.delete("dirk", path).status_code, 403)
        self.assertEqual(self.delete("ida", path).status_code, 422)
        services.return_parts([self.harness], self.inventory, location=self.cupboard)
        self.assertEqual(self.delete("ida", path).status_code, 200)
        self.assertFalse(Part.objects.filter(pk=self.harness.pk).exists())
        self.assertEqual(self.delete("ida", path).status_code, 404)

    def test_create_parts(self):
        r = self.post(
            "ida",
            "/parts",
            {"product_type": self.sling_type.pk, "count": 3, "home_location": self.cupboard.pk},
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()), 3)
        self.assertEqual(r.json()[0]["location"]["name"], "Griffwerk")
        r = self.post(
            "ida",
            "/parts",
            {
                "product_type": self.harness_type.pk,
                "psa_id": "G2",
                "manufactured_on": "2025-01-01",
                "group": self.jugend.pk,
                "parent": self.slings[0].pk,
            },
        )
        self.assertEqual(r.json()[0]["group"]["name"], "Jugend")
        self.assertEqual(Part.objects.get(psa_id="G2").parent, self.slings[0])
        r = self.post("ida", "/parts", {"product_type": self.harness_type.pk})
        self.assertEqual(r.status_code, 422)
        r = self.post("ida", "/parts", {"product_type": self.sling_type.pk, "count": 0})
        self.assertEqual(r.status_code, 422)
        r = self.post(
            "ida", "/parts", {"product_type": self.sling_type.pk, "count": 2, "serial_number": "S"}
        )
        self.assertEqual(r.status_code, 422)
        r = self.post("alice", "/parts", {"product_type": self.sling_type.pk})
        self.assertEqual(r.status_code, 403)

    def test_update_part(self):
        path = "/parts/{}".format(self.slings[0].pk)
        r = self.patch("ida", path, {"note": "neu", "psa_id": "", "home_location": None})
        self.assertEqual(
            (r.json()["note"], r.json()["psa_id"], r.json()["home_location"]), ("neu", None, None)
        )
        r = self.patch("ida", path, {"parent": self.slings[1].pk})
        self.assertEqual(r.json()["parent"]["id"], self.slings[1].pk)
        r = self.patch("ida", path, {"parent": None})
        self.assertIsNone(r.json()["parent"])
        r = self.upload("ida", path + "/photo", {"photo": self.image()})
        self.assertTrue(r.json()["photo"])
        r = self.patch("ida", "/parts/{}".format(self.harness.pk), {"psa_id": ""})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(self.patch("alice", path, {"note": "x"}).status_code, 403)

    def test_only_psa_and_damaged_pieces_are_inspected(self):
        # taxis #689: other material has no inspections, unless it came back damaged.
        path = "/parts/{}/inspections".format(self.slings[0].pk)
        self.assertEqual(self.upload("ida", path, {"result": "ok"}).status_code, 422)
        self.assertFalse(self.get("ida", "/parts/{}".format(self.slings[0].pk)).json()["is_psa"])
        self.assertTrue(self.get("ida", "/parts/{}".format(self.harness.pk)).json()["is_psa"])
        services.return_parts([self.slings[0]], self.inventory, flagged=[self.slings[0]])
        self.assertEqual(self.upload("ida", path, {"result": "ok"}).status_code, 200)
        self.slings[0].refresh_from_db()
        self.assertEqual(self.slings[0].status, Part.ACTIVE)

    def test_only_psa_types_have_an_inspection_interval(self):
        r = self.post("ida", "/types", {"name": "Helm", "inspection_interval_days": 100})
        self.assertIsNone(r.json()["inspection_interval_days"])
        path = "/types/{}".format(r.json()["id"])
        r = self.patch("ida", path, {"is_psa": True})
        # Turned PSA without an interval: it needs one.
        self.assertEqual(r.status_code, 422)
        r = self.patch("ida", path, {"is_psa": True, "inspection_interval_days": 180})
        self.assertEqual(r.json()["inspection_interval_days"], 180)
        r = self.post("ida", "/types", {"name": "Seil", "is_psa": True})
        self.assertEqual(r.json()["inspection_interval_days"], 365)
        r = self.get("ida", "/types/{}".format(self.sling_type.pk))
        self.assertIsNone(r.json()["inspection_interval_days"])

    def test_inspections(self):
        path = "/parts/{}/inspections".format(self.harness.pk)
        r = self.upload("ida", path, {"result": "ok", "date": "2026-01-02", "photo": self.image()})
        self.assertEqual(r.json()["date"], "2026-01-02")
        self.assertTrue(r.json()["photo"])
        r = self.upload("ida", path, {"result": "retired", "comment": "Sturz"})
        self.assertEqual(r.json()["result"], "retired")
        self.assertEqual(self.upload("ida", path, {"result": "ok"}).status_code, 422)
        self.assertEqual(self.upload("alice", path, {"result": "ok"}).status_code, 403)

    def test_psa_register(self):
        self.assertEqual(self.get("alice", "/psa").status_code, 403)
        undated = self.make_part(self.harness_type)
        rows = self.get("ida", "/psa").json()
        self.assertEqual([r["id"] for r in rows], [self.harness.pk, undated.pk])
        self.assertTrue(rows[1]["incomplete"])
        self.assertLess(rows[0]["days_left"], 0)
        services.inspect(self.harness, Inspection.RETIRED, self.inventory)
        self.assertEqual(
            [r["id"] for r in self.get("ida", "/psa", retired=True).json()], [self.harness.pk]
        )

    def test_transfer(self):
        r = self.post(
            "bob", "/parts/transfer", {"parts": [self.slings[2].pk], "location": self.cupboard.pk}
        )
        self.assertEqual(r.json(), {"warnings": []})
        r = self.post(
            "bob", "/parts/transfer", {"parts": [self.harness.pk], "member": self.carol.pk}
        )
        self.assertEqual(r.status_code, 200)
        r = self.post(
            "alice", "/parts/transfer", {"parts": [self.slings[0].pk], "member": self.alice.pk}
        )
        self.assertEqual(r.status_code, 403)
        r = self.post(
            "dirk", "/parts/transfer", {"parts": [self.slings[0].pk], "member": self.alice.pk}
        )
        self.assertEqual(r.status_code, 200)
        r = self.post("dirk", "/parts/transfer", {"parts": [0], "member": self.alice.pk})
        self.assertEqual(r.status_code, 422)
        r = self.post(
            "dirk",
            "/parts/transfer",
            {"parts": [self.slings[2].pk], "member": self.alice.pk, "due": days(2)},
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.get("alice", "/loans").json()[0]["due"], days(2))

    # --- reservations ----------------------------------------------------

    def test_check_and_reserve(self):
        body = {
            "start": days(1),
            "end": days(2),
            "lines": [
                {"product_type": self.crampon_type.pk, "quantity": 1},
                {"part": self.harness.pk},
                {"product_type": self.sling_type.pk, "quantity": 0},
                {},
            ],
        }
        r = self.post("alice", "/reservations/check", body)
        self.assertTrue(r.json()["ok"])
        self.assertEqual(
            r.json()["approval_groups"], [{"id": self.hochtour.pk, "name": "Hochtour"}]
        )
        r = self.post("alice", "/reservations", body)
        self.assertEqual(r.json()["status"], "requested")
        self.assertEqual(len(r.json()["lines"]), 2)
        self.assertEqual(r.json()["decidable_groups"], [])
        r = self.post("alice", "/reservations", body)
        self.assertEqual(r.status_code, 422)
        self.assertIn("errors", r.json())

    def test_taking_material_now_sends_no_reservation_mail(self):
        # taxis #688: reserved only to be picked up at once, it is a loan, not a reservation.
        body = {"start": days(0), "end": days(2), "lines": [{"part": self.slings[0].pk}]}
        r = self.post("alice", "/reservations", {**body, "take_now": True})
        self.assertEqual(r.json()["status"], "confirmed")
        r = self.post(
            "alice", "/loans", {"parts": [self.slings[0].pk], "reservation": r.json()["id"]}
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(mail.outbox, [])
        # Reserved for later, it is.
        self.post("alice", "/reservations", {**body, "lines": [{"part": self.slings[1].pk}]})
        self.assertEqual([m.subject for m in mail.outbox], [site_text("Material reserved")])
        # Taken now or not, a reservation starting later is told by mail.
        mail.outbox = []
        later = {"start": days(1), "end": days(2), "lines": [{"part": self.slings[2].pk}]}
        r = self.post("alice", "/reservations", {**later, "take_now": True})
        self.assertEqual(r.status_code, 200)
        self.assertEqual([m.subject for m in mail.outbox], [site_text("Material reserved")])

    def test_reserving_for_others_needs_the_desk(self):
        body = {
            "start": days(1),
            "end": days(1),
            "lines": [{"part": self.harness.pk}],
            "borrower": self.bob.pk,
        }
        self.assertEqual(self.post("alice", "/reservations", body).status_code, 403)
        r = self.post("dirk", "/reservations", body)
        self.assertEqual(r.json()["borrower"]["name"], "Bob Test")
        body["borrower"] = self.alice.pk
        self.assertEqual(self.post("alice", "/reservations/check", body).status_code, 200)

    def test_list_and_view_reservations(self):
        mine = services.reserve(self.alice, day(1), day(2), [Line(self.crampon_type, 1)])
        services.reserve(self.bob, day(1), day(2), [Line(self.sling_type, 1)])
        self.assertEqual([r["id"] for r in self.get("alice", "/reservations").json()], [mine.pk])
        rows = self.get("carol", "/reservations", scope="approvals").json()
        self.assertEqual([r["id"] for r in rows], [mine.pk])
        self.assertEqual(rows[0]["decidable_groups"], [self.hochtour.pk])
        self.assertEqual(self.get("alice", "/reservations", scope="all").status_code, 403)
        self.assertEqual(len(self.get("dirk", "/reservations", scope="all").json()), 2)
        r = self.get(
            "dirk",
            "/reservations",
            scope="all",
            status="requested",
            product_type=self.crampon_type.pk,
        )
        self.assertEqual(len(r.json()), 1)
        path = "/reservations/{}".format(mine.pk)
        self.assertEqual(self.get("alice", path).status_code, 200)
        self.assertEqual(self.get("carol", path).status_code, 200)
        self.assertEqual(self.get("dirk", path).status_code, 200)
        self.assertEqual(self.get("bob", path).status_code, 403)

    def test_cancel_and_decide(self):
        reservation = services.reserve(self.alice, day(1), day(2), [Line(self.crampon_type, 1)])
        path = "/reservations/{}".format(reservation.pk)
        self.assertEqual(
            self.post(
                "bob", path + "/decide", {"group": self.hochtour.pk, "approved": True}
            ).status_code,
            403,
        )
        r = self.post(
            "carol",
            path + "/decide",
            {"group": self.hochtour.pk, "approved": True, "comment": "ok"},
        )
        self.assertEqual(r.json()["status"], "confirmed")
        self.assertEqual(r.json()["approvals"][0]["decided_by"]["name"], "Carol Test")
        self.assertEqual(self.post("bob", path + "/cancel").status_code, 403)
        self.assertEqual(self.post("alice", path + "/cancel").json()["status"], "cancelled")
        other = services.reserve(self.bob, day(1), day(2), [Line(self.sling_type, 1)])
        self.assertEqual(
            self.post("dirk", "/reservations/{}/cancel".format(other.pk)).status_code, 200
        )

    # --- loans -----------------------------------------------------------

    def test_lend_and_return(self):
        r = self.post("alice", "/loans", {"parts": [self.slings[0].pk], "due": days(2)})
        self.assertEqual(r.status_code, 200)
        loan_id = r.json()["id"]
        self.assertFalse(r.json()["overdue"])
        self.assertEqual([loan["id"] for loan in self.get("alice", "/loans").json()], [loan_id])
        self.assertEqual(self.get("alice", "/loans", scope="all").status_code, 403)
        self.assertEqual(len(self.get("dirk", "/loans", scope="all", open=False).json()), 1)
        r = self.post("bob", "/returns", {"parts": [self.slings[0].pk]})
        self.assertEqual(r.status_code, 403)
        r = self.post(
            "alice", "/returns", {"parts": [self.slings[0].pk], "flagged": [self.slings[0].pk]}
        )
        self.assertEqual(r.json(), {"returned": [self.slings[0].pk]})
        self.assertEqual(self.get("alice", "/loans").json(), [])
        r = self.post(
            "dirk", "/returns", {"parts": [self.slings[2].pk], "location": self.cupboard.pk}
        )
        self.assertEqual(r.status_code, 200)

    def test_pickup(self):
        reservation = services.reserve(self.alice, today(), day(1), [Line(self.sling_type, 1)])
        piece = reservation.parts.get()
        r = self.post("bob", "/loans", {"parts": [piece.pk], "reservation": reservation.pk})
        self.assertEqual(r.status_code, 403)
        r = self.post("alice", "/loans", {"parts": [piece.pk], "reservation": reservation.pk})
        self.assertEqual(r.json()["reservation"], reservation.pk)
        r = self.post(
            "dirk",
            "/loans",
            {"parts": [self.slings[3].pk], "due": days(1), "borrower": self.bob.pk},
        )
        self.assertEqual(r.json()["borrower"]["name"], "Bob Test")

    def test_pickup_candidates(self):
        """The borrower chooses the pieces to take, seeing where each is (taxis #692)."""
        reservation = services.reserve(self.bob, today(), day(1), [Line(self.sling_type, 1)])
        path = "/reservations/{}/candidates".format(reservation.pk)
        self.assertEqual(self.get("alice", path).status_code, 403)
        self.assertEqual(self.get("ida", path).status_code, 403)
        for name in ("bob", "dirk"):
            r = self.get(name, path)
            self.assertEqual(r.status_code, 200)
            [choice] = r.json()
            self.assertEqual(choice["product_type"]["id"], self.sling_type.pk)
            self.assertEqual(choice["reserved"], [self.slings[0].pk])
            # Not the sling Bob holds already.
            self.assertEqual(
                [(p["id"], p["location"], p["holder"]) for p in choice["parts"]],
                [
                    (self.slings[0].pk, {"id": self.cupboard.pk, "name": "Griffwerk"}, None),
                    (self.slings[1].pk, {"id": self.cupboard.pk, "name": "Griffwerk"}, None),
                    (self.slings[3].pk, None, {"id": self.carol.pk, "name": "Carol Test"}),
                ],
            )
        r = self.post(
            "bob", "/loans", {"parts": [self.slings[3].pk], "reservation": reservation.pk}
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual([line["part"]["id"] for line in r.json()["lines"]], [self.slings[3].pk])

    def test_pickup_limits_per_approved_group(self):
        """Another group's pieces: no more than it approved, as lend() checks."""
        reservation = services.reserve(self.bob, today(), day(1), [Line(self.crampon_type, 1)])
        services.decide(reservation, self.hochtour, True, self.carol)
        path = "/reservations/{}/candidates".format(reservation.pk)
        [choice] = self.get("bob", path).json()
        self.assertEqual(len(choice["parts"]), 2)
        self.assertEqual(
            choice["limits"], [{"group": {"id": self.hochtour.pk, "name": "Hochtour"}, "count": 1}]
        )
        # Taking both crampons is refused.
        r = self.post(
            "bob",
            "/loans",
            {"parts": [c.pk for c in self.crampons], "reservation": reservation.pk},
        )
        self.assertEqual(r.status_code, 422)
        # The borrower's own pieces need no approval and are not limited.
        sling = services.reserve(self.bob, today(), day(1), [Line(self.sling_type, 1)])
        [choice] = self.get("bob", "/reservations/{}/candidates".format(sling.pk)).json()
        self.assertEqual(choice["limits"], [])

    def test_receipt(self):
        self.sling_type.daily_rate = "1.50"
        self.sling_type.save()
        loan = services.lend(
            self.alice, [self.slings[0], self.harness], self.alice, due=today() + timedelta(days=1)
        )
        path = "/loans/{}/receipt".format(loan.pk)
        self.assertEqual(self.get("bob", path).status_code, 403)
        with patch("equipment.api.router.render_tex", return_value=HttpResponse("pdf")) as render:
            self.assertEqual(self.get("alice", path).status_code, 200)
        context = render.call_args.args[2]
        self.assertEqual(context["days"], 2)
        self.assertEqual(str(context["total"]), "3.00")
        self.assertIsNone(context["rows"][1]["amount"])

    def test_receipt_compiles(self):
        """The receipt through pdflatex, not a stand-in: ``tex_base.tex`` reads ``settings``."""
        self.sling_type.daily_rate = "1.50"
        self.sling_type.save()
        loan = services.lend(
            self.alice, [self.slings[0], self.harness], self.alice, due=today() + timedelta(days=1)
        )
        r = self.get("alice", "/loans/{}/receipt".format(loan.pk))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertTrue(r.getvalue().startswith(b"%PDF"))

    # --- overviews -------------------------------------------------------

    def test_a_retired_piece_is_no_ones_material(self):
        # taxis #687: retiring ends who holds a piece; the history keeps who had it.
        path = "/parts/{}/retire".format(self.slings[2].pk)
        self.assertEqual(self.post("alice", path).status_code, 403)
        r = self.post("ida", path)
        self.assertEqual((r.json()["status"], r.json()["holder"]), (Part.RETIRED, None))
        event = self.slings[2].custody.first()
        self.assertEqual(
            (event.kind, event.from_member, event.to_member), ("retire", self.bob, None)
        )
        self.assertEqual(self.post("ida", path).status_code, 422)
        self.assertEqual(self.get("bob", "/mine").json()["held"], [])
        # PSA is retired by an inspection, which says why.
        r = self.post("ida", "/parts/{}/retire".format(self.harness.pk))
        self.assertEqual(r.status_code, 422)

    def test_retiring_a_set_retires_what_is_built_into_it(self):
        # Nothing can be built into a retired piece: its components leave the stock with it.
        services.assemble(self.slings[3], self.slings[2], self.inventory)
        services.assemble(self.slings[1], self.slings[3], self.inventory)
        services.retire(self.slings[1], self.inventory)
        r = self.post("ida", "/parts/{}/retire".format(self.slings[2].pk))
        self.assertEqual(r.status_code, 200)
        for piece in self.slings[2:]:
            piece.refresh_from_db()
            self.assertEqual((piece.status, piece.holder), (Part.RETIRED, None))
            event = piece.custody.get(kind=CustodyEvent.RETIRE)
            self.assertEqual(
                (event.kind, event.from_member, event.to_member), ("retire", self.bob, None)
            )
        self.assertEqual(self.get("bob", "/mine").json()["held"], [])

    def test_a_retired_piece_out_on_loan_stays_with_its_borrower(self):
        services.assemble(self.slings[1], self.slings[0], self.inventory)
        lent = services.lend(self.alice, [self.slings[0]], self.alice, due=day(3))
        services.retire(self.slings[0], self.inventory)
        for piece in self.slings[:2]:
            piece.refresh_from_db()
            self.assertEqual((piece.status, piece.holder), (Part.RETIRED, self.alice))
            event = piece.custody.get(kind=CustodyEvent.RETIRE)
            self.assertEqual(
                (event.kind, event.from_member, event.to_member), ("retire", self.alice, self.alice)
            )
        self.assertTrue(is_open(lent))

    def test_mine_leaves_out_retired_pieces_unless_they_are_out_on_loan(self):
        lent = services.lend(self.alice, [self.slings[0]], self.alice, due=day(3))
        services.retire(self.slings[0], self.inventory)
        services.transfer([self.slings[1]], self.bob, member=self.alice)
        # Retired before retiring ended the holding.
        Part.objects.filter(pk=self.slings[1].pk).update(status=Part.RETIRED)
        held = self.get("alice", "/mine").json()["held"]
        self.assertEqual([p["id"] for p in held], [self.slings[0].pk])
        self.assertTrue(is_open(lent))

    def test_mine(self):
        services.lend(self.alice, [self.slings[0]], self.alice, due=today())
        loan = services.lend(
            self.alice, [self.slings[1]], self.alice, due=today() + timedelta(days=3)
        )
        loan.due = today() - timedelta(days=1)
        loan.save()
        services.transfer([self.slings[2]], self.bob, member=self.alice)
        services.reserve(self.alice, day(1), day(2), [Line(self.crampon_type, 1)])
        data = self.get("alice", "/mine").json()
        self.assertEqual(
            [p["id"] for p in data["held"]],
            [self.slings[1].pk, self.slings[0].pk, self.slings[2].pk],
        )
        self.assertTrue(data["held"][0]["overdue"])
        self.assertIsNone(data["held"][2]["due"])
        self.assertEqual(len(data["reservations"]), 1)
        self.assertEqual(self.get("carol", "/mine").json()["to_decide"], 1)

    def test_desk(self):
        self.assertEqual(self.get("alice", "/desk").status_code, 403)
        services.reserve(self.alice, today(), day(1), [Line(self.sling_type, 1)])
        services.reserve(self.alice, day(1), day(2), [Line(self.crampon_type, 1)])
        services.lend(self.bob, [self.slings[2]], self.bob, due=today())
        overdue = services.lend(self.carol, [self.slings[3]], self.carol, due=today())
        overdue.due = today() - timedelta(days=1)
        overdue.save()
        services.return_parts([self.slings[0]], self.inventory, flagged=[self.slings[0]])
        data = self.get("dirk", "/desk").json()
        self.assertEqual(len(data["pickups"]), 1)
        self.assertEqual(len(data["due"]), 1)
        self.assertEqual(len(data["overdue"]), 1)
        self.assertTrue(data["overdue"][0]["overdue"])
        self.assertEqual(len(data["requests"]), 1)
        self.assertEqual([p["id"] for p in data["inspection_due"]], [self.slings[0].pk])

    # --- deficits --------------------------------------------------------

    def test_deficits(self):
        r = self.post(
            "alice", "/deficits", {"product_type": self.crampon_type.pk, "wanted_from": days(3)}
        )
        self.assertEqual(r.json()["product_type"]["name"], "Steigeisen")
        self.assertEqual(self.post("alice", "/deficits", {"text": " "}).status_code, 422)
        r = self.post("alice", "/deficits", {"text": "Seilsack"})
        self.assertEqual(r.json()["reported_by"]["name"], "Alice Test")
        self.assertEqual(self.get("alice", "/deficits").status_code, 403)
        self.assertEqual(len(self.get("ida", "/deficits").json()), 2)
        deficit = Deficit.objects.get(text="Seilsack")
        r = self.patch("ida", "/deficits/{}".format(deficit.pk), {"status": "ordered"})
        self.assertEqual(r.json()["status"], "ordered")
        self.assertEqual(len(self.get("ida", "/deficits").json()), 1)
        self.assertEqual(len(self.get("ida", "/deficits", status="").json()), 2)
        r = self.patch("ida", "/deficits/{}".format(deficit.pk), {"status": "lost"})
        self.assertEqual(r.status_code, 422)


class SizeApiTestCase(ApiMixin, TestCase):
    """Types kept by size: their stock, reservations, loans and returns."""

    def setUp(self):
        super().setUp()
        self.setUpSizes()

    def test_catalogue_and_detail(self):
        services.reserve(self.bob, day(1), day(1), [Line(size=self.size2, quantity=2)])
        cards = {c["name"]: c for c in self.get("alice", "/types", start=days(1)).json()}
        card = cards["Friends"]
        self.assertEqual((card["total"], card["available"], card["sets"]), (6, 4, 0))
        self.assertEqual([s["available"] for s in card["sizes"]], [2, 1, 1])
        self.assertEqual(card["groups"][1]["name"], "Hochtour")
        r = self.get("alice", "/types", group=self.hochtour.pk)
        self.assertIn("Friends", [c["name"] for c in r.json()])
        data = self.get("alice", "/types/{}".format(self.friends_type.pk)).json()
        self.assertEqual(data["calendar"][0]["count"], 2)
        self.assertEqual(len(self.get("alice", "/sizes").json()), 3)

    def test_a_group_with_sizes_in_stock_owns_material(self):
        bigwall = Group.objects.create(name="Bigwall")
        used_up = Group.objects.create(name="Aufgebraucht")
        Size.objects.create(product_type=self.friends_type, name="4", quantity=1, group=bigwall)
        Size.objects.create(product_type=self.friends_type, name="5", quantity=0, group=used_up)
        names = [g["name"] for g in self.get("alice", "/groups").json()]
        self.assertIn("Bigwall", names)
        self.assertNotIn("Aufgebraucht", names)

    def test_editing(self):
        path = "/types/{}/sizes".format(self.friends_type.pk)
        self.assertEqual(self.post("alice", path, {"name": "4"}).status_code, 403)
        r = self.post("ida", path, {"name": "4", "quantity": 2, "group": self.jugend.pk})
        self.assertEqual((r.json()["name"], r.json()["group"]["name"]), ("4", "Jugend"))
        size_id = r.json()["id"]
        r = self.patch(
            "ida", "/sizes/{}".format(size_id), {"quantity": 3, "location": self.cupboard.pk}
        )
        self.assertEqual((r.json()["quantity"], r.json()["location"]["name"]), (3, "Griffwerk"))
        self.assertEqual(self.delete("ida", "/sizes/{}".format(size_id)).status_code, 200)
        self.assertFalse(Size.objects.filter(pk=size_id).exists())
        services.reserve(self.alice, day(1), day(1), [Line(size=self.size1)])
        r = self.delete("ida", "/sizes/{}".format(self.size1.pk))
        self.assertEqual(r.status_code, 422)

    def test_reserve_lend_and_return(self):
        body = {"start": days(0), "end": days(1), "lines": [{"size": self.size1.pk, "quantity": 2}]}
        r = self.post("alice", "/reservations/check", body)
        self.assertEqual(r.json()["sizes"][0]["quantity"], 2)
        r = self.post("alice", "/reservations", body)
        reservation = r.json()
        self.assertEqual(reservation["sizes"][0]["size"]["name"], "1")
        r = self.get("alice", "/reservations", product_type=self.friends_type.pk)
        self.assertEqual(len(r.json()), 1)
        r = self.post(
            "alice",
            "/loans",
            {
                "reservation": reservation["id"],
                "sizes": [{"size": self.size1.pk, "quantity": 2}],
            },
        )
        loan = r.json()
        self.assertEqual(loan["sizes"][0]["quantity"], 2)
        self.assertEqual(len(self.get("alice", "/loans").json()), 1)
        held = self.get("alice", "/mine").json()["held_sizes"]
        self.assertEqual((held[0]["quantity"], held[0]["overdue"]), (2, False))
        lent = {"lent": held[0]["id"], "quantity": 1}
        self.assertEqual(self.post("bob", "/returns", {"sizes": [lent]}).status_code, 403)
        self.assertEqual(self.post("alice", "/returns", {"sizes": [lent]}).status_code, 200)
        self.assertEqual(self.get("alice", "/mine").json()["held_sizes"][0]["quantity"], 1)
        self.assertEqual(len(self.get("dirk", "/desk").json()["due"]), 0)
        self.assertEqual(self.post("dirk", "/returns", {"sizes": [lent]}).status_code, 200)
        self.assertEqual(self.get("alice", "/loans").json(), [])

    def test_receipt(self):
        self.friends_type.daily_rate = "2.00"
        self.friends_type.save()
        loan = services.lend(self.alice, [], self.alice, due=today(), sizes=[(self.size2, 2)])
        with patch("equipment.api.router.render_tex", return_value=HttpResponse("pdf")) as render:
            self.get("alice", "/loans/{}/receipt".format(loan.pk))
        context = render.call_args.args[2]
        self.assertEqual(context["rows"][0]["part"], "2 × Friends 2")
        self.assertEqual(str(context["total"]), "4.00")

    def test_hand_over_sizes(self):
        body = {"sizes": [{"size": self.size1.pk, "quantity": 1}], "member": self.bob.pk}
        r = self.post("alice", "/parts/transfer", {**body, "due": days(1)})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.post("dirk", "/parts/transfer", body).status_code, 422)
        r = self.post("dirk", "/parts/transfer", {**body, "due": days(1)})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.get("bob", "/mine").json()["held_sizes"][0]["quantity"], 1)

    def test_take_for_good(self):
        r = self.post("alice", "/loans", {"parts": [self.slings[0].pk], "permanent": True})
        self.assertEqual((r.status_code, r.json()), (200, None))
        self.slings[0].refresh_from_db()
        self.assertEqual(self.slings[0].holder, self.alice)


class SetApiTestCase(ApiMixin, TestCase):
    """Set types: shown as sets, reserved as their pieces, edited by the inventory."""

    def setUp(self):
        super().setUp()
        self.setUpSet()

    def test_catalogue_and_detail(self):
        services.reserve(self.bob, day(1), day(1), [Line(part=self.small_cams[0])])
        cards = {c["name"]: c for c in self.get("alice", "/types", start=days(1)).json()}
        card = cards["Totem Satz"]
        self.assertEqual((card["total"], card["available"], card["sets"]), (2, 1, 1))
        self.assertEqual(
            [
                (e["product_type"]["name"], e["per_set"], e["available"])
                for e in card["set_entries"]
            ],
            [("CAM 0.5", 1, 1), ("CAM 1", 1, 2)],
        )
        self.assertEqual(cards["CAM 0.5"]["set_entries"], [])
        r = self.get("alice", "/types", group=self.hochtour.pk)
        self.assertIn("Totem Satz", [c["name"] for c in r.json()])
        data = self.get("alice", "/types/{}".format(self.cam_set.pk)).json()
        self.assertEqual((data["sets"], len(data["set_entries"]), data["in_sets"]), (2, 2, []))
        data = self.get("alice", "/types/{}".format(self.small_type.pk)).json()
        self.assertEqual(data["in_sets"], [{"id": self.cam_set.pk, "name": "Totem Satz"}])

    def test_hidden_member_types(self):
        # The material team hides the members of the set: they go out with it.
        for product_type in (self.small_type, self.large_type):
            r = self.patch("ida", "/types/{}".format(product_type.pk), {"hidden": True})
            self.assertEqual(r.status_code, 200)
        r = self.patch("alice", "/types/{}".format(self.small_type.pk), {"hidden": False})
        self.assertEqual(r.status_code, 403)
        cards = {c["name"]: c for c in self.get("alice", "/types").json()}
        self.assertNotIn("CAM 0.5", cards)
        self.assertNotIn("CAM 1", cards)
        # The set is still offered, counting the hidden members' pieces.
        card = cards["Totem Satz"]
        self.assertEqual((card["sets"], card["hidden"]), (2, False))
        self.assertEqual([e["available"] for e in card["set_entries"]], [2, 2])
        # ... and reserved as them.
        body = {"start": days(1), "end": days(1), "lines": [{"product_type": self.small_type.pk}]}
        self.assertEqual(self.post("alice", "/reservations", body).status_code, 200)
        # The detail page and a search by ID still lead to a hidden type's pieces.
        self.assertEqual(self.get("alice", "/types/{}".format(self.small_type.pk)).status_code, 200)
        hits = self.get("alice", "/parts/match", code="C05-1").json()
        self.assertEqual([p["psa_id"] for p in hits], ["C05-1"])
        # The material team sees hidden types, marked.
        cards = {c["name"]: c for c in self.get("ida", "/types").json()}
        self.assertTrue(cards["CAM 0.5"]["hidden"])
        self.assertFalse(cards["Totem Satz"]["hidden"])

    def test_a_set_is_not_reserved_as_a_line(self):
        body = {"start": days(1), "end": days(1), "lines": [{"product_type": self.cam_set.pk}]}
        r = self.post("alice", "/reservations/check", body)
        self.assertEqual(
            r.json()["problems"],
            [site_text("%(type)s is a set. Reserve the pieces it is made of.", type="Totem Satz")],
        )
        body["lines"] = [{"product_type": self.small_type.pk}, {"product_type": self.large_type.pk}]
        self.assertEqual(self.post("alice", "/reservations", body).status_code, 200)

    def test_editing(self):
        other = ProductType.objects.create(name="Klemmkeile")
        path = "/types/{}/set-entries".format(other.pk)
        body = {"product_type": self.small_type.pk, "per_set": 2}
        self.assertEqual(self.post("alice", path, body).status_code, 403)
        r = self.post("ida", path, body)
        self.assertEqual(r.status_code, 200)
        entry = r.json()
        self.assertEqual(
            (entry["product_type"]["name"], entry["per_set"], entry["available"]),
            ("CAM 0.5", 2, 2),
        )
        self.assertEqual(self.post("ida", path, body).status_code, 422)
        self.assertEqual(self.post("ida", path, {"product_type": other.pk}).status_code, 422)
        r = self.post("ida", path, {"product_type": self.cam_set.pk})
        self.assertEqual(r.status_code, 422)
        r = self.post("ida", "/types/{}/set-entries".format(self.sling_type.pk), body)
        self.assertEqual(r.status_code, 422)
        r = self.post("ida", "/parts", {"product_type": other.pk})
        self.assertEqual(r.status_code, 422)
        r = self.post("ida", "/types/{}/sizes".format(other.pk), {"name": "1"})
        self.assertEqual(r.status_code, 422)
        r = self.post("ida", path, {"product_type": 99999})
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.post("ida", "/parts", {"product_type": 99999}).status_code, 404)
        entry_path = "/set-entries/{}".format(entry["id"])
        self.assertEqual(self.patch("alice", entry_path, {"per_set": 3}).status_code, 403)
        r = self.patch("ida", entry_path, {"per_set": 3, "position": 4})
        self.assertEqual((r.json()["per_set"], r.json()["position"]), (3, 4))
        self.assertEqual(self.patch("ida", entry_path, {"per_set": 0}).status_code, 422)
        self.assertEqual(self.delete("alice", entry_path).status_code, 403)
        self.assertEqual(self.delete("ida", entry_path).status_code, 200)
        self.assertFalse(SetEntry.objects.filter(pk=entry["id"]).exists())

    def test_deleting_types_of_a_set(self):
        for part in self.small_cams:
            services.delete_part(part)
        r = self.delete("ida", "/types/{}".format(self.small_type.pk))
        self.assertEqual(r.status_code, 422)
        self.assertIn("Totem Satz", r.json()["detail"][0])
        self.assertEqual(self.delete("ida", "/types/{}".format(self.cam_set.pk)).status_code, 200)
        self.assertFalse(SetEntry.objects.exists())
        self.assertEqual(
            self.delete("ida", "/types/{}".format(self.small_type.pk)).status_code, 200
        )


class LendingRulesApiTestCase(ApiMixin, TestCase):
    """Who may take, pass on and hand back what."""

    def setUp(self):
        super().setUp()
        self.setUpSizes()

    def test_taking_another_groups_material_needs_approval(self):
        body = {"parts": [self.crampons[0].pk], "due": days(3)}
        r = self.post("alice", "/loans", body)
        self.assertEqual(r.status_code, 422)
        self.assertEqual(
            r.json()["detail"][0],
            site_text(
                "%(part)s belongs to %(group)s. Reserve it and wait for the group's approval.",
                part=self.crampons[0],
                group="Hochtour",
            ),
        )
        r = self.post("alice", "/loans", {"parts": [self.crampons[0].pk], "permanent": True})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(self.post("carol", "/loans", body).status_code, 200)
        r = self.post(
            "dirk",
            "/loans",
            {"parts": [self.crampons[1].pk], "due": days(3), "borrower": self.alice.pk},
        )
        self.assertEqual(r.status_code, 200)

    def test_picking_up_an_approved_request(self):
        reservation = services.reserve(self.alice, today(), day(2), [Line(self.crampon_type, 1)])
        services.decide(reservation, self.hochtour, True, self.carol)
        piece = reservation.parts.get()
        r = self.post("alice", "/loans", {"parts": [piece.pk], "reservation": reservation.pk})
        self.assertEqual(r.status_code, 200)

    def test_a_borrower_cannot_keep_a_loan_by_handing_it_to_themselves(self):
        loan = services.lend(self.alice, [self.slings[0]], self.alice, due=day(3))
        body = {"parts": [self.slings[0].pk], "member": self.alice.pk}
        r = self.post("alice", "/parts/transfer", body)
        self.assertEqual(r.status_code, 422)
        self.assertEqual(
            self.post("alice", "/parts/transfer", {**body, "due": days(9)}).status_code, 422
        )
        self.assertTrue(is_open(loan))
        # The desk may end a loan by handing a piece over for good.
        self.assertEqual(self.post("dirk", "/parts/transfer", body).status_code, 200)
        self.assertFalse(is_open(loan))
        self.assertFalse(Loan.objects.filter(pk__gt=loan.pk).exists())

    def test_a_lent_piece_passed_on_stays_on_loan(self):
        loan = services.lend(self.alice, [self.slings[0]], self.alice, due=day(3))
        r = self.post(
            "alice", "/parts/transfer", {"parts": [self.slings[0].pk], "member": self.carol.pk}
        )
        self.assertEqual(
            r.json()["warnings"],
            [site_text("%(part)s stays on loan until %(due)s.", part=self.slings[0], due=day(3))],
        )
        self.assertFalse(is_open(loan))
        self.assertEqual([loan["due"] for loan in self.get("carol", "/loans").json()], [days(3)])
        # Passed on with a date, the loan runs until then.
        r = self.post(
            "carol",
            "/parts/transfer",
            {"parts": [self.slings[0].pk], "member": self.bob.pk, "due": days(5)},
        )
        self.assertEqual(r.json(), {"warnings": []})
        self.assertEqual([loan["due"] for loan in self.get("bob", "/loans").json()], [days(5)])

    def test_only_the_borrower_passes_on_a_lent_piece(self):
        loan = services.lend(self.alice, [self.harness], self.alice, due=day(3))
        body = {"parts": [self.harness.pk], "location": self.cupboard.pk}
        # Bob leads the group that owns it, but Alice has it on loan.
        r = self.post("bob", "/parts/transfer", body)
        self.assertEqual(r.status_code, 403)
        self.assertTrue(is_open(loan))
        # The material team may take it back.
        self.assertEqual(self.post("ida", "/parts/transfer", body).status_code, 200)
        self.assertFalse(is_open(loan))

    def test_returning_needs_a_place(self):
        services.lend(self.carol, [self.crampons[0]], self.carol, due=day(1))
        r = self.post("carol", "/returns", {"parts": [self.crampons[0].pk]})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(
            r.json()["detail"][0],
            site_text(
                "%(part)s has no home location. Choose where it is returned to.",
                part=self.crampons[0],
            ),
        )

    def test_deleting_a_type_with_a_used_size(self):
        services.reserve(self.alice, day(1), day(1), [Line(size=self.size1)])
        r = self.delete("ida", "/types/{}".format(self.friends_type.pk))
        self.assertEqual(r.status_code, 422)
        self.assertEqual(
            r.json()["detail"][0],
            site_text("A size of this type has been reserved or lent. Set its stock to 0 instead."),
        )

    def test_a_wish_ends_after_it_starts(self):
        r = self.post(
            "alice", "/deficits", {"text": "Seilsack", "wanted_from": days(3), "wanted_to": days(1)}
        )
        self.assertEqual(r.status_code, 422)
        self.assertIn("wanted_to", r.json()["errors"])

    def test_receipt_counts_local_days(self):
        loan = services.lend(self.alice, [self.slings[0]], self.alice, due=day(1))
        # Half past midnight here is still the day before in UTC.
        loan.out_at = timezone.make_aware(datetime.datetime.combine(today(), datetime.time(0, 30)))
        loan.save()
        with patch("equipment.api.router.render_tex", return_value=HttpResponse("pdf")) as render:
            self.get("alice", "/loans/{}/receipt".format(loan.pk))
        self.assertEqual(render.call_args.args[2]["days"], 2)

    def test_the_loan_of_a_deleted_member(self):
        loan = services.lend(self.alice, [self.slings[0]], self.alice, due=today())
        self.alice.delete()
        data = self.get("dirk", "/loans", scope="all").json()
        self.assertEqual([(row["id"], row["borrower"]) for row in data], [(loan.pk, None)])
        self.assertIsNone(self.get("dirk", "/desk").json()["due"][0]["borrower"])
        with patch("equipment.api.router.render_tex", return_value=HttpResponse("pdf")) as render:
            self.assertEqual(self.get("dirk", "/loans/{}/receipt".format(loan.pk)).status_code, 200)
        tex = render_to_string("equipment/loan_receipt.tex", render.call_args.args[2], using="tex")
        self.assertIn(site_text("a deleted member"), tex)


# Each read is written with its own request. Buffered, the reads of earlier
# tests fill the buffer, and whichever request finds it full writes them all:
# a count that depends on the tests that ran before.
@override_settings(AUDIT_READ_BUFFER_SIZE=1)
class QueryCountApiTestCase(ApiMixin, TestCase):
    """The lists ask the database a fixed number of times, however many rows they show."""

    def setUp(self):
        super().setUp()
        self.setUpSizes()
        self.rows = 0

    def add_row(self):
        i = self.rows
        self.rows += 1
        services.reserve(
            self.alice,
            day(10 * i + 1),
            day(10 * i + 2),
            [Line(self.sling_type, 1), Line(self.crampon_type, 1), Line(size=self.size1)],
        )
        services.lend(self.bob, [self.slings[i]], self.bob, due=today(), sizes=[(self.size2, 1)])

    def count(self, name, path, **params):
        headers = self.auth(name)
        with CaptureQueriesContext(connection) as context:
            r = self.client.get(BASE + path, params, **headers)
        self.assertEqual(r.status_code, 200)
        return len(context)

    def counts(self):
        return {
            "reservations": self.count("alice", "/reservations"),
            "all reservations": self.count("dirk", "/reservations", scope="all"),
            "mine": self.count("alice", "/mine"),
            "desk": self.count("dirk", "/desk"),
            "loans": self.count("dirk", "/loans", scope="all"),
            "type": self.count("alice", "/types/{}".format(self.sling_type.pk)),
        }

    def test_queries_do_not_grow_with_rows(self):
        self.add_row()
        one = self.counts()
        self.add_row()
        self.add_row()
        self.assertEqual(len(self.get("alice", "/reservations").json()), 3)
        self.assertEqual(len(self.get("dirk", "/desk").json()["due"]), 3)
        self.assertEqual(self.counts(), one)
