"""Helpers for tests.

Uploads: real files of the types ``contrib.uploads`` accepts, and attacks. Renders: whether a
generated document was left on disk.
"""

import os
from io import BytesIO
from unittest import mock

from contrib.media import media_path
from contrib.media import new_render_dir
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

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
