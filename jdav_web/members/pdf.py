import json
import logging
import os
import shutil
import signal
import subprocess
from datetime import datetime
from io import BytesIO

from contrib.media import discard_on_error
from contrib.media import discard_render
from contrib.media import find_template
from contrib.media import media_path
from contrib.media import new_render_dir
from contrib.media import serve_and_discard
from contrib.uploads import IMAGE_FORMATS
from contrib.uploads import IMAGE_TYPES
from contrib.uploads import WEBP
from django.conf import settings
from django.db.models import prefetch_related_objects
from django.template import engines
from django.utils.translation import gettext_lazy as _
from PIL import Image
from utils import normalize_filename

# `pypdf` (~20 MB) is imported by the functions that use it: the models import
# this module, so at the top it would be loaded by every process, Celery beat
# and the LMTP router included, which never handle a PDF. The web and Celery
# workers load it before they fork (jdav_web/preload.py).

logger = logging.getLogger(__name__)


class TexRenderError(RuntimeError):
    """``pdflatex`` left no usable PDF behind for a rendered template.

    ``pdflatex`` is not reliably loud about this. A document whose body renders
    to nothing — the group checklist on an installation where no group is
    flagged ``show_website``, for instance — ends in "No pages of output" and
    still *exits 0*, leaving a zero-byte ``.pdf`` behind. The browser saves a
    PDF it cannot open, so the render raises instead and the caller either
    refuses up front or the failure reaches the log.

    Only what this run left behind is checked. Each render works in a directory
    of its own (``new_render_dir`` in ``contrib/media.py``), so this is never
    left looking at a concurrent request's file instead of its own.
    """


#: The one way the group checklist reaches that dead end in practice, and the
#: refusal both callers (the admin action and the API route) show for it. Every
#: page of the checklist is one group flagged ``show_website``, so on an
#: installation where none is, there is nothing to typeset at all.
NO_PUBLIC_GROUPS = _(
    "No group is marked as shown on the website, so the checklist would be empty. "
    "Mark the groups it should cover as shown on the website and try again."
)


def render_path(name, date=None):
    """Media-relative stem of a new file named after `name`, in a render directory of its own."""
    return os.path.join(new_render_dir(), normalize_filename(name, date=date))


def keep_only(filename):
    """Delete everything in `filename`'s render directory except `filename` itself.

    Raises ``ValueError`` unless `filename` lies directly in a render directory: anywhere
    else, the directory emptied could be the media directory itself, with every other
    render in it.
    """
    directory = os.path.dirname(filename)
    if os.path.dirname(directory) or not directory.startswith("render-"):
        raise ValueError(f"{filename!r} is not in a render directory.")
    with os.scandir(media_path(directory)) as entries:
        for entry in entries:
            if entry.name == os.path.basename(filename):
                continue
            if entry.is_dir(follow_symlinks=False):
                shutil.rmtree(entry.path)
            else:
                os.remove(entry.path)


#: Seconds ``pdflatex`` or ``pandoc`` may take for one document before it is
#: killed. The largest documents take a few seconds; a run past this is stuck,
#: and would otherwise hold its worker for good.
RENDER_TIMEOUT = 60

#: ``kpathsea`` settings for ``pdflatex``, on top of ``-no-shell-escape``. The
#: rendered LaTeX escapes every user-provided value (``contrib/tex.py``), so
#: these only matter if that is ever circumvented: "paranoid" refuses to read or
#: write any file named by an absolute path, outside of the working directory or
#: starting with a dot. Files are found relative to the render directory and the
#: static files (the section's logo) and in TeX's own tree, nowhere else.
SANDBOX_ENV = {
    "openin_any": "p",
    "openout_any": "p",
    "shell_escape": "f",
}

#: The name of the LaTeX source in its render directory, and so of what
#: ``pdflatex`` and ``pandoc`` produce from it. Not the document's own name: that
#: comes from user input (an excursion's name, say), and ``pdflatex`` runs a
#: file name starting with a backslash as LaTeX.
SOURCE = "document"


