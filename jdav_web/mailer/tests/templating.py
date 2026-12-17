import datetime

from django.conf import settings
from django.test import SimpleTestCase
from django.test import TestCase
from django.utils import timezone
from mailer.mailutils import kompass_link
from mailer.models import EmailAddress
from mailer.templating import available
from mailer.templating import check
from mailer.templating import KINDS
from mailer.templating import personalisable
from mailer.templating import Placeholder
from mailer.templating import placeholders_in
from mailer.templating import recipient_template
from mailer.templating import register
from mailer.templating import render
from mailer.templating import SafeFormatter
from mailer.templating import TemplateError
from mailer.templating import values_for
from members.models import DIVERSE
from members.models import Freizeit
from members.models import GEMEINSCHAFTS_TOUR
from members.models import Group
from members.models import Member
from members.models import MUSKELKRAFT_ANREISE


class SafeFormatterTestCase(SimpleTestCase):
    def test_bare_names(self):
        self.assertEqual(
            render(
                "Hallo {prename}, {excursion} am {begin}.",
                {"prename": "Fritz", "excursion": "Skitour", "begin": "01.02.2027"},
            ),
            "Hallo Fritz, Skitour am 01.02.2027.",
        )

    def test_escaped_braces(self):
        self.assertEqual(render("{{prename}} {prename}", {"prename": "Fritz"}), "{prename} Fritz")

    def test_values_are_text(self):
        self.assertEqual(render("{n}", {"n": 3}), "3")

    def test_value_is_not_reformatted(self):
        self.assertEqual(render("{a}", {"a": "{b}"}), "{b}")

    def test_rejects_attribute_and_index(self):
        for text in ["{member.user.password}", "{member[0]}", "{member.__class__}"]:
            with self.subTest(text=text), self.assertRaisesMessage(TemplateError, text):
                render(text, {"member": object()})

    def test_rejects_positional_fields(self):
        for text in ["{}", "{0}"]:
            with self.subTest(text=text), self.assertRaises(TemplateError):
                render(text, {})

    def test_rejects_conversion_and_format_spec(self):
        for text in ["{prename!r}", "{prename:>10}", "{prename:{width}}", "{prename!s:x}"]:
            with self.subTest(text=text), self.assertRaisesMessage(TemplateError, text):
                render(text, {"prename": "Fritz", "width": "10"})

    def test_rejects_malformed(self):
        for text in ["{prename", "prename}", "{"]:
            with self.subTest(text=text), self.assertRaises(TemplateError):
                render(text, {"prename": "Fritz"})

    def test_missing_value(self):
        with self.assertRaisesMessage(TemplateError, "{prename}"):
            render("Hallo {prename}", {})

    def test_formatter_rejects_args(self):
        with self.assertRaises(TemplateError):
            SafeFormatter().format("{0}", "Fritz")

    def test_template_error_is_a_value_error(self):
        self.assertTrue(issubclass(TemplateError, ValueError))

    def test_placeholders_in(self):
        self.assertEqual(
            placeholders_in("{b} {a} {{c}} {b}"),
            ["b", "a"],
        )
        self.assertEqual(placeholders_in("no fields"), [])

    def test_placeholders_in_rejects_unsafe(self):
        with self.assertRaises(TemplateError):
            placeholders_in("{member.email}")


class RecipientTemplateTestCase(SimpleTestCase):
    """A message draft is sent personalised: only {prename} and {name} are fields."""

    def test_personalisable(self):
        self.assertTrue(personalisable("Hallo {prename}"))
        self.assertTrue(personalisable("Betreff", "Liebe*r {name},"))
        self.assertFalse(personalisable("Hallo", "Text"))
        self.assertFalse(personalisable("{excursion} {prename!r} {name.user} { prename}"))
        # A brace that is no valid template is plain text, not an error.
        self.assertFalse(personalisable("ein { allein", "}{"))
        self.assertTrue(personalisable("{ und {prename}"))

    def test_only_recipient_fields_are_filled(self):
        text = "Hallo {prename} ({name}), {excursion} {{x}} { allein } {prename!r}"
        self.assertEqual(
            render(recipient_template(text), {"prename": "Anna", "name": "Anna Berg"}),
            "Hallo Anna (Anna Berg), {excursion} {{x}} { allein } {prename!r}",
        )

    def test_text_without_fields_is_unchanged(self):
        for text in ("", "Text", "{a} }{ {{ }}"):
            self.assertEqual(render(recipient_template(text), {}), text)


