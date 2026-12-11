from django.core.exceptions import ValidationError
from notify.models import NotificationOptOut
from notify.models import NotificationRule

from .utils import DUTY
from .utils import NotifyTestCase
from .utils import VIEWED


class RuleTestCase(NotifyTestCase):
    def test_clean(self):
        self.rule(DUTY, ["leaders_of_object"]).clean()
        for rule in [
            NotificationRule(trigger="test.none"),
            NotificationRule(trigger="test.duty", dynamic=["creator_of_object"]),
            NotificationRule(trigger="test.duty", dynamic="leaders_of_object"),
        ]:
            with self.subTest(rule=rule.trigger), self.assertRaises(ValidationError):
                rule.clean()

    def test_duty_takes_no_static_recipients(self):
        rule = self.rule(DUTY)
        rule.check_static_recipients()
        rule.to_members.add(self.boss)
        with self.assertRaises(ValidationError):
            rule.check_static_recipients()
        viewed = self.rule(VIEWED)
        viewed.to_groups.add(self.board)
        viewed.check_static_recipients()

    def test_label(self):
        self.assertEqual(str(self.rule(DUTY)), "Duty")
        self.assertEqual(str(NotificationRule(trigger="test.gone")), "test.gone")

    def test_opt_out_key(self):
        rule = self.rule(VIEWED)
        key = NotificationOptOut.key_for(rule, self.boss)
        self.assertEqual(len(key), 32)
        self.assertEqual(NotificationOptOut.key_for(rule, self.boss), key)