def run_sandboxed(args, cwd, stdin=None):
    """Run `args` in `cwd`, killing it and everything it started after ``RENDER_TIMEOUT``.

    A process that timed out ends with a negative return code, like one that
    failed, and the renderers treat it that way.
    """
    env = {
        **os.environ,
        **SANDBOX_ENV,
        "TEXINPUTS": f".:{settings.DEFAULT_STATIC_PATH}:",
    }
    env.pop("TEXMFOUTPUT", None)
    with subprocess.Popen(
        args,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL if stdin is None else subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        # A process group of its own, so the kill below reaches its children too.
        start_new_session=True,
    ) as process:
        try:
            stdout, stderr = process.communicate(stdin, timeout=RENDER_TIMEOUT)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            stdout, stderr = process.communicate()
            stderr += f"\nKilled after {RENDER_TIMEOUT} s."
    return subprocess.CompletedProcess(args, process.returncode, stdout, stderr)


def take_output(filename, template_path, result):
    """Move what `result` produced from ``SOURCE`` to `filename`.

    Raises ``TexRenderError`` if it produced nothing or an empty file, after
    deleting the render directory: the source holds the same personal data as
    the document.
    """
    directory = media_path(os.path.dirname(filename))
    extension = os.path.splitext(filename)[1]
    output = os.path.join(directory, SOURCE + extension)
    if result.returncode == 0 and os.path.exists(output) and os.path.getsize(output) > 0:
        os.replace(output, media_path(filename))
        return
    discard_render(filename)
    # The .log is gone by now (discarded with the render directory), so keep the program's own
    # output. Only the tail of it: the ~90 lines before that are the .sty
    # files pdflatex loaded, while the error and the "No pages of output" are at
    # the very end.
    logger.error(
        "%s produced no %s for %s (exit %s):\n%s\n%s",
        result.args[0],
        extension,
        template_path,
        result.returncode,
        "\n".join(result.stdout.splitlines()[-40:]),
        result.stderr,
    )
    raise TexRenderError(f"{result.args[0]} produced no {extension} for {template_path}")


def generate_tex(name, template_path, context, date=None):
    """Render `template_path` to ``SOURCE.tex`` in a new render directory.

    Returns the media-relative stem of the document, named after `name`, in
    that directory.
    """
    filename = render_path(name, date=date)

    with discard_on_error(filename):
        # The engine that escapes every value for LaTeX, see ``contrib/tex.py``.
        tmpl = engines["tex"].get_template(template_path)
        res = tmpl.render(dict(context, creation_date=datetime.today().strftime("%d.%m.%Y")))

        source = media_path(os.path.join(os.path.dirname(filename), SOURCE + ".tex"))
        with open(source, "w", encoding="utf-8") as f:
            f.write(res)
    return filename


def without_images(node):
    """A pandoc JSON document (or part of one) with every image replaced by its description."""
    if isinstance(node, list):
        return [without_images(child) for child in node]
    if isinstance(node, dict):
        if node.get("t") == "Image":
            attributes, description, _target = node["c"]
            return {"t": "Span", "c": [attributes, without_images(description)]}
        return {key: without_images(value) for key, value in node.items()}
    return node


def render_docx(name, template_path, context, date=None, save_only=False):
    filename = generate_tex(name, template_path, context, date=date)
    filename_docx = filename + ".docx"
    # ``cwd=`` rather than ``os.chdir``: the working directory belongs to the
    # whole process, and uwsgi runs several request threads in each one.
    directory = media_path(os.path.dirname(filename))
    with discard_on_error(filename):
        # Read the LaTeX in pandoc's sandbox, so that ``\input`` and the like cannot
        # reach any file or URL. The DOCX is written outside of it, because pandoc
        # before 2.18 cannot write one in its sandbox (Debian bookworm has 2.17).
        # Images are the one thing that writer fetches, so they are dropped first.
        result = run_sandboxed(
            ["pandoc", "--sandbox", "--from=latex", "--to=json", "--", SOURCE + ".tex"], directory
        )
        if result.returncode == 0:
            result = run_sandboxed(
                ["pandoc", "--from=json", "--to=docx", f"--output={SOURCE}.docx"],
                directory,
                stdin=json.dumps(without_images(json.loads(result.stdout))),
            )
        logger.debug(f"Pandoc stdout: {result.stdout}")
        logger.debug(f"Pandoc stderr: {result.stderr}")
        take_output(filename_docx, template_path, result)
        keep_only(filename_docx)
    if save_only:
        return filename_docx
    return serve_and_discard(filename_docx, "application/docx")