class RegistryTestCase(SimpleTestCase):
    def names(self, kind):
        return [p.name for p in available(kind)]

    def test_kinds_of_the_design(self):
        self.assertEqual(self.names("recipient"), ["prename", "name"])
        self.assertEqual(
            self.names("excursion"),
            ["prename", "name", "excursion", "place", "begin", "end", "excursion_link", "leaders"],
        )
        self.assertEqual(
            self.names("excursion_invitation"),
            self.names("excursion") + ["registration_link", "registration_deadline"],
        )
        self.assertEqual(
            self.names("group"), ["prename", "name", "group", "group_time", "contact_email"]
        )

    def test_every_placeholder_has_a_label(self):
        for kind in KINDS.values():
            self.assertTrue(str(kind.label))
            for placeholder in kind.placeholders:
                with self.subTest(kind=kind.name, placeholder=placeholder.name):
                    self.assertTrue(str(placeholder.label))
                    self.assertTrue(placeholder.name.isidentifier())

    def test_check_accepts_known(self):
        check(
            "Hallo {prename}, {registration_link} bis {registration_deadline}",
            "excursion_invitation",
        )
        check("Hallo {name}", "recipient")

    def test_check_rejects_unknown(self):
        with self.assertRaisesMessage(TemplateError, "{registration_link}, {foo}"):
            check("{prename} {registration_link} {foo} {foo}", "excursion")

    def test_check_rejects_unsafe(self):
        with self.assertRaises(TemplateError):
            check("{prename.upper}", "recipient")

    def test_unknown_kind(self):
        with self.assertRaises(KeyError):
            check("{prename}", "nonexistent")

    def test_register_twice(self):
        with self.assertRaisesMessage(ValueError, "already registered"):
            register("group", "Group", [])

    def test_register_duplicate_placeholder(self):
        with self.assertRaisesMessage(ValueError, "twice"):
            register("test_duplicate", "Test", [Placeholder("place", "Place")], extends="excursion")
        self.assertNotIn("test_duplicate", KINDS)

    def test_register_trigger_kind(self):
        kind = register("test_trigger", "Test", [Placeholder("amount", "Amount", lambda s: s)])
        self.addCleanup(KINDS.pop, "test_trigger")
        self.assertIs(KINDS["test_trigger"], kind)
        self.assertEqual(values_for("test_trigger", "12,00 €"), {"amount": "12,00 €"})
        check("{prename}: {amount}", "test_trigger")


class ValuesTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.leader = Member.objects.create(
            prename="Fritz",
            lastname="Wulter",
            birth_date=timezone.now().date(),
            email="fritz@foo.com",
            gender=DIVERSE,
        )
        cls.second_leader = Member.objects.create(
            prename="Paul",
            lastname="Wulter",
            birth_date=timezone.now().date(),
            email="paul@foo.com",
            gender=DIVERSE,
        )
        cls.freizeit = Freizeit.objects.create(
            name="Skitour",
            place="Oberstdorf",
            date=timezone.make_aware(datetime.datetime(2027, 2, 1, 23, 30)),
            end=timezone.make_aware(datetime.datetime(2027, 2, 3, 18, 0)),
            kilometers_traveled=120,
            tour_type=GEMEINSCHAFTS_TOUR,
            tour_approach=MUSKELKRAFT_ANREISE,
            difficulty=1,
        )
        cls.freizeit.jugendleiter.add(cls.leader, cls.second_leader)
        cls.group = Group.objects.create(
            name="Jugend A",
            weekday=1,
            start_time=datetime.time(17, 0),
            end_time=datetime.time(19, 0),
        )

    def test_recipient(self):
        self.assertEqual(
            values_for("recipient", self.leader), {"prename": "Fritz", "name": "Fritz Wulter"}
        )

    def test_excursion(self):
        values = values_for("excursion", self.freizeit)
        self.assertEqual(values["excursion"], "Skitour")
        self.assertEqual(values["place"], "Oberstdorf")
        self.assertEqual(values["begin"], "01.02.2027")
        self.assertEqual(values["end"], "03.02.2027")
        self.assertEqual(values["excursion_link"], kompass_link(f"/excursions/{self.freizeit.pk}"))
        self.assertEqual(sorted(values["leaders"].split(", ")), ["Fritz Wulter", "Paul Wulter"])

    def test_excursion_invitation_leaves_personal_values_to_the_sender(self):
        values = values_for("excursion_invitation", self.freizeit)
        self.assertEqual(values, values_for("excursion", self.freizeit))

    def test_group(self):
        self.assertEqual(
            values_for("group", self.group),
            {
                "group": "Jugend A",
                "group_time": self.group.get_time_info(),
                # Without its own contact email the group names the section's.
                "contact_email": settings.RESPONSIBLE_MAIL,
            },
        )
        self.assertTrue(settings.RESPONSIBLE_MAIL)
        self.assertIn("17:00", self.group.get_time_info())

    def test_group_contact_email(self):
        self.group.contact_email = EmailAddress.objects.create(name="jugend-a")
        self.assertEqual(
            values_for("group", self.group)["contact_email"], f"jugend-a@{settings.DOMAIN}"
        )

    def test_render_with_values(self):
        values = values_for("recipient", self.leader) | values_for("excursion", self.freizeit)
        text = "Hallo {prename}, {excursion} ({begin}–{end}) mit {leaders}."
        check(text, "excursion")
        self.assertIn("Hallo Fritz, Skitour (01.02.2027–03.02.2027) mit ", render(text, values))
