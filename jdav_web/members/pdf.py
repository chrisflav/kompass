import logging
import os
import subprocess
from datetime import datetime
from io import BytesIO

from contrib.media import discard_render
from contrib.media import find_template
from contrib.media import media_path
from contrib.media import new_render_dir
from contrib.media import serve_media
from django.conf import settings
from django.template.loader import get_template
from django.utils.translation import gettext_lazy as _
from PIL import Image
from pypdf import PageObject
from pypdf import PdfReader
from pypdf import PdfWriter
from utils import normalize_filename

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


def serve_pdf(filename_pdf):
    return serve_media(filename_pdf, "application/pdf")


def serve_and_discard(filename, content_type):
    """Serve a generated file, then delete its render directory.

    The response holds the file's content by the time ``serve_media`` returns,
    so nothing is left on disk afterwards.
    """
    try:
        return serve_media(filename, content_type)
    finally:
        discard_render(filename)


def render_path(name, date=None):
    """Media-relative stem of a new file named after `name`, in a render directory of its own."""
    return os.path.join(new_render_dir(), normalize_filename(name, date=date))


def keep_only(filename):
    """Delete everything in `filename`'s render directory except `filename` itself."""
    directory = media_path(os.path.dirname(filename))
    for entry in os.listdir(directory):
        if entry != os.path.basename(filename):
            os.remove(os.path.join(directory, entry))


def generate_tex(name, template_path, context, date=None):
    filename = render_path(name, date=date)
    filename_tex = filename + ".tex"

    tmpl = get_template(template_path)
    res = tmpl.render(dict(context, creation_date=datetime.today().strftime("%d.%m.%Y")))

    with open(media_path(filename_tex), "w", encoding="utf-8") as f:
        f.write(res)
    return filename


def render_docx(name, template_path, context, date=None, save_only=False):
    filename = generate_tex(name, template_path, context, date=date)
    filename_tex = filename + ".tex"
    filename_docx = filename + ".docx"
    # ``cwd=`` rather than ``os.chdir``: the working directory belongs to the
    # whole process, and uwsgi runs several request threads in each one.
    result = subprocess.run(
        ["pandoc", os.path.basename(filename_tex), "-o", os.path.basename(filename_docx)],
        capture_output=True,
        text=True,
        cwd=media_path(os.path.dirname(filename)),
    )
    logger.debug(f"Pandoc stdout: {result.stdout}")
    logger.debug(f"Pandoc stderr: {result.stderr}")
    keep_only(filename_docx)
    if save_only:
        return filename_docx
    return serve_and_discard(filename_docx, "application/docx")


def render_tex_with_attachments(name, template_path, context, attachments, save_only=False):
    rendered_pdf = render_tex(name, template_path, context, save_only=True)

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
    filename_tex = filename + ".tex"
    filename_pdf = filename + ".pdf"
    # compile using pdflatex, in the render directory without changing into it
    # (see ``render_docx``)
    result = subprocess.run(
        ["pdflatex", "-halt-on-error", os.path.basename(filename_tex)],
        capture_output=True,
        text=True,
        cwd=media_path(os.path.dirname(filename)),
    )
    logger.debug(f"pdflatex stdout: {result.stdout}")
    logger.debug(f"pdflatex stderr: {result.stderr}")

    pdf_path = media_path(filename_pdf)
    if result.returncode != 0 or not os.path.exists(pdf_path) or os.path.getsize(pdf_path) == 0:
        discard_render(filename)
        # The .log is gone by now (discarded with the render directory), so keep pdflatex's own
        # output. Only the tail of it: the ~90 lines before that are the .sty
        # files it loaded, while the error and the "No pages of output" are at
        # the very end.
        logger.error(
            "pdflatex produced no PDF for %s (exit %s):\n%s\n%s",
            template_path,
            result.returncode,
            "\n".join(result.stdout.splitlines()[-40:]),
            result.stderr,
        )
        raise TexRenderError(f"pdflatex produced no PDF for {template_path}")

    # the .tex, .aux and .log hold the same personal data as the PDF
    keep_only(filename_pdf)
    if save_only:
        return filename_pdf
    return serve_and_discard(filename_pdf, "application/pdf")


def pdf_add_attachments(pdf_writer, attachments):
    for fp in attachments:
        try:
            if fp.endswith(".pdf"):
                # append pdf directly
                img_pdf = PdfReader(fp)
            else:
                # convert ensures that png files with an alpha channel can be appended
                img = Image.open(fp).convert("RGB")
                img_io = BytesIO()
                img.save(img_io, "pdf")
                img_io.seek(0)
                img_pdf = PdfReader(img_io)
            img_pdf_scaled = scale_pdf_to_a4(img_pdf)
            pdf_writer.append(img_pdf_scaled)

        except Exception as e:
            logger.warning(f"Could not add image under filepath {fp}: {e}.")


def scale_pdf_page_to_a4(page):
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
    scaled_pdf = PdfWriter()
    for page in pdf.pages:
        scaled_pdf.add_page(scale_pdf_page_to_a4(page))

    return scaled_pdf


def fill_pdf_form(name, template_path, fields, attachments=[], date=None, save_only=False):
    path = find_template(template_path)

    filename_pdf = render_path(name, date=date) + ".pdf"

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


def merge_pdfs(name, filenames, date=None, save_only=False):
    merger = PdfWriter()

    for pdf in filenames:
        merger.append(media_path(pdf))

    filename_pdf = render_path(name, date=date) + ".pdf"
    merger.write(media_path(filename_pdf))
    merger.close()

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
