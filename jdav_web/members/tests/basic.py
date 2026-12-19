import datetime
import math
import os
import os.path
import tempfile
from io import BytesIO
from unittest import mock

from contrib.media import serve_media
from contrib.testing import fake_renderer
from contrib.testing import image_bytes
from contrib.testing import jpeg_upload
from contrib.testing import mpo_bytes
from contrib.testing import pdf_upload
from django import template
from django.conf import settings
from django.contrib.auth.models import User
from django.core import mail
from django.template import engines
from django.test import Client
from django.test import override_settings
from django.test import TestCase
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from finance.models import Statement
from finance.testing import answer
from mailer.models import EmailAddress
from mailer.models import Message
from members.excel import generate_ljp_vbk
from members.models import ActivityCategory
from members.models import annotate_activity_score
from members.models import AUSBILDUNGS_TOUR
from members.models import DIVERSE
from members.models import EmergencyContact
from members.models import FAHRGEMEINSCHAFT_ANREISE
from members.models import FEMALE
from members.models import Freizeit
from members.models import FUEHRUNGS_TOUR
from members.models import GEMEINSCHAFTS_TOUR
from members.models import Group
from members.models import Intervention
from members.models import InvitationToGroup
from members.models import Klettertreff
from members.models import KlettertreffAttendee
from members.models import LJPProposal
from members.models import MALE
from members.models import Member
from members.models import MemberDocument
from members.models import MemberNoteList
from members.models import MemberTraining
from members.models import MemberUnconfirmedProxy
from members.models import MemberWaitingList
from members.models import MUSKELKRAFT_ANREISE
from members.models import NewMemberOnList
from members.models import OEFFENTLICHE_ANREISE
from members.models import PermissionGroup
from members.models import PermissionMember
from members.models import TrainingCategory
from members.models import WEEKDAYS
from members.pdf import discard_render
from members.pdf import fill_pdf_form
from members.pdf import find_template
from members.pdf import keep_only
from members.pdf import media_path
from members.pdf import new_render_dir
from members.pdf import pdf_add_attachments
from members.pdf import render_docx
from members.pdf import render_tex
from members.pdf import render_tex_with_attachments
from members.pdf import scale_pdf_page_to_a4
from members.pdf import scale_pdf_to_a4
from members.pdf import TexRenderError
from members.tests.utils import add_memberonlist_by_age
from members.tests.utils import add_memberonlist_by_local
from members.tests.utils import BasicMemberTestCase
from members.tests.utils import cleanup_excursion
from members.tests.utils import create_custom_user
from members.tests.utils import REGISTRATION_DATA
from members.tests.utils import WAITER_DATA
from PIL import Image
from pypdf import PageObject
from pypdf import PdfReader
from pypdf import PdfWriter
from utils import mondays_until_nth
from utils import normalize_filename

EMERGENCY_CONTACT_DATA = {
    "emergencycontact_set-TOTAL_FORMS": "1",
    "emergencycontact_set-INITIAL_FORMS": "0",
    "emergencycontact_set-MIN_NUM_FORMS": "1",
    "emergencycontact_set-MAX_NUM_FORMS": "1000",
    "emergencycontact_set-0-prename": "Papa",
    "emergencycontact_set-0-lastname": "Wulter",
    "emergencycontact_set-0-email": settings.TEST_MAIL,
    "emergencycontact_set-0-phone_number": "-49 124125",
    "emergencycontact_set-0-id": "",
    "emergencycontact_set-0-DELETE": "",
    "emergencycontact_set-0-member": "",
}


def may_list(member, other):
    """Whether ``member`` may list ``other``, read off the permissions one by one.

    The reference ``filter_queryset_by_permissions`` is compared against.
    """
    if member.pk == other.pk:
        return True

    holders = [member] + list(member.group.all())
    for holder in holders:
        if not hasattr(holder, "permissions"):
            continue
        if other in holder.permissions.list_members.all():
            return True
        if any(gr in other.group.all() for gr in holder.permissions.list_groups.all()):
            return True

    return False


