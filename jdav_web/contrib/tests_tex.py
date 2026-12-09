from decimal import Decimal
from unittest.mock import patch

from contrib.tex import tex_escape
from contrib.tex import tex_text
from contrib.tex import TexSafe
from django.template import engines
from django.template import TemplateSyntaxError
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

    @classmethod
    def setUpTestData(cls):
        cls.member = Member.objects.create(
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


PAYLOAD = r"\input{/etc/passwd}"
ESCAPED = r"\textbackslash{}input\{/etc/passwd\}"


class TexTagTestCase(SimpleTestCase):
    """Django's tags that output a value escape it in the TeX engine, like ``{{ value }}``."""

    def render(self, template, **context):
        return engines["tex"].from_string("{% load i18n %}" + template).render(context)

    def test_firstof(self):
        self.assertEqual(self.render("{% firstof empty value %}", empty="", value=PAYLOAD), ESCAPED)
        self.assertEqual(self.render("{% firstof empty %}", empty=""), "")
        self.assertEqual(
            self.render("{% firstof value as v %}[{{ v }}]", value=PAYLOAD), "[" + ESCAPED + "]"
        )
        self.assertEqual(self.render("{% firstof value %}", value=TexSafe(r"\par")), r"\par")

    def test_cycle(self):
        self.assertEqual(
            self.render(
                "{% for i in items %}{% cycle value 'b' %}{% endfor %}",
                items=[1, 2, 3],
                value=PAYLOAD,
            ),
            ESCAPED + "b" + ESCAPED,
        )
        # The value stored under a name is escaped when that is output.
        self.assertEqual(
            self.render("{% cycle value 'b' as c silent %}[{{ c }}]", value=PAYLOAD),
            "[" + ESCAPED + "]",
        )
        self.assertEqual(
            self.render("{% cycle value 'b' as c %}|{% cycle c %}", value=PAYLOAD),
            ESCAPED + "|b",
        )

    def test_translate(self):
        self.assertEqual(self.render("{% translate value %}", value=PAYLOAD), ESCAPED)
        self.assertEqual(
            self.render("{% translate value as t %}[{{ t }}]", value=PAYLOAD), "[" + ESCAPED + "]"
        )
        self.assertEqual(self.render('{% translate "a"|add:value %}', value=PAYLOAD), "a" + ESCAPED)
        # A string written in the template is part of the template.
        self.assertEqual(self.render(r'{% translate "\\textbf{a}" %}'), r"\textbf{a}")

    def test_blocktranslate(self):
        self.assertEqual(
            self.render(
                r"{% blocktranslate %}\textbf{ {{ value }} }{% endblocktranslate %}", value=PAYLOAD
            ),
            r"\textbf{ " + ESCAPED + " }",
        )
        self.assertEqual(
            self.render("{% blocktrans with v=value %}<{{ v }}>{% endblocktrans %}", value=PAYLOAD),
            "<" + ESCAPED + ">",
        )
        self.assertEqual(
            self.render(
                "{% blocktranslate context 'c' %}{{ value }}{% endblocktranslate %}",
                value=PAYLOAD,
            ),
            ESCAPED,
        )
        self.assertEqual(
            self.render(
                "{% blocktranslate asvar t %}{{ value }}{% endblocktranslate %}[{{ t }}]",
                value=PAYLOAD,
            ),
            "[" + ESCAPED + "]",
        )
        self.assertEqual(
            self.render("{% blocktranslate %}<{{ missing }}>{% endblocktranslate %}"), "<>"
        )
        with patch.object(engines["tex"].engine, "string_if_invalid", "%s?"):
            self.assertEqual(
                self.render("{% blocktranslate %}<{{ missing }}>{% endblocktranslate %}"),
                "<missing?>",
            )

    def test_blocktranslate_plural(self):
        template = (
            "{% blocktranslate count n=count %}{{ value }} {{ n }}{% plural %}"
            "{{ value }} {{ n }}s{% endblocktranslate %}"
        )
        self.assertEqual(self.render(template, count=1, value=PAYLOAD), ESCAPED + " 1")
        self.assertEqual(self.render(template, count=2, value=PAYLOAD), ESCAPED + " 2s")
        self.assertEqual(
            self.render(
                "{% blocktranslate context 'c' count n=2 %}{{ n }}{% plural %}{{ n }}s"
                "{% endblocktranslate %}"
            ),
            "2s",
        )
        with self.assertRaises(TemplateSyntaxError):
            self.render(template, count="2", value=PAYLOAD)

    def test_blocktranslate_broken_translation(self):
        template = "{% blocktranslate %}{{ value }}{% endblocktranslate %}"
        # A translation naming a value the template does not have falls back to the original.
        with patch("django.utils.translation.gettext", side_effect=["%(other)s", "%(value)s"]):
            self.assertEqual(self.render(template, value=PAYLOAD), ESCAPED)
        with patch("django.utils.translation.gettext", return_value="%(other)s"):
            with self.assertRaises(TemplateSyntaxError):
                self.render(template, value=PAYLOAD)

    def test_debug(self):
        self.assertEqual(self.render("{% debug %}", value=PAYLOAD), "")
        with self.settings(DEBUG=True):
            output = self.render("{% debug %}", value=PAYLOAD)
        self.assertNotIn(PAYLOAD, output)
        self.assertIn(r"\textbackslash{}input", output)

    def test_default_engine_unchanged(self):
        template = engines["django"].from_string("{% firstof value %}")
        self.assertEqual(template.render({"value": "<&>"}), "&lt;&amp;&gt;")
