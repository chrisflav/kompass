from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase
from mailer.models import Message
from mailer.rules import is_creator
from members.models import MALE
from members.models import Member


class MailerRulesTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user1 = User.objects.create_user(username="alice", password="test123")
        cls.member1 = Member.objects.create(
            prename="Alice",
            lastname="Smith",
            birth_date="1990-01-01",
            email=settings.TEST_MAIL,
            gender=MALE,
            user=cls.user1,
        )
        cls.message = Message.objects.create(
            subject="Test Message", content="Test content", created_by=cls.member1
        )

    def test_is_creator_returns_true_when_user_created_message(self):
        """Test is_creator predicate returns True when user created the message"""
        result = is_creator(self.user1, self.message)
        self.assertTrue(result)

    def test_is_creator_returns_false_when_message_is_none(self):
        """Test is_creator predicate returns False when message is None"""
        result = is_creator(self.user1, None)
        self.assertFalse(result)
