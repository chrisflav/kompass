"""Accept uploaded files by what they contain, not by what the client says.

Uploaded files are served on the application's own origin, some of them to
anyone (see ``jdav_web.views.media_access``). The content type a browser sends
along with an upload, and the file name it chose, are both up to the uploader:
a member could send an HTML or SVG document as ``image/png`` named ``x.html``,
and the web server would hand it out as a page that runs script with a
visitor's session. So the type of a file is decided here by looking at its
content, and the file is stored under a random name with the extension of that
type, never the one it came with.
"""

import uuid

from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _
from PIL import Image

PDF = "application/pdf"
JPEG = "image/jpeg"
PNG = "image/png"
GIF = "image/gif"
WEBP = "image/webp"

# The raster formats accepted, by content type: Pillow's format name and the
# extension a file of that format is stored with.
IMAGE_FORMATS = {
    JPEG: ("JPEG", "jpg"),
    PNG: ("PNG", "png"),
    GIF: ("GIF", "gif"),
    WEBP: ("WEBP", "webp"),
}

# Phones store photos as MPO: a JPEG with further images (a depth map, a
# preview) appended. Pillow's JPEG reader opens such a file but reports it as
# format "MPO"; it is a JPEG all the same, and stored and served as one.
FORMAT_ALIASES = {"MPO": "JPEG"}

IMAGE_TYPES = [JPEG, PNG, GIF]
DOCUMENT_TYPES = [PDF, *IMAGE_TYPES]

PDF_MAGIC = b"%PDF-"


def _is_pdf(f):
    return f.read(len(PDF_MAGIC)) == PDF_MAGIC


def _image_extension(f, content_types):
    formats = {
        IMAGE_FORMATS[t][0]: IMAGE_FORMATS[t][1] for t in content_types if t in IMAGE_FORMATS
    }
    if not formats:
        return None
    try:
        with Image.open(f, formats=list(formats)) as image:
            image.verify()
            return formats[FORMAT_ALIASES.get(image.format, image.format)]
    # Pillow raises all kinds of errors on content it cannot read; any of them
    # means the file is not an image of an accepted format.
    except Exception:
        return None


def detect_extension(f, content_types):
    """The extension of the type out of ``content_types`` that ``f`` holds, else ``None``."""
    f.seek(0)
    try:
        if PDF in content_types and _is_pdf(f):
            return "pdf"
        f.seek(0)
        return _image_extension(f, content_types)
    finally:
        f.seek(0)


def safe_name(f, content_types):
    """A random file name for ``f``, with the extension of the type its content has.

    Raises ``ValidationError`` if the content is none of ``content_types``.
    """
    extension = detect_extension(f, content_types)
    if extension is None:
        raise ValidationError(_("Filetype not supported."))
    return f"{uuid.uuid4().hex}.{extension}"


def accept_upload(upload, content_types, max_mb=None):
    """Check ``upload`` holds one of ``content_types`` and rename it to a safe name.

    ``max_mb`` is the size limit in MiB of the model field's ``RestrictedFileField``.
    """
    upload.name = safe_name(upload, content_types)
    if max_mb is not None and upload.size > max_mb * 1024 * 1024:
        raise ValidationError(_("Please keep filesize under %(mb)s MiB.") % {"mb": max_mb})
    return upload


def store_file(instance, field, upload):
    """Save ``upload`` (or ``None``, to clear it) as ``instance``'s file ``field``.

    Answers ``{field: url}``, the url ``None`` without a file.
    """
    setattr(instance, field, upload)
    instance.save()
    file = getattr(instance, field)
    return {field: file.url if file else None}
