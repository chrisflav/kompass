from datetime import date
from decimal import Decimal
from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase
from equipment.models import CustodyEvent
from equipment.models import Location
from equipment.models import Part
from equipment.models import ProductType
from equipment.models import Tag
from material.models import MaterialCategory
from material.models import MaterialPart
from material.models import Ownership
from members.models import FEMALE
from members.models import MALE
from members.models import Member

COMMAND = "migrate_material_to_equipment"


def run(*args):
    out = StringIO()
    call_command(COMMAND, *args, stdout=out)
    return out.getvalue()


def equipment_counts():
    return (
        Tag.objects.count(),
        ProductType.objects.count(),
        Part.objects.count(),
        CustodyEvent.objects.count(),
    )


class MigrateMaterialTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ropes = MaterialCategory.objects.create(name="Ropes")
        cls.metal = MaterialCategory.objects.create(name="Metal")
        cls.anna = Member.objects.create(
            prename="Anna",
            lastname="Seil",
            birth_date=date(1990, 1, 1),
            email="anna@example.com",
            gender=FEMALE,
        )
        cls.ben = Member.objects.create(
            prename="Ben",
            lastname="Haken",
            birth_date=date(1991, 2, 2),
            email="ben@example.com",
            gender=MALE,
        )
        cls.rope = MaterialPart.objects.create(
            name="Rope 60m",
            description="Dynamic rope",
            quantity=5,
            buy_date=date(2020, 1, 15),
            lifetime=Decimal("8"),
            photo="images/rope.jpg",
        )
        cls.rope.material_cat.add(cls.ropes, cls.metal)
        Ownership.objects.create(material=cls.rope, owner=cls.anna, count=2)
        Ownership.objects.create(material=cls.rope, owner=cls.ben, count=1)
        cls.biner = MaterialPart.objects.create(
            name="HMS", quantity=1, buy_date=date(2019, 3, 1), lifetime=Decimal("10")
        )

    def test_dry_run_writes_nothing(self):
        output = run()
        self.assertEqual(equipment_counts(), (0, 0, 0, 0))
        self.assertIn("Dry run, nothing written", output)
        self.assertIn("tags: 2", output)
        self.assertIn("product types: 2", output)
        self.assertIn("pieces: 6", output)
        self.assertIn("held pieces: 3", output)
        self.assertIn("Run with --apply", output)
        self.assertNotIn("warnings", output)

    def test_apply_maps_every_field(self):
        output = run("--apply")
        self.assertIn("Migrated material to equipment", output)

        ropes = Tag.objects.get(legacy_category_id=self.ropes.pk)
        self.assertEqual(ropes.name, "Ropes")
        metal = Tag.objects.get(legacy_category_id=self.metal.pk)

        rope = ProductType.objects.get(legacy_material_id=self.rope.pk)
        self.assertEqual(rope.name, "Rope 60m")
        self.assertEqual(rope.description, "Dynamic rope")
        self.assertEqual(rope.usage_years, 8)
        self.assertEqual(rope.photo.name, "images/rope.jpg")
        self.assertFalse(rope.is_psa)
        self.assertEqual(set(rope.tags.all()), {ropes, metal})

        pieces = Part.objects.filter(product_type=rope)
        self.assertEqual(pieces.count(), 5)
        for piece in pieces:
            self.assertEqual(piece.legacy_material_id, self.rope.pk)
            self.assertEqual(piece.buy_date, date(2020, 1, 15))
            self.assertEqual(piece.status, Part.ACTIVE)
            self.assertIsNone(piece.group)
            self.assertIsNone(piece.location)
        self.assertEqual(pieces.filter(holder=self.anna).count(), 2)
        self.assertEqual(pieces.filter(holder=self.ben).count(), 1)
        self.assertEqual(pieces.filter(holder__isnull=True).count(), 2)
        for piece in pieces.filter(holder__isnull=False):
            event = piece.custody.get()
            self.assertEqual(event.kind, CustodyEvent.TRANSFER)
            self.assertEqual(event.to_member, piece.holder)
            self.assertIsNone(event.from_member)
        self.assertFalse(CustodyEvent.objects.filter(part__holder__isnull=True).exists())

        biner = ProductType.objects.get(legacy_material_id=self.biner.pk)
        self.assertEqual(biner.description, "")
        self.assertEqual(biner.photo.name, "")
        self.assertFalse(biner.tags.exists())
        self.assertEqual(biner.parts.get().buy_date, date(2019, 3, 1))

    def test_second_run_is_a_no_op(self):
        run("--apply")
        before = equipment_counts()
        output = run("--apply")
        self.assertEqual(equipment_counts(), before)
        self.assertIn("skipped categories: 2", output)
        self.assertIn("skipped parts: 2", output)
        self.assertIn("pieces: 0", output)

    def test_new_material_is_migrated_on_a_later_run(self):
        run("--apply")
        MaterialPart.objects.create(
            name="Helmet", quantity=2, buy_date=date(2021, 5, 5), lifetime=Decimal("5")
        )
        output = run("--apply")
        self.assertIn("product types: 1", output)
        self.assertEqual(ProductType.objects.get(name="Helmet").parts.count(), 2)

    def test_unmappable_rows_give_warnings(self):
        odd = MaterialPart.objects.create(
            name="Odd", quantity=1, buy_date=date(2018, 1, 1), lifetime=Decimal("0")
        )
        Ownership.objects.create(material=odd, owner=self.anna, count=0)
        Ownership.objects.create(material=odd, owner=self.ben, count=3)
        empty = MaterialPart.objects.create(
            name="Empty", quantity=0, buy_date=date(2018, 1, 1), lifetime=Decimal("4")
        )
        output = run("--apply")
        self.assertIn(f"material part {odd.pk} (Odd): lifetime 0 years", output)
        self.assertIn("counts 0 pieces, skipped", output)
        self.assertIn("quantity 1, but owners have 3 pieces; 3 pieces created", output)
        self.assertIn(f"material part {empty.pk} (Empty): no pieces", output)
        self.assertIn("4 warnings:", output)

        odd_type = ProductType.objects.get(legacy_material_id=odd.pk)
        self.assertIsNone(odd_type.usage_years)
        self.assertEqual(odd_type.parts.filter(holder=self.ben).count(), 3)
        self.assertEqual(odd_type.parts.count(), 3)
        self.assertFalse(ProductType.objects.get(legacy_material_id=empty.pk).parts.exists())

    def test_deleted_member_gives_pieces_without_holder(self):
        missing = Member.objects.order_by("-pk").first().pk + 1000
        # A database that did not cascade the member's deletion.
        with connection.constraint_checks_disabled():
            ownership = Ownership.objects.create(material=self.biner, owner_id=missing, count=1)
        self.addCleanup(Ownership.objects.filter(pk=ownership.pk).delete)
        output = run("--apply")
        self.assertIn(
            f"ownership {ownership.pk} belongs to deleted member {missing}, "
            "its 1 pieces get no holder",
            output,
        )
        piece = ProductType.objects.get(legacy_material_id=self.biner.pk).parts.get()
        self.assertIsNone(piece.holder)
        self.assertFalse(piece.custody.exists())

    def test_existing_equipment_data_refuses_apply(self):
        Tag.objects.create(name="Own")
        Location.objects.create(name="Shelf")
        with self.assertRaisesMessage(CommandError, "(1 tags, 1 locations); pass --allow-existing"):
            run("--apply")
        self.assertEqual(ProductType.objects.count(), 0)

    def test_existing_equipment_data_warns_in_dry_run(self):
        ProductType.objects.create(name="Own")
        output = run()
        self.assertIn("equipment already has data not from material: 1 product types", output)
        self.assertEqual(ProductType.objects.count(), 1)

    def test_allow_existing(self):
        own = ProductType.objects.create(name="Own")
        Part.objects.create(product_type=own)
        output = run("--apply", "--allow-existing")
        self.assertIn("1 product types, 1 pieces", output)
        self.assertEqual(ProductType.objects.count(), 3)