class MemberTestCase(BasicMemberTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        p1 = PermissionMember.objects.create(member=cls.fritz)
        p1.list_members.add(cls.lara)
        p1.view_members.add(cls.lara)
        p1.change_members.add(cls.lara)
        p1.delete_members.add(cls.lara)
        p1.list_groups.add(cls.spiel)
        p1.view_groups.add(cls.spiel)
        p1.change_groups.add(cls.spiel)
        p1.delete_groups.add(cls.spiel)
        cls.ja = Group.objects.create(name="Jugendausschuss")
        cls.peter = Member.objects.create(
            prename="Peter",
            lastname="Keks",
            birth_date=timezone.now().date(),
            email=settings.TEST_MAIL,
            gender=MALE,
            street="Peters Street 123",
            town="Peters Town",
            plz="3515 AJ",
            phone_number="+49 124125125",
        )
        cls.anna = Member.objects.create(
            prename="Anna",
            lastname="Keks",
            birth_date=timezone.now().date(),
            email=settings.TEST_MAIL,
            gender=FEMALE,
            good_conduct_certificate_presented_date=timezone.now().date(),
        )
        img = jpeg_upload("image.jpg")
        pdf = pdf_upload("form.pdf")
        cls.lisa = Member.objects.create(
            prename="Lisa",
            lastname="Keks",
            birth_date=timezone.now().date(),
            email=settings.TEST_MAIL,
            gender=DIVERSE,
            image=img,
            registration_form=pdf,
        )
        cls.lisa.confirmed_mail, cls.lisa.confirmed_alternative_mail = True, True
        cls.peter.group.add(cls.ja)
        cls.anna.group.add(cls.ja)
        cls.lisa.group.add(cls.ja)
        cls.ex = Freizeit.objects.create(
            name="Wild trip",
            kilometers_traveled=120,
            tour_type=GEMEINSCHAFTS_TOUR,
            tour_approach=MUSKELKRAFT_ANREISE,
            difficulty=1,
            date=timezone.localtime(),
        )
        cls.ex.jugendleiter.add(cls.fritz)
        cls.ex.save()
        p2 = PermissionGroup.objects.create(group=cls.ja)
        p2.list_members.add(cls.lara)
        p2.view_members.add(cls.lara)
        p2.change_members.add(cls.lara)
        p2.delete_members.add(cls.lara)
        p2.list_groups.add(cls.ja)
        p2.list_groups.add(cls.spiel)
        p2.view_groups.add(cls.spiel)
        p2.change_groups.add(cls.spiel)
        p2.delete_groups.add(cls.spiel)

    def test_may(self):
        self.assertTrue(may_list(self.fritz, self.lara))
        self.assertTrue(self.fritz.may_view(self.lara))
        self.assertTrue(self.fritz.may_change(self.lara))
        self.assertTrue(self.fritz.may_delete(self.lara))
        self.assertTrue(may_list(self.fritz, self.fridolin))
        self.assertTrue(self.fritz.may_view(self.fridolin))
        self.assertTrue(self.fritz.may_change(self.fridolin))
        self.assertTrue(self.fritz.may_delete(self.fridolin))
        self.assertFalse(self.fritz.may_view(self.anna))

        # every member should be able to list, view and change themselves
        for member in Member.objects.all():
            self.assertTrue(may_list(member, member))
            self.assertTrue(member.may_view(member))
            self.assertTrue(member.may_change(member))
            self.assertTrue(member.may_delete(member))

        # every member of Jugendausschuss should be able to view every other member of Jugendausschuss
        for member in self.ja.member_set.all():
            self.assertTrue(may_list(member, self.fridolin))
            self.assertTrue(member.may_view(self.fridolin))
            self.assertTrue(member.may_view(self.lara))
            self.assertTrue(member.may_change(self.lara))
            self.assertTrue(member.may_change(self.fridolin))
            self.assertTrue(member.may_delete(self.lara))
            self.assertTrue(member.may_delete(self.fridolin))
            for other in self.ja.member_set.all():
                self.assertTrue(may_list(member, other))
                if member != other:
                    self.assertFalse(member.may_view(other))
                    self.assertFalse(member.may_change(other))
                    self.assertFalse(member.may_delete(other))

    def test_filter_queryset(self):
        # lise may only list herself
        self.assertEqual(set(self.lise.filter_queryset_by_permissions(model=Member)), {self.lise})

        for member in Member.objects.all():
            # passing the empty queryset as starting queryset, should give the empty queryset back
            self.assertEqual(
                member.filter_queryset_by_permissions(Member.objects.none(), model=Member).count(),
                0,
            )
            # passing all objects as start queryset should give the same result as not giving any start queryset
            self.assertEqual(
                set(member.filter_queryset_by_permissions(Member.objects.all(), model=Member)),
                set(member.filter_queryset_by_permissions(model=Member)),
            )

    def test_filter_members_by_permissions(self):
        qs = Member.objects.all()
        qs_a = self.anna.filter_members_by_permissions(qs, annotate=True)
        # Anna may list Peter, because Peter is also in the Jugendausschuss.
        self.assertIn(self.peter, qs_a)
        # Anna may not view Peter.
        self.assertNotIn(self.peter, qs_a.filter(_viewable=True))

    def test_filter_messages_by_permissions(self):
        good = Message.objects.create(
            subject="Good message", content="This is a test message", created_by=self.fritz
        )
        Message.objects.create(subject="Bad message", content="This is a test message")
        self.assertQuerySetEqual(
            self.fritz.filter_messages_by_permissions(Message.objects.all()), [good], ordered=False
        )

    def test_filter_statements_by_permissions(self):
        st1 = Statement.objects.create(created_by=self.fritz, inputs={"night_cost": "42"})
        st2 = Statement.objects.create(excursion=self.ex, inputs={"night_cost": "42"})
        Statement.objects.create(inputs={"night_cost": "42"})
        qs = Statement.objects.all()
        self.assertQuerySetEqual(
            self.fritz.filter_statements_by_permissions(qs), [st1, st2], ordered=False
        )

    def test_filter_waiters_by_permissions(self):
        waiter = MemberWaitingList.objects.create(**WAITER_DATA)
        MemberWaitingList.objects.create(**WAITER_DATA)
        InvitationToGroup.objects.create(group=self.alp, waiter=waiter)
        qs = MemberWaitingList.objects.all()
        self.assertQuerySetEqual(
            self.lise.filter_waiters_by_permissions(qs), [waiter], ordered=False
        )

    def test_annotate_view_permissions(self):
        qs = Member.objects.all()
        # if the model is not Member, the queryset should not change
        self.assertQuerySetEqual(
            self.fritz.annotate_view_permission(qs, MemberWaitingList), qs, ordered=False
        )

        # Fritz can't view Anna.
        qs_a = self.fritz.annotate_view_permission(qs, Member)
        self.assertNotIn(self.anna, qs_a.filter(_viewable=True))

        # Anna can't view Fritz.
        qs_a = self.anna.annotate_view_permission(qs, Member)
        self.assertNotIn(self.fritz, qs_a.filter(_viewable=True))

    def test_compare_filter_queryset_may_list(self):
        # filter_queryset and filtering manually by may_list should be the same
        for member in Member.objects.all():
            s1 = set(member.filter_queryset_by_permissions(model=Member))
            s2 = {other for other in Member.objects.all() if may_list(member, other)}
            self.assertEqual(s1, s2)

    def test_image_visible(self):
        url = self.lisa.image.url
        c = Client()
        response = c.get("/de" + url)
        self.assertEqual(
            response.status_code, 302, "Members images should not be visible without login."
        )

        self.ja.show_website = True
        self.ja.save()
        self.ja.leiters.add(self.lisa)
        response = c.get("/de" + url)
        self.assertEqual(
            response.status_code,
            200,
            "Images of youth leaders on the website should be visible without login.",
        )

    def test_registration_form_not_visible(self):
        url = self.lisa.registration_form.url
        c = Client()
        response = c.get("/de" + url)
        self.assertEqual(
            response.status_code,
            302,
            "Members registration forms should not be visible without login.",
        )

        User.objects.create_user(username="user", password="secret", is_staff=True)
        res = c.login(username="user", password="secret")
        assert res
        response = c.get("/de" + url)
        self.assertEqual(
            response.status_code,
            404,
            "Members registration forms should not be visible to any staff.",
        )

        User.objects.create_superuser(username="superuser", password="secret")
        res = c.login(username="superuser", password="secret")
        assert res
        response = c.get("/de" + url)
        self.assertEqual(
            response.status_code,
            200,
            "Members registration forms should be visible to who may view the member.",
        )

    def test_suggested_username(self):
        self.fritz.prename = "Päter"
        self.fritz.lastname = "Püt er"
        self.assertEqual(self.fritz.suggested_username(), "paeter.puet_er")

    def test_place(self):
        self.assertIn(self.peter.plz, self.peter.place)

    def test_address(self):
        self.assertIn(self.peter.street, self.peter.address)
        self.assertEqual("---", self.lisa.address)

        self.assertIn(self.peter.street, self.peter.address_multiline)
        self.assertIn("\\linebreak", self.peter.address_multiline)
        self.assertEqual("---", self.lisa.address_multiline)

    def test_good_conduct_certificate_valid(self):
        self.assertFalse(self.peter.good_conduct_certificate_valid())
        self.assertTrue(self.anna.good_conduct_certificate_valid())
        delta = datetime.timedelta(days=2 * settings.MAX_AGE_GOOD_CONDUCT_CERTIFICATE_MONTHS * 30)
        self.anna.good_conduct_certificate_presented_date -= delta
        self.assertFalse(self.anna.good_conduct_certificate_valid())

    def test_generate_key(self):
        key = self.peter.generate_key()
        p = Member.objects.get(pk=self.peter.pk)
        self.assertEqual(key, p.unsubscribe_key)

    def test_unsubscribe(self):
        key = self.peter.generate_key()
        self.assertTrue(self.peter.unsubscribe(key))
        self.assertFalse(self.lisa.unsubscribe(key))

        p = Member.objects.get(pk=self.peter.pk)
        self.assertFalse(p.gets_newsletter)

    def test_contact_phone_number(self):
        self.assertEqual(self.peter.phone_number, self.peter.contact_phone_number)
        self.assertEqual("---", self.lisa.contact_phone_number)

    def test_contact_email(self):
        self.assertEqual(self.peter.email, self.peter.contact_email)

    def test_username(self):
        self.assertEqual(self.peter.username, self.peter.suggested_username())
        u = User.objects.create_user(username="user", password="secret", is_staff=True)
        self.peter.user = u
        self.assertEqual(self.peter.username, "user")

    def test_association_email(self):
        self.assertIn(settings.DOMAIN, self.peter.association_email)

    def test_registration_complete(self):
        # this is currently a dummy that always returns True
        self.assertTrue(self.peter.registration_complete())

    def test_unconfirm(self):
        self.assertTrue(self.peter.confirmed)
        self.peter.unconfirm()
        self.assertFalse(self.peter.confirmed)

    def test_generate_upload_registration_form_key(self):
        self.peter.generate_upload_registration_form_key()
        self.assertIsNotNone(self.peter.upload_registration_form_key)

    def test_has_internal_email(self):
        self.peter.email = "foobar"
        self.assertFalse(self.peter.has_internal_email())

    def test_invite_as_user(self):
        # sucess
        self.assertTrue(self.lara.has_internal_email())
        self.lara.user = None
        u = User.objects.create_user(username="user", password="secret", is_staff=True)
        self.assertTrue(self.lara.invite_as_user(u))
        self.assertEqual(self.lara.invite_as_user_key_issuer, u)

        # failure: already has user data
        self.lara.user = u
        self.assertFalse(self.lara.invite_as_user(u))

        # failure: no internal email
        self.peter.email = "foobar"
        self.assertFalse(self.peter.invite_as_user(u))

    def test_request_password_reset(self):
        u = User.objects.create_user(username="user", password="secret", is_staff=True)
        self.peter.user = u
        # failure: no internal email
        self.peter.email = "foobar"
        self.assertFalse(self.peter.request_password_reset(u))

    def test_birth_date_str(self):
        self.fritz.birth_date = None
        self.assertEqual(self.fritz.birth_date_str, "---")
        date = timezone.now().date()
        self.fritz.birth_date = date
        self.assertEqual(self.fritz.birth_date_str, date.strftime("%d.%m.%Y"))

    def test_gender_str(self):
        self.assertGreater(len(self.fritz.gender_str), 0)

    def test_create_from_registration(self):
        self.lisa.confirmed = False
        # Lisa's registration is ready, no more mail requests needed
        self.assertFalse(self.lisa.create_from_registration(None, self.alp))
        # After creating from registration, Lisa should be unconfirmed.
        self.assertFalse(self.lisa.confirmed)

    def test_validate_registration_form(self):
        self.lisa.confirmed = False
        self.assertIsNotNone(self.lisa.registration_form)
        self.assertIsNone(self.lisa.validate_registration_form())

    def test_send_upload_registration_form_link(self):
        self.assertEqual(self.lisa.upload_registration_form_key, "")
        self.assertIsNone(self.lisa.send_upload_registration_form_link())

    def test_demote_to_waiter(self):
        applied = timezone.now() - timezone.timedelta(days=30)
        self.lisa.waitinglist_application_date = applied
        pk = self.lisa.pk
        self.lisa.demote_to_waiter()
        self.assertFalse(Member.objects.filter(pk=pk).exists())
        waiter = MemberWaitingList.objects.get(prename="Lisa", lastname="Keks")
        self.assertEqual(waiter.email, settings.TEST_MAIL)
        self.assertEqual(waiter.birth_date, self.lisa.birth_date)
        # A member who came from the waiting list keeps their original application date.
        self.assertEqual(waiter.application_date, applied)

    def test_filter_queryset_by_permissions_message(self):
        """Test filtering of Message objects via filter_queryset_by_permissions"""
        message = Message.objects.create(
            subject="Test Message", content="Content", created_by=self.fritz
        )
        queryset = Message.objects.all()
        filtered = self.fritz.filter_queryset_by_permissions(queryset=queryset, model=Message)
        self.assertQuerySetEqual(filtered, [message], ordered=False)


def spy_render_dirs():
    """Patch ``new_render_dir`` to record the render directories it hands out."""
    created = []

    def record():
        created.append(new_render_dir())
        return created[-1]

    return mock.patch("members.pdf.new_render_dir", side_effect=record), created


class PDFTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ex = Freizeit.objects.create(
            name="Wild & ‬_törip",
            kilometers_traveled=120,
            tour_type=GEMEINSCHAFTS_TOUR,
            tour_approach=MUSKELKRAFT_ANREISE,
            difficulty=1,
        )
        cls.note = MemberNoteList.objects.create(title="Coolß! ‬löst")
        cls.cat = ActivityCategory.objects.create(name="Climbing", description="Climbing")
        ActivityCategory.objects.create(name="Walking", description="Climbing")
        cls.ex.activity.add(cls.cat)
        cls.ex.save()
        for i in range(15):
            m = Member.objects.create(
                prename="Liääüuße {}".format(i),
                lastname="Walter&co ‬: _ kg &",
                birth_date=timezone.now().date(),
                email=settings.TEST_MAIL,
                gender=FEMALE,
            )
            NewMemberOnList.objects.create(member=m, comments="a" * i, memberlist=cls.ex)
            NewMemberOnList.objects.create(member=m, comments="a" * i, memberlist=cls.note)

    def _assert_file_exists(self, fp):
        self.assertTrue(
            os.path.isfile(media_path(fp)), "{fp} does not exist after generating it.".format(fp=fp)
        )

    def _test_render_tex(self, template, context):
        fp = render_tex("Foo Bar", template, context, save_only=True)
        self._assert_file_exists(fp)
        return fp

    def _test_fill_pdf(self, template, context):
        fp = fill_pdf_form("Foo Bar", template, context, save_only=True)
        self._assert_file_exists(fp)

    def test_invalid_template(self):
        self.assertRaises(template.TemplateDoesNotExist, find_template, "foobar")

    def test_seminar_report(self):
        context = dict(memberlist=self.ex, settings=settings, mode="basic")
        self._test_render_tex("members/seminar_report.tex", context)

    def test_notes_list(self):
        people, skills = self.ex.skill_summary
        context = dict(memberlist=self.ex, people=people, skill=skills, settings=settings)
        self._test_render_tex("members/notes_list.tex", context)

    def test_crisis_intervention_list(self):
        context = dict(memberlist=self.ex, settings=settings)
        self._test_render_tex("members/crisis_intervention_list.tex", context)

    def test_group_checklist_rows_hold_together(self):
        """No line inside the checklist's table may render blank.

        TeX reads a blank or whitespace-only line as a paragraph break; between
        a row's ``\\`` and the next ``\\midrule``, current LaTeX then gets the
        row heights wrong. With the name cell's old negative space, every name
        slid into the row below, struck through by its rule. Both had to go;
        this guards the blank lines, which the template tags left behind. The
        layout itself (a long name wraps and makes its row taller) shows only
        in the PDF.
        """
        group = Group.objects.create(name="Klettergruppe", show_website=True, weekday=2)
        # A name long enough to wrap, with a barcode; a member without a ticket.
        people = [("Maximilian-Alexander", "Schneider-Hohenberg", "123 45"), ("Kim", "Test", "")]
        for prename, lastname, ticket_no in people:
            member = Member.objects.create(
                prename=prename,
                lastname=lastname,
                birth_date=timezone.now().date(),
                email=settings.TEST_MAIL,
                gender=FEMALE,
                ticket_no=ticket_no,
            )
            member.group.add(group)
        group.leiters.add(member)
        context = dict(
            groups=Group.objects.filter(pk=group.pk),
            settings=settings,
            week_range=range(3),
            member_range=range(4),
            dates=mondays_until_nth(3),
            weekdays=[entry[1] for entry in WEEKDAYS],
            header_text="",
        )
        source = engines["tex"].get_template("members/group_checklist.tex").render(context)
        table = source[source.index("\\begin{tabularx}") : source.index("\\end{tabularx}")]
        self.assertEqual([line for line in table.splitlines() if not line.strip()], [])
        self.assertIn("\\barcode", table)
        self.assertIn("\\textbf{JL}", table)
        self._assert_file_exists(
            render_tex("Checkliste", "members/group_checklist.tex", context, save_only=True)
        )

    def test_render_tex_without_pages(self):
        """A run that typesets nothing must not pass for a rendered PDF.

        The group checklist puts every group on a page of its own, so without
        groups pdflatex reaches the end of an empty document: it reports "No
        pages of output", exits 0 and leaves a zero-byte .pdf behind. Serving
        that file hands the browser a PDF it cannot open.
        """
        context = dict(
            groups=[],
            settings=settings,
            week_range=range(1),
            member_range=range(1),
            dates=mondays_until_nth(1),
            weekdays=[entry[1] for entry in WEEKDAYS],
            header_text="",
        )
        with self.assertRaises(TexRenderError):
            render_tex("Leere Checkliste", "members/group_checklist.tex", context, save_only=True)

    def test_sjr_application(self):
        context = self.ex.sjr_application_fields()
        self._test_fill_pdf("members/sjr_template.pdf", context)

    def test_render_docx_save_only(self):
        """Test render_docx with save_only=True"""
        context = dict(memberlist=self.ex, settings=settings, mode="basic")
        fp = render_docx("Test DOCX", "members/seminar_report.tex", context, save_only=True)
        self.assertIsInstance(fp, str)
        self.assertTrue(fp.endswith(".docx"))

    def test_render_leaves_process_cwd_alone(self):
        """Rendering must not change the process's working directory.

        uwsgi runs several request threads per process and the working directory
        is shared by all of them, so the renderers run pdflatex and pandoc in the
        media directory without changing into it, from wherever the process is.
        """
        context = dict(memberlist=self.ex, settings=settings, mode="basic")
        oldwd = os.getcwd()
        with tempfile.TemporaryDirectory() as elsewhere:
            os.chdir(elsewhere)
            try:
                fp = render_tex("Foo Bar", "members/seminar_report.tex", context, save_only=True)
                self.assertEqual(os.getcwd(), elsewhere)
                self._assert_file_exists(fp)
                # only this run's own auxiliary files are cleaned up
                stem = fp.removesuffix(".pdf")
                self.assertFalse(os.path.exists(media_path(stem + ".log")))
                self.assertFalse(os.path.exists(media_path(stem + ".aux")))

                fp = render_docx("Foo Bar", "members/seminar_report.tex", context, save_only=True)
                self.assertEqual(os.getcwd(), elsewhere)
                self._assert_file_exists(fp)
                self.assertEqual(os.listdir(elsewhere), [])
            finally:
                os.chdir(oldwd)

    def test_pdf_add_attachments_with_image(self):
        """Test pdf_add_attachments with non-PDF image files"""
        # Create a simple test image
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp_file:
            img = Image.new("RGB", (100, 100), color="red")
            img.save(tmp_file.name, "PNG")
            tmp_file.flush()

            # Create a PDF writer and test adding the image
            writer = PdfWriter()
            blank_page = PageObject.create_blank_page(width=595, height=842)
            writer.add_page(blank_page)

            # add image as attachment and verify page count
            pdf_add_attachments(writer, [tmp_file.name])
            self.assertGreater(len(writer.pages), 1)

            # Clean up
            os.unlink(tmp_file.name)

    def test_pdf_add_attachments_with_webp_and_phone_photo(self):
        """Old WebP proofs and phone (MPO) photos are added as pages."""
        with tempfile.TemporaryDirectory() as directory:
            paths = []
            for name, content in (("proof.webp", image_bytes("WEBP")), ("proof.jpg", mpo_bytes())):
                paths.append(os.path.join(directory, name))
                with open(paths[-1], "wb") as f:
                    f.write(content)
            writer = PdfWriter()
            with self.assertNoLogs("members.pdf", level="WARNING"):
                pdf_add_attachments(writer, paths)
        self.assertEqual(len(writer.pages), 2)

    def test_pdf_add_attachments_does_not_read_eps(self):
        """An EPS file uploaded as a picture never reaches Ghostscript."""
        eps = b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 10 10\nshowpage\n%%EOF\n"
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "proof.png")
            with open(path, "wb") as f:
                f.write(eps)
            # Pillow on its own would read it as EPS.
            with Image.open(path) as image:
                self.assertEqual(image.format, "EPS")

            writer = PdfWriter()
            writer.add_page(PageObject.create_blank_page(width=595, height=842))
            with (
                mock.patch("PIL.EpsImagePlugin.Ghostscript") as ghostscript,
                self.assertLogs("members.pdf", level="WARNING"),
            ):
                pdf_add_attachments(writer, [path])
        ghostscript.assert_not_called()
        self.assertEqual(len(writer.pages), 1)

    def test_scale_pdf_page_to_a4(self):
        """Test scale_pdf_page_to_a4 function"""
        # Create a test page with different dimensions
        original_page = PageObject.create_blank_page(width=200, height=300)
        scaled_page = scale_pdf_page_to_a4(original_page)

        # A4 dimensions are 595x842
        self.assertEqual(float(scaled_page.mediabox.width), 595.0)
        self.assertEqual(float(scaled_page.mediabox.height), 842.0)

    def test_scale_pdf_to_a4(self):
        """Test scale_pdf_to_a4 function"""
        # Create a simple PDF with multiple pages of different sizes
        original_pdf = PdfWriter()
        original_pdf.add_page(PageObject.create_blank_page(width=200, height=300))
        original_pdf.add_page(PageObject.create_blank_page(width=400, height=600))

        # Write to BytesIO to create a readable PDF
        pdf_io = BytesIO()
        original_pdf.write(pdf_io)
        pdf_io.seek(0)

        # Read it back and scale
        pdf_reader = PdfReader(pdf_io)
        scaled_pdf = scale_pdf_to_a4(pdf_reader)

        # All pages should be A4 size (595x842)
        for page in scaled_pdf.pages:
            self.assertEqual(float(page.mediabox.width), 595.0)
            self.assertEqual(float(page.mediabox.height), 842.0)

    @fake_renderer()
    def test_render_tex_same_day_distinct_paths(self):
        """Two renders of the same document on the same day must not collide.

        Both calls use the same name, template and (implicit) date, so a
        filename built from only those would be identical for both: one
        request could then serve the other's half-written file.
        """
        context = dict(memberlist=self.ex, settings=settings, mode="basic")
        fp1 = render_tex("Foo Bar", "members/seminar_report.tex", context, save_only=True)
        fp2 = render_tex("Foo Bar", "members/seminar_report.tex", context, save_only=True)

        self.assertNotEqual(fp1, fp2)
        self._assert_file_exists(fp1)
        self._assert_file_exists(fp2)
        # ... while the name the user gets to see is the same clean one
        expected = normalize_filename("Foo Bar") + ".pdf"
        self.assertEqual(os.path.basename(fp1), expected)
        self.assertEqual(os.path.basename(fp2), expected)

    def test_normalize_filename_has_no_random_suffix(self):
        """normalize_filename is the user-facing name: stable for the same name and date."""
        date = timezone.now()
        self.assertEqual(
            normalize_filename("Foo Bar", date=date), normalize_filename("Foo Bar", date=date)
        )
        self.assertEqual(
            normalize_filename("Foo Bar", date=date), "Foo_Bar_" + date.strftime("%d_%m_%Y")
        )

    def test_normalize_filename_no_leading_dash(self):
        """A file name never reads as an option to a program it is passed to."""
        self.assertEqual(normalize_filename("--output=x", append_date=False), "output=x")
        self.assertEqual(normalize_filename("-ü- Tour", append_date=False), "u-_Tour")
        # Also a dash that is first once the characters before it are dropped.
        self.assertEqual(normalize_filename("\u2013-x", append_date=False), "x")
        self.assertEqual(normalize_filename("- a-b", append_date=False), "_a-b")

    @fake_renderer()
    def test_download_name_is_quoted(self):
        """A file name with quotes or semicolons cannot add to the Content-Disposition header."""
        name = 'a"; filename=x.html; b'
        context = dict(memberlist=self.ex, settings=settings, mode="basic")
        fp = render_tex(name, "members/seminar_report.tex", context, save_only=True)
        response = serve_media(fp, "application/pdf")
        self.assertEqual(
            response["Content-Disposition"],
            'inline; filename="{}"'.format(os.path.basename(fp).replace('"', '\\"')),
        )
        discard_render(fp)

    def test_render_tex_save_only_keeps_only_the_pdf(self):
        """The .tex, .aux and .log hold personal data too and are removed after compiling."""
        context = dict(memberlist=self.ex, settings=settings, mode="basic")
        fp = render_tex("Foo Bar", "members/seminar_report.tex", context, save_only=True)
        self.assertEqual(os.listdir(media_path(os.path.dirname(fp))), [os.path.basename(fp)])

        fp = render_docx("Foo Bar", "members/seminar_report.tex", context, save_only=True)
        self.assertEqual(os.listdir(media_path(os.path.dirname(fp))), [os.path.basename(fp)])

        discard_render(fp)
        self.assertFalse(os.path.exists(media_path(os.path.dirname(fp))))

    def test_served_files_have_clean_names_and_are_removed(self):
        """A served file is offered under its clean name and nothing of it stays on disk."""
        context = dict(memberlist=self.ex, settings=settings, mode="basic")
        name = normalize_filename("Foo Bar")
        spy, created = spy_render_dirs()
        # What the documents say is test_seminar_report's business.
        with spy, fake_renderer():
            pdf = render_tex("Foo Bar", "members/seminar_report.tex", context)
            docx = render_docx("Foo Bar", "members/seminar_report.tex", context)
            form = fill_pdf_form(
                "Foo Bar",
                "members/sjr_template.pdf",
                self.ex.sjr_application_fields(),
            )
            fp = render_tex("Foo Bar", "members/seminar_report.tex", context, save_only=True)
            with_attachments = render_tex_with_attachments(
                "Foo Bar", "members/seminar_report.tex", context, []
            )

        self.assertEqual(pdf["Content-Disposition"], f'inline; filename="{name}.pdf"')
        self.assertEqual(docx["Content-Disposition"], f'attachment; filename="{name}.docx"')
        for response in (form, with_attachments):
            self.assertEqual(response["Content-Disposition"], f'inline; filename="{name}.pdf"')
        self.assertTrue(pdf.getvalue().startswith(b"%PDF"))

        self.assertEqual(len(created), 5)
        # all but the save_only render (whose caller owns it) are gone
        save_only_dir = os.path.dirname(fp)
        for directory in created:
            self.assertEqual(os.path.exists(media_path(directory)), directory == save_only_dir)

    def test_failed_render_is_removed(self):
        """A render pdflatex gives up on leaves nothing behind either."""
        context = dict(
            groups=[],
            settings=settings,
            week_range=range(1),
            member_range=range(1),
            dates=mondays_until_nth(1),
            weekdays=[entry[1] for entry in WEEKDAYS],
            header_text="",
        )
        spy, created = spy_render_dirs()
        with spy, self.assertRaises(TexRenderError), self.assertLogs("members.pdf", "ERROR"):
            render_tex("Leere Checkliste", "members/group_checklist.tex", context)
        self.assertEqual(len(created), 1)
        self.assertFalse(os.path.exists(media_path(created[0])))

    def test_renders_that_raise_are_removed(self):
        """A render that raises on the way leaves nothing behind either.

        Not only one pdflatex gives up on: a template that cannot be rendered,
        a renderer that cannot be started, or a PDF that cannot be read or
        written.
        """
        context = dict(memberlist=self.ex, settings=settings, mode="basic")
        not_installed = mock.patch(
            "members.pdf.run_sandboxed", side_effect=FileNotFoundError("pdflatex")
        )
        unreadable = mock.patch("members.pdf.pdf_add_attachments", side_effect=OSError)
        spy, created = spy_render_dirs()
        with spy:
            with self.assertRaises(template.TemplateDoesNotExist):
                render_tex("Foo Bar", "members/missing.tex", context)
            with not_installed:
                with self.assertRaises(FileNotFoundError):
                    render_tex("Foo Bar", "members/seminar_report.tex", context)
                with self.assertRaises(FileNotFoundError):
                    render_docx("Foo Bar", "members/seminar_report.tex", context, save_only=True)
            with fake_renderer(), unreadable:
                with self.assertRaises(OSError):
                    render_tex_with_attachments(
                        "Foo Bar", "members/seminar_report.tex", context, [], save_only=True
                    )
                with self.assertRaises(OSError):
                    fill_pdf_form(
                        "Foo Bar",
                        "members/sjr_template.pdf",
                        self.ex.sjr_application_fields(),
                        save_only=True,
                    )
        self.assertEqual(len(created), 5)
        for directory in created:
            self.assertFalse(os.path.exists(media_path(directory)), directory)

    def test_keep_only_removes_directories_too(self):
        filename = os.path.join(new_render_dir(), "Liste.pdf")
        directory = media_path(os.path.dirname(filename))
        for name in ("Liste.pdf", "document.tex"):
            with open(os.path.join(directory, name), "w"):
                pass
        os.makedirs(os.path.join(directory, "sub", "deeper"))
        keep_only(filename)
        self.assertEqual(os.listdir(directory), ["Liste.pdf"])
        discard_render(filename)

    def test_keep_only_refuses_anything_but_a_render_directory(self):
        render = new_render_dir()
        self.addCleanup(discard_render, os.path.join(render, "Liste.pdf"))
        for filename in (
            "Liste.pdf",
            "other/Liste.pdf",
            os.path.join(render, "..", "Liste.pdf"),
            os.path.join(render, "sub", "Liste.pdf"),
            os.path.join(media_path(render), "Liste.pdf"),
        ):
            with self.subTest(filename=filename), self.assertRaises(ValueError):
                keep_only(filename)
        self.assertTrue(os.path.isdir(media_path(render)))


