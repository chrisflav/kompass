"""End-to-end tests for the startpage REST API.

These exercise the real authentication path (OAuth2 bearer tokens) and the
standard Django permission gating used by the plain startpage content models,
mirroring the structure of ``members/tests/api.py``.
"""

import datetime
import uuid

from contrib.testing import html_upload
from contrib.testing import image_bytes
from contrib.testing import jpeg_upload
from contrib.testing import pdf_upload
from contrib.testing import png_upload
from contrib.testing import svg_upload
from django.conf import settings
from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from members.models import DIVERSE
from members.models import Group
from members.models import Member
from oauth2_provider.models import get_access_token_model
from oauth2_provider.models import get_application_model
from startpage.models import FAQ
from startpage.models import Image
from startpage.models import Link
from startpage.models import MemberOnPost
from startpage.models import Post
from startpage.models import Section

Application = get_application_model()
AccessToken = get_access_token_model()


def make_member_user(username):
    user = User.objects.create_user(username=username, password="secret", is_staff=True)
    member = Member.objects.create(
        prename=username.title(),
        lastname="Test",
        birth_date=timezone.now().date(),
        email=settings.TEST_MAIL,
        gender=DIVERSE,
    )
    member.user = user
    member.save()
    return user, member


def grant(user, *codenames):
    for codename in codenames:
        user.user_permissions.add(
            Permission.objects.get(content_type__app_label="startpage", codename=codename)
        )
    # Return a fresh instance so the permission cache is clear.
    return User.objects.get(pk=user.pk)


