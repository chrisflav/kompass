"""Helpers for tests.

Uploads: real files of the types ``contrib.uploads`` accepts, and attacks. Renders: whether a
generated document was left on disk, and a stand-in for pdflatex and pandoc. API: an OAuth
application shared by a test class, and bearer tokens for it.
"""

import datetime
import os
import subprocess
import types
import uuid
from io import BytesIO
from unittest import mock

from contrib.media import media_path
from contrib.media import new_render_dir
from django.conf import settings
from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from members.models import DIVERSE
from members.models import Member
from oauth2_provider.models import get_access_token_model
from oauth2_provider.models import get_application_model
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


def mpo_bytes():
    """A tiny phone photo: a JPEG with a second image appended, which Pillow calls MPO."""
    buffer = BytesIO()
    Image.new("RGB", (2, 2), (200, 30, 30)).save(
        buffer, format="MPO", save_all=True, append_images=[Image.new("RGB", (1, 1))]
    )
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


def body(response):
    """``response``'s body as the message of a failing assertion.

    A served file is streamed (``FileResponse``) and has no ``content``; it is
    left unread, so the test can still read the file afterwards.
    """
    return "<streamed file>" if response.streaming else response.content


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


API_SCOPE = "read write kompass-api"


class ApiTestMixin:
    """Fixtures for tests of the REST API, for use before ``TestCase``.

    ``setUpTestData`` creates one OAuth application for the whole class; subclasses create
    their users and grants in their own ``setUpTestData`` after calling ``super()``. Django
    hands every test a deep copy of these, and rolls back what a test writes to the database.

    ``auth(user)`` returns the headers of a bearer token for ``user``. A test reuses one
    token per user instead of creating one for every request.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        Application = get_application_model()
        cls.application = Application.objects.create(
            name="test-client",
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_PASSWORD,
            # A short secret; the default 128-char one exceeds bcrypt's 72-byte
            # limit configured via PASSWORD_HASHERS.
            client_secret="test-secret",
        )

    def auth(self, user):
        tokens = self.__dict__.setdefault("_api_tokens", {})
        if user.pk not in tokens:
            tokens[user.pk] = get_access_token_model().objects.create(
                user=user,
                application=self.application,
                token=f"tok-{user.pk}-{uuid.uuid4().hex}",
                expires=timezone.now() + datetime.timedelta(days=1),
                scope=API_SCOPE,
            )
        return {"HTTP_AUTHORIZATION": f"Bearer {tokens[user.pk].token}"}


class hybridmethod:
    """A method bound to the instance when called on one, and to the class otherwise.

    For a fixture helper that ``setUpTestData`` calls on the class and a test calls on
    itself: called from a test, it reads and writes the test's own copy of the fixtures,
    as it did when it was a plain method.
    """

    def __init__(self, function):
        self.function = function

    def __get__(self, instance, owner):
        return types.MethodType(self.function, owner if instance is None else instance)


def make_member_user(username, email=None):
    """A staff user with a member of the same name; returns ``(user, member)``."""
    user = User.objects.create_user(username=username, password="secret", is_staff=True)
    member = Member.objects.create(
        prename=username.title(),
        lastname="Test",
        birth_date=timezone.now().date(),
        email=email or settings.TEST_MAIL,
        gender=DIVERSE,
    )
    member.user = user
    member.save()
    return user, member


def whole(*perms):
    """``perms``, and for each that is part of a merged capability the rest of
    its codenames: the import grants a capability that several codenames
    became only with all of them (``access.importer.translate``)."""
    from access.mapping import merges

    result = list(perms)
    for codenames in merges().values():
        if set(codenames) & set(perms):
            result += [code for code in codenames if code not in result]
    return result


def grant_rights(user, *perms, app_label=None):
    """:func:`grant_permissions` of :func:`whole`: the capabilities ``perms``
    are part of, as a holder of the whole gets them."""
    if app_label:
        perms = [f"{app_label}.{perm}" for perm in perms]
    return grant_permissions(user, *whole(*perms))


def grant_permissions(user, *perms, app_label=None):
    """Grant ``app_label.codename`` permissions, or bare codenames of ``app_label``.

    Returns a fresh instance of ``user``, so the permission cache is clear.
    """
    for perm in perms:
        label, codename = (app_label, perm) if app_label else perm.split(".")
        user.user_permissions.add(
            Permission.objects.get(content_type__app_label=label, codename=codename)
        )
    return User.objects.get(pk=user.pk)
