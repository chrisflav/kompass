"""End-to-end tests for the members document-generation API.

Each generator endpoint is checked for the permission gate the admin enforces
(``403`` for an unauthorized user, success for an authorized one) and, where the
artifact can be produced with pure-Python tooling, for the correct
``Content-Type``. Generators that shell out to ``pdflatex`` / ``pandoc`` guard
the heavy generation path with :func:`unittest.skipUnless` so the suite still
runs (and still verifies the gate) on hosts without those binaries installed.

Mirrors the OAuth2 bearer / ``grant`` fixtures of ``members/tests/api.py``.
"""

import datetime
import shutil
import zipfile
from functools import partial
from io import BytesIO
from unittest import skipUnless

from audit.models import AuditEntry
from contrib.testing import ApiTestMixin
from contrib.testing import assert_discarded
from contrib.testing import body
from contrib.testing import fake_renderer
from contrib.testing import grant_permissions
from contrib.testing import make_member_user
from contrib.testing import spy_render_dirs
from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone
from finance.models import Bill
from finance.models import Statement
from members.models import Freizeit
from members.models import GEMEINSCHAFTS_TOUR
from members.models import Group
from members.models import LJPProposal
from members.models import MemberNoteList
from members.models import NewMemberOnList
from pypdf import PdfReader

HAS_PDFLATEX = shutil.which("pdflatex") is not None
# Smallest thing pypdf will open; the SJR application merges the proof in.
PDF_BYTES = (
    b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
    b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]>>endobj\n"
    b"trailer<</Root 1 0 R>>\n"
)
HAS_PANDOC = shutil.which("pandoc") is not None


grant = partial(grant_permissions, app_label="members")


