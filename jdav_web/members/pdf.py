import json
import logging
import os
import shutil
import signal
import subprocess
import tempfile
from datetime import datetime
from io import BytesIO

from contrib.media import ensure_media_dir
from contrib.media import find_template
from contrib.media import media_dir
from contrib.media import media_path
from contrib.media import serve_media
from django.conf import settings
from django.template import engines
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
    still *exits 0*, leaving a zero-byte ``.pdf`` behind (it truncates an
    existing one, so a real file from an earlier run of the same day does not
    survive to be served in its place either). The browser saves a PDF it
    cannot open, so the render raises instead and the caller either refuses up
    front or the failure reaches the log.

    Only what a run left behind is checked. Filenames carry the date rather
    than anything unique, so two requests for the same document on the same day
    still share one path and one can read it while the other rewrites it. That
    race predates this check and is untouched by it.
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


#: Seconds ``pdflatex`` or ``pandoc`` may take for one document before it is
#: killed. The largest documents take a few seconds; a run past this is stuck,
#: and would otherwise hold its worker for good.
RENDER_TIMEOUT = 60

#: ``kpathsea`` settings for ``pdflatex``, on top of ``-no-shell-escape``. The
#: rendered LaTeX escapes every user-provided value (``contrib/tex.py``), so
#: these only matter if that is ever circumvented: "paranoid" refuses to read or
#: write any file named by an absolute path, outside of the working directory or
#: starting with a dot. Files are found relative to the working directory and the
#: static files (the section's logo) and in TeX's own tree, nowhere else.
SANDBOX_ENV = {
    "openin_any": "p",
    "openout_any": "p",
    "shell_escape": "f",
}

#: The name of the LaTeX source in its working directory, and so of what
#: ``pdflatex`` and ``pandoc`` produce from it. Not the document's own name: that
#: comes from user input (a member's or an excursion's name, say), and
#: ``pdflatex`` runs a file name starting with a backslash as LaTeX.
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


def take_output(workdir, filename, template_path, result):
    """Move what `result` produced from ``SOURCE`` in `workdir` to `filename`.

    `workdir` is deleted either way: the source, .aux and .log hold the same
    personal data as the document. Raises ``TexRenderError`` if the run
    produced nothing or an empty file.
    """
    extension = os.path.splitext(filename)[1]
    output = os.path.join(workdir, SOURCE + extension)
    try:
        if result.returncode == 0 and os.path.exists(output) and os.path.getsize(output) > 0:
            os.replace(output, media_path(filename))
            return
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    # The .log is gone by now (deleted with the working directory), so keep the
    # program's own output. Only the tail of it: the ~90 lines before that are
    # the .sty files pdflatex loaded, while the error and the "No pages of
    # output" are at the very end.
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
    """Render `template_path` to ``SOURCE.tex`` in a new working directory.

    Returns the media-relative stem of the document, named after `name`, and
    the working directory. Every render gets a directory of its own, so that
    two renders at the same time never share their files.
    """
    filename = normalize_filename(name, date=date)

    # The engine that escapes every value for LaTeX, see ``contrib/tex.py``.
    tmpl = engines["tex"].get_template(template_path)
    res = tmpl.render(dict(context, creation_date=datetime.today().strftime("%d.%m.%Y")))

    ensure_media_dir()
    workdir = tempfile.mkdtemp(prefix="render-", dir=media_dir())

    with open(os.path.join(workdir, SOURCE + ".tex"), "w", encoding="utf-8") as f:
        f.write(res)
    return filename, workdir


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
    filename, workdir = generate_tex(name, template_path, context, date=date)
    filename_docx = filename + ".docx"
    # Read the LaTeX in pandoc's sandbox, so that ``\input`` and the like cannot
    # reach any file or URL. The DOCX is written outside of it, because pandoc
    # before 2.18 cannot write one in its sandbox (Debian bookworm has 2.17).
    # Images are the one thing that writer fetches, so they are dropped first.
    result = run_sandboxed(
        ["pandoc", "--sandbox", "--from=latex", "--to=json", "--", SOURCE + ".tex"], workdir
    )
    if result.returncode == 0:
        result = run_sandboxed(
            ["pandoc", "--from=json", "--to=docx", f"--output={SOURCE}.docx"],
            workdir,
            stdin=json.dumps(without_images(json.loads(result.stdout))),
        )
    logger.debug(f"Pandoc stdout: {result.stdout}")
    logger.debug(f"Pandoc stderr: {result.stderr}")
    take_output(workdir, filename_docx, template_path, result)
    if save_only:
        return filename_docx
    return serve_media(filename_docx, "application/docx")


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
    return serve_pdf(rendered_pdf)


def render_tex(name, template_path, context, date=None, save_only=False):
    filename, workdir = generate_tex(name, template_path, context, date=date)
    filename_pdf = filename + ".pdf"
    # compile using pdflatex, in the working directory without changing into it:
    # the working directory of the process is shared by all its request threads
    result = run_sandboxed(
        [
            "pdflatex",
            "-no-shell-escape",
            "-interaction=nonstopmode",
            "-halt-on-error",
            "--",
            SOURCE + ".tex",
        ],
        workdir,
    )
    logger.debug(f"pdflatex stdout: {result.stdout}")
    logger.debug(f"pdflatex stderr: {result.stderr}")
    take_output(workdir, filename_pdf, template_path, result)

    if save_only:
        return filename_pdf
    return serve_pdf(filename_pdf)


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
    filename = normalize_filename(name, date=date)
    filename_pdf = filename + ".pdf"

    path = find_template(template_path)

    ensure_media_dir()

    reader = PdfReader(path)
    writer = PdfWriter()

    writer.append(reader)

    writer.update_page_form_field_values(None, fields, auto_regenerate=False)

    pdf_add_attachments(writer, attachments)

    with open(media_path(filename_pdf), "wb") as output_stream:
        writer.write(output_stream)

    if save_only:
        return filename_pdf
    return serve_pdf(filename_pdf)


def merge_pdfs(name, filenames, date=None, save_only=False):
    merger = PdfWriter()

    for pdf in filenames:
        merger.append(media_path(pdf))

    filename = normalize_filename(name, date=date)
    filename_pdf = filename + ".pdf"
    merger.write(media_path(filename_pdf))
    merger.close()

    if save_only:
        return filename_pdf
    return serve_pdf(filename_pdf)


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
            HttpResponse serving it.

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
