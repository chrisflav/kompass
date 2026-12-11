import datetime

from django.utils import timezone
from finance.tests.migrations import MigrationTestCase


class DeliveryEventBackwardsMigrationTestCase(MigrationTestCase):
    """Going back from ``0003`` drops the deliveries the old constraint does not allow.

    Since ``0003`` a delivery is unique per event, so one member can have several
    about the same object. The constraint before it allows one: the earliest
    stays.
    """

    migrate_from = [("notify", "0003_delivery_event")]
    migrate_to = [("notify", "0002_schedule_digests_and_pruning")]

    @classmethod
    def setUpOldData(cls, apps):
        Rule = apps.get_model("notify", "NotificationRule")
        Delivery = apps.get_model("notify", "NotificationDelivery")
        Member = apps.get_model("members", "Member")
        ContentType = apps.get_model("contenttypes", "ContentType")
        content_type, _created = ContentType.objects.get_or_create(
            app_label="members", model="member"
        )
        rule = Rule.objects.create(trigger="registration.ready")
        lea, bea = (
            Member.objects.create(
                prename=name, lastname="Test", email=f"{name}@example.com", gender=0
            )
            for name in ("lea", "bea")
        )
        now = timezone.now()

        def delivery(member, object_id, event, minutes):
            row = Delivery.objects.create(
                rule=rule,
                member=member,
                content_type=content_type,
                object_id=object_id,
                event=event,
            )
            Delivery.objects.filter(pk=row.pk).update(
                created_at=now - datetime.timedelta(minutes=minutes)
            )
            return row.pk

        # Three events about object 1 for Lea; the second one written is the earliest.
        delivery(lea, 1, "a", 10)
        cls.earliest = delivery(lea, 1, "b", 30)
        delivery(lea, 1, "c", 20)
        # The rest differ in object or member, and stay.
        cls.others = {delivery(lea, 2, "d", 10), delivery(bea, 1, "a", 10)}

    def test_earliest_kept(self):
        Delivery = self.apps.get_model("notify", "NotificationDelivery")
        self.assertEqual(
            set(Delivery.objects.values_list("pk", flat=True)), {self.earliest, *self.others}
        )
