"""Tests for the startpage public read API and the write-hardening (full_clean).

The ``/public/*`` endpoints are unauthenticated (``auth=None``) and mirror the
public website views in the former ``startpage/views.py``; the hardening tests exercise the
``full_clean`` validation added to the authenticated create/update endpoints,
which the root API maps to HTTP 422.
"""

import copy
import datetime
import os
import tempfile
from functools import partial

from contrib.testing import ApiTestMixin
from contrib.testing import grant_permissions
from contrib.testing import jpeg_upload
from contrib.testing import make_member_user
from django.conf import settings
from django.test import override_settings
from django.test import TestCase
from mailer.models import EmailAddress
from members.models import Group
from members.models import RegistrationPassword
from startpage.api import schemas
from startpage.models import FAQ
from startpage.models import Image
from startpage.models import MemberOnPost
from startpage.models import Post
from startpage.models import Section


def assert_matches_schema(test, schema_cls, body):
    """Assert ``body`` carries exactly the keys ``schema_cls`` declares.

    This is the check that would have caught ``PublicMemberBrief`` promising
    ``prename``/``lastname`` while a resolver omitted them (taxis #506): a
    missing key fails here with a clear diff instead of surfacing as a frontend
    ``TypeError`` on ``undefined`` three layers away.
    """
    test.assertEqual(set(body.keys()), set(schema_cls.model_fields.keys()), schema_cls.__name__)


grant = partial(grant_permissions, app_label="startpage")


