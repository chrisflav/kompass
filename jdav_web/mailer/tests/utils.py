from django.test import TestCase
from django.utils import timezone
from mailer.models import EmailAddress
from members.models import DIVERSE
from members.models import Group
from members.models import Member


class BasicMailerTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.mygroup = Group.objects.create(name="My Group")
        cls.fritz = Member.objects.create(
            prename="Fritz",
            lastname="Wulter",
            birth_date=timezone.now().date(),
            email="fritz@foo.com",
            gender=DIVERSE,
        )
        cls.fritz.group.add(cls.mygroup)
        cls.fritz.save()
        cls.fritz.generate_key()
        cls.paul = Member.objects.create(
            prename="Paul",
            lastname="Wulter",
            birth_date=timezone.now().date(),
            email="paul@foo.com",
            gender=DIVERSE,
        )
        cls.em = EmailAddress.objects.create(name="foobar")
        cls.em.to_groups.add(cls.mygroup)
        cls.em.to_members.add(cls.paul)
