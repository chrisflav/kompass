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

from contrib.media import ensure_media_dir
from contrib.media import media_dir
from contrib.media import media_path
from contrib.tex import TexSafe
from django.conf import settings
from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.template import engines
from django.test import Client
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from finance.models import Bill
from finance.models import Statement
from members.models import DIVERSE
from members.models import Freizeit
from members.models import GEMEINSCHAFTS_TOUR
from members.models import Group
from members.models import Intervention
from members.models import LJPProposal
from members.models import Member
from members.models import MemberNoteList
from members.models import NewMemberOnList
from members.models import WEEKDAYS
from members.pdf import render_docx
from members.pdf import render_tex
from members.pdf import RENDER_TIMEOUT
from members.pdf import SOURCE
from members.pdf import TexRenderError
from members.pdf import without_images
from members.tests.api_documents import grant
from members.tests.api_documents import make_member_user
from oauth2_provider.models import get_access_token_model
from oauth2_provider.models import get_application_model
from pypdf import PdfReader
from utils import mondays_until_nth
from utils import normalize_filename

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


class HostileDataMixin(SecretFileMixin):
    """A member and an excursion with LaTeX in every field a user can fill."""

    def setUp(self):
        super().setUp()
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

    def timed(self, request, *args, **kwargs):
        started = time.monotonic()
        response = request(*args, **kwargs)
        self.assertLess(time.monotonic() - started, RENDER_TIMEOUT)
        self.assertEqual(response.status_code, 200, response.content[:500])
        return response.content

    def excursion(self):
        excursion = Freizeit.objects.create(
            # The excursion's name starts the file name of the crisis intervention list.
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
        excursion.jugendleiter.add(self.other)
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

    def statement(self, excursion):
        statement = Statement.objects.create(
            short_description=self.read,
            explanation=self.payload,
            night_cost=0,
            excursion=excursion,
            ljp_to=self.other,
        )
        Bill.objects.create(
            statement=statement,
            short_description=self.loop,
            explanation=self.payload,
            amount=10,
            paid_by=self.other,
            costs_covered=True,
        )
        Statement.objects.filter(pk=statement.pk).update(status=Statement.CONFIRMED)
        return statement


class DocumentInjectionApiTestCase(HostileDataMixin, TestCase):
    """The API documents, with LaTeX in every field a user can fill."""

    def setUp(self):
        super().setUp()
        self.application = Application.objects.create(
            name="test-client",
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_PASSWORD,
            client_secret="test-secret",
        )
        self.viewer_user, self.viewer = make_member_user("viewer")
        self.viewer_user = grant(self.viewer_user, "view_global_member", "view_group")

    def auth(self):
        token, _ = AccessToken.objects.get_or_create(
            user=self.viewer_user,
            application=self.application,
            token="tok-viewer",
            defaults=dict(expires=timezone.now() + timezone.timedelta(days=1), scope="read write"),
        )
        return {"HTTP_AUTHORIZATION": f"Bearer {token.token}"}

    def post(self, path, **kwargs):
        return self.timed(self.client.post, path, **kwargs, **self.auth())

    def excursion(self):
        excursion = super().excursion()
        excursion.jugendleiter.add(self.viewer)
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

    def test_note_list_summary(self):
        notelist = MemberNoteList.objects.create(title=self.read)
        NewMemberOnList.objects.create(
            member=self.other, memberlist=notelist, comments=self.payload
        )
        content = self.post(f"/api/members/documents/note-lists/{notelist.pk}/summary")
        self.assertTypesetSafely(pdf_text(content))

    def test_group_checklist(self):
        group = Group.objects.create(name=self.read, show_website=True)
        # ticket_no holds at most 20 characters, too few for ``self.shell``.
        # The digits in it reach the barcode, so this goes through that branch.
        self.other.ticket_no = r"\input{1}\write18{2}"
        self.assertLessEqual(
            len(self.other.ticket_no), Member._meta.get_field("ticket_no").max_length
        )
        self.other.save()
        self.other.group.add(group)
        content = self.post("/api/members/documents/groups/checklist")
        self.assertTypesetSafely(pdf_text(content))

    def test_statement_summary(self):
        statement = self.statement(self.excursion())
        self.viewer_user.user_permissions.add(
            Permission.objects.get(codename="may_manage_confirmed_statements")
        )
        content = self.timed(
            self.client.get,
            f"/api/finance/documents/statements/{statement.pk}/summary",
            **self.auth(),
        )
        self.assertTypesetSafely(pdf_text(content))


class DocumentInjectionAdminTestCase(HostileDataMixin, TestCase):
    """The same documents, generated from the Django admin."""

    def setUp(self):
        super().setUp()
        User.objects.create_superuser(username="superuser", password="secret")
        self.admin = Client()
        self.admin.login(username="superuser", password="secret")

    def test_excursion_documents(self):
        excursion = self.excursion()
        for name in ["crisis_intervention_list", "notes_list"]:
            with self.subTest(name):
                url = reverse(f"admin:members_freizeit_{name}", args=(excursion.pk,))
                content = self.timed(self.admin.post, url, {name: "hoho"})
                self.assertTypesetSafely(pdf_text(content))
        url = reverse(
            "admin:members_freizeit_download_ljp_costs_participants", args=(excursion.pk,)
        )
        self.assertTypesetSafely(pdf_text(self.timed(self.admin.get, url)))
        url = reverse("admin:members_freizeit_download_ljp_report_docx", args=(excursion.pk,))
        self.assertTypesetSafely(docx_text(self.timed(self.admin.get, url)))

    def test_note_list_summary(self):
        notelist = MemberNoteList.objects.create(title=self.read)
        NewMemberOnList.objects.create(
            member=self.other, memberlist=notelist, comments=self.payload
        )
        url = reverse("admin:members_membernotelist_summary", args=(notelist.pk,))
        self.assertTypesetSafely(pdf_text(self.timed(self.admin.post, url, {"summary": "hoho"})))

    def test_group_checklist(self):
        group = Group.objects.create(name=self.read, show_website=True)
        self.other.group.add(group)
        url = reverse("admin:members_group_action")
        content = self.timed(self.admin.post, url, {"group_checklist": ""})
        self.assertTypesetSafely(pdf_text(content))

    def test_statement_summary(self):
        statement = self.statement(self.excursion())
        url = reverse("admin:finance_statement_summary", args=(statement.pk,))
        self.assertTypesetSafely(pdf_text(self.timed(self.admin.get, url)))

    def test_crisis_intervention_list_by_mail(self):
        """The nightly task renders the same list and attaches it to a mail."""
        filename = self.excursion().crisis_intervention_list_pdf(save_only=True)
        with open(media_path(filename), "rb") as f:
            self.assertTypesetSafely(pdf_text(f.read()))


class RegistrationFormInjectionTestCase(HostileDataMixin, TestCase):
    """The public registration form, filled in by whoever has the link.

    A section provides its own ``members/registration_form.tex`` in the
    configuration directory; it is rendered by the same engine.
    """

    def setUp(self):
        super().setUp()
        templates = tempfile.mkdtemp(prefix="tpl", dir="/tmp")
        self.addCleanup(shutil.rmtree, templates)
        os.makedirs(os.path.join(templates, "members"))
        with open(os.path.join(templates, "members", "registration_form.tex"), "w") as f:
            f.write(
                "{% load tex_extras %}\\documentclass{article}\\begin{document}\n"
                "{{ member.name }} \\\\ {{ member.address_multiline }} \\\\ "
                "{{ member.phone_number }} \\\\ {{ member.comments|esc_all }}\n"
                "\\end{document}\n"
            )
        engine = engines["tex"].engine
        patcher = mock.patch.object(engine, "dirs", [templates])
        patcher.start()
        self.addCleanup(patcher.stop)
        for loader in engine.template_loaders:
            loader.reset()
            self.addCleanup(loader.reset)
        self.other.upload_registration_form_key = "hostilekey"
        self.other.save()

    def test_view(self):
        url = reverse("members:download_registration_form") + "?key=hostilekey"
        self.assertTypesetSafely(pdf_text(self.timed(self.client.get, url)))

    def test_api(self):
        content = self.timed(self.client.get, "/api/members/public/registration-form/hostilekey")
        self.assertTypesetSafely(pdf_text(content))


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

    def test_no_file_outside_the_working_directory(self):
        with self.assertRaises(TexRenderError), self.assertLogs("members.pdf", "ERROR") as logs:
            self.checklist(r"\input{%s}" % self.secret)
        self.assertIn("openin_any = p", "\n".join(logs.output))

    def test_no_file_written_outside_the_working_directory(self):
        with self.assertRaises(TexRenderError), self.assertLogs("members.pdf", "ERROR"):
            self.checklist(
                r"\immediate\openout5=%s \immediate\write5{x}\immediate\closeout5" % self.marker
            )
        self.assertFalse(os.path.exists(self.marker))

    def test_no_shell_escape(self):
        filename = self.checklist(r"\immediate\write18{touch %s}" % self.marker)
        self.assertTrue(os.path.exists(media_path(filename)))
        self.assertFalse(os.path.exists(self.marker))

    def test_working_directory_is_removed(self):
        """Nothing of a render is left but the document, whether it worked or not."""

        def working_directories():
            return [entry for entry in os.listdir(media_dir()) if entry.startswith("render-")]

        ensure_media_dir()
        before = working_directories()
        filename = self.checklist("fertig")
        self.assertEqual(os.path.dirname(filename), "")
        self.assertTrue(os.path.exists(media_path(filename)))
        with self.assertRaises(TexRenderError), self.assertLogs("members.pdf", "ERROR"):
            self.checklist(r"\undefinedcommand")
        self.assertEqual(working_directories(), before)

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
            ensure_media_dir()
            workdir = tempfile.mkdtemp(prefix="render-", dir=media_dir())
            with open(os.path.join(workdir, SOURCE + ".tex"), "w") as f:
                f.write(
                    "\\documentclass{article}\\begin{document}\n"
                    "Vorher \\input{%s} \\include{%s}\n"
                    "\\includegraphics{%s}\n"
                    "Nachher\n\\end{document}\n" % (self.secret, self.secret[:-4], logo)
                )
            return normalize_filename(name, date=date), workdir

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