class PermissionTestCase(TestCase):
    def setUp(self):
        User.objects.create_superuser(username="superuser", password="secret")
        standard = create_custom_user("standard", ["Standard"], "Paul", "Wulter")
        create_custom_user("trainer", ["Standard", "Trainings"], "Lise", "Lotte")
        create_custom_user("treasurer", ["Standard", "Finance"], "Lara", "Litte")
        create_custom_user("materialwarden", ["Standard", "Material"], "Loro", "Lutte")
        create_custom_user("waitinglistmanager", ["Standard", "Waitinglist"], "Liri", "Litti")

        paul = standard.member

        self.em = EmailAddress.objects.create(name="foobar")
        # The members migrations create the youth leader group.
        self.staff = Group.objects.get(name=settings.YOUTH_LEADER_GROUP)
        self.staff.contact_email = self.em
        self.staff.save()
        cool_kids = Group.objects.create(name="cool kids", show_website=True)
        super_kids = Group.objects.create(name="super kids")

        p1 = PermissionMember.objects.create(member=paul)
        p1.view_groups.add(cool_kids)
        p1.list_groups.add(super_kids)
        p1.list_groups.add(cool_kids)

        for i in range(3):
            m = Member.objects.create(
                prename="Fritz {}".format(i),
                lastname="Walter",
                birth_date=timezone.now().date(),
                email=settings.TEST_MAIL,
                gender=MALE,
            )
            m.group.add(cool_kids)
            m.save()
        for i in range(7):
            m = Member.objects.create(
                prename="Lise {}".format(i),
                lastname="Walter",
                birth_date=timezone.now().date(),
                email=settings.TEST_MAIL,
                gender=FEMALE,
            )
            m.group.add(super_kids)
            m.save()
        for i in range(5):
            m = Member.objects.create(
                prename="Lulla {}".format(i),
                lastname="Hulla",
                birth_date=timezone.now().date(),
                email=settings.TEST_MAIL,
                gender=DIVERSE,
            )
            m.group.add(self.staff)
            m.save()
        m = Member.objects.create(
            prename="Peter",
            lastname="Hulla",
            birth_date=timezone.now().date(),
            email=settings.TEST_MAIL,
            gender=MALE,
        )
        m.group.add(self.staff)
        p1.list_members.add(m)

    def test_standard_permissions(self):
        u = User.objects.get(username="standard")
        self.assertTrue(u.has_perm("members.view_member"))
        self.assertTrue(u.has_perm("members.view_memberwaitinglist"))
        self.assertFalse(u.has_perm("members.view_memberwaitinglist_global"))

    def test_queryset_standard(self):
        u = User.objects.get(username="standard")
        queryset = u.member.filter_queryset_by_permissions(model=Member)
        super_kids = Group.objects.get(name="super kids")
        super_kid = super_kids.member_set.first()
        self.assertTrue(super_kid in queryset, "super kid is not in queryset for Paul.")

    def test_queryset_trainer(self):
        u = User.objects.get(username="trainer")
        queryset = u.member.filter_queryset_by_permissions(model=Member)
        self.assertEqual(
            set(queryset), {u.member}, "Filtering trainer queryset yields more the trainer."
        )


