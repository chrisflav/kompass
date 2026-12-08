"""Helpers for tests.

Uploads: real files of the types ``contrib.uploads`` accepts, and attacks. Renders: whether a
generated document was left on disk, and a stand-in for pdflatex and pandoc.
"""

import os
import subprocess
from io import BytesIO
from unittest import mock

from contrib.media import media_path
from contrib.media import new_render_dir
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image
from pypdf import PdfWriter

PDF_BYTES = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF\n"
HTML_BYTES = b"<!doctype html><script>fetch('/o/authorize/?client_id=x')</script>"
SVG_BYTES = (
    b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(document.cookie)">'
    b"<script>alert(1)</script></svg>"
)


def image_bytes(format="PNG"):
    """A tiny image in the Pillow ``format`` given."""
    buffer = BytesIO()
    Image.new("RGB", (2, 2), (200, 30, 30)).save(buffer, format=format)
    return buffer.getvalue()


def upload(name, content, content_type):
    return SimpleUploadedFile(name, content, content_type=content_type)


def png_upload(name="photo.png", content_type="image/png"):
    return upload(name, image_bytes("PNG"), content_type)


def jpeg_upload(name="photo.jpg", content_type="image/jpeg"):
    return upload(name, image_bytes("JPEG"), content_type)


def pdf_upload(name="document.pdf", content_type="application/pdf"):
    return upload(name, PDF_BYTES, content_type)


def html_upload(name="x.html", content_type="image/png"):
    """An HTML page claiming to be ``content_type`` — the stored-XSS attack."""
    return upload(name, HTML_BYTES, content_type)


def svg_upload(name="x.svg", content_type="image/png"):
    """An SVG with script claiming to be ``content_type``."""
    return upload(name, SVG_BYTES, content_type)


def spy_render_dirs(target):
    """Patch the ``new_render_dir`` at ``target`` to record the render directories it hands out.

    Returns the patch and the list it records into.
    """
    created = []

    def record():
        created.append(new_render_dir())
        return created[-1]

    return mock.patch(target, side_effect=record), created


def assert_discarded(test, created, count=1):
    """Assert that ``count`` render directories were made and none is left on disk."""
    test.assertEqual(len(created), count)
    test.assertEqual(len(set(created)), count)
    for directory in created:
        test.assertFalse(os.path.exists(media_path(directory)), directory)


def blank_pdf():
    """A PDF of one empty A4 page, which pypdf reads like any other."""
    writer = PdfWriter()
    writer.add_blank_page(595, 842)
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def fake_renderer():
    """Patch ``members.pdf.run_sandboxed`` so that pdflatex and pandoc only write a blank file.

    The template is still rendered with the real context, so a context the
    template cannot take still fails; only compiling it is skipped, which takes
    about half a second a document. For tests of who may download a document,
    or of what happens around a render. Each template keeps a test that
    compiles it for real (``members.tests.basic.PDFTestCase`` and the
    ``members.tests.api_documents`` tests that do not use this).
    """
    from members.pdf import SOURCE

    def run(args, cwd, stdin=None):
        if args[0] == "pandoc" and "--to=json" in args:
            return subprocess.CompletedProcess(args, 0, '{"blocks": []}', "")
        extension, content = (".docx", b"docx") if args[0] == "pandoc" else (".pdf", blank_pdf())
        with open(os.path.join(cwd, SOURCE + extension), "wb") as output:
            output.write(content)
        return subprocess.CompletedProcess(args, 0, "", "")

    return mock.patch("members.pdf.run_sandboxed", new=run)
