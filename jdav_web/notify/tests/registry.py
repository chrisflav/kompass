from unittest.mock import ANY
from unittest.mock import patch

from django.test import TestCase
from members.models import DIVERSE
from members.models import Freizeit
from members.models import Group
from members.models import InvitationToGroup
from members.models import Member
from members.models import MemberWaitingList
from members.models.excursion import GEMEINSCHAFTS_TOUR
from members.models.excursion import MUSKELKRAFT_ANREISE
from notify import emit
from notify import triggers
from notify.triggers import DYNAMIC_SETS
from notify.triggers import registered
from notify.triggers import Trigger

from .utils import DUTY
from .utils import member


def trigger(**kwargs):
    values = {
        "name": "test.other",
        "model": Member,
        "label": "Other",
        "subject": "S",
        "default_text": "NEW_UNCONFIRMED_REGISTRATION",
        "view": None,
    }
    values.update(kwargs)
    return Trigger(**values)


class RegistryTestCase(TestCase):
    def test_register_and_get(self):
        with registered(DUTY):
            self.assertIs(triggers.get("test.duty"), DUTY)
            self.assertIn(("test.duty", "Duty"), triggers.choices())
            self.assertTrue(DUTY.duty)
        with self.assertRaises(KeyError):
            triggers.get("test.duty")

    def test_inconsistent_declarations(self):
        with registered(DUTY), self.assertRaises(ValueError):
            triggers.register(DUTY)
        for kwargs in [
            {"name": "x" * 65},
            {"dynamic": ("everybody",)},
            # Member declares no creator.
            {"dynamic": ("creator_of_object",)},
            # Group has no group field.
            {"model": Group, "dynamic": ("leaders_of_object",)},
            {"on": "update"},
        ]:
            with self.subTest(**kwargs), self.assertRaises(ValueError):
                triggers.register(trigger(**kwargs))
        with self.assertRaises(KeyError):
            triggers.register(trigger(view="nothing.view"))
        self.assertNotIn("test.other", triggers.REGISTRY)

    def test_on_create(self):
        """A create fires ``on="create"`` triggers, an update or a fixture load does not."""
        created = trigger(on="create")
        with registered(created, trigger(name="test.again", on="create")):
            with patch("notify.emit") as emitted:
                m = member("Neu", "neu@example.com")
                m.save()
                triggers._on_create(Member, m, created=True, raw=True)
            self.assertEqual(
                [c.args for c in emitted.call_args_list],
                [("test.other", m), ("test.again", m)],
            )
        with patch("notify.emit") as emitted:
            member("Alt", "alt@example.com")
        emitted.assert_not_called()


class DynamicSetsTestCase(TestCase):
    def test_leaders_and_creator(self):
        group = Group.objects.create(name="Gämsen")
        leader = member("Lea", "lea@example.com")
        group.leiters.add(leader)
        excursion = Freizeit.objects.create(
            name="Hüttentour",
            kilometers_traveled=1,
            tour_type=GEMEINSCHAFTS_TOUR,
            tour_approach=MUSKELKRAFT_ANREISE,
            difficulty=1,
        )
        excursion.jugendleiter.add(leader)
        waiter = MemberWaitingList.objects.create(
            prename="W",
            lastname="W",
            birth_date="2010-01-01",
            email="w@example.com",
            gender=DIVERSE,
        )
        invitation = InvitationToGroup.objects.create(waiter=waiter, group=group)
        leaders = DYNAMIC_SETS["leaders_of_object"]
        creator = DYNAMIC_SETS["creator_of_object"]
        self.assertTrue(leaders.offered_for(Freizeit))
        self.assertTrue(leaders.offered_for(InvitationToGroup))
        self.assertTrue(creator.offered_for(InvitationToGroup))
        self.assertEqual(
            [(m, str(r)) for m, r in leaders.members(excursion)],
            [(leader, "als Jugendleiter*in der Ausfahrt Hüttentour")],
        )
        self.assertEqual(
            [(m, str(r)) for m, r in leaders.members(invitation)],
            [(leader, "als Jugendleiter*in der Gruppe Gämsen")],
        )
        self.assertEqual(creator.members(invitation), [])
        invitation.created_by = leader
        self.assertEqual([m for m, _r in creator.members(invitation)], [leader])


class EmitTestCase(TestCase):
    def test_emit_after_commit(self):
        m = member("Sam", "sam@example.com")
        with registered(DUTY), patch("notify.tasks.dispatch.delay") as delay:
            with self.captureOnCommitCallbacks(execute=True):
                emit("test.duty", m)
                delay.assert_not_called()
            # A duty trigger takes the text's values and its recipients now.
            captured = {
                "context": {"group": "Gruppe {x}", "link": f"https://kompass.example/m/{m.pk}"},
                "recipients": {"leaders_of_object": []},
            }
            delay.assert_called_once_with("test.duty", "members.Member", m.pk, ANY, captured)
            with self.assertRaises(TypeError):
                emit("test.duty", Group.objects.create(name="G"))
        with self.assertRaises(KeyError):
            emit("test.duty", m)
