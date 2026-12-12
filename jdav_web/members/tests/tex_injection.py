"""User text in the LaTeX documents is typeset, never run.

The documents are LaTeX source with user-provided values in them. These tests
put LaTeX into those values — reading a file, running a shell command, a macro
that never terminates, unbalanced braces — and check that the documents come
out with the text in them and without the file, quickly.

The second half checks the sandbox ``pdflatex`` and ``pandoc`` run in, for the
case that LaTeX gets past the escaping anyway: it is given LaTeX on purpose,
as a :class:`contrib.tex.TexSafe` value or a ``.tex`` written by the test.
"""

import os
import shutil
import tempfile
import time
import zipfile
from io import BytesIO
from unittest import mock

from contrib.media import media_path
from contrib.testing import body
from contrib.testing import make_member_user
from contrib.tex import TexSafe
from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.test import TestCase
from django.utils import timezone
from members.models import DIVERSE
from members.models import Freizeit
from members.models import GEMEINSCHAFTS_TOUR
from members.models import Group
from members.models import Intervention
from members.models import LJPProposal
from members.models import Member
from members.models import NewMemberOnList
from members.models import WEEKDAYS
from members.pdf import render_docx
from members.pdf import render_path
from members.pdf import render_tex
from members.pdf import RENDER_TIMEOUT
from members.pdf import SOURCE
from members.pdf import TexRenderError
from members.pdf import without_images
from members.tests.api_documents import grant
from oauth2_provider.models import get_access_token_model
from oauth2_provider.models import get_application_model
from pypdf import PdfReader
from utils import mondays_until_nth

AccessToken = get_access_token_model()
Application = get_application_model()

SECRET = "KOMPASS-SECRET-FIXTURE-7f3a"


class SecretFileMixin:
    """A file with ``SECRET`` in it, and LaTeX trying to get it into a document.

    The paths are short, so that the payloads fit into the short fields.
    """

    def setUp(self):
        super().setUp()
        self.directory = tempfile.mkdtemp(prefix="k", dir="/tmp")
        self.addCleanup(shutil.rmtree, self.directory)
        with open(os.path.join(self.directory, "s.tex"), "w") as f:
            f.write(SECRET + "\n")
        self.secret = os.path.join(self.directory, "s")
        self.marker = os.path.join(self.directory, "w")
        self.read = r"\input{%s}" % self.secret
        self.shell = r"\immediate\write18{touch %s}" % self.marker
        self.loop = r"\def\x{\x}\x"
        self.payload = " ".join(
            [
                self.read,
                self.shell,
                self.loop,
                r"\csname { open close } back\slash",
                "a^b ~c #1 $x$ 100% &_ [0pt] <>|",
                "Zeile eins\n\nZeile zwei\x00 Ümläute ß é",
            ]
        )

    def assertTypesetSafely(self, text):
        self.assertNotIn(SECRET, text)
        self.assertFalse(os.path.exists(self.marker))
        # The LaTeX is in the document as text.
        self.assertIn("input", text)


def pdf_text(content):
    return "".join(page.extract_text() for page in PdfReader(BytesIO(content)).pages)


def docx_text(content):
    with zipfile.ZipFile(BytesIO(content)) as docx:
        return docx.read("word/document.xml").decode()


class DocumentInjectionApiTestCase(SecretFileMixin, TestCase):
    """The API documents of an excursion, with LaTeX in every field a user can fill."""

    def setUp(self):
        super().setUp()
        self.application = Application.objects.create(
            name="test-client",
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_PASSWORD,
            client_secret="test-secret",
        )
        self.viewer_user, self.viewer = make_member_user("viewer")
        # add_global_freizeit for the ad-hoc crisis intervention list.
        self.viewer_user = grant(
            self.viewer_user, "view_global_member", "view_group", "add_global_freizeit"
        )
        self.other = Member.objects.create(
            prename=self.loop,
            lastname="{ open ^ ~",
            street=self.read,
            town=r"back\slash }",
            phone_number=self.shell,
            comments=self.payload,
            birth_date=timezone.now().date(),
            email=settings.TEST_MAIL,
            gender=DIVERSE,
        )
        self.other.emergencycontact_set.create(
            prename=r"\csname", lastname="close }", phone_number=self.read
        )

    def auth(self):
        token, _ = AccessToken.objects.get_or_create(
            user=self.viewer_user,
            application=self.application,
            token="tok-viewer",
            defaults=dict(
                expires=timezone.now() + timezone.timedelta(days=1), scope="read write kompass-api"
            ),
        )
        return {"HTTP_AUTHORIZATION": f"Bearer {token.token}"}

    def post(self, path, **kwargs):
        started = time.monotonic()
        response = self.client.post(path, **kwargs, **self.auth())
        self.assertLess(time.monotonic() - started, RENDER_TIMEOUT)
        self.assertEqual(response.status_code, 200, body(response))
        return response.getvalue()

    def excursion(self):
        excursion = Freizeit.objects.create(
            name=self.loop,
            place=self.read,
            destination=self.shell,
            description=self.payload,
            tour_type=GEMEINSCHAFTS_TOUR,
            kilometers_traveled=10,
            difficulty=1,
            date=timezone.now(),
            end=timezone.now() + timezone.timedelta(days=1),
        )
        excursion.groups.add(Group.objects.create(name=r"{ \csname"))
        excursion.jugendleiter.add(self.viewer)
        NewMemberOnList.objects.create(
            member=self.other,
            content_type=ContentType.objects.get_for_model(Freizeit),
            object_id=excursion.pk,
            comments=self.payload,
        )
        proposal = LJPProposal.objects.create(
            excursion=excursion,
            title=self.read,
            goal_strategy=self.payload,
            category=LJPProposal.LJP_EDUCATIONAL,
            goal=LJPProposal.LJP_PARTICIPATION,
        )
        Intervention.objects.create(
            ljp_proposal=proposal, date_start=timezone.now(), duration=2, activity=self.payload
        )
        return excursion

    def test_adhoc_crisis_intervention_list(self):
        content = self.post(
            "/api/members/documents/crisis-intervention-list",
            data={
                "activity": self.loop,
                "place": self.read,
                "start_date": "2026-07-12",
                "end_date": "2026-07-12",
                "description": self.payload,
                "member_ids": [self.other.pk],
            },
            content_type="application/json",
        )
        self.assertTypesetSafely(pdf_text(content))

    def test_excursion_documents(self):
        excursion = self.excursion()
        for document in ["crisis-intervention-list", "notes-list", "seminar-report-costs"]:
            with self.subTest(document):
                content = self.post(f"/api/members/documents/excursions/{excursion.pk}/{document}")
                self.assertTypesetSafely(pdf_text(content))

    def test_seminar_report_docx(self):
        excursion = self.excursion()
        content = self.post(f"/api/members/documents/excursions/{excursion.pk}/seminar-report-docx")
        self.assertTypesetSafely(docx_text(content))