class MembersDocumentsApiTestCase(ApiTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        # A plain member with no permissions and no relation to the fixtures.
        cls.owner_user, cls.owner = make_member_user("owner")
        # The member placed on every list; the owner may not view them.
        cls.other_user, cls.other = make_member_user("other")
        # Global-view user: may view every member and every group.
        cls.viewer_user, cls.viewer = make_member_user("viewer")
        cls.viewer_user = grant(
            cls.viewer_user,
            "view_global_member",
            "view_group",
            "view_global_freizeit",
            "view_membernotelist",
        )
        # May view every member, but no excursion and no note list.
        cls.member_viewer_user, _ = make_member_user("member_viewer")
        cls.member_viewer_user = grant(cls.member_viewer_user, "view_global_member")
        cls.group = Group.objects.create(name="Alpenfuechse", year_from=2010, year_to=2015)

    # --- helpers ----------------------------------------------------------

    def make_excursion(self, name="Seminar"):
        excursion = Freizeit.objects.create(
            name=name,
            place="Alpen",
            tour_type=GEMEINSCHAFTS_TOUR,
            kilometers_traveled=10,
            difficulty=1,
        )
        content_type = ContentType.objects.get_for_model(Freizeit)
        NewMemberOnList.objects.create(
            member=self.other, content_type=content_type, object_id=excursion.pk
        )
        return excursion

    def make_notelist(self, title="Liste"):
        notelist = MemberNoteList.objects.create(title=title)
        content_type = ContentType.objects.get_for_model(MemberNoteList)
        NewMemberOnList.objects.create(
            member=self.other, content_type=content_type, object_id=notelist.pk
        )
        return notelist

    # --- group overview (pure python, always generatable) -----------------

    def test_group_overview_forbidden_without_permission(self):
        r = self.client.post("/api/members/documents/groups/overview", **self.auth(self.owner_user))
        self.assertEqual(r.status_code, 403)

    def test_group_overview_allowed_with_permission(self):
        spy, created = spy_render_dirs("members.excel.new_render_dir")
        with spy:
            r = self.client.post(
                "/api/members/documents/groups/overview", **self.auth(self.viewer_user)
            )
        self.assertEqual(r.status_code, 200, body(r))
        self.assertEqual(r["Content-Type"], "application/xlsx")
        self.assertTrue(r.getvalue())
        # Written apart from any other request's, and deleted once served.
        assert_discarded(self, created)

    # --- group checklist (pdflatex) ---------------------------------------

    def test_group_checklist_forbidden_without_permission(self):
        r = self.client.post(
            "/api/members/documents/groups/checklist", **self.auth(self.owner_user)
        )
        self.assertEqual(r.status_code, 403)

    def test_group_checklist_refused_without_public_groups(self):
        """No group flagged ``show_website`` means nothing to typeset.

        pdflatex answers such a document with "No pages of output", exits 0 and
        leaves a zero-byte PDF behind, which the route used to serve as a 200 —
        the browser then saved a file it could not open.
        """
        r = self.client.post(
            "/api/members/documents/groups/checklist", **self.auth(self.viewer_user)
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertTrue(r.json()["detail"])

    @skipUnless(HAS_PDFLATEX, "pdflatex not available")
    def test_group_checklist_allowed_with_permission(self):
        self.group.show_website = True
        self.group.save()
        self.other.group.add(self.group)
        r = self.client.post(
            "/api/members/documents/groups/checklist", **self.auth(self.viewer_user)
        )
        self.assertEqual(r.status_code, 200, body(r))
        self.assertEqual(r["Content-Type"], "application/pdf")
        # A status code says nothing about the file: check it really is a PDF
        # and that it carries the page the group should have produced.
        content = r.getvalue()
        self.assertTrue(content.startswith(b"%PDF"), content[:64])
        self.assertGreaterEqual(len(PdfReader(BytesIO(content)).pages), 1)

    # --- excursion crisis intervention list (pdflatex) --------------------

    def test_excursion_crisis_list_forbidden(self):
        excursion = self.make_excursion()
        r = self.client.post(
            "/api/members/documents/excursions/{}/crisis-intervention-list".format(excursion.pk),
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 403)
        # A refusal for one object is a security event in the audit trail.
        denied = AuditEntry.objects.get(action="access.denied")
        self.assertEqual(
            (denied.model, denied.object_id, denied.actor_id),
            ("members.freizeit", str(excursion.pk), self.owner_user.pk),
        )

    # Compiled for real in members.tests.basic.PDFTestCase.
    @fake_renderer()
    def test_list_documents_need_the_list_itself(self):
        # Seeing every participant is not enough: an excursion or note list one
        # may not see gives none of its documents, with or without participants.
        excursion = self.make_excursion()
        empty = Freizeit.objects.create(
            name="Leer", place="Alpen", tour_type=GEMEINSCHAFTS_TOUR, difficulty=1
        )
        for target in (excursion, empty):
            for document in ("crisis-intervention-list", "notes-list", "ljp-proofs"):
                r = self.client.post(
                    "/api/members/documents/excursions/{}/{}".format(target.pk, document),
                    **self.auth(self.member_viewer_user),
                )
                self.assertEqual(r.status_code, 403, document)
        r = self.client.post(
            "/api/members/documents/note-lists/{}/summary".format(self.make_notelist().pk),
            **self.auth(self.member_viewer_user),
        )
        self.assertEqual(r.status_code, 403)

    def test_excursion_crisis_list_allowed(self):
        excursion = self.make_excursion()
        r = self.client.post(
            "/api/members/documents/excursions/{}/crisis-intervention-list".format(excursion.pk),
            **self.auth(self.viewer_user),
        )
        self.assertEqual(r.status_code, 200, body(r))
        self.assertEqual(r["Content-Type"], "application/pdf")
        # A document made by a POST is a download in the audit trail all the same,
        # written once the file is sent: consuming the stream closes the response.
        b"".join(r.streaming_content)
        downloaded = AuditEntry.objects.get(action="export.downloaded")
        self.assertEqual(
            (downloaded.model, downloaded.object_id, downloaded.actor_id),
            ("members.freizeit", str(excursion.pk), self.viewer_user.pk),
        )
        # The kind of document, not the file name (which can hold a name).
        self.assertEqual(downloaded.data, {"document": "excursion_crisis_intervention_list"})

    # --- excursion notes list (pdflatex) ----------------------------------

    def test_excursion_notes_list_forbidden(self):
        excursion = self.make_excursion()
        r = self.client.post(
            "/api/members/documents/excursions/{}/notes-list".format(excursion.pk),
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 403)

    # Compiled for real in members.tests.basic.PDFTestCase.
    @fake_renderer()
    def test_excursion_notes_list_allowed(self):
        excursion = self.make_excursion()
        r = self.client.post(
            "/api/members/documents/excursions/{}/notes-list".format(excursion.pk),
            **self.auth(self.viewer_user),
        )
        self.assertEqual(r.status_code, 200, body(r))
        self.assertEqual(r["Content-Type"], "application/pdf")

    # --- note-list summary (pdflatex) -------------------------------------

    def test_note_list_summary_forbidden(self):
        notelist = self.make_notelist()
        r = self.client.post(
            "/api/members/documents/note-lists/{}/summary".format(notelist.pk),
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 403)

    @skipUnless(HAS_PDFLATEX, "pdflatex not available")
    def test_note_list_summary_allowed(self):
        notelist = self.make_notelist()
        r = self.client.post(
            "/api/members/documents/note-lists/{}/summary".format(notelist.pk),
            **self.auth(self.viewer_user),
        )
        self.assertEqual(r.status_code, 200, body(r))
        self.assertEqual(r["Content-Type"], "application/pdf")

    # --- ad-hoc crisis intervention list (pdflatex) -----------------------

    def _adhoc_payload(self, member):
        return {
            "activity": "Klettern",
            "place": "Halle",
            "start_date": "2026-07-12",
            "end_date": "2026-07-12",
            "description": "Ad-hoc",
            "member_ids": [member.pk],
        }

    def post_adhoc_crisis_list(self, user, payload):
        return self.client.post(
            "/api/members/documents/crisis-intervention-list",
            data=payload,
            content_type="application/json",
            **self.auth(user),
        )

    def test_adhoc_crisis_list_forbidden(self):
        # Neither may the owner create an excursion nor view the member.
        r = self.post_adhoc_crisis_list(self.owner_user, self._adhoc_payload(self.other))
        self.assertEqual(r.status_code, 403)

    def test_adhoc_crisis_list_needs_the_right_to_create_excursions(self):
        # The admin offered it with add_global_freizeit, the guard of the
        # create_excursion capability; viewing every member is not enough.
        r = self.post_adhoc_crisis_list(self.viewer_user, self._adhoc_payload(self.other))
        self.assertEqual(r.status_code, 403)

    def test_adhoc_crisis_list_needs_the_members_too(self):
        # Creating excursions does not open the members' emergency data.
        user = grant(self.owner_user, "add_global_freizeit")
        r = self.post_adhoc_crisis_list(user, self._adhoc_payload(self.other))
        self.assertEqual(r.status_code, 403)

    def test_adhoc_crisis_list_empty_selection_rejected(self):
        payload = self._adhoc_payload(self.other)
        payload["member_ids"] = []
        user = grant(self.viewer_user, "add_global_freizeit")
        self.assertEqual(self.post_adhoc_crisis_list(user, payload).status_code, 422)

    # Compiled for real in members.tests.basic.PDFTestCase.
    @fake_renderer()
    def test_adhoc_crisis_list_allowed(self):
        user = grant(self.viewer_user, "add_global_freizeit")
        r = self.post_adhoc_crisis_list(user, self._adhoc_payload(self.other))
        self.assertEqual(r.status_code, 200, body(r))
        self.assertEqual(r["Content-Type"], "application/pdf")

    # --- LJP / seminar documents (require an LJP proposal) ----------------
    #
    # The member gate runs before the LJP-proposal guard, so an unauthorized
    # user is rejected with 403 while an authorized user hitting an excursion
    # without a proposal gets 422 — both without invoking pdflatex/pandoc.

    def test_seminar_vbk_forbidden(self):
        excursion = self.make_excursion()
        r = self.client.post(
            "/api/members/documents/excursions/{}/seminar-vbk".format(excursion.pk),
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 403)

    def test_seminar_vbk_without_ljp_proposal_rejected(self):
        excursion = self.make_excursion()
        r = self.client.post(
            "/api/members/documents/excursions/{}/seminar-vbk".format(excursion.pk),
            **self.auth(self.viewer_user),
        )
        self.assertEqual(r.status_code, 422)

    def test_seminar_report_docx_forbidden(self):
        excursion = self.make_excursion()
        r = self.client.post(
            "/api/members/documents/excursions/{}/seminar-report-docx".format(excursion.pk),
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 403)

    def test_seminar_report_docx_without_ljp_proposal_rejected(self):
        excursion = self.make_excursion()
        r = self.client.post(
            "/api/members/documents/excursions/{}/seminar-report-docx".format(excursion.pk),
            **self.auth(self.viewer_user),
        )
        self.assertEqual(r.status_code, 422)

    def test_seminar_report_costs_forbidden(self):
        excursion = self.make_excursion()
        r = self.client.post(
            "/api/members/documents/excursions/{}/seminar-report-costs".format(excursion.pk),
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 403)

    def test_seminar_report_costs_without_ljp_proposal_rejected(self):
        excursion = self.make_excursion()
        r = self.client.post(
            "/api/members/documents/excursions/{}/seminar-report-costs".format(excursion.pk),
            **self.auth(self.viewer_user),
        )
        self.assertEqual(r.status_code, 422)

    def test_ljp_proofs_forbidden(self):
        excursion = self.make_excursion()
        r = self.client.post(
            "/api/members/documents/excursions/{}/ljp-proofs".format(excursion.pk),
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 403)

    def test_ljp_proofs_without_ljp_proposal_rejected(self):
        excursion = self.make_excursion()
        r = self.client.post(
            "/api/members/documents/excursions/{}/ljp-proofs".format(excursion.pk),
            **self.auth(self.viewer_user),
        )
        self.assertEqual(r.status_code, 422)

    # --- SJR application --------------------------------------------------

    def test_sjr_application_forbidden(self):
        excursion = self.make_excursion()
        r = self.client.post(
            "/api/members/documents/excursions/{}/sjr-application".format(excursion.pk),
            data={"bill_id": None},
            content_type="application/json",
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 403)

    # --- the generators themselves ----------------------------------------
    #
    # The cases above stop at the permission and the "no LJP proposal" guards.
    # These run the generators, which is where the template context is actually
    # exercised — a missing field there is a 500 no guard would catch.

    def _seminar_excursion(self, name="Seminar"):
        """An excursion with the LJP proposal the seminar documents require."""
        excursion = self.make_excursion(name)
        excursion.date = timezone.now()
        excursion.end = timezone.now() + datetime.timedelta(days=1)
        excursion.save()
        excursion.jugendleiter.add(self.viewer)
        LJPProposal.objects.create(
            excursion=excursion,
            title="Kletterkurs",
            category=LJPProposal.LJP_EDUCATIONAL,
            goal=LJPProposal.LJP_PARTICIPATION,
        )
        return excursion

    def test_seminar_vbk_allowed(self):
        excursion = self._seminar_excursion()
        spy, created = spy_render_dirs("members.excel.new_render_dir")
        with spy:
            r = self.client.post(
                "/api/members/documents/excursions/{}/seminar-vbk".format(excursion.pk),
                **self.auth(self.viewer_user),
            )
        self.assertEqual(r.status_code, 200, body(r))
        self.assertEqual(r["Content-Type"], "application/xlsx")
        self.assertTrue(r.getvalue())
        assert_discarded(self, created)

    @skipUnless(shutil.which("pandoc") is not None, "pandoc not available")
    def test_seminar_report_docx_allowed(self):
        excursion = self._seminar_excursion()
        r = self.client.post(
            "/api/members/documents/excursions/{}/seminar-report-docx".format(excursion.pk),
            **self.auth(self.viewer_user),
        )
        self.assertEqual(r.status_code, 200, body(r))

    @skipUnless(shutil.which("pandoc") is not None, "pandoc not available")
    def test_seminar_report_docx_methods_and_goals(self):
        """Filled sections reach the Word document, empty ones are left out."""
        excursion = self._seminar_excursion()
        proposal = excursion.ljpproposal
        proposal.methods = "Vormachen und Ueben"
        proposal.alpine_goals = "Sicher sichern"
        proposal.save()
        r = self.client.post(
            "/api/members/documents/excursions/{}/seminar-report-docx".format(excursion.pk),
            **self.auth(self.viewer_user),
        )
        self.assertEqual(r.status_code, 200, body(r))
        with zipfile.ZipFile(BytesIO(r.getvalue())) as docx:
            document = docx.read("word/document.xml").decode()
        self.assertIn("Methoden", document)
        self.assertIn("Vormachen und Ueben", document)
        self.assertIn("Alpinsportliche Ziele", document)
        self.assertIn("Sicher sichern", document)
        self.assertNotIn("Pädagogische Ziele", document)

    # Compiled for real in members.tests.basic.PDFTestCase.
    @fake_renderer()
    def test_seminar_report_costs_allowed(self):
        excursion = self._seminar_excursion()
        r = self.client.post(
            "/api/members/documents/excursions/{}/seminar-report-costs".format(excursion.pk),
            **self.auth(self.viewer_user),
        )
        self.assertEqual(r.status_code, 200, body(r))
        self.assertEqual(r["Content-Type"], "application/pdf")

    def test_ljp_proofs_without_a_statement_rejected(self):
        # Past the LJP-proposal guard there is a second precondition: the proofs
        # are the statement's bills, so without one there is nothing to collect.
        excursion = self._seminar_excursion()
        r = self.client.post(
            "/api/members/documents/excursions/{}/ljp-proofs".format(excursion.pk),
            **self.auth(self.viewer_user),
        )
        self.assertEqual(r.status_code, 422, r.content)

    @skipUnless(HAS_PDFLATEX, "pdflatex not available")
    def test_ljp_proofs_allowed(self):
        excursion = self._seminar_excursion()
        statement = Statement.objects.create(
            short_description="Abrechnung", explanation="", excursion=excursion
        )
        Bill.objects.create(
            statement=statement,
            short_description="Hütte",
            amount=10,
            proof=SimpleUploadedFile("beleg.pdf", PDF_BYTES, content_type="application/pdf"),
        )
        r = self.client.post(
            "/api/members/documents/excursions/{}/ljp-proofs".format(excursion.pk),
            **self.auth(self.viewer_user),
        )
        self.assertEqual(r.status_code, 200, body(r))
        self.assertEqual(r["Content-Type"], "application/pdf")

    def test_sjr_application_allowed(self):
        excursion = self._seminar_excursion()
        r = self.client.post(
            "/api/members/documents/excursions/{}/sjr-application".format(excursion.pk),
            data={"bill_id": None},
            content_type="application/json",
            **self.auth(self.viewer_user),
        )
        self.assertEqual(r.status_code, 200, body(r))
        self.assertEqual(r["Content-Type"], "application/pdf")

    def test_sjr_application_with_a_selected_invoice(self):
        excursion = self._seminar_excursion()
        statement = Statement.objects.create(
            short_description="Abrechnung", explanation="", excursion=excursion
        )
        bill = Bill.objects.create(
            statement=statement,
            short_description="Hütte",
            amount=10,
            proof=SimpleUploadedFile("beleg.pdf", PDF_BYTES, content_type="application/pdf"),
        )
        r = self.client.post(
            "/api/members/documents/excursions/{}/sjr-application".format(excursion.pk),
            data={"bill_id": bill.pk},
            content_type="application/json",
            **self.auth(self.viewer_user),
        )
        self.assertEqual(r.status_code, 200, body(r))

    def test_sjr_application_rejects_a_bill_from_another_excursion(self):
        excursion = self._seminar_excursion()
        other = Statement.objects.create(short_description="Fremd", explanation="")
        bill = Bill.objects.create(
            statement=other,
            short_description="Fremd",
            amount=10,
            proof=SimpleUploadedFile("beleg.pdf", PDF_BYTES, content_type="application/pdf"),
        )
        r = self.client.post(
            "/api/members/documents/excursions/{}/sjr-application".format(excursion.pk),
            data={"bill_id": bill.pk},
            content_type="application/json",
            **self.auth(self.viewer_user),
        )
        self.assertEqual(r.status_code, 422, r.content)

    def test_sjr_invoices_are_the_bills_with_a_proof(self):
        excursion = self.make_excursion()
        url = "/api/members/documents/excursions/{}/sjr-application/invoices".format(excursion.pk)
        r = self.client.get(url, **self.auth(self.viewer_user))
        self.assertEqual(r.status_code, 200, body(r))
        self.assertEqual(r.json(), [])
        statement = Statement.objects.create(
            short_description="Abrechnung", explanation="", excursion=excursion
        )
        bill = Bill.objects.create(
            statement=statement,
            short_description="Hütte",
            explanation="Zwei Nächte",
            amount=10,
            proof=SimpleUploadedFile("beleg.pdf", PDF_BYTES, content_type="application/pdf"),
        )
        Bill.objects.create(statement=statement, short_description="Ohne Beleg", amount=5)
        r = self.client.get(url, **self.auth(self.viewer_user))
        self.assertEqual(r.status_code, 200, body(r))
        self.assertEqual(r.json(), [{"id": bill.pk, "label": "Hütte: Zwei Nächte (10.00€)"}])

    def test_sjr_invoices_forbidden_like_the_application(self):
        excursion = self.make_excursion()
        r = self.client.get(
            "/api/members/documents/excursions/{}/sjr-application/invoices".format(excursion.pk),
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 403)

    def test_sjr_application_rejects_a_bill_without_a_proof(self):
        excursion = self._seminar_excursion()
        statement = Statement.objects.create(
            short_description="Abrechnung", explanation="", excursion=excursion
        )
        bill = Bill.objects.create(statement=statement, short_description="Ohne Beleg", amount=10)
        r = self.client.post(
            "/api/members/documents/excursions/{}/sjr-application".format(excursion.pk),
            data={"bill_id": bill.pk},
            content_type="application/json",
            **self.auth(self.viewer_user),
        )
        self.assertEqual(r.status_code, 422, r.content)
