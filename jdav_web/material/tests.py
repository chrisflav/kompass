from datetime import date
from decimal import Decimal

from django.test import TestCase
from material.models import MaterialCategory
from material.models import MaterialPart
from material.models import Ownership
from members.models import FEMALE
from members.models import MALE
from members.models import Member


class MaterialCategoryTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.category = MaterialCategory.objects.create(name="Climbing Gear")

    def test_str(self):
        """Test string representation of MaterialCategory"""
        self.assertEqual(str(self.category), "Climbing Gear")


class MaterialPartTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.category = MaterialCategory.objects.create(name="Ropes")
        cls.material_part = MaterialPart.objects.create(
            name="Dynamic Rope 10mm",
            description="60m dynamic climbing rope",
            quantity=5,
            buy_date=date(2020, 1, 15),
            lifetime=Decimal(8),
        )
        cls.material_part.material_cat.add(cls.category)
        cls.member = Member.objects.create(
            prename="John",
            lastname="Doe",
            birth_date=date(1990, 1, 1),
            email="john@example.com",
            gender=MALE,
        )

    def test_str(self):
        """Test string representation of MaterialPart"""
        self.assertEqual(str(self.material_part), "Dynamic Rope 10mm")


class OwnershipTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.category = MaterialCategory.objects.create(name="Hardware")
        cls.material_part = MaterialPart.objects.create(
            name="Carabiner Set",
            description="Lightweight aluminum carabiners",
            quantity=10,
            buy_date=date(2021, 6, 1),
            lifetime=Decimal(10),
        )
        cls.member = Member.objects.create(
            prename="Alice",
            lastname="Smith",
            birth_date=date(1985, 3, 15),
            email="alice@example.com",
            gender=FEMALE,
        )
        cls.ownership = Ownership.objects.create(
            material=cls.material_part, owner=cls.member, count=6
        )

    def test_ownership_creation(self):
        """Test ownership record creation"""
        self.assertEqual(self.ownership.material, self.material_part)
        self.assertEqual(self.ownership.owner, self.member)
        self.assertEqual(self.ownership.count, 6)

    def test_material_part_relationship(self):
        """Test relationship between MaterialPart and Ownership"""
        ownerships = Ownership.objects.filter(material=self.material_part)
        self.assertEqual(ownerships.count(), 1)
        self.assertEqual(ownerships.first(), self.ownership)

    def test_str(self):
        """Test string representation of Ownership"""
        result = str(self.ownership)
        self.assertEqual(result, str(self.member))