class FreizeitTestCase(BasicMemberTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        # this excursion is used for the counting tests
        cls.ex = Freizeit.objects.create(
            name="Wild trip",
            kilometers_traveled=120,
            tour_type=GEMEINSCHAFTS_TOUR,
            tour_approach=MUSKELKRAFT_ANREISE,
            difficulty=1,
            date=timezone.localtime(),
        )
        # this excursion is used in the other tests
        cls.ex2 = Freizeit.objects.create(
            name="Wild trip 2",
            kilometers_traveled=120,
            tour_type=GEMEINSCHAFTS_TOUR,
            tour_approach=MUSKELKRAFT_ANREISE,
            difficulty=1,
            date=timezone.localtime(),
        )
        cls.ex2.jugendleiter.add(cls.fritz)
        cls.st = Statement.objects.create(excursion=cls.ex2, inputs={"night_cost": "42"})
        cls.ex2.save()
        # this excursion is used in the other tests
        cls.ex3 = Freizeit.objects.create(
            name="Wild trip 3",
            kilometers_traveled=120,
            tour_type=GEMEINSCHAFTS_TOUR,
            tour_approach=MUSKELKRAFT_ANREISE,
            difficulty=1,
            date=timezone.localtime(),
        )

    def _setup_test_sjr_application_numbers(self, n_yl, n_b27_local, n_b27_non_local):
        add_memberonlist_by_local(self.ex, n_yl, n_b27_local, n_b27_non_local)

    def _setup_test_ljp_participant_count(self, n_yl, n_correct_age, n_too_old):
        add_memberonlist_by_age(self.ex, n_yl, n_correct_age, n_too_old)

    def _cleanup_excursion(self):
        cleanup_excursion(self.ex)

    def _test_theoretic_ljp_participant_count_proportion(self, n_yl, n_correct_age, n_too_old):
        self._setup_test_ljp_participant_count(n_yl, n_correct_age, n_too_old)
        self.assertGreaterEqual(
            self.ex.theoretic_ljp_participant_count,
            n_yl,
            "An excursion with {n_yl} youth leaders and {n_correct_age} participants in the correct age range should have at least {n} participants.".format(
                n_yl=n_yl, n_correct_age=n_correct_age, n=n_yl + n_correct_age
            ),
        )
        self.assertLessEqual(
            self.ex.theoretic_ljp_participant_count,
            n_yl + n_correct_age + n_too_old,
            "An excursion with a total number of youth leaders and participants of {n} should have not more than {n} participants".format(
                n=n_yl + n_correct_age + n_too_old
            ),
        )

        n_parts_only = self.ex.theoretic_ljp_participant_count - n_yl
        self.assertLessEqual(
            n_parts_only - n_correct_age,
            1 / 5 * n_parts_only,
            "An excursion with {n_parts_only} non-youth-leaders, of which {n_correct_age} have the correct age, the number of participants violating the age range must not exceed 20% of the total participants, i.e. {d}".format(
                n_parts_only=n_parts_only, n_correct_age=n_correct_age, d=1 / 5 * n_parts_only
            ),
        )

        self.assertEqual(
            n_parts_only - n_correct_age,
            min(math.floor(1 / 5 * n_parts_only), n_too_old),
            "An excursion with {n_parts_only} non-youth-leaders, of which {n_correct_age} have the correct age, the number of participants violating the age range must be equal to the minimum of {n_too_old} and the smallest integer less than 20% of the total participants, i.e. {d}".format(
                n_parts_only=n_parts_only,
                n_correct_age=n_correct_age,
                d=math.floor(1 / 5 * n_parts_only),
                n_too_old=n_too_old,
            ),
        )

        # cleanup
        self._cleanup_excursion()

    def _test_ljp_participant_count_proportion(self, n_yl, n_correct_age, n_too_old):
        self._setup_test_ljp_participant_count(n_yl, n_correct_age, n_too_old)
        if n_yl + n_correct_age + n_too_old < 5:
            self.assertEqual(self.ex.ljp_participant_count, 0)
        else:
            self.assertEqual(self.ex.ljp_participant_count, self.ex.theoretic_ljp_participant_count)

        # cleanup
        self._cleanup_excursion()

    def test_theoretic_ljp_participant_count(self):
        self._test_theoretic_ljp_participant_count_proportion(2, 0, 0)
        for i in range(10):
            self._test_theoretic_ljp_participant_count_proportion(2, 10 - i, i)

    def test_ljp_participant_count(self):
        self._test_ljp_participant_count_proportion(2, 1, 1)
        self._test_ljp_participant_count_proportion(2, 5, 1)

    def _test_sjr_application_numbers(self, n_yl, n_b27_local, n_b27_non_local):
        self._setup_test_sjr_application_numbers(n_yl, n_b27_local, n_b27_non_local)
        numbers = self.ex.sjr_application_numbers()

        self.assertEqual(numbers["b27_local"], n_b27_local)
        self.assertEqual(numbers["b27_non_local"], n_b27_non_local)
        self.assertEqual(numbers["staff"], n_yl)
        self.assertLessEqual(numbers["relevant_b27"], n_b27_local + n_b27_non_local)
        self.assertLessEqual(numbers["relevant_b27"] - n_b27_local, 1 / 3 * numbers["relevant_b27"])
        self.assertLessEqual(numbers["subsidizable"] - numbers["relevant_b27"], n_yl)
        self.assertLessEqual(
            numbers["subsidizable"] - numbers["relevant_b27"], numbers["relevant_b27"] / 7 + 1
        )

        # cleanup
        self._cleanup_excursion()

    def test_sjr_application_numbers(self):
        self._test_sjr_application_numbers(0, 10, 0)
        for i in range(10):
            self._test_sjr_application_numbers(10, 10 - i, i)

    def test_notify_leaders_crisis_intervention_list(self):
        self.ex2.notification_crisis_intervention_list_sent = False
        self.ex2.notify_leaders_crisis_intervention_list()
        self.assertTrue(self.ex2.notification_crisis_intervention_list_sent)
        self.ex2.notify_leaders_crisis_intervention_list(sending_time=timezone.now())

    def test_send_crisis_intervention_list(self):
        self.ex2.crisis_intervention_list_sent = False
        self.ex2.add_members(Member.objects.filter(pk=self.lara.pk))
        mail.outbox = []

        spy, created = spy_render_dirs()
        with spy:
            self.ex2.send_crisis_intervention_list()

        self.assertTrue(self.ex2.crisis_intervention_list_sent)
        # the list is attached and then removed from disk
        self.assertEqual(len(created), 1)
        self.assertFalse(os.path.exists(media_path(created[0])))
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, [settings.SEKTION_CRISIS_INTERVENTION_MAIL])
        self.assertIn(self.fritz.email, message.cc)
        self.assertEqual(len(message.attachments), 1)
        filename, content, _mimetype = message.attachments[0]
        self.assertTrue(filename.startswith(self.ex2.code))
        # under its clean name, without anything that only keeps it unique on disk
        self.assertRegex(filename, r"_Krisenliste_\d\d_\d\d_\d{4}\.pdf$")
        # the attached list has to contain the excursion and its participants,
        # an empty form is of no use in a crisis
        text = PdfReader(BytesIO(content)).pages[0].extract_text()
        self.assertIn(self.ex2.name, text)
        self.assertIn(self.lara.name, text)

    def test_send_crisis_intervention_list_leaves_nothing_behind_on_errors(self):
        """Preparing the mail can raise too, and then the rendered list must not stay behind."""
        self.ex2.crisis_intervention_list_sent = False
        spy, created = spy_render_dirs()
        with spy, mock.patch("django.utils.timezone.localtime", side_effect=ValueError):
            with self.assertRaises(ValueError):
                self.ex2.send_crisis_intervention_list()
        self.assertFalse(self.ex2.crisis_intervention_list_sent)
        self.assertEqual([d for d in created if os.path.exists(media_path(d))], [])

    @override_settings(EMAIL_BACKEND="members.tests.utils.FailingEmailBackend")
    def test_send_crisis_intervention_list_keeps_flag_on_failure(self):
        """An undelivered list has to be retried, not silently marked as sent."""
        self.ex2.date = timezone.now() + timezone.timedelta(hours=4)
        self.ex2.crisis_intervention_list_sent = False
        self.ex2.save()

        with self.assertRaises(RuntimeError):
            self.ex2.send_crisis_intervention_list()

        self.assertFalse(self.ex2.crisis_intervention_list_sent)
        self.ex2.refresh_from_db()
        self.assertFalse(self.ex2.crisis_intervention_list_sent)
        self.assertIn(self.ex2, Freizeit.to_send_crisis_intervention_list())

    def test_filter_queryset_by_permissions(self):
        qs = Freizeit.filter_queryset_by_permissions(self.fritz)
        self.assertIn(self.ex2, qs)

    def test_no_statement(self):
        self.assertEqual(self.ex.total_relative_costs, 0)
        self.assertEqual(self.ex.payable_ljp_contributions, 0)
        self.assertEqual(self.ex.potential_ljp_contributions, 0)

    def test_no_ljpproposal(self):
        self.assertEqual(self.ex2.total_intervention_hours, 0)
        self.assertEqual(self.ex2.seminar_time_per_day, [])

    def test_intervention_without_duration_counts_as_zero(self):
        proposal = LJPProposal.objects.create(excursion=self.ex2, title="Kurs")
        start = timezone.datetime(2024, 7, 12, 10, 0, tzinfo=datetime.UTC)
        Intervention.objects.create(
            ljp_proposal=proposal, date_start=start, duration=3, activity="Knoten"
        )
        Intervention.objects.create(ljp_proposal=proposal, date_start=start, activity="Pause")
        self.ex2.refresh_from_db()
        self.assertEqual(self.ex2.total_intervention_hours, 3)
        self.assertEqual(
            self.ex2.seminar_time_per_day,
            [{"day": start.date(), "total_duration": 3, "sum_days": 0.5}],
        )
        report = (
            engines["tex"]
            .get_template("members/seminar_report_docx.tex")
            .render({"memberlist": self.ex2, "settings": settings})
        )
        self.assertIn("& 3,00 h", report)
        self.assertIn("& --", report)
        self.assertIn("Summe: 3,00 h", report)

    def test_seminar_report_sections_for_methods_and_goals(self):
        """The three sections appear when filled in and are left out when empty."""
        proposal = LJPProposal.objects.create(excursion=self.ex2, title="Kurs")
        headings = ["Methoden", "Pädagogische Ziele", "Alpinsportliche Ziele"]

        def report():
            self.ex2.refresh_from_db()
            return (
                engines["tex"]
                .get_template("members/seminar_report_docx.tex")
                .render({"memberlist": self.ex2, "settings": settings})
            )

        empty = report()
        for heading in headings:
            self.assertNotIn("\\section{%s}" % heading, empty)

        proposal.methods = "Vormachen & Üben\nKleingruppen"
        proposal.pedagogical_goals = "Verantwortung_übernehmen"
        proposal.alpine_goals = "100% sicher sichern"
        proposal.save()
        filled = report()
        for heading in headings:
            self.assertIn("\\section{%s}" % heading, filled)
        self.assertIn("Vormachen \\& Üben\\par Kleingruppen", filled)
        self.assertIn("Verantwortung\\_übernehmen", filled)
        self.assertIn("100\\% sicher sichern", filled)
        # The sections follow the goal strategy and precede the schedule.
        self.assertLess(filled.index("Zielverfolgung"), filled.index("\\section{Methoden}"))
        self.assertLess(
            filled.index("\\section{Alpinsportliche Ziele}"), filled.index("Zeitlicher Ablauf")
        )

    def test_relative_costs(self):
        # after deducting contributions, the total costs should still be non-negative
        self.assertGreaterEqual(self.ex2.total_relative_costs, 0)

    def test_payable_ljp_contributions(self):
        self.assertGreaterEqual(self.ex2.payable_ljp_contributions, 0)
        answer(self.st, ljp_to=self.fritz.pk)
        self.assertGreaterEqual(self.ex2.payable_ljp_contributions, 0)

    def test_get_tour_type(self):
        self.ex2.tour_type = GEMEINSCHAFTS_TOUR
        self.assertEqual(self.ex2.get_tour_type(), "Gemeinschaftstour")
        self.ex2.tour_type = FUEHRUNGS_TOUR
        self.assertEqual(self.ex2.get_tour_type(), "Führungstour")
        self.ex2.tour_type = AUSBILDUNGS_TOUR
        self.assertEqual(self.ex2.get_tour_type(), "Ausbildung")

    def test_get_tour_approach(self):
        self.ex2.tour_approach = MUSKELKRAFT_ANREISE
        self.assertEqual(self.ex2.get_tour_approach(), "Muskelkraft")
        self.ex2.tour_approach = OEFFENTLICHE_ANREISE
        self.assertEqual(self.ex2.get_tour_approach(), "ÖPNV")
        self.ex2.tour_approach = FAHRGEMEINSCHAFT_ANREISE
        self.assertEqual(self.ex2.get_tour_approach(), "Fahrgemeinschaften")

    def test_duration(self):
        self.assertGreaterEqual(self.ex.duration, 0)

        # less than 6 hours
        self.ex.date = timezone.datetime(2000, 1, 1, 8, 0, 0)
        self.ex.end = timezone.datetime(2000, 1, 1, 10, 0, 0)
        self.assertEqual(self.ex.duration, 0.5)

        # at least 6 hours
        self.ex.date = timezone.datetime(2000, 1, 1, 8, 0, 0)
        self.ex.end = timezone.datetime(2000, 1, 1, 14, 0, 0)
        self.assertEqual(self.ex.duration, 1)

        # one full day and two extra days on beginning and end
        self.ex.date = timezone.datetime(2000, 1, 1, 8, 0, 0)
        self.ex.end = timezone.datetime(2000, 1, 3, 14, 0, 0)
        self.assertEqual(self.ex.duration, 3)

        # one full day and two half days on beginning and end
        self.ex.date = timezone.datetime(2000, 1, 1, 16, 0, 0)
        self.ex.end = timezone.datetime(2000, 1, 3, 8, 0, 0)
        self.assertEqual(self.ex.duration, 2)

    def test_duration_midday_midday(self):
        self.ex.date = timezone.datetime(2000, 1, 1, 12, 0, 0)
        self.ex.end = timezone.datetime(2000, 1, 1, 12, 0, 0)
        self.assertEqual(self.ex.duration, 0.5)

    def test_generate_ljp_vbk_no_proposal_raises_error(self):
        """Test generate_ljp_vbk raises ValueError when excursion has no LJP proposal"""
        with self.assertRaises(ValueError) as cm:
            generate_ljp_vbk(self.ex)
        self.assertIn("Excursion has no LJP proposal", str(cm.exception))

    def test_filter_queryset_date_next_n_hours(self):
        self.ex.date = timezone.now() + timezone.timedelta(hours=12)
        self.ex.save()
        self.ex2.date = timezone.now() + timezone.timedelta(hours=36)
        self.ex2.save()
        self.ex3.date = timezone.now() - timezone.timedelta(hours=1)
        self.ex3.save()
        qs = Freizeit.filter_queryset_date_next_n_hours(24)
        self.assertIn(self.ex, qs)
        self.assertNotIn(self.ex2, qs)
        self.assertNotIn(self.ex3, qs)

    def test_querysets_crisis_intervention_list(self):
        self.ex.date = timezone.now() + timezone.timedelta(hours=12)
        self.ex.crisis_intervention_list_sent = False
        self.ex.save()
        self.ex2.date = timezone.now() + timezone.timedelta(hours=36)
        self.ex2.notification_crisis_intervention_list_sent = False
        self.ex2.save()
        self.ex3.notification_crisis_intervention_list_sent = True
        self.ex3.save()
        to_send = Freizeit.to_send_crisis_intervention_list()
        to_notify = Freizeit.to_notify_crisis_intervention_list()
        self.assertIn(self.ex, to_send)
        self.assertNotIn(self.ex2, to_send)
        self.assertNotIn(self.ex3, to_send)
        self.assertIn(self.ex2, to_notify)

    def test_get_dropdown_display(self):
        """Test get_dropdown_display formats name and date correctly."""
        display = self.ex.get_dropdown_display()
        self.assertIn("Wild trip", display)
        self.assertIn("-", display)
        self.assertRegex(display, r"\d{2}\.\d{2}\.\d{4}")

    def test_filter_queryset_by_change_permissions_without_member_attribute(self):
        """Test filter_queryset when user has no member attribute."""
        user = User.objects.create_user(username="no_member", password="secret")
        queryset = Freizeit.filter_queryset_by_change_permissions(user)
        self.assertEqual(queryset.count(), 0)

    def test_filter_queryset_by_change_permissions_with_limited_permissions(self):
        """Test filter_queryset when user has member but limited permissions."""
        user = User.objects.create_user(username="limited_user", password="secret")
        member = Member.objects.create(
            prename="Limited",
            lastname="User",
            birth_date=timezone.now().date(),
            email=settings.TEST_MAIL,
            gender=DIVERSE,
        )
        member.user = user
        member.save()
        queryset = Freizeit.filter_queryset_by_change_permissions(user)
        self.assertIsNotNone(queryset)


