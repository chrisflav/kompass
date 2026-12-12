import os

from contrib.testing import jpeg_upload
from django.conf import settings
from django.test import override_settings
from django.test import TestCase
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from members.models import DIVERSE
from members.models import Group
from members.models import Member

from .models import FAQ
from .models import Image
from .models import Link
from .models import Post
from .models import Section


class BasicTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        orga = Section.objects.create(
            title="Organisation", urlname="orga", website_text="Section is a about everything."
        )
        recent = Section.objects.create(
            title="Recent", urlname=settings.RECENT_SECTION, website_text="Recently recent."
        )
        reports = Section.objects.create(
            title="Reports", urlname=settings.REPORTS_SECTION, website_text="Reporty reports."
        )
        Post.objects.create(
            title="Climbing is fun",
            urlname="climbing-is-fun",
            website_text="Climbing is fun!",
            section=recent,
        )
        Post.objects.create(
            title="Last trip", urlname="last-trip", website_text="A fun trip.", section=reports
        )
        file = jpeg_upload("post_image.jpg")
        staff_post = Post.objects.create(
            title="Staff", urlname="staff", website_text="This is our staff: Peter.", section=orga
        )
        cls.image_with_file = Image.objects.create(post=staff_post, f=file)
        file = jpeg_upload("member_image.jpg")
        m = Member.objects.create(
            prename="crazy",
            lastname="cool",
            birth_date=timezone.now().date(),
            email=settings.TEST_MAIL,
            gender=DIVERSE,
            image=file,
        )
        crazy_group = Group.objects.create(name="CrazyClimbers", show_website=True)
        m.group.add(crazy_group)
        m.save()
        Group.objects.create(name="SuperClimbers", show_website=False)
        crazy_post = Post.objects.create(
            title="The crazy climbers", urlname="crazy", website_text="foobar", section=orga
        )
        crazy_post.groups.add(crazy_group)
        crazy_post.save()
        cls.post_no_section = Post.objects.create(
            title="No Section", urlname="no-section", section=None
        )
        cls.image_no_file = Image.objects.create(post=staff_post)
        cls.test_link = Link.objects.create(title="Test Link", url="https://example.com")


class ModelsTestCase(BasicTestCase):
    def test_str(self):
        orga = Section.objects.get(urlname="orga")
        self.assertEqual(str(orga), orga.title, "String representation does not match title.")
        post = Post.objects.get(urlname="staff", section=orga)
        self.assertEqual(
            post.absolute_section(),
            orga.title,
            "Displayed section of post does not match section title.",
        )
        self.assertEqual(str(post), post.title, "String representation does not match title.")

    def test_absolute_urlnames(self):
        # The pages of the public website in the frontend.
        orga = Section.objects.get(urlname="orga")
        self.assertEqual(orga.absolute_urlname(), "/bereich/orga")
        post1 = Post.objects.get(urlname="staff", section=orga)
        self.assertEqual(post1.absolute_urlname(), "/beitrag/orga/staff")
        self.assertEqual(self.post_no_section.absolute_urlname(), "/beitrag/aktuelles/no-section")

    @override_settings(STARTPAGE_REDIRECT_URL="https://www.example.org")
    def test_no_urlnames_where_the_website_is_elsewhere(self):
        section = Section.objects.get(urlname="orga")
        self.assertEqual(section.absolute_urlname(), str(_("deactivated")))
        self.assertEqual(self.post_no_section.absolute_urlname(), str(_("deactivated")))

    def test_post_absolute_section_none(self):
        """Test Post.absolute_section when section is None"""
        self.assertEqual(self.post_no_section.absolute_section(), "Aktuelles")

    def test_image_str_without_file(self):
        """Test Image.__str__ when no file is associated"""
        self.assertEqual(str(self.image_no_file), str(_("Empty")))

    def test_image_str_with_file(self):
        """Test Image.__str__ when file is associated"""
        # The str should return basename of the file
        expected = os.path.basename(self.image_with_file.f.name)
        self.assertEqual(str(self.image_with_file), expected)

    def test_link_str(self):
        """Test Link.__str__ method"""
        self.assertEqual(str(self.test_link), "Test Link")

    def test_faq_str(self):
        faq = FAQ.objects.create(question="Was kostet die Halbjahreskarte?", answer="30 Euro.")
        self.assertEqual(str(faq), "Was kostet die Halbjahreskarte?")
