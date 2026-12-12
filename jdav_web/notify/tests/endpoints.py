from contrib.testing import ApiTestMixin
from django.contrib.auth.models import User
from members.models import Member
from notify.models import NotificationDelivery
from notify.models import NotificationOptOut
from notify.models import NotificationRule
from notify.triggers import registered

from .utils import member
from .utils import NotifyTestCase
from .utils import VIEWED

MANAGE = ["notify.manage_notificationrule"]


class NotifyApiTestCase(ApiTestMixin, NotifyTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.manager = member("Max", "max@example.com", account=True, perms=MANAGE)
        cls.lena = member("Lena", "lena@example.com", account=True)
        cls.group.leiters.add(cls.lena)
        cls.duty = NotificationRule.objects.get(trigger="registration.ready")
        # Access to the Kompass.
        User.objects.filter(member__isnull=False).update(is_staff=True)

    def setUp(self):
        context = registered(VIEWED)
        context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)

    def call(self, who, method, path, data=None):
        kwargs = self.auth(who.user) if who is not None else {}
        return getattr(self.client, method)(
            "/api/notify" + path, data=data, content_type="application/json", **kwargs
        )

    def viewed_rule(self, **kwargs):
        rule = NotificationRule.objects.create(trigger=VIEWED.name, **kwargs)
        rule.to_groups.add(self.board)
        return rule


class RuleApiTests(NotifyApiTestCase):
    def test_triggers(self):
        response = self.call(self.manager, "get", "/triggers")
        self.assertEqual(response.status_code, 200, response.content)
        triggers = {t["name"]: t for t in response.json()}
        self.assertTrue(triggers["registration.ready"]["duty"])
        viewed = triggers[VIEWED.name]
        self.assertEqual((viewed["label"], viewed["duty"]), ("Viewed", False))
        self.assertEqual([d["name"] for d in viewed["dynamic"]], ["leaders_of_object"])

    def test_managing_needs_the_permission(self):
        rule = self.viewed_rule()
        for method, path in [
            ("get", "/triggers"),
            ("get", "/rules"),
            ("get", f"/rules/{rule.pk}"),
            ("post", "/rules"),
            ("put", f"/rules/{rule.pk}"),
            ("delete", f"/rules/{rule.pk}"),
        ]:
            with self.subTest(method=method, path=path):
                response = self.call(self.boss, method, path, {"trigger": VIEWED.name})
                self.assertEqual(response.status_code, 403, response.content)

    def test_duty_rules_are_read_only(self):
        response = self.call(self.manager, "get", "/rules")
        duties = [r for r in response.json() if r["duty"]]
        self.assertEqual(len(duties), 4)
        rule = self.call(self.manager, "get", f"/rules/{self.duty.pk}").json()
        self.assertEqual(rule["permissions"], {"change": False, "delete": False})
        self.assertEqual(rule["without_account"], 0)
        self.assertFalse(rule["opt_out_allowed"])
        payload = {"trigger": "registration.ready", "dynamic": ["leaders_of_object"]}
        self.assertEqual(
            self.call(self.manager, "put", f"/rules/{self.duty.pk}", payload).status_code, 403
        )
        self.assertEqual(
            self.call(self.manager, "delete", f"/rules/{self.duty.pk}").status_code, 403
        )
        self.assertTrue(NotificationRule.objects.filter(pk=self.duty.pk).exists())

    def test_no_new_rule_for_a_duty_or_unknown_trigger(self):
        for trigger in ("registration.ready", "nope"):
            with self.subTest(trigger=trigger):
                response = self.call(self.manager, "post", "/rules", {"trigger": trigger})
                self.assertEqual(response.status_code, 422, response.content)

    def test_create_update_delete(self):
        payload = {
            "trigger": VIEWED.name,
            "dynamic": ["leaders_of_object"],
            "to_groups": [self.board.pk],
            "to_members": [self.subject.pk],
            "mode": "daily",
        }
        response = self.call(self.manager, "post", "/rules", payload)
        self.assertEqual(response.status_code, 201, response.content)
        rule = response.json()
        self.assertEqual(rule["created_by"]["id"], self.manager.pk)
        self.assertEqual(rule["mode"], "daily")
        self.assertEqual([g["id"] for g in rule["to_groups"]], [self.board.pk])
        self.assertEqual(rule["permissions"], {"change": True, "delete": True})
        # Lea (a leader in the board) and Sam have no account.
        self.assertEqual(rule["without_account"], 2)
        payload.update(mode="immediate", to_members=[], active=False)
        response = self.call(self.manager, "put", f"/rules/{rule['id']}", payload)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["mode"], "immediate")
        self.assertEqual(response.json()["to_members"], [])
        self.assertFalse(response.json()["active"])
        self.assertEqual(self.call(self.manager, "delete", f"/rules/{rule['id']}").status_code, 204)
        self.assertFalse(NotificationRule.objects.filter(pk=rule["id"]).exists())

    def test_invalid_rules(self):
        for payload in [
            {"trigger": VIEWED.name, "to_members": [0]},
            {"trigger": VIEWED.name, "to_groups": [0]},
            {"trigger": VIEWED.name, "dynamic": ["creator_of_object"]},
        ]:
            with self.subTest(payload=payload):
                response = self.call(self.manager, "post", "/rules", payload)
                self.assertEqual(response.status_code, 422, response.content)
        self.assertFalse(NotificationRule.objects.filter(trigger=VIEWED.name).exists())