def render_tex_with_attachments(name, template_path, context, attachments, save_only=False):
    from pypdf import PdfReader
    from pypdf import PdfWriter

    rendered_pdf = render_tex(name, template_path, context, save_only=True)

    with discard_on_error(rendered_pdf):
        reader = PdfReader(media_path(rendered_pdf))
        writer = PdfWriter()
        writer.append(reader)

        pdf_add_attachments(writer, attachments)

        with open(media_path(rendered_pdf), "wb") as output_stream:
            writer.write(output_stream)

    if save_only:
        return rendered_pdf
    return serve_and_discard(rendered_pdf, "application/pdf")


def render_tex(name, template_path, context, date=None, save_only=False):
    filename = generate_tex(name, template_path, context, date=date)
    filename_pdf = filename + ".pdf"
    with discard_on_error(filename):
        # compile using pdflatex, in the render directory without changing into it
        # (see ``render_docx``)
        result = run_sandboxed(
            [
                "pdflatex",
                "-no-shell-escape",
                "-interaction=nonstopmode",
                "-halt-on-error",
                "--",
                SOURCE + ".tex",
            ],
            media_path(os.path.dirname(filename)),
        )
        logger.debug(f"pdflatex stdout: {result.stdout}")
        logger.debug(f"pdflatex stderr: {result.stderr}")
        take_output(filename_pdf, template_path, result)

        # the .tex, .aux and .log hold the same personal data as the PDF
        keep_only(filename_pdf)
    if save_only:
        return filename_pdf
    return serve_and_discard(filename_pdf, "application/pdf")


#: The formats Pillow may read an attached image as: the ones a bill's proof can
#: be uploaded in. Without the list, Pillow guesses the format from the content,
#: and would hand an EPS file (named ``.png``, say) to Ghostscript. WebP is no
#: longer accepted as a proof, but older proofs were stored as WebP; Pillow
#: decodes it itself. A phone photo (MPO) is opened by the JPEG reader.
ATTACHMENT_IMAGE_FORMATS = [IMAGE_FORMATS[content_type][0] for content_type in [*IMAGE_TYPES, WEBP]]


def pdf_add_attachments(pdf_writer, attachments):
    from pypdf import PdfReader

    for fp in attachments:
        try:
            if fp.endswith(".pdf"):
                # append pdf directly
                img_pdf = PdfReader(fp)
            else:
                # convert ensures that png files with an alpha channel can be appended
                img = Image.open(fp, formats=ATTACHMENT_IMAGE_FORMATS).convert("RGB")
                img_io = BytesIO()
                img.save(img_io, "pdf")
                img_io.seek(0)
                img_pdf = PdfReader(img_io)
            img_pdf_scaled = scale_pdf_to_a4(img_pdf)
            pdf_writer.append(img_pdf_scaled)

        except Exception as e:
            logger.warning(f"Could not add image under filepath {fp}: {e}.")