class StartpagePublicReadApiTestCase(TestCase):
    """The unauthenticated ``/public/*`` read surface."""

    @classmethod
    def setUpTestData(cls):
        cls.recent = Section.objects.create(title="Aktuelles", urlname=settings.RECENT_SECTION)
        cls.reports = Section.objects.create(title="Berichte", urlname=settings.REPORTS_SECTION)
        cls.root = Section.objects.create(title="Verein", urlname=settings.ROOT_SECTION)
        cls.recent_post = Post.objects.create(
            title="Neue Tour",
            urlname="neue-tour",
            section=cls.recent,
            website_text="Wir waren unterwegs.",
            date=datetime.date(2026, 1, 1),
        )
        cls.report_post = Post.objects.create(
            title="Rückblick",
            urlname="rueckblick",
            section=cls.reports,
            website_text="Ein schöner Bericht.",
            date=datetime.date(2026, 2, 1),
        )
        cls.visible_group = Group.objects.create(
            name="Alpenfuechse", year_from=2010, year_to=2015, show_website=True
        )
        cls.hidden_group = Group.objects.create(
            name="Geheim", year_from=2000, year_to=2005, show_website=False
        )
        cls.leiter_user, cls.leiter = make_member_user("leiter")
        cls.visible_group.leiters.add(cls.leiter)

    # --- no authentication required ---------------------------------------

    def test_public_endpoint_needs_no_auth(self):
        r = self.client.get("/api/startpage/public/navigation")
        self.assertEqual(r.status_code, 200)

    # --- site identity ----------------------------------------------------

    def test_public_site_reports_the_configured_section(self):
        r = self.client.get("/api/startpage/public/site")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["name"], settings.SEKTION)
        self.assertEqual(body["display_name"], f"JDAV {settings.SEKTION}")
        self.assertEqual(body["street"], settings.SEKTION_STREET)
        self.assertEqual(body["town"], settings.SEKTION_TOWN)
        self.assertEqual(body["telephone"], settings.SEKTION_TELEPHONE)
        self.assertEqual(body["contact_mail"], settings.SEKTION_CONTACT_MAIL)
        self.assertEqual(body["responsible_mail"], settings.RESPONSIBLE_MAIL)
        # Nothing the imprint does not print: the endpoint is unauthenticated.
        self.assertNotIn("telefax", body)
        self.assertNotIn("board_mail", body)

    @override_settings(
        SEKTION="Musterstadt",
        SEKTION_DAV="Schwaben",
        SEKTION_LATITUDE=48.8974,
        SEKTION_LONGITUDE=9.1916,
    )
    def test_public_site_follows_the_deployment_configuration(self):
        """Nothing here is this section's: another deployment gets its own name."""
        body = self.client.get("/api/startpage/public/site").json()
        self.assertEqual(body["name"], "Musterstadt")
        self.assertEqual(body["display_name"], "JDAV Musterstadt")
        self.assertEqual(body["dav_section"], "Schwaben")
        self.assertEqual(body["latitude"], 48.8974)
        self.assertEqual(body["longitude"], 9.1916)

    @override_settings(KOMPASS_VERSION="2.0.1", KOMPASS_BUILD_SHA="15cb2527")
    def test_public_site_names_the_running_version(self):
        """Which Kompass runs here, for the footer and for bug reports."""
        body = self.client.get("/api/startpage/public/site").json()
        self.assertEqual(body["version"], "2.0.1")
        self.assertEqual(body["build_sha"], "15cb2527")

    @override_settings(INSTANCE_LABEL="TEST", INSTANCE_COLOR="#1565c0")
    def test_public_site_marks_a_test_instance(self):
        """A test instance says so, for the banner that tells it from production."""
        body = self.client.get("/api/startpage/public/site").json()
        self.assertEqual(body["instance_label"], "TEST")
        self.assertEqual(body["instance_color"], "#1565c0")

    @override_settings(INSTANCE_LABEL="")
    def test_public_site_marks_no_production_instance(self):
        self.assertEqual(self.client.get("/api/startpage/public/site").json()["instance_label"], "")

    @override_settings(SEKTION_LATITUDE=None, SEKTION_LONGITUDE=None)
    def test_public_site_omits_unconfigured_coordinates(self):
        """A deployment that set no position gets no coordinate readout."""
        body = self.client.get("/api/startpage/public/site").json()
        self.assertIsNone(body["latitude"])
        self.assertIsNone(body["longitude"])

    def test_public_site_reports_no_redirect_by_default(self):
        self.assertEqual(self.client.get("/api/startpage/public/site").json()["redirect_url"], "")

    @override_settings(STARTPAGE_REDIRECT_URL="https://www.example.org/jugend")
    def test_public_site_reports_where_the_website_lives_instead(self):
        body = self.client.get("/api/startpage/public/site").json()
        self.assertEqual(body["redirect_url"], "https://www.example.org/jugend")

    # --- the deployment's own texts ----------------------------------------

    def test_public_content_is_empty_where_the_deployment_wrote_none(self):
        r = self.client.get("/api/startpage/public/content")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"impressum": "", "faq": "", "group_introduction": ""})

    def test_public_content_renders_the_deployments_templates(self):
        with tempfile.TemporaryDirectory() as config:
            os.makedirs(os.path.join(config, "startpage"))
            with open(os.path.join(config, "startpage", "impressum_content.html"), "w") as f:
                f.write("{% load i18n %}<p>Vereinsregister {{ 1|add:1 }}</p>")
            templates = copy.deepcopy(settings.TEMPLATES)
            templates[0]["DIRS"] = [config, *templates[0]["DIRS"]]
            with override_settings(TEMPLATES=templates, PUBLIC_API_CACHE_SECONDS=0):
                body = self.client.get("/api/startpage/public/content").json()
        self.assertEqual(body["impressum"], "<p>Vereinsregister 2</p>")
        self.assertEqual(body["faq"], "")

    # --- navigation -------------------------------------------------------

    def test_public_navigation(self):
        r = self.client.get("/api/startpage/public/navigation")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertIn(self.recent.pk, {s["id"] for s in body["sections"]})
        group_ids = {g["id"] for g in body["groups"]}
        self.assertIn(self.visible_group.pk, group_ids)
        self.assertNotIn(self.hidden_group.pk, group_ids)
        self.assertEqual(body["root_section"]["urlname"], settings.ROOT_SECTION)

    # --- index ------------------------------------------------------------

    def test_public_index(self):
        r = self.client.get("/api/startpage/public/index")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual({p["id"] for p in body["recent_posts"]}, {self.recent_post.pk})
        self.assertEqual({p["id"] for p in body["reports"]}, {self.report_post.pk})
        self.assertEqual(body["recent_posts"][0]["website_text"], "Wir waren unterwegs.")

    def test_public_index_is_bounded(self):
        """The landing page leads with one story and lists a few; the full
        archives live behind /aktuelles and /berichte. It used to return every
        post, so the page grew without limit as the section published."""
        for i in range(9):
            Post.objects.create(
                title=f"Extra {i}",
                urlname=f"extra-{i}",
                section=self.recent,
                date=datetime.date(2026, 1, 1) + datetime.timedelta(days=i),
                website_text="x",
            )
        r = self.client.get("/api/startpage/public/index")
        self.assertEqual(r.status_code, 200)
        self.assertLessEqual(len(r.json()["recent_posts"]), 5)

    def test_public_post_carries_its_lead_image(self):
        """Posts have always had images; no public schema exposed them, so the
        whole public site rendered text-only."""
        Image.objects.create(
            post=self.recent_post,
            f=jpeg_upload("berg.jpg"),
        )
        r = self.client.get("/api/startpage/public/index")
        self.assertEqual(r.status_code, 200)
        post = next(p for p in r.json()["recent_posts"] if p["id"] == self.recent_post.pk)
        self.assertRegex(post["image"], r"^/media/images/[0-9a-f]{32}\.jpg$")

    def test_public_post_without_an_image_reports_none(self):
        r = self.client.get("/api/startpage/public/index")
        post = next(p for p in r.json()["reports"] if p["id"] == self.report_post.pk)
        self.assertIsNone(post["image"])

    # --- aktuelles / berichte ---------------------------------------------

    def test_public_aktuelles(self):
        r = self.client.get("/api/startpage/public/aktuelles")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["section"]["urlname"], settings.RECENT_SECTION)
        self.assertEqual({p["id"] for p in body["posts"]}, {self.recent_post.pk})

    def test_public_berichte(self):
        r = self.client.get("/api/startpage/public/berichte")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["section"]["urlname"], settings.REPORTS_SECTION)
        self.assertEqual({p["id"] for p in body["posts"]}, {self.report_post.pk})

    def test_public_aktuelles_missing_section_404(self):
        Section.objects.filter(urlname=settings.RECENT_SECTION).delete()
        r = self.client.get("/api/startpage/public/aktuelles")
        self.assertEqual(r.status_code, 404)

    # --- faqs -------------------------------------------------------------

    def test_public_faqs(self):
        FAQ.objects.create(question="Wann?", answer="Montags.")
        r = self.client.get("/api/startpage/public/faqs")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(len(body), 1)
        self.assertEqual(body[0]["answer"], "Montags.")
        assert_matches_schema(self, schemas.FAQOut, body[0])

    # --- groups -----------------------------------------------------------

    def test_public_groups_lists_only_visible(self):
        r = self.client.get("/api/startpage/public/groups")
        self.assertEqual(r.status_code, 200)
        ids = {g["id"] for g in r.json()}
        self.assertEqual(ids, {self.visible_group.pk})
        for group in r.json():
            assert_matches_schema(self, schemas.PublicGroupBrief, group)

    def test_public_group_detail(self):
        r = self.client.get("/api/startpage/public/groups/{}".format(self.visible_group.name))
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["name"], "Alpenfuechse")
        self.assertEqual({p["id"] for p in body["people"]}, {self.leiter.pk})

    def test_public_group_detail_exposes_registration_flag(self):
        # The SPA gates the registration link on this flag, the way
        # ``startpage/gruppen/detail.html`` does.
        self.visible_group.show_website_registration = True
        self.visible_group.save()
        r = self.client.get("/api/startpage/public/groups/{}".format(self.visible_group.name))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["show_website_registration"])

    def test_public_group_detail_with_weekday(self):
        # Regression: a group with a weekday set previously returned 500 because
        # the gettext_lazy weekday label reached pydantic as a proxy, not a str.
        group = Group.objects.create(
            name="Dienstagsgruppe",
            year_from=2010,
            year_to=2015,
            show_website=True,
            show_website_weekday=True,
            weekday=1,
            start_time=datetime.time(18, 0),
            end_time=datetime.time(20, 0),
        )
        r = self.client.get("/api/startpage/public/groups/{}".format(group.name))
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["weekday_display"])
        self.assertIsInstance(body["weekday_display"], str)

    def _group_detail_with_flags(self, **flags):
        """A public group with every detail filled in and the given flags."""
        group = Group.objects.create(
            name="Flaggruppe",
            year_from=2011,
            year_to=2013,
            show_website=True,
            weekday=2,
            start_time=datetime.time(17, 0),
            end_time=datetime.time(19, 0),
            contact_email=EmailAddress.objects.create(name="flaggruppe"),
            **flags,
        )
        RegistrationPassword.objects.create(group=group, password="flaggruppe-pw")
        r = self.client.get("/api/startpage/public/groups/{}".format(group.name))
        self.assertEqual(r.status_code, 200)
        assert_matches_schema(self, schemas.PublicGroupDetail, r.json())
        return r.json()

    def test_public_group_detail_hides_details_without_flags(self):
        # Security: the anonymous API must not publish what the section chose
        # to keep off the website; hiding it only in the SPA is not enough.
        body = self._group_detail_with_flags()
        self.assertIsNone(body["age_info"])
        self.assertFalse(body["has_age_info"])
        self.assertIsNone(body["weekday_display"])
        self.assertIsNone(body["time_slot"])
        self.assertIsNone(body["contact_email"])
        self.assertFalse(body["has_registration_password"])
        self.assertNotIn("2011", str(body))
        self.assertNotIn("17:00", str(body))
        self.assertNotIn("flaggruppe@", str(body))

    def test_public_group_detail_year_flag(self):
        body = self._group_detail_with_flags(show_website_year=True)
        self.assertTrue(body["has_age_info"])
        self.assertIn("2011", body["age_info"])
        self.assertIsNone(body["weekday_display"])

    def test_public_group_detail_weekday_flag(self):
        body = self._group_detail_with_flags(show_website_weekday=True)
        self.assertTrue(body["weekday_display"])
        self.assertIsNone(body["time_slot"])

    def test_public_group_detail_time_flag(self):
        body = self._group_detail_with_flags(show_website_time=True)
        self.assertEqual(body["time_slot"], "17:00 – 19:00")
        self.assertIsNone(body["weekday_display"])

    def test_public_group_detail_contact_email_flag(self):
        body = self._group_detail_with_flags(show_website_contact_email=True)
        self.assertTrue(body["contact_email"].startswith("flaggruppe@"))
        self.assertIsNone(body["age_info"])

    def test_public_group_detail_contact_email_flag_without_address(self):
        group = Group.objects.create(
            name="Ohnemail", show_website=True, show_website_contact_email=True
        )
        r = self.client.get("/api/startpage/public/groups/{}".format(group.name))
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(r.json()["contact_email"])

    def test_public_group_detail_registration_flag(self):
        body = self._group_detail_with_flags(show_website_registration=True)
        self.assertTrue(body["has_registration_password"])
        self.assertIsNone(body["contact_email"])

    def test_public_group_detail_hidden_group_details_404(self):
        # A group off the website is not public at all, whatever its detail
        # flags say; it is also missing from the public list.
        self.hidden_group.show_website_year = True
        self.hidden_group.show_website_contact_email = True
        self.hidden_group.save()
        r = self.client.get("/api/startpage/public/groups/{}".format(self.hidden_group.name))
        self.assertEqual(r.status_code, 404)
        r = self.client.get("/api/startpage/public/groups")
        self.assertNotIn(self.hidden_group.pk, {g["id"] for g in r.json()})

    def test_public_group_detail_hidden_404(self):
        r = self.client.get("/api/startpage/public/groups/{}".format(self.hidden_group.name))
        self.assertEqual(r.status_code, 404)

    def test_public_group_detail_unknown_404(self):
        r = self.client.get("/api/startpage/public/groups/DoesNotExist")
        self.assertEqual(r.status_code, 404)

    # --- timetable --------------------------------------------------------

    def _timetable_group(self, name, weekday, start=None, end=None, **flags):
        fields = {
            "show_website": True,
            "show_website_weekday": True,
            "show_website_time": True,
            "show_website_year": True,
        }
        fields.update(flags)
        return Group.objects.create(
            name=name,
            year_from=2012,
            year_to=2014,
            weekday=weekday,
            start_time=start,
            end_time=end,
            **fields,
        )

    def test_public_timetable_lists_only_website_groups_with_weekday(self):
        t = datetime.time
        shown = self._timetable_group("Montagsgruppe", 0, t(17), t(19))
        self._timetable_group("Versteckt", 1, t(17), t(19), show_website=False)
        self._timetable_group("Ohne Wochentag", 2, t(17), t(19), show_website_weekday=False)
        self._timetable_group("Kein Termin", None)
        r = self.client.get("/api/startpage/public/timetable")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        # ``visible_group`` has no weekday, ``hidden_group`` is not on the website.
        self.assertEqual([e["id"] for e in body], [shown.pk])
        assert_matches_schema(self, schemas.PublicTimetableEntry, body[0])
        self.assertEqual(
            body[0],
            {
                "id": shown.pk,
                "name": "Montagsgruppe",
                "weekday": 0,
                "weekday_display": shown.get_weekday_display_info(),
                "start_time": "17:00",
                "end_time": "19:00",
                "age_info": str(shown.get_age_info()),
            },
        )

    def test_public_timetable_hides_fields_the_group_page_hides(self):
        t = datetime.time
        self._timetable_group(
            "Diskret", 3, t(16, 30), t(18), show_website_time=False, show_website_year=False
        )
        halbe = self._timetable_group("Halbe Zeit", 4, t(16, 30))
        body = self.client.get("/api/startpage/public/timetable").json()
        for entry in body:
            self.assertIsNone(entry["start_time"], entry["name"])
            self.assertIsNone(entry["end_time"], entry["name"])
        self.assertEqual([e["age_info"] for e in body], [None, str(halbe.get_age_info())])

    def test_public_timetable_is_ordered_by_weekday_time_and_name(self):
        t = datetime.time
        self._timetable_group("Sonntag", 6, t(10), t(12))
        self._timetable_group("Di spät", 1, t(19), t(21))
        self._timetable_group("Di ohne Zeit", 1)
        self._timetable_group("Di früh B", 1, t(16), t(18))
        self._timetable_group("Di früh A", 1, t(16), t(17))
        self._timetable_group("Montag", 0, t(20), t(22))
        body = self.client.get("/api/startpage/public/timetable").json()
        self.assertEqual(
            [e["name"] for e in body],
            ["Montag", "Di früh A", "Di früh B", "Di spät", "Di ohne Zeit", "Sonntag"],
        )

    # --- sections ---------------------------------------------------------

    def test_public_sections(self):
        r = self.client.get("/api/startpage/public/sections")
        self.assertEqual(r.status_code, 200)
        ids = {s["id"] for s in r.json()}
        self.assertTrue({self.recent.pk, self.reports.pk, self.root.pk} <= ids)
        for section in r.json():
            assert_matches_schema(self, schemas.SectionBrief, section)

    def test_public_section_detail(self):
        self.root.website_text = "Über uns."
        self.root.save()
        r = self.client.get("/api/startpage/public/sections/{}".format(settings.ROOT_SECTION))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["website_text"], "Über uns.")
        assert_matches_schema(self, schemas.SectionOut, r.json())

    def test_public_section_detail_unknown_404(self):
        r = self.client.get("/api/startpage/public/sections/nope-nope")
        self.assertEqual(r.status_code, 404)

    # --- post detail ------------------------------------------------------

    def test_public_post_detail(self):
        self.recent_post.groups.add(self.visible_group)
        member_user, member = make_member_user("teilnehmer")
        member.group.add(self.visible_group)
        mop = MemberOnPost.objects.create(
            post=self.recent_post, description="Gipfelfoto", tag="gipfel"
        )
        mop.members.add(member)

        r = self.client.get(
            "/api/startpage/public/sections/{}/posts/{}".format(
                settings.RECENT_SECTION, self.recent_post.urlname
            )
        )
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["title"], "Neue Tour")
        self.assertEqual(body["section"]["urlname"], settings.RECENT_SECTION)
        self.assertEqual({p["id"] for p in body["people"]}, {member.pk})
        self.assertEqual(len(body["people_on_post"]), 1)
        self.assertEqual(body["people_on_post"][0]["tag"], "gipfel")
        self.assertEqual({m["id"] for m in body["people_on_post"][0]["members"]}, {member.pk})

    def test_public_post_detail_unknown_404(self):
        r = self.client.get(
            "/api/startpage/public/sections/{}/posts/missing".format(settings.RECENT_SECTION)
        )
        self.assertEqual(r.status_code, 404)


