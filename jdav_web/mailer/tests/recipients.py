from django.utils import timezone
from mailer.models import Message
from mailer.recipients import RecipientSet
from members.models import DIVERSE
from members.models import Freizeit
from members.models import GEMEINSCHAFTS_TOUR
from members.models import Group
from members.models import Member
from members.models import MemberNoteList
from members.models import MUSKELKRAFT_ANREISE

from .utils import BasicMailerTestCase


def submit_recipients(message):
    """The members ``Message.submit`` resolved inline before ``RecipientSet``."""
    members = set()
    groups = [gr.member_set.all() for gr in message.to_groups.all()]
    members.update([m for gr in groups for m in gr])
    members.update(message.to_members.all())
    if message.to_freizeit is not None:
        members.update([mol.member for mol in message.to_freizeit.membersonlist.all()])
        members.update(message.to_freizeit.jugendleiter.all())
    if message.to_notelist is not None:
        members.update([mol.member for mol in message.to_notelist.membersonlist.all()])
    return members


class RecipientSetTestCase(BasicMailerTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.other_group = Group.objects.create(name="Other Group")
        cls.freizeit = Freizeit.objects.create(
            name="Test Freizeit",
            kilometers_traveled=120,
            tour_type=GEMEINSCHAFTS_TOUR,
            tour_approach=MUSKELKRAFT_ANREISE,
            difficulty=1,
        )
        cls.notelist = MemberNoteList.objects.create(title="Test Note List")
        cls.leader = cls.member("Lea", "leader@foo.com")
        cls.participant = cls.member("Pia", "participant@foo.com")
        cls.noted = cls.member("Nora", "noted@foo.com")
        cls.outsider = cls.member("Otto", "outsider@foo.com")
        cls.outsider.group.add(cls.other_group)
        cls.freizeit.jugendleiter.add(cls.leader)
        cls.freizeit.membersonlist.create(member=cls.participant)
        cls.notelist.membersonlist.create(member=cls.noted)
        # Unconfirmed: dropped from groups, single members and leaders, kept as
        # participants of an excursion or a note list, as ``submit`` did.
        cls.unconfirmed = cls.member("Uwe", "unconfirmed@foo.com", confirmed=False)
        cls.unconfirmed.group.add(cls.mygroup)
        cls.freizeit.jugendleiter.add(cls.unconfirmed)
        cls.unconfirmed_participant = cls.member("Ute", "ute@foo.com", confirmed=False)
        cls.freizeit.membersonlist.create(member=cls.unconfirmed_participant)
        cls.notelist.membersonlist.create(member=cls.unconfirmed_participant)

    @classmethod
    def member(cls, prename, email, confirmed=True):
        return Member.objects.create(
            prename=prename,
            lastname="Recipient",
            birth_date=timezone.now().date(),
            email=email,
            gender=DIVERSE,
            confirmed=confirmed,
        )

    def message(self, groups=(), members=(), freizeit=None, notelist=None):
        message = Message.objects.create(
            subject="Recipients", content="Body", to_freizeit=freizeit, to_notelist=notelist
        )
        message.to_groups.add(*groups)
        message.to_members.add(*members)
        return message

    def assertSameAsSubmit(self, message, expected):
        resolved = list(message.recipient_set().members_for())
        self.assertEqual(len(resolved), len(set(resolved)))
        self.assertEqual(set(resolved), submit_recipients(message))
        self.assertEqual(set(resolved), set(expected))

    def test_empty(self):
        self.assertSameAsSubmit(self.message(), [])
        self.assertFalse(RecipientSet().members_for().exists())

    def test_groups(self):
        self.assertSameAsSubmit(self.message(groups=[self.mygroup]), [self.fritz])

    def test_several_groups(self):
        self.assertSameAsSubmit(
            self.message(groups=[self.mygroup, self.other_group]), [self.fritz, self.outsider]
        )

    def test_members(self):
        self.assertSameAsSubmit(
            self.message(members=[self.paul, self.unconfirmed]), [self.paul]
        )

    def test_excursion(self):
        self.assertSameAsSubmit(
            self.message(freizeit=self.freizeit),
            [self.leader, self.participant, self.unconfirmed_participant],
        )

    def test_notelist(self):
        self.assertSameAsSubmit(
            self.message(notelist=self.notelist), [self.noted, self.unconfirmed_participant]
        )

    def test_all_kinds_each_member_once(self):
        self.freizeit.membersonlist.create(member=self.fritz)
        self.notelist.membersonlist.create(member=self.leader)
        self.assertSameAsSubmit(
            self.message(
                groups=[self.mygroup],
                members=[self.fritz, self.paul],
                freizeit=self.freizeit,
                notelist=self.notelist,
            ),
            [
                self.fritz,
                self.paul,
                self.leader,
                self.participant,
                self.noted,
                self.unconfirmed_participant,
            ],
        )

    def test_gets_newsletter_is_left_to_the_sender(self):
        self.paul.gets_newsletter = False
        self.paul.save()
        self.assertSameAsSubmit(self.message(members=[self.paul]), [self.paul])

    def test_without_message(self):
        recipients = RecipientSet(groups=[self.other_group], members=[self.paul])
        self.assertEqual(set(recipients.members_for()), {self.outsider, self.paul})
