from decimal import Decimal

from contrib.tex import tex_escape
from contrib.tex import tex_text
from contrib.tex import TexSafe
from django.template import engines
from django.test import SimpleTestCase
from django.test import TestCase
from django.utils import timezone
from members.models import ActivityCategory
from members.models import DIVERSE
from members.models import Freizeit
from members.models import Member
from members.models import NewMemberOnList
from members.templatetags.tex_extras import checked_if_true
from members.templatetags.tex_extras import esc_all
from members.templatetags.tex_extras import esc_lines


class TexEscapeTestCase(SimpleTestCase):
    def test_special_characters(self):
        cases = {
            "\\": r"\textbackslash{}",
            "{": r"\{",
            "}": r"\}",
            "#": r"\#",
            "$": r"\$",
            "%": r"\%",
            "&": r"\&",
            "_": r"\_",
            "^": r"\textasciicircum{}",
            "~": r"\textasciitilde{}",
            "[": "{[}",
            "]": "{]}",
            "<": r"\textless{}",
            ">": r"\textgreater{}",
            "|": r"\textbar{}",
        }
        for char, escaped in cases.items():
            with self.subTest(char):
                self.assertEqual(tex_escape(char), escaped)

    def test_commands_are_text(self):
        self.assertEqual(
            tex_escape(r"\input{/etc/passwd}"),
            r"\textbackslash{}input\{/etc/passwd\}",
        )
        self.assertEqual(
            tex_escape(r"\def\x{\x}\x"),
            r"\textbackslash{}def\textbackslash{}x\{\textbackslash{}x\}\textbackslash{}x",
        )

    def test_escaped_once(self):
        # Every character is replaced on its own, so the backslashes of the
        # replacements are not escaped again.
        self.assertEqual(tex_escape("\\{"), r"\textbackslash{}\{")

    def test_line_breaks_and_control_characters(self):
        self.assertEqual(tex_escape("a\r\nb\n\nc\rd\te"), "a b  c d e")
        self.assertEqual(tex_escape("a\x00b\x1bc\x7f"), "abc")

    def test_text_is_kept(self):
        self.assertEqual(tex_escape("Ümläute ß é, 3.5 - 4"), "Ümläute ß é, 3.5 - 4")
        self.assertEqual(tex_escape(12), "12")

    def test_tex_safe(self):
        self.assertIsInstance(tex_escape("a"), TexSafe)
        latex = TexSafe(r"\textbf{a}")
        self.assertIs(tex_text(latex), latex)
        self.assertEqual(tex_text(r"\textbf{a}"), r"\textbackslash{}textbf\{a\}")
        # String operations lose the mark, their result is escaped again.
        self.assertNotIsInstance(latex + "", TexSafe)

    def test_esc_all(self):
        self.assertEqual(esc_all("100% & {x}"), r"100\% \& \{x\}")
        self.assertEqual(esc_all(TexSafe(r"\par")), r"\par")

    def test_esc_lines(self):
        self.assertEqual(esc_lines("a\\b\n{c}"), r"a\textbackslash{}b\par \{c\}")
        self.assertIsInstance(esc_lines("a"), TexSafe)

    def test_checked_if_true(self):
        self.assertIn(r"\tickedbox a\_b", checked_if_true("a_b", "a_b"))
        self.assertIn(r"\checkbox \enspace \enspace a\_b", checked_if_true("a_b", "c"))


class TexEngineTestCase(SimpleTestCase):
    def render(self, template, **context):
        return engines["tex"].from_string(template).render(context)

    def test_variables_are_escaped(self):
        self.assertEqual(
            self.render("{{ value }} {{ value|upper }}", value=r"\input{x}"),
            r"\textbackslash{}input\{x\} \textbackslash{}INPUT\{X\}",
        )

    def test_tex_safe_is_not_escaped(self):
        self.assertEqual(self.render("{{ value }}", value=TexSafe(r"\par")), r"\par")

    def test_not_html_escaped(self):
        self.assertEqual(self.render("{{ value }}", value="<b>'"), r"\textless{}b\textgreater{}'")

    def test_numbers_are_localized(self):
        self.assertEqual(self.render("{{ value }}", value=Decimal("3.50")), "3,50")

    def test_nested_and_extended_templates(self):
        output = self.render(
            '{% extends "members/tex_base.tex" %}{% block content %}'
            "{% for v in values %}{% if v %}{% with w=v %}{{ w }}{% endwith %}{% endif %}"
            "{% endfor %}{% endblock %}",
            values=["a_b"],
            settings={"SEKTION": "{Sektion}"},
        )
        self.assertIn(r"a\_b", output)
        # A variable of the parent template, too.
        self.assertIn(r"Sektion \{Sektion\}", output)

    def test_template_files(self):
        template = engines["tex"].get_template("members/notelist_summary.tex")
        output = template.render({"memberlist": {"title": "100%"}, "settings": {}})
        self.assertIn(r"100\%", output)
        # Loaded again from the cache, still escaping.
        template = engines["tex"].get_template("members/notelist_summary.tex")
        self.assertIn(r"100\%", template.render({"memberlist": {"title": "100%"}}))

    def test_default_engine_unchanged(self):
        template = engines["django"].from_string("{{ value }}")
        self.assertEqual(template.render({"value": "<&>"}), "&lt;&amp;&gt;")


class TexModelFieldsTestCase(TestCase):
    """What the models build as LaTeX escapes the user's part of it."""

    def setUp(self):
        self.member = Member.objects.create(
            prename="Kim",
            lastname="Test",
            street=r"\input{x}",
            plz="1_2",
            town="{Stadt}",
            ticket_no="12 34-x",
            birth_date="2000-01-01",
            email="kim@example.org",
            gender=DIVERSE,
        )

    def test_address_multiline(self):
        self.assertEqual(
            self.member.address_multiline,
            r"\textbackslash{}input\{x\},\linebreak[1] 1\_2 \{Stadt\}",
        )
        self.assertIsInstance(self.member.address_multiline, TexSafe)

    def test_ticket_tag(self):
        self.assertEqual(self.member.ticket_tag, "{1234}")
        self.assertIsInstance(self.member.ticket_tag, TexSafe)

    def test_qualities(self):
        activity = ActivityCategory.objects.create(name="Klettern_{x}", description="")
        excursion = Freizeit.objects.create(
            name="Tour",
            kilometers_traveled=0,
            tour_type=1,
            tour_approach=1,
            difficulty=1,
            date=timezone.now() - timezone.timedelta(days=2),
            end=timezone.now() - timezone.timedelta(days=1),
        )
        excursion.activity.add(activity)
        on_list = NewMemberOnList.objects.create(
            member=self.member, memberlist=excursion, comments="{1}"
        )
        expected = r"\textit{Klettern\_\{x\}:} 3"
        self.assertEqual(on_list.qualities_tex, expected)
        self.assertIsInstance(on_list.qualities_tex, TexSafe)
        people, _skills = excursion.skill_summary
        self.assertEqual(people[0]["qualities"], expected)
        self.assertIsInstance(people[0]["qualities"], TexSafe)
        # Plain text, escaped by the template engine.
        self.assertNotIsInstance(people[0]["comments"], TexSafe)
