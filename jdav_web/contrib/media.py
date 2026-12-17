import os
import shutil
import tempfile
from contextlib import contextmanager

from django import template
from django.conf import settings
from django.http import FileResponse


def find_template(template_name):
    for engine in template.engines.all():
        for loader in engine.engine.template_loaders:
            for origin in loader.get_template_sources(template_name):
                if os.path.exists(origin.name):
                    return origin.name
    raise template.TemplateDoesNotExist(f"Could not find template: {template_name}")


def media_path(fp):
    return os.path.join(os.path.join(settings.MEDIA_ROOT, "memberlists"), fp)


def media_dir():
    return os.path.join(settings.MEDIA_ROOT, "memberlists")


def serve_media(filename, content_type):
    """
    Serve the media file with the given `filename` as an HTTP response.

    `filename` is relative to the media directory and may lie in a render
    directory (see ``new_render_dir``). Only its last component is offered to
    the browser, so the directory name never shows up in the download.

    The file is streamed from its open handle rather than read into memory: a
    proof of an excursion with its scanned bills runs to tens of megabytes.
    """
    return FileResponse(
        open(media_path(filename), "rb"),  # closed with the response
        content_type=content_type,
        # download other files than pdf, show pdfs in the browser
        as_attachment=content_type != "application/pdf",
        filename=os.path.basename(filename),
    )


def ensure_media_dir():
    os.makedirs(media_dir(), exist_ok=True)


def new_render_dir():
    """Create a directory of its own for one render and return its media-relative name.

    Generated files are named after the document and a date, so two requests for
    the same document on the same day would otherwise share one path, and one
    could serve or attach the other's half-written file. Giving every render its
    own directory keeps that clean name for the user while the path on disk is
    unique.
    """
    ensure_media_dir()
    return os.path.basename(tempfile.mkdtemp(prefix="render-", dir=media_dir()))


def discard_render(filename):
    """Delete the render directory that `filename` (relative to the media directory) lives in.

    The generated files carry members' personal data, so they are removed once
    served or sent. A file directly in the media directory is left alone: that
    is not a directory of its own to remove.
    """
    directory = os.path.dirname(filename)
    if directory:
        shutil.rmtree(media_path(directory), ignore_errors=True)


@contextmanager
def discard_on_error(filename):
    """Delete `filename`'s render directory if the block raises, then raise on.

    Wrap everything a generator does between creating a render directory and
    handing its file over: a template that fails to render, a corrupt
    attachment or a renderer that cannot be started would otherwise leave the
    directory behind, with the personal data written so far.
    """
    try:
        yield
    except BaseException:
        discard_render(filename)
        raise


def serve_and_discard(filename, content_type):
    """Serve a generated file, then delete its render directory.

    The directory goes as soon as the file is open: the response streams from
    that handle, which keeps the content readable until it is sent and closed,
    so nothing is left on disk even while it is being sent.
    """
    try:
        return serve_media(filename, content_type)
    finally:
        discard_render(filename)