class MailConfirmationTestCase(BasicMemberTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.father = EmergencyContact.objects.create(
            prename="Olaf", lastname="Old", email=settings.TEST_MAIL, member=cls.fritz
        )
        cls.father.save()
        cls.reg = MemberUnconfirmedProxy.objects.create(**REGISTRATION_DATA, confirmed=False)
        cls.reg.group.add(cls.alp)
        file = pdf_upload("form.pdf")
        cls.reg.registration_form = file
        cls.reg.save()

    def test_request_mail_confirmation(self):
        self.reg.confirmed_mail = True
        self.reg.confirmed_alternative_mail = True
        self.assertFalse(self.reg.request_mail_confirmation(rerequest=False))

    def test_clearing_the_alternative_email_drops_its_pending_confirmation(self):
        self.reg.confirmed_mail = True
        self.reg.alternative_email = "alt@example.org"
        self.reg.confirmed_alternative_mail = False
        self.reg.confirm_alternative_mail_key = "pending"
        self.reg.save()
        self.assertFalse(self.reg.confirm())
        self.reg.alternative_email = ""
        self.reg.save(update_fields=["alternative_email"])
        self.reg.refresh_from_db()
        self.assertTrue(self.reg.confirmed_alternative_mail)
        self.assertEqual(self.reg.confirm_alternative_mail_key, "")
        self.assertTrue(self.reg.confirm())

    def test_clearing_the_last_pending_alternative_email_notifies(self):
        """Dropping the only pending confirmation makes the registration ready,
        so the youth leaders hear of it as if the address had been confirmed."""
        self.reg.confirmed_mail = True
        self.reg.alternative_email = "alt@example.org"
        self.reg.confirmed_alternative_mail = False
        self.reg.save()
        with mock.patch.object(
            Member, "notify_jugendleiters_about_confirmed_mail"
        ) as notify_leaders:
            self.reg.alternative_email = ""
            self.reg.save(update_fields=["alternative_email"])
            notify_leaders.assert_called_once_with()
            # Saving again changes nothing and is no news.
            self.reg.save()
            notify_leaders.assert_called_once_with()

    def test_clearing_the_alternative_email_does_not_notify_while_not_ready(self):
        self.reg.confirmed_mail = False
        self.reg.alternative_email = "alt@example.org"
        self.reg.confirmed_alternative_mail = False
        self.reg.save()
        with mock.patch.object(
            Member, "notify_jugendleiters_about_confirmed_mail"
        ) as notify_leaders:
            self.reg.alternative_email = None
            self.reg.save()
            notify_leaders.assert_not_called()

    def test_confirm_mail_memberunconfirmed(self):
        requested = self.reg.request_mail_confirmation()
        self.assertTrue(requested)
        self.assertIsNone(self.reg.confirm_mail("foobar"))
        self.assertTrue(self.reg.confirm_mail(self.reg.confirm_mail_key))
        self.assertTrue(self.reg.confirm_mail(self.reg.confirm_alternative_mail_key))
        self.assertTrue(self.reg.registration_ready())

    def test_contact_confirmation(self):
        # request mail confirmation of father
        requested_confirmation = self.father.request_mail_confirmation()
        self.assertTrue(
            requested_confirmation,
            msg="Requesting mail confirmation should return true, if rerequest is false.",
        )
        # father's mail should not be confirmed
        self.assertFalse(
            self.father.confirmed_mail,
            msg="Mail should not be confirmed after requesting confirmation.",
        )

        key = self.father.confirm_mail_key
        # key should not be empty
        self.assertFalse(
            key == "",
            msg="Mail confirmation key should not be blank after requesting confirmation.",
        )

        # now confirm mail by using the generated key
        self.father.confirm_mail(key)

        # father's mail should now be confirmed
        self.assertTrue(
            self.father.confirmed_mail, msg="After confirming by key, the mail should be confirmed."
        )

    def test_emergency_contacts_are_not_asked_to_confirm(self):
        # Emergency contact addresses are not required to be confirmed: asking a
        # member to confirm theirs leaves the contacts alone.
        mail.outbox = []
        self.assertTrue(self.fritz.request_mail_confirmation())
        self.father.refresh_from_db()
        self.assertEqual(self.father.confirm_mail_key, "")
        self.assertEqual(
            {tuple(message.to) for message in mail.outbox},
            {(address,) for address in (self.fritz.email, self.fritz.alternative_email) if address},
        )

    def test_request_mail_confirmation_skips_empty_email(self):
        """Ensure request_mail_confirmation continues when email field is empty."""
        # set emergency contact email to empty -> should be skipped
        self.father.email = ""
        self.father.save()
        requested = self.father.request_mail_confirmation()
        self.assertFalse(requested)
        # no key should have been generated
        self.assertEqual(getattr(self.father, "confirm_mail_key", ""), "")


class InvitationToGroupTestCase(BasicMemberTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.waiter = MemberWaitingList.objects.create(**WAITER_DATA)
        cls.waiter.invite_to_group(cls.alp)
        cls.invitation = InvitationToGroup.objects.get(group=cls.alp, waiter=cls.waiter)
        cls.invitation.created_by = cls.fritz
        # The notifications read the invitation from the database.
        cls.invitation.save()

    def test_status(self):
        self.assertEqual(self.invitation.status(), _("Undecided"))
        # expire the invitation
        self.invitation.date = (timezone.now() - timezone.timedelta(days=100)).date()
        self.assertTrue(self.invitation.is_expired())
        self.assertEqual(self.invitation.status(), _("Expired"))
        # reject the invitation
        self.invitation.reject()
        self.assertEqual(self.invitation.status(), _("Rejected"))

    def test_confirm(self):
        self.assertTrue(self.invitation.confirm())
        self.assertFalse(self.invitation.rejected)
        self.assertEqual(self.invitation.status(), _("Confirmed"))
        self.invitation.refresh_from_db()
        self.assertIsNotNone(self.invitation.confirmed_at)
        # A second confirmation changes nothing.
        self.assertFalse(self.invitation.confirm())

    def test_confirm_confirmation_without_contact_email(self):
        """The confirmation mail of a group without contact email names the
        responsible address instead of "None"."""
        self.waiter.invite_to_group(self.spiel)
        invitation = InvitationToGroup.objects.get(group=self.spiel, waiter=self.waiter)
        mail.outbox = []
        invitation.send_confirm_confirmation()
        self.assertEqual(len(mail.outbox), 1)
        self.assertNotIn("None", mail.outbox[0].body)
        self.assertIn(settings.RESPONSIBLE_MAIL, mail.outbox[0].body)

    def test_confirmed_invitation_does_not_expire(self):
        self.invitation.confirm()
        self.invitation.date = (timezone.now() - timezone.timedelta(days=100)).date()
        self.assertFalse(self.invitation.is_expired())
        self.assertEqual(self.invitation.status_code(), InvitationToGroup.CONFIRMED)

    def test_confirm_refuses_rejected_and_expired(self):
        self.invitation.reject()
        self.assertFalse(self.invitation.confirm())
        self.assertEqual(self.invitation.status_code(), InvitationToGroup.REJECTED)

        self.invitation.rejected = False
        self.invitation.date = (timezone.now() - timezone.timedelta(days=100)).date()
        self.invitation.save()
        self.assertFalse(self.invitation.confirm())
        self.assertEqual(self.invitation.status_code(), InvitationToGroup.EXPIRED)

    def test_reject_after_confirm(self):
        self.invitation.confirm()
        self.invitation.reject()
        self.assertEqual(self.invitation.status(), _("Rejected"))
        self.invitation.refresh_from_db()
        self.assertIsNone(self.invitation.confirmed_at)

    def test_notify_left_waitinglist(self):
        mail.outbox = []
        with self.captureOnCommitCallbacks(execute=True):
            self.invitation.notify_left_waitinglist()
        # One mail to the inviter and one to each youth leader of the group.
        self.assertEqual(len(mail.outbox), 1 + self.alp.leiters.count())
        for message in mail.outbox:
            self.assertIn(str(self.waiter), message.subject)
            self.assertEqual(message.to, [settings.TEST_MAIL])


class MemberWaitingListTestCase(BasicMemberTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.waiter = MemberWaitingList.objects.create(**WAITER_DATA)
        cls.waiter.invite_to_group(cls.alp)
        cls.invitation = InvitationToGroup.objects.get(group=cls.alp, waiter=cls.waiter)

    def test_latest_group_invitation(self):
        self.assertGreater(len(self.waiter.latest_group_invitation()), 1)

    def test_confirm_waiting_invalid(self):
        self.assertEqual(
            self.waiter.confirm_waiting("foobar"), MemberWaitingList.WAITING_CONFIRMATION_INVALID
        )


class ActivityCategoryTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.cat = ActivityCategory.objects.create(
            name="crazy climbing", ljp_category="Klettern", description="foobar"
        )

    def test_str(self):
        self.assertEqual(str(self.cat), "crazy climbing")


class GroupTestCase(BasicMemberTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.alp.show_website = True
        cls.alp.weekday = 3
        cls.alp.start_time = datetime.time(15, 0)
        cls.alp.end_time = datetime.time(17, 0)
        cls.alp.save()

    def test_str(self):
        self.assertEqual(str(self.alp), self.alp.name)

    def test_has_time_info(self):
        self.assertTrue(self.alp.has_time_info())
        self.assertFalse(self.spiel.has_time_info())

    def test_has_age_info(self):
        self.assertTrue(self.alp.has_age_info())
        self.assertFalse(self.jl.has_age_info())

    def test_get_age_info(self):
        self.assertGreater(len(self.alp.get_age_info()), 0)
        self.assertEqual(self.jl.get_age_info(), "")

    def test_get_weekday_display_info(self):
        self.assertGreater(len(self.alp.get_weekday_display_info()), 0)
        self.assertEqual(self.spiel.get_weekday_display_info(), "")

    def test_get_time_slot_info(self):
        self.assertIn("15:00", self.alp.get_time_slot_info())
        self.assertIn("17:00", self.alp.get_time_slot_info())
        self.assertEqual(self.spiel.get_time_slot_info(), "")

    def test_get_invitation_text_template(self):
        alp_text = self.alp.get_invitation_text_template()
        spiel_text = self.spiel.get_invitation_text_template()
        # The group's page on the public website, which only a shown group has.
        self.assertIn("({}/gruppe/{}) ".format(settings.FRONTEND_BASE_URL, self.alp.name), alp_text)
        self.assertNotIn("/gruppe/", spiel_text)

        self.assertIn(str(WEEKDAYS[self.alp.weekday][1]), alp_text)

        # check that method does not crash if no age info exists
        self.assertGreater(len(self.jl.get_invitation_text_template()), 0)

    @override_settings(STARTPAGE_REDIRECT_URL="https://www.example.org")
    def test_get_invitation_text_template_without_public_group_pages(self):
        # A group shown on the website, while the website is elsewhere
        # (redirect mode): the text is still built, just without the link.
        self.assertTrue(self.alp.show_website)
        alp_text = self.alp.get_invitation_text_template()
        self.assertIn(str(WEEKDAYS[self.alp.weekday][1]), alp_text)
        self.assertNotIn("/gruppe/", alp_text)

    def test_texts_without_contact_email_name_the_responsible_address(self):
        """A group without contact email does not leave "Gruppenleitung ()" (or
        "None") in the invitation: the section's responsible address stands in."""
        self.assertIsNone(self.spiel.contact_email)
        text = self.spiel.get_invitation_text_template()
        self.assertNotIn("()", text)
        self.assertNotIn("None", text)
        self.assertIn("({})".format(settings.RESPONSIBLE_MAIL), text)
        self.assertEqual(self.alp.get_contact_address(), str(self.alp.contact_email))

    def test_missing_contact_email_warning(self):
        self.assertIsNone(self.alp.missing_contact_email_warning())
        warning = self.spiel.missing_contact_email_warning()
        self.assertIn(self.spiel.name, warning)
        self.assertIn(settings.RESPONSIBLE_MAIL, warning)

    @override_settings(FRONTEND_BASE_URL="https://jdav-town.de")
    def test_the_group_link_is_quoted(self):
        self.alp.name = "Jugend & Familie"
        self.assertIn(
            "(https://jdav-town.de/gruppe/Jugend%20%26%20Familie) ",
            self.alp.get_invitation_text_template(),
        )


class TrainingCategoryTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.cat = TrainingCategory.objects.create(name="school", permission_needed=True)

    def test_str(self):
        self.assertEqual(str(self.cat), "school")


class MemberTrainingTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.member_training = MemberTraining.objects.create(
            member=Member.objects.create(**REGISTRATION_DATA),
            category=TrainingCategory.objects.create(name="Test Training", permission_needed=False),
            date=timezone.now().date(),
        )
        cls.member_training_no_date = MemberTraining.objects.create(
            member=Member.objects.create(**REGISTRATION_DATA),
            category=TrainingCategory.objects.create(name="Test Training", permission_needed=False),
            date=None,
        )

    def test_str(self):
        self.assertIn(self.member_training.date.strftime("%d.%m.%Y"), str(self.member_training))
        self.assertIn(str(_("(no date)")), str(self.member_training_no_date))


class PermissionMemberGroupTestCase(BasicMemberTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.gp = PermissionGroup.objects.create(group=cls.alp)
        cls.gm = PermissionMember.objects.create(member=cls.fritz)

    def test_str(self):
        self.assertEqual(str(self.gp), _("Group permissions"))
        self.assertEqual(str(self.gm), _("Permissions"))


class LJPProposalTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.proposal = LJPProposal.objects.create(title="Foo")

    def test_str(self):
        self.assertEqual(str(self.proposal), "Foo")


class KlettertreffTestCase(BasicMemberTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.kt = Klettertreff.objects.create(location="foo", topic="bar", group=cls.alp)
        cls.kt.jugendleiter.add(cls.fritz)
        cls.kt.save()
        cls.attendee = KlettertreffAttendee.objects.create(klettertreff=cls.kt, member=cls.peter)

    def test_str_attendee(self):
        self.assertEqual(str(self.attendee), str(self.peter))


class ActivityScoreTestCase(BasicMemberTestCase):
    def excursion(self, days_ago=10):
        return Freizeit.objects.create(
            name="Tour",
            kilometers_traveled=0,
            tour_type=GEMEINSCHAFTS_TOUR,
            tour_approach=MUSKELKRAFT_ANREISE,
            difficulty=1,
            date=timezone.now() - datetime.timedelta(days=days_ago),
        )

    def test_score_counts_the_activities_of_the_last_year(self):
        # Leading or joining an excursion counts three, a Klettertreff one; an
        # excursion more than a year ago counts nothing.
        for days_ago in (10, 20, 400):
            excursion = self.excursion(days_ago)
            excursion.jugendleiter.add(self.fritz)
            NewMemberOnList.objects.create(memberlist=excursion, member=self.peter)
        kt = Klettertreff.objects.create(location="foo", topic="bar", group=self.alp)
        kt.jugendleiter.add(self.fritz)
        KlettertreffAttendee.objects.create(klettertreff=kt, member=self.peter)
        KlettertreffAttendee.objects.create(klettertreff=kt, member=self.lise)

        scores = dict(
            annotate_activity_score(Member.objects.all()).values_list("pk", "_activity_score")
        )
        self.assertEqual(scores[self.fritz.pk], 3 * 2 + 1)
        self.assertEqual(scores[self.peter.pk], 3 * 2 + 1)
        self.assertEqual(scores[self.lise.pk], 1)
        self.assertEqual(scores[self.lara.pk], 0)


class EmergencyContactTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.member = Member.objects.create(**REGISTRATION_DATA)
        cls.emergency_contact = EmergencyContact.objects.create(member=cls.member)

    def test_str(self):
        self.assertEqual(str(self.emergency_contact), str(self.member))


class MemberDocumentTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.member = Member.objects.create(**REGISTRATION_DATA)
        cls.document = MemberDocument.objects.create(member=cls.member)

    def test_str_with_file(self):
        # Simulate a file name
        self.document.f.name = "member_documents/test_medical_form.pdf"
        self.assertEqual(str(self.document), "test_medical_form.pdf")

    def test_str_without_file(self):
        self.assertEqual(str(self.document), _("Empty"))


class UploadRegistrationFormLinkTestCase(BasicMemberTestCase):
    def test_upload_registration_form_link(self):
        reg = MemberUnconfirmedProxy.objects.create(**REGISTRATION_DATA)
        reg.create_from_registration(None, self.alp)
        self.assertEqual(
            reg.get_upload_registration_form_link(),
            "{}/anmeldebogen?key={}".format(
                settings.FRONTEND_BASE_URL, reg.upload_registration_form_key
            ),
        )


class ModelDetailsTestCase(TestCase):
    """Names and details the old administration's lists showed, used elsewhere too."""

    @classmethod
    def setUpTestData(cls):
        cls.member = Member.objects.create(
            prename="Ria",
            lastname="Rot",
            birth_date=datetime.date(2010, 5, 1),
            email=settings.TEST_MAIL,
            gender=FEMALE,
        )

    def test_names(self):
        group = Group.objects.create(name="Gipfelstuermer")
        klettertreff = Klettertreff.objects.create(
            location="Halle", date=datetime.date(2026, 3, 1), group=group
        )
        self.assertEqual(str(klettertreff), "Halle 01.03.2026")
        notes = MemberNoteList.objects.create(title="Notizen", date=None)
        self.assertEqual(str(notes), "Notizen")
        self.assertEqual(notes.get_dropdown_display(), "Notizen")
        on_list = NewMemberOnList.objects.create(member=self.member, memberlist=notes)
        self.assertEqual(str(on_list), str(self.member))
        Member.all_objects.filter(pk=self.member.pk).update(confirmed=False)
        self.assertEqual(str(MemberUnconfirmedProxy.objects.get(pk=self.member.pk)), "Ria Rot")

    def test_groups_other_than_the_youth_leaders_are_deleted_in_bulk(self):
        Group.objects.create(name="Weg damit")
        Group.objects.filter(name="Weg damit").delete()
        self.assertFalse(Group.objects.filter(name="Weg damit").exists())

    def test_no_password_reset_without_an_account(self):
        self.assertFalse(self.member.request_password_reset(None))