class StartpageApiTestCase(TestCase):
    def setUp(self):
        self.application = Application.objects.create(
            name="test-client",
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_PASSWORD,
            # Short secret: the default 128-char one exceeds bcrypt's 72-byte
            # limit configured via PASSWORD_HASHERS.
            client_secret="test-secret",
        )
        self.plain_user, self.plain_member = make_member_user("plain")
        self.editor_user, self.editor_member = make_member_user("editor")
        self.editor_user = grant(
            self.editor_user,
            "view_section",
            "add_section",
            "change_section",
            "delete_section",
            "view_post",
            "add_post",
            "change_post",
            "delete_post",
            "view_faq",
            "add_faq",
            "change_faq",
            "delete_faq",
            "view_link",
            "add_link",
            "change_link",
            "delete_link",
            "view_image",
            "add_image",
            "change_image",
            "delete_image",
            "view_memberonpost",
            "add_memberonpost",
            "change_memberonpost",
            "delete_memberonpost",
        )
        self.section = Section.objects.create(title="Aktuelles", urlname="aktuelles")
        self.group = Group.objects.create(name="Alpenfuechse", year_from=2010, year_to=2015)

    def auth(self, user):
        token = AccessToken.objects.create(
            user=user,
            application=self.application,
            token="tok-{}-{}".format(user.username, uuid.uuid4().hex[:8]),
            expires=timezone.now() + datetime.timedelta(days=1),
            scope="read write kompass-api",
        )
        return {"HTTP_AUTHORIZATION": "Bearer {}".format(token.token)}

    # --- permission gating ------------------------------------------------

    def test_list_forbidden_without_permission(self):
        r = self.client.get("/api/startpage/sections", **self.auth(self.plain_user))
        self.assertEqual(r.status_code, 403)

    def test_list_allowed_with_permission(self):
        r = self.client.get("/api/startpage/sections", **self.auth(self.editor_user))
        self.assertEqual(r.status_code, 200)
        self.assertEqual({s["id"] for s in r.json()}, {self.section.pk})

    def test_create_forbidden_without_permission(self):
        r = self.client.post(
            "/api/startpage/sections",
            data={"title": "Neu", "urlname": "neu"},
            content_type="application/json",
            **self.auth(self.plain_user),
        )
        self.assertEqual(r.status_code, 403)
        self.assertFalse(Section.objects.filter(urlname="neu").exists())

    # --- sections ---------------------------------------------------------

    def test_section_crud(self):
        r = self.client.post(
            "/api/startpage/sections",
            data={"title": "Ausbildung", "urlname": "ausbildung"},
            content_type="application/json",
            **self.auth(self.editor_user),
        )
        self.assertEqual(r.status_code, 200)
        section_id = r.json()["id"]
        self.assertTrue(Section.objects.filter(pk=section_id, title="Ausbildung").exists())

        r = self.client.put(
            "/api/startpage/sections/{}".format(section_id),
            data={"title": "Kurse", "urlname": "ausbildung", "show_in_navigation": False},
            content_type="application/json",
            **self.auth(self.editor_user),
        )
        self.assertEqual(r.status_code, 200)
        section = Section.objects.get(pk=section_id)
        self.assertEqual(section.title, "Kurse")
        self.assertFalse(section.show_in_navigation)

        r = self.client.delete(
            "/api/startpage/sections/{}".format(section_id), **self.auth(self.editor_user)
        )
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Section.objects.filter(pk=section_id).exists())

    def test_urlname_must_match_the_admin_pattern(self):
        # ``SectionForm`` / ``PostForm``: only STARTPAGE_URL_NAME_PATTERN characters.
        headers = self.auth(self.editor_user)
        message = ["Die URL darf nur aus Buchstaben, Zahlen, _, -, :, * oder Leerzeichen bestehen."]
        post = Post.objects.create(title="Alt", urlname="alt", section=self.section)
        for method, url, data in (
            ("post", "/api/startpage/sections", {"title": "X"}),
            ("put", f"/api/startpage/sections/{self.section.pk}", {"title": "X"}),
            ("post", "/api/startpage/posts", {"title": "X", "group_ids": []}),
            ("put", f"/api/startpage/posts/{post.pk}", {"title": "X", "group_ids": []}),
        ):
            with self.subTest(method=method, url=url):
                r = getattr(self.client, method)(
                    url,
                    data={**data, "urlname": "a/b?c"},
                    content_type="application/json",
                    **headers,
                )
                self.assertEqual(r.status_code, 422, r.content)
                self.assertEqual(r.json()["errors"], {"urlname": message})
        self.assertFalse(Section.objects.filter(urlname="a/b?c").exists())
        self.assertFalse(Post.objects.filter(urlname="a/b?c").exists())
        r = self.client.post(
            "/api/startpage/sections",
            data={"title": "Touren", "urlname": "touren-2024: alle*_x"},
            content_type="application/json",
            **headers,
        )
        self.assertEqual(r.status_code, 200, r.content)

    # --- posts (M2M groups + section FK) ----------------------------------

    def test_post_create_with_groups_and_section(self):
        r = self.client.post(
            "/api/startpage/posts",
            data={
                "title": "Tour",
                "urlname": "tour",
                "section_id": self.section.pk,
                "group_ids": [self.group.pk],
            },
            content_type="application/json",
            **self.auth(self.editor_user),
        )
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["section"]["id"], self.section.pk)
        self.assertEqual({g["id"] for g in body["groups"]}, {self.group.pk})
        post = Post.objects.get(pk=body["id"])
        self.assertEqual(list(post.groups.all()), [self.group])

    def test_post_update_replaces_groups(self):
        post = Post.objects.create(title="Alt", urlname="alt", section=self.section)
        post.groups.add(self.group)
        other_group = Group.objects.create(name="Adler", year_from=2000, year_to=2005)

        r = self.client.put(
            "/api/startpage/posts/{}".format(post.pk),
            data={
                "title": "Neu",
                "urlname": "alt",
                "section_id": self.section.pk,
                "group_ids": [other_group.pk],
            },
            content_type="application/json",
            **self.auth(self.editor_user),
        )
        self.assertEqual(r.status_code, 200)
        post.refresh_from_db()
        self.assertEqual(post.title, "Neu")
        self.assertEqual(list(post.groups.all()), [other_group])

    def test_post_list_queries_do_not_grow_with_sections(self):
        def add_posts(n):
            for _ in range(n):
                section = Section.objects.create(
                    title="Rubrik", urlname="rubrik{}".format(Section.objects.count())
                )
                Post.objects.create(title="Tour", urlname="tour", section=section)

        def count_queries():
            with CaptureQueriesContext(connection) as queries:
                r = self.client.get("/api/startpage/posts", **headers)
            self.assertEqual(r.status_code, 200, r.content)
            return r.json(), len(queries)

        headers = self.auth(self.editor_user)
        add_posts(2)
        _, few = count_queries()
        add_posts(4)
        body, many = count_queries()
        self.assertEqual(many, few)
        self.assertEqual(len(body), 6)
        self.assertEqual(
            {row["section_id"] for row in body},
            set(Section.objects.exclude(pk=self.section.pk).values_list("pk", flat=True)),
        )
        self.assertTrue(all(row["section_title"] == "Rubrik" for row in body))

    # --- what the lists show ----------------------------------------------

    def test_section_brief_exposes_absolute_urlname(self):
        r = self.client.get("/api/startpage/sections", **self.auth(self.editor_user))
        self.assertEqual(r.status_code, 200, r.content)
        entry = next(s for s in r.json() if s["id"] == self.section.pk)
        self.assertIsInstance(entry["absolute_urlname"], str)

    def test_post_brief_exposes_section_title_and_urlname(self):
        post = Post.objects.create(
            title="Bericht", urlname="bericht", date=datetime.date(2026, 7, 1), section=self.section
        )
        r = self.client.get("/api/startpage/posts", **self.auth(self.editor_user))
        self.assertEqual(r.status_code, 200, r.content)
        entry = next(p for p in r.json() if p["id"] == post.pk)
        self.assertEqual(entry["section_id"], self.section.pk)
        self.assertEqual(entry["section_title"], "Aktuelles")
        self.assertIsInstance(entry["absolute_urlname"], str)

    def test_post_brief_section_title_none_when_no_section(self):
        orphan = Post.objects.create(title="Solo", urlname="solo", section=None)
        r = self.client.get("/api/startpage/posts", **self.auth(self.editor_user))
        self.assertEqual(r.status_code, 200)
        entry = next(p for p in r.json() if p["id"] == orphan.pk)
        self.assertIsNone(entry["section_title"])

    def test_post_list_forbidden_without_permission(self):
        r = self.client.get("/api/startpage/posts", **self.auth(self.plain_user))
        self.assertEqual(r.status_code, 403)

    def test_create_section_blank_title_returns_422(self):
        r = self.client.post(
            "/api/startpage/sections",
            data={"title": "", "urlname": "neu"},
            content_type="application/json",
            **self.auth(self.editor_user),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertFalse(Section.objects.filter(urlname="neu").exists())

    # --- faqs -------------------------------------------------------------

    def test_faq_crud(self):
        r = self.client.post(
            "/api/startpage/faqs",
            data={"question": "Wann?", "answer": "Montags."},
            content_type="application/json",
            **self.auth(self.editor_user),
        )
        self.assertEqual(r.status_code, 200)
        faq_id = r.json()["id"]
        self.assertEqual(FAQ.objects.get(pk=faq_id).answer, "Montags.")

        r = self.client.get("/api/startpage/faqs/{}".format(faq_id), **self.auth(self.editor_user))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["question"], "Wann?")

    # --- links (incl. icon upload with content-type constraint) -----------

    def test_link_crud(self):
        r = self.client.post(
            "/api/startpage/links",
            data={"title": "DAV", "url": "https://dav.de"},
            content_type="application/json",
            **self.auth(self.editor_user),
        )
        self.assertEqual(r.status_code, 200)
        link_id = r.json()["id"]
        self.assertEqual(Link.objects.get(pk=link_id).url, "https://dav.de")

    def test_link_list_carries_description_and_icon(self):
        """The dashboard needs icon + description from the list endpoint."""
        with_icon = Link.objects.create(
            title="DAV", description="Alpenverein", url="https://dav.de"
        )
        with_icon.icon = png_upload("icon.png")
        with_icon.save()
        Link.objects.create(title="JDAV", description="", url="https://jdav.de")

        r = self.client.get("/api/startpage/links", **self.auth(self.editor_user))
        self.assertEqual(r.status_code, 200)
        by_title = {row["title"]: row for row in r.json()}
        self.assertEqual(by_title["DAV"]["description"], "Alpenverein")
        self.assertEqual(by_title["DAV"]["icon"], with_icon.icon.url)
        self.assertEqual(by_title["JDAV"]["description"], "")
        self.assertIsNone(by_title["JDAV"]["icon"])

    def test_link_list_hides_invisible_links_by_default(self):
        """The dashboard's listing must not leak hidden links' description/icon."""
        visible = Link.objects.create(title="DAV", url="https://dav.de", visible=True)
        hidden = Link.objects.create(title="Intern", url="https://intern.de", visible=False)

        r = self.client.get("/api/startpage/links", **self.auth(self.editor_user))
        self.assertEqual(r.status_code, 200)
        ids = {row["id"] for row in r.json()}
        self.assertIn(visible.pk, ids)
        self.assertNotIn(hidden.pk, ids)

    def test_link_list_needs_no_permission_for_the_dashboard(self):
        """The admin index showed the visible links to everyone signed in."""
        visible = Link.objects.create(title="DAV", url="https://dav.de", visible=True)
        hidden = Link.objects.create(title="Intern", url="https://intern.de", visible=False)

        r = self.client.get("/api/startpage/links", **self.auth(self.plain_user))
        self.assertEqual(r.status_code, 200)
        ids = {row["id"] for row in r.json()}
        self.assertIn(visible.pk, ids)
        self.assertNotIn(hidden.pk, ids)
        r = self.client.get(
            "/api/startpage/links?include_hidden=true", **self.auth(self.plain_user)
        )
        self.assertEqual(r.status_code, 403)

    def test_link_list_include_hidden_shows_invisible_links(self):
        """The CMS editor passes include_hidden=true to manage hidden links too."""
        visible = Link.objects.create(title="DAV", url="https://dav.de", visible=True)
        hidden = Link.objects.create(title="Intern", url="https://intern.de", visible=False)

        r = self.client.get(
            "/api/startpage/links?include_hidden=true", **self.auth(self.editor_user)
        )
        self.assertEqual(r.status_code, 200)
        ids = {row["id"] for row in r.json()}
        self.assertIn(visible.pk, ids)
        self.assertIn(hidden.pk, ids)

    def test_link_icon_upload_valid(self):
        link = Link.objects.create(title="DAV", url="https://dav.de")
        icon = png_upload("icon.png")
        r = self.client.post(
            "/api/startpage/links/{}/icon".format(link.pk),
            data={"icon": icon},
            **self.auth(self.editor_user),
        )
        self.assertEqual(r.status_code, 200)
        link.refresh_from_db()
        self.assertTrue(link.icon)

    def test_link_icon_upload_rejects_wrong_content_type(self):
        link = Link.objects.create(title="DAV", url="https://dav.de")
        bad = pdf_upload("icon.pdf")
        r = self.client.post(
            "/api/startpage/links/{}/icon".format(link.pk),
            data={"icon": bad},
            **self.auth(self.editor_user),
        )
        self.assertEqual(r.status_code, 422)
        link.refresh_from_db()
        self.assertFalse(link.icon)

    # --- images (file upload) ---------------------------------------------

    def test_image_create_and_delete(self):
        post = Post.objects.create(title="Tour", urlname="tour", section=self.section)
        f = jpeg_upload("pic.jpg")
        r = self.client.post(
            "/api/startpage/images",
            data={"post_id": post.pk, "f": f},
            **self.auth(self.editor_user),
        )
        self.assertEqual(r.status_code, 200)
        image_id = r.json()["id"]
        image = Image.objects.get(pk=image_id)
        self.assertEqual(image.post, post)
        self.assertTrue(image.f)

        r = self.client.delete(
            "/api/startpage/images/{}".format(image_id), **self.auth(self.editor_user)
        )
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Image.objects.filter(pk=image_id).exists())

    def test_image_create_refuses_a_page_posing_as_an_image(self):
        # Post images are served to anyone (`media_access`).
        post = Post.objects.create(title="Tour", urlname="tour", section=self.section)
        for bad in (html_upload("x.html", "image/jpeg"), svg_upload("x.svg", "image/png")):
            r = self.client.post(
                "/api/startpage/images",
                data={"post_id": post.pk, "f": bad},
                **self.auth(self.editor_user),
            )
            self.assertEqual(r.status_code, 422, r.content)
        self.assertFalse(Image.objects.filter(post=post).exists())

    def test_image_create_forbidden_without_permission(self):
        post = Post.objects.create(title="Tour", urlname="tour", section=self.section)
        f = jpeg_upload("pic.jpg")
        r = self.client.post(
            "/api/startpage/images",
            data={"post_id": post.pk, "f": f},
            **self.auth(self.plain_user),
        )
        self.assertEqual(r.status_code, 403)
        self.assertFalse(Image.objects.exists())

    # --- members on posts (M2M members) -----------------------------------

    def test_member_on_post_crud(self):
        post = Post.objects.create(title="Tour", urlname="tour", section=self.section)
        r = self.client.post(
            "/api/startpage/member-on-posts",
            data={
                "post_id": post.pk,
                "description": "Gipfelfoto",
                "tag": "gipfel",
                "member_ids": [self.plain_member.pk],
            },
            content_type="application/json",
            **self.auth(self.editor_user),
        )
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual({m["id"] for m in body["members"]}, {self.plain_member.pk})
        mop = MemberOnPost.objects.get(pk=body["id"])
        self.assertEqual(mop.tag, "gipfel")
        self.assertEqual(list(mop.members.all()), [self.plain_member])

    # --- the read, update and delete halves of each resource --------------
    #
    # The cases above create content and read one item back; these walk the
    # rest of each resource's cycle, which is what the SPA's edit screens use.

    def test_list_and_retrieve_faqs(self):
        faq = FAQ.objects.create(question="Wann?", answer="Montags.")
        listed = self.client.get("/api/startpage/faqs", **self.auth(self.editor_user))
        self.assertEqual(listed.status_code, 200, listed.content)
        self.assertIn(faq.pk, {row["id"] for row in listed.json()})

    def test_update_faq(self):
        faq = FAQ.objects.create(question="Wann?", answer="Montags.")
        r = self.client.put(
            "/api/startpage/faqs/{}".format(faq.pk),
            data={"question": "Wann genau?", "answer": "Dienstags."},
            content_type="application/json",
            **self.auth(self.editor_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        faq.refresh_from_db()
        self.assertEqual(faq.question, "Wann genau?")
        self.assertEqual(faq.answer, "Dienstags.")

    def test_delete_faq(self):
        faq = FAQ.objects.create(question="Weg?", answer="Ja.")
        r = self.client.delete(
            "/api/startpage/faqs/{}".format(faq.pk), **self.auth(self.editor_user)
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(FAQ.objects.filter(pk=faq.pk).exists())

    def test_list_and_retrieve_links(self):
        link = Link.objects.create(title="DAV", url="https://dav.de")
        listed = self.client.get("/api/startpage/links", **self.auth(self.editor_user))
        self.assertEqual(listed.status_code, 200, listed.content)
        self.assertIn(link.pk, {row["id"] for row in listed.json()})

        fetched = self.client.get(
            "/api/startpage/links/{}".format(link.pk), **self.auth(self.editor_user)
        )
        self.assertEqual(fetched.status_code, 200, fetched.content)
        self.assertEqual(fetched.json()["url"], "https://dav.de")

    def test_update_link(self):
        link = Link.objects.create(title="DAV", url="https://dav.de")
        r = self.client.put(
            "/api/startpage/links/{}".format(link.pk),
            data={
                "title": "Alpenverein",
                "description": "Sektion",
                "url": "https://alpenverein.de",
                "visible": False,
            },
            content_type="application/json",
            **self.auth(self.editor_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        link.refresh_from_db()
        self.assertEqual(link.title, "Alpenverein")
        self.assertEqual(link.url, "https://alpenverein.de")
        self.assertFalse(link.visible)

    def test_delete_link(self):
        link = Link.objects.create(title="Weg", url="https://weg.de")
        r = self.client.delete(
            "/api/startpage/links/{}".format(link.pk), **self.auth(self.editor_user)
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(Link.objects.filter(pk=link.pk).exists())

    def test_delete_post(self):
        post = Post.objects.create(title="Weg", urlname="weg", section=self.section)
        r = self.client.delete(
            "/api/startpage/posts/{}".format(post.pk), **self.auth(self.editor_user)
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(Post.objects.filter(pk=post.pk).exists())

    def test_retrieve_post_and_section(self):
        post = Post.objects.create(title="Tour", urlname="tour", section=self.section)
        r = self.client.get(
            "/api/startpage/posts/{}".format(post.pk), **self.auth(self.editor_user)
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["title"], "Tour")

        r = self.client.get(
            "/api/startpage/sections/{}".format(self.section.pk), **self.auth(self.editor_user)
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["urlname"], "aktuelles")

    def _image(self):
        post = Post.objects.create(title="Tour", urlname="tour", section=self.section)
        return Image.objects.create(post=post, f=jpeg_upload("pic.jpg"))

    def test_list_and_retrieve_images(self):
        image = self._image()
        listed = self.client.get("/api/startpage/images", **self.auth(self.editor_user))
        self.assertEqual(listed.status_code, 200, listed.content)
        self.assertIn(image.pk, {row["id"] for row in listed.json()})

        fetched = self.client.get(
            "/api/startpage/images/{}".format(image.pk), **self.auth(self.editor_user)
        )
        self.assertEqual(fetched.status_code, 200, fetched.content)

    def test_replace_image_file(self):
        image = self._image()
        before = image.f.name
        replacement = jpeg_upload("neu.jpg")
        r = self.client.post(
            "/api/startpage/images/{}/file".format(image.pk),
            data={"f": replacement},
            **self.auth(self.editor_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        image.refresh_from_db()
        self.assertNotEqual(image.f.name, before)

    def test_replace_image_file_refuses_anything_but_an_image(self):
        # Post images are public (`media_access`), so they are images only.
        image = self._image()
        before = image.f.name
        for upload in (pdf_upload("doc.pdf"), html_upload("x.jpg", "image/jpeg")):
            r = self.client.post(
                "/api/startpage/images/{}/file".format(image.pk),
                data={"f": upload},
                **self.auth(self.editor_user),
            )
            self.assertEqual(r.status_code, 422, r.content)
        image.refresh_from_db()
        self.assertEqual(image.f.name, before)

    def test_upload_over_the_size_limit_is_refused(self):
        # The link icon's limit is 5 MiB; one byte past it has to be refused
        # with the field's own message rather than saved.
        link = Link.objects.create(title="DAV", url="https://dav.de")
        oversized = SimpleUploadedFile(
            "huge.png", image_bytes("PNG") + b"x" * (5 * 1024 * 1024), content_type="image/png"
        )
        r = self.client.post(
            "/api/startpage/links/{}/icon".format(link.pk),
            data={"icon": oversized},
            **self.auth(self.editor_user),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("MiB", str(r.json()["detail"]))
        link.refresh_from_db()
        self.assertFalse(link.icon)

    def _member_on_post(self):
        post = Post.objects.create(title="Tour", urlname="tour", section=self.section)
        mop = MemberOnPost.objects.create(post=post, description="Gipfelfoto", tag="gipfel")
        mop.members.set([self.plain_member])
        return mop

    def test_list_and_retrieve_member_on_posts(self):
        mop = self._member_on_post()
        listed = self.client.get("/api/startpage/member-on-posts", **self.auth(self.editor_user))
        self.assertEqual(listed.status_code, 200, listed.content)
        self.assertIn(mop.pk, {row["id"] for row in listed.json()})

        fetched = self.client.get(
            "/api/startpage/member-on-posts/{}".format(mop.pk), **self.auth(self.editor_user)
        )
        self.assertEqual(fetched.status_code, 200, fetched.content)
        self.assertEqual(fetched.json()["tag"], "gipfel")
        # The admin's inline is a select of names; ``view_post`` gives no
        # access to the contact data of the people credited.
        self.assertEqual(
            fetched.json()["members"],
            [{"id": self.plain_member.pk, "name": self.plain_member.name}],
        )

    def test_update_member_on_post_replaces_members(self):
        mop = self._member_on_post()
        r = self.client.put(
            "/api/startpage/member-on-posts/{}".format(mop.pk),
            data={
                "post_id": mop.post_id,
                "description": "Am Grat",
                "tag": "grat",
                "member_ids": [self.editor_member.pk],
            },
            content_type="application/json",
            **self.auth(self.editor_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        mop.refresh_from_db()
        self.assertEqual(mop.tag, "grat")
        self.assertEqual(list(mop.members.all()), [self.editor_member])

    def test_delete_member_on_post(self):
        mop = self._member_on_post()
        r = self.client.delete(
            "/api/startpage/member-on-posts/{}".format(mop.pk), **self.auth(self.editor_user)
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(MemberOnPost.objects.filter(pk=mop.pk).exists())


class PublicSectionPostsQueryCountTestCase(TestCase):
    """The public news and reports pages loaded each post's image and section apiece."""

    def count(self, url):
        with CaptureQueriesContext(connection) as ctx:
            r = self.client.get(url)
        self.assertEqual(r.status_code, 200, r.content)
        return len(ctx.captured_queries), r.json()

    def test_section_posts(self):
        for urlname, url in (
            (settings.RECENT_SECTION, "/api/startpage/public/aktuelles"),
            (settings.REPORTS_SECTION, "/api/startpage/public/berichte"),
        ):
            with self.subTest(url=url):
                section = Section.objects.create(title=urlname, urlname=urlname)

                def make_rows(n, section=section):
                    for _ in range(n):
                        post = Post.objects.create(
                            title="Bericht",
                            urlname="bericht-{}".format(uuid.uuid4().hex[:8]),
                            section=section,
                        )
                        Image.objects.create(post=post, f="people/bild.jpg")

                make_rows(3)
                self.count(url)
                few, _ = self.count(url)
                make_rows(6)
                many, body = self.count(url)
                self.assertEqual(few, many)
                self.assertEqual(len(body["posts"]), 9)
                self.assertTrue(all(p["section_urlname"] == urlname for p in body["posts"]))
                self.assertTrue(all(p["image"] for p in body["posts"]))