class OwnOptOutTests(NotifyApiTestCase):
    def mine(self, who):
        response = self.call(who, "get", "/me")
        self.assertEqual(response.status_code, 200, response.content)
        return {r["id"]: r for r in response.json()}

    def test_duty_rules_reach_leaders_but_cannot_be_opted_out_of(self):
        mine = self.mine(self.lena)
        # The four duty rules, plus the configurable excursion-registration
        # rule seeded by 0005, which reaches every group leader too.
        self.assertEqual(len([r for r in mine.values() if r["duty"]]), 4)
        self.assertTrue(all(r["opt_out_allowed"] for r in mine.values() if not r["duty"]))
        duty = mine[self.duty.pk]
        self.assertEqual(
            (duty["duty"], duty["opt_out_allowed"], duty["opted_out"]), (True, False, False)
        )
        response = self.call(self.lena, "put", f"/me/{self.duty.pk}", {"opted_out": True})
        self.assertEqual(response.status_code, 403, response.content)
        # Not a leader: none of them.
        self.assertEqual(self.mine(self.boss), {})

    def test_opt_out_and_back_in(self):
        rule = self.viewed_rule()
        self.assertFalse(self.mine(self.boss)[rule.pk]["opted_out"])
        with self.recorded() as entries:
            response = self.call(self.boss, "put", f"/me/{rule.pk}", {"opted_out": True})
            self.assertEqual(response.status_code, 200, response.content)
            self.assertTrue(response.json()["opted_out"])
            # Again: nothing changes, nothing is recorded.
            self.call(self.boss, "put", f"/me/{rule.pk}", {"opted_out": True})
        entry = self.assertEvent(entries, "notification.opted_out", rule)
        self.assertEqual(entry.data, {"member": self.boss.pk})
        self.assertTrue(self.mine(self.boss)[rule.pk]["opted_out"])
        with self.recorded() as entries:
            response = self.call(self.boss, "put", f"/me/{rule.pk}", {"opted_out": False})
        self.assertFalse(response.json()["opted_out"])
        self.assertEvent(entries, "notification.opted_in", rule)

    def test_rules_that_mailed_me_reach_me(self):
        rule = NotificationRule.objects.create(trigger=VIEWED.name)
        other = NotificationRule.objects.create(trigger=VIEWED.name)
        self.assertEqual(self.mine(self.manager), {})
        NotificationOptOut.key_for(rule, self.manager)
        NotificationDelivery.objects.create(
            rule=other, content_type_id=1, object_id=1, event="e", member=self.manager
        )
        self.assertEqual(set(self.mine(self.manager)), {rule.pk, other.pk})

    def test_rules_that_do_not_reach_me_or_forbid_opting_out(self):
        rule = self.viewed_rule(opt_out_allowed=False)
        response = self.call(self.manager, "put", f"/me/{rule.pk}", {"opted_out": True})
        self.assertEqual(response.status_code, 404, response.content)
        response = self.call(self.boss, "put", f"/me/{rule.pk}", {"opted_out": True})
        self.assertEqual(response.status_code, 403, response.content)
        self.assertFalse(self.mine(self.boss)[rule.pk]["opt_out_allowed"])

    def test_needs_a_member(self):
        user = self.boss.user
        Member.objects.filter(pk=self.boss.pk).update(user=None)
        response = self.client.get("/api/notify/me", **self.auth(user))
        self.assertEqual(response.status_code, 403, response.content)


class PublicOptOutTests(NotifyApiTestCase):
    def get(self, key):
        return self.client.get("/api/notify/public/opt-out", {"key": key})

    def post(self, data):
        return self.call(None, "post", "/public/opt-out", data)

    def test_opt_out_with_the_link(self):
        rule = self.viewed_rule()
        key = NotificationOptOut.key_for(rule, self.boss)
        info = {"rule": "Viewed", "name": "Bea", "opt_out_allowed": True, "opted_out": False}
        self.assertEqual(self.get(key).json(), info)
        with self.recorded() as entries:
            response = self.post({"key": key})
        self.assertEqual(response.json(), {**info, "opted_out": True})
        self.assertEvent(entries, "notification.opted_out", rule)
        self.assertEqual(self.post({"key": key, "opted_out": False}).json(), info)

    def test_duty_rule(self):
        key = NotificationOptOut.key_for(self.duty, self.lena)
        self.assertFalse(self.get(key).json()["opt_out_allowed"])
        self.assertEqual(self.post({"key": key}).status_code, 403)

    def test_bad_keys(self):
        for key in ("", " ", "unknown"):
            with self.subTest(key=key):
                self.assertEqual(self.get(key).status_code, 404)
                self.assertEqual(self.post({"key": key}).status_code, 404)