class SandboxTestCase(SecretFileMixin, TestCase):
    """LaTeX that is not escaped, as if the escaping were circumvented."""

    def checklist(self, header):
        group = Group.objects.create(name="Gruppe", show_website=True)
        member = Member.objects.create(
            prename="Kim",
            lastname="Test",
            birth_date=timezone.now().date(),
            email=settings.TEST_MAIL,
            gender=DIVERSE,
        )
        member.group.add(group)
        context = dict(
            groups=Group.objects.filter(pk=group.pk),
            settings=settings,
            week_range=range(2),
            member_range=range(2),
            dates=mondays_until_nth(2),
            weekdays=[entry[1] for entry in WEEKDAYS],
            header_text=TexSafe(header),
        )
        return render_tex("Checkliste", "members/group_checklist.tex", context, save_only=True)

    def test_trusted_latex_is_typeset(self):
        filename = self.checklist(r"Kreuz ($\times$) \textbf{fett}")
        with open(media_path(filename), "rb") as f:
            self.assertIn("fett", pdf_text(f.read()))

    def test_no_file_outside_the_render_directory(self):
        with self.assertRaises(TexRenderError), self.assertLogs("members.pdf", "ERROR") as logs:
            self.checklist(r"\input{%s}" % self.secret)
        self.assertIn("openin_any = p", "\n".join(logs.output))

    def test_no_file_written_outside_the_render_directory(self):
        with self.assertRaises(TexRenderError), self.assertLogs("members.pdf", "ERROR"):
            self.checklist(
                r"\immediate\openout5=%s \immediate\write5{x}\immediate\closeout5" % self.marker
            )
        self.assertFalse(os.path.exists(self.marker))

    def test_no_shell_escape(self):
        filename = self.checklist(r"\immediate\write18{touch %s}" % self.marker)
        self.assertTrue(os.path.exists(media_path(filename)))
        self.assertFalse(os.path.exists(self.marker))

    def test_endless_macro_is_killed(self):
        started = time.monotonic()
        with (
            mock.patch("members.pdf.RENDER_TIMEOUT", 2),
            self.assertRaises(TexRenderError),
            self.assertLogs("members.pdf", "ERROR") as logs,
        ):
            self.checklist(r"\def\x{\x}\x")
        self.assertLess(time.monotonic() - started, 30)
        self.assertIn("Killed after 2 s.", "\n".join(logs.output))

    def test_pandoc_sandbox(self):
        """pandoc reads no file and no image the LaTeX names."""
        logo = os.path.join(settings.DEFAULT_STATIC_PATH, "general/img/dav_logo_sektion.png")

        def hostile_tex(name, template_path, context, date=None):
            filename = render_path(name, date=date)
            source = os.path.join(os.path.dirname(filename), SOURCE + ".tex")
            with open(media_path(source), "w") as f:
                f.write(
                    "\\documentclass{article}\\begin{document}\n"
                    "Vorher \\input{%s} \\include{%s}\n"
                    "\\includegraphics{%s}\n"
                    "Nachher\n\\end{document}\n" % (self.secret, self.secret[:-4], logo)
                )
            return filename

        with mock.patch("members.pdf.generate_tex", side_effect=hostile_tex):
            filename = render_docx("Bericht", "members/seminar_report_docx.tex", {}, save_only=True)
        with zipfile.ZipFile(media_path(filename)) as docx:
            text = docx.read("word/document.xml").decode()
            media = [name for name in docx.namelist() if name.startswith("word/media/")]
        self.assertIn("Vorher", text)
        self.assertIn("Nachher", text)
        self.assertNotIn(SECRET, text)
        self.assertEqual(media, [])

    def test_pandoc_failure(self):
        with (
            mock.patch("members.pdf.RENDER_TIMEOUT", 0),
            self.assertRaises(TexRenderError),
            self.assertLogs("members.pdf", "ERROR"),
        ):
            render_docx("Bericht", "members/seminar_report_docx.tex", {"memberlist": None})

    def test_without_images(self):
        image = {
            "t": "Image",
            "c": [["id", [], []], [{"t": "Str", "c": "Logo"}], ["/etc/logo.png", ""]],
        }
        document = {"meta": {}, "blocks": [{"t": "Para", "c": [image, {"t": "Space"}]}]}
        self.assertEqual(
            without_images(document),
            {
                "meta": {},
                "blocks": [
                    {
                        "t": "Para",
                        "c": [
                            {"t": "Span", "c": [["id", [], []], [{"t": "Str", "c": "Logo"}]]},
                            {"t": "Space"},
                        ],
                    }
                ],
            },
        )
