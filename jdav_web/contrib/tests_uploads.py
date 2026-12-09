from contrib.testing import html_upload
from contrib.testing import image_bytes
from contrib.testing import jpeg_upload
from contrib.testing import mpo_bytes
from contrib.testing import pdf_upload
from contrib.testing import png_upload
from contrib.testing import svg_upload
from contrib.uploads import accept_upload
from contrib.uploads import detect_extension
from contrib.uploads import DOCUMENT_TYPES
from contrib.uploads import GIF
from contrib.uploads import IMAGE_TYPES
from contrib.uploads import JPEG
from contrib.uploads import PDF
from contrib.uploads import PNG
from contrib.uploads import WEBP
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import SimpleTestCase
from members.models import MemberDocument
from members.tests.utils import BasicMemberTestCase
from startpage.models import Image
from startpage.models import Post

SAFE_NAME = r"^[0-9a-f]{32}\.%s$"


class DetectExtensionTestCase(SimpleTestCase):
    """The type of a file is decided by its content, never by name or claim."""

    def test_accepted_types(self):
        cases = [
            (png_upload(), [PNG], "png"),
            (jpeg_upload(), IMAGE_TYPES, "jpg"),
            (SimpleUploadedFile("a.gif", image_bytes("GIF")), DOCUMENT_TYPES, "gif"),
            (SimpleUploadedFile("a.webp", image_bytes("WEBP")), [WEBP], "webp"),
            (pdf_upload(), DOCUMENT_TYPES, "pdf"),
        ]
        for f, types, extension in cases:
            with self.subTest(extension=extension):
                self.assertEqual(detect_extension(f, types), extension)
                # Left at the start, ready to be stored.
                self.assertEqual(f.tell(), 0)

    def test_phone_photo_is_a_jpeg(self):
        """Phones save photos as MPO, which Pillow reads with its JPEG reader."""
        f = SimpleUploadedFile("IMG_0001.jpg", mpo_bytes(), content_type=JPEG)
        self.assertEqual(detect_extension(f, IMAGE_TYPES), "jpg")
        self.assertEqual(detect_extension(f, DOCUMENT_TYPES), "jpg")
        self.assertIsNone(detect_extension(f, [PNG, GIF, PDF]))

    def test_pages_are_no_type_at_all(self):
        for f in (html_upload(), svg_upload(), html_upload("x.pdf", PDF)):
            with self.subTest(name=f.name):
                self.assertIsNone(detect_extension(f, DOCUMENT_TYPES))

    def test_only_the_types_asked_for(self):
        self.assertIsNone(detect_extension(pdf_upload(), IMAGE_TYPES))
        self.assertIsNone(detect_extension(png_upload(), [PDF]))
        self.assertIsNone(detect_extension(png_upload(), [JPEG, GIF]))

    def test_truncated_image_is_refused(self):
        content = image_bytes("PNG")
        f = SimpleUploadedFile("a.png", content[: len(content) // 2])
        self.assertIsNone(detect_extension(f, [PNG]))

    def test_accept_upload_renames(self):
        f = accept_upload(png_upload("../../x.html", "text/html"), IMAGE_TYPES)
        self.assertRegex(f.name, SAFE_NAME % "png")
        self.assertNotEqual(accept_upload(png_upload(), IMAGE_TYPES).name, f.name)

    def test_accept_upload_refuses(self):
        with self.assertRaises(ValidationError):
            accept_upload(svg_upload("x.png", PNG), IMAGE_TYPES)


class RestrictedFileFieldTestCase(BasicMemberTestCase):
    """``RestrictedFileField`` checks and renames however a file gets saved."""

    def test_save_without_full_clean_refuses_a_page(self):
        post = Post.objects.create(title="Tour", urlname="tour", section=None)
        with self.assertRaises(ValidationError), transaction.atomic():
            Image.objects.create(post=post, f=html_upload("x.png"))
        self.assertFalse(Image.objects.exists())

    def test_save_renames_to_the_detected_type(self):
        document = MemberDocument.objects.create(member=self.fritz, f=pdf_upload("x.html"))
        self.assertRegex(document.f.name, r"^member_documents/[0-9a-f]{32}\.pdf$")
        # Saving again leaves the stored file alone.
        name = document.f.name
        document.save()
        self.assertEqual(document.f.name, name)

    def test_full_clean_refuses_a_page(self):
        document = MemberDocument(member=self.fritz, f=html_upload("x.pdf", PDF))
        with self.assertRaises(ValidationError) as cm:
            document.full_clean()
        self.assertIn("f", cm.exception.message_dict)

    def test_full_clean_accepts_a_real_file(self):
        document = MemberDocument(member=self.fritz, f=jpeg_upload())
        document.full_clean()
        document.save()
        self.assertRegex(document.f.name, r"^member_documents/[0-9a-f]{32}\.jpg$")

    def test_full_clean_accepts_a_phone_photo(self):
        document = MemberDocument(
            member=self.fritz, f=SimpleUploadedFile("IMG_0001.jpg", mpo_bytes(), content_type=JPEG)
        )
        document.full_clean()
        document.save()
        self.assertRegex(document.f.name, r"^member_documents/[0-9a-f]{32}\.jpg$")

    def test_full_clean_of_a_stored_file(self):
        document = MemberDocument.objects.create(member=self.fritz, f=pdf_upload())
        document = MemberDocument.objects.get(pk=document.pk)
        document.full_clean()