class StartpageWriteHardeningTestCase(ApiTestMixin, TestCase):
    """``full_clean`` on the authenticated create/update endpoints (HTTP 422)."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.editor_user, _ = make_member_user("editor")
        cls.editor_user = grant(
            cls.editor_user,
            "add_section",
            "change_section",
            "add_post",
            "add_link",
        )
        cls.section = Section.objects.create(title="Aktuelles", urlname="aktuelles")

    def test_create_section_rejects_duplicate_urlname(self):
        r = self.client.post(
            "/api/startpage/sections",
            data={"title": "Zweitens", "urlname": "aktuelles"},
            content_type="application/json",
            **self.auth(self.editor_user),
        )
        self.assertEqual(r.status_code, 422)
        self.assertEqual(Section.objects.filter(urlname="aktuelles").count(), 1)

    def test_create_link_rejects_invalid_url(self):
        r = self.client.post(
            "/api/startpage/links",
            data={"title": "Kaputt", "url": "not a url"},
            content_type="application/json",
            **self.auth(self.editor_user),
        )
        self.assertEqual(r.status_code, 422)

    def test_create_post_rejects_missing_section(self):
        r = self.client.post(
            "/api/startpage/posts",
            data={"title": "Tour", "urlname": "tour"},
            content_type="application/json",
            **self.auth(self.editor_user),
        )
        self.assertEqual(r.status_code, 422)
        self.assertFalse(Post.objects.filter(urlname="tour").exists())

    def test_update_section_keeps_own_urlname(self):
        r = self.client.put(
            "/api/startpage/sections/{}".format(self.section.pk),
            data={"title": "Neu", "urlname": "aktuelles"},
            content_type="application/json",
            **self.auth(self.editor_user),
        )
        self.assertEqual(r.status_code, 200)
        self.section.refresh_from_db()
        self.assertEqual(self.section.title, "Neu")