def scale_pdf_page_to_a4(page):
    from pypdf import PageObject

    A4_WIDTH, A4_HEIGHT = 595, 842

    page_width = page.mediabox.width
    page_height = page.mediabox.height
    scale_x = A4_WIDTH / page_width
    scale_y = A4_HEIGHT / page_height
    scale_factor = min(scale_x, scale_y)

    new_page = PageObject.create_blank_page(width=A4_WIDTH, height=A4_HEIGHT)
    page.scale_by(scale_factor)
    x_offset = (A4_WIDTH - page.mediabox.width) / 2
    y_offset = (A4_HEIGHT - page.mediabox.height) / 2
    new_page.merge_translated_page(page, x_offset, y_offset)

    return new_page


def scale_pdf_to_a4(pdf):
    from pypdf import PdfWriter

    scaled_pdf = PdfWriter()
    for page in pdf.pages:
        scaled_pdf.add_page(scale_pdf_page_to_a4(page))

    return scaled_pdf


def fill_pdf_form(name, template_path, fields, attachments=[], date=None, save_only=False):
    from pypdf import PdfReader
    from pypdf import PdfWriter

    path = find_template(template_path)

    filename_pdf = render_path(name, date=date) + ".pdf"

    with discard_on_error(filename_pdf):
        reader = PdfReader(path)
        writer = PdfWriter()

        writer.append(reader)

        writer.update_page_form_field_values(None, fields, auto_regenerate=False)

        pdf_add_attachments(writer, attachments)

        with open(media_path(filename_pdf), "wb") as output_stream:
            writer.write(output_stream)

    if save_only:
        return filename_pdf
    return serve_and_discard(filename_pdf, "application/pdf")


def generate_crisis_intervention_list_pdf(
    *,
    name,
    description,
    code,
    place,
    destination,
    groups,
    staff,
    start_date,
    end_date,
    tour_type,
    tour_approach,
    members,
    filename_base=None,
    save_only=False,
):
    """Generate a crisis intervention list PDF.

    Args:
        name: Activity name
        description: Activity description
        code: Activity code (e.g., K-260101)
        place: Location of the activity
        destination: Destination (optional, e.g., a peak)
        groups: List or queryset of Group objects
        staff: List or queryset of Member objects (youth leaders)
        start_date: Start date of the activity
        end_date: End date of the activity
        tour_type: Tour type identifier (empty string for ad-hoc lists)
        tour_approach: Tour approach identifier (empty string for ad-hoc lists)
        members: List of Member objects participating in the activity
        filename_base: Base name of the generated file. Defaults to the activity
            name, or its description if the name is too long for a file name.
        save_only: Return the file name of the generated PDF instead of an
            HttpResponse serving it. The caller then owns the file and removes
            it with ``contrib.media.discard_render`` once done with it.

    Returns:
        HttpResponse with the generated PDF, or its file name if `save_only`
    """
    # The list names every member's emergency contacts: load them in one query.
    members = list(members)
    prefetch_related_objects(members, "emergencycontact_set")

    # Format groups string
    groups_str = ", ".join([g.name for g in groups]) if groups else ""

    # Format staff string
    staff_str = ", ".join([s.name for s in staff]) if staff else ""

    # Format time period string
    # Handle both date and datetime objects
    start_date_only = start_date.date() if hasattr(start_date, "date") else start_date
    end_date_only = end_date.date() if hasattr(end_date, "date") else end_date

    if start_date_only == end_date_only:
        time_period_str = start_date_only.strftime("%d.%m.%Y")
    else:
        time_period_str = (
            f"{start_date_only.strftime('%d.%m.%Y')} - {end_date_only.strftime('%d.%m.%Y')}"
        )

    context = {
        "name": name,
        "description": description,
        "code": code,
        "place": place,
        "destination": destination,
        "groups_str": groups_str,
        "staff_str": staff_str,
        "time_period_str": time_period_str,
        "tour_type": tour_type,
        "tour_approach": tour_approach,
        "members": members,
        "settings": settings,
    }

    if filename_base is None:
        # Use description for filename if name is long, otherwise use name
        filename_base = description if len(name) > 30 else name
    return render_tex(
        f"{filename_base}_Krisenliste",
        "members/crisis_intervention_list.tex",
        context,
        date=start_date,
        save_only=save_only,
    )
