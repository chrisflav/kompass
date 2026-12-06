"""LaTeX escaping, and the template engine that applies it to every ``.tex`` template.

Every document Kompass generates with ``pdflatex`` or ``pandoc`` is a Django
template whose output is LaTeX source, and much of what goes into it is typed
by users: names, places, descriptions, comments. LaTeX is a programming
language, so a value that reaches the source unescaped is code: ``\\input``
reads files from the server, a recursive macro never terminates.

So the ``.tex`` templates are rendered by an engine of their own (``"tex"`` in
``TEMPLATES``, see :class:`TexTemplates`) in which ``{{ value }}`` escapes the
value for LaTeX, as the default engine escapes it for HTML. A template cannot
forget a field. What is LaTeX on purpose is a :class:`TexSafe` string, built by
code that escaped every user-controlled part of it itself.

Output of template *tags* is not escaped: ``autoescape`` is off in this engine,
so that the LaTeX a tag like ``checked_if_true`` produces is not mangled by
HTML escaping. A tag that outputs data has to escape it itself.
"""

from django.conf import settings
from django.template.backends.base import BaseEngine
from django.template.backends.django import DjangoTemplates
from django.template.base import render_value_in_context
from django.template.base import VariableNode
from django.template.engine import Engine


class TexSafe(str):
    """A string that is LaTeX source already and is output as it is.

    Only build one from constants and :func:`tex_escape`'d values. Any string
    operation on it returns a plain ``str`` again, which is escaped on output.
    """


_TEX_SPECIAL = {
    "\\": r"\textbackslash{}",
    "{": r"\{",
    "}": r"\}",
    "#": r"\#",
    "$": r"\$",
    "%": r"\%",
    "&": r"\&",
    "_": r"\_",
    "^": r"\textasciicircum{}",
    "~": r"\textasciitilde{}",
    # Not special on their own, but read as an optional argument right after
    # ``\\`` or ``\item``, and as the wrong glyph in the default font encoding.
    "[": "{[}",
    "]": "{]}",
    "<": r"\textless{}",
    ">": r"\textgreater{}",
    "|": r"\textbar{}",
}
# Every line break becomes a space: TeX reads an empty line as the end of a
# paragraph, which is an error inside the table cells most values are in. A
# value whose lines matter goes through ``esc_lines`` instead. Other control
# characters are dropped, ``pdflatex`` refuses them as invalid characters.
_TEX_TRANSLATION = str.maketrans(
    {
        **{chr(c): "" for c in [*range(0x20), 0x7F]},
        **{c: " " for c in "\t\n\v\f\r"},
        **_TEX_SPECIAL,
    }
)


def tex_escape(value):
    """`value` as LaTeX source that typesets it literally, on a single line."""
    return TexSafe(str(value).replace("\r\n", "\n").translate(_TEX_TRANSLATION))


def tex_text(value):
    """`value` as LaTeX: kept if it is :class:`TexSafe` already, escaped otherwise."""
    if isinstance(value, TexSafe):
        return value
    return tex_escape(value)


class TexVariableNode(VariableNode):
    """``{{ value }}`` in a ``.tex`` template: the value, escaped for LaTeX."""

    def render(self, context):
        output = self.filter_expression.resolve(context)
        if isinstance(output, TexSafe):
            return output
        # Localizes numbers and dates the way the default engine does.
        return tex_escape(render_value_in_context(output, context))


class TexEngine(Engine):
    """A template engine whose variables are escaped for LaTeX instead of HTML."""

    @staticmethod
    def _escape_variables(template):
        # Swapping the class of the compiled nodes is idempotent, so a template
        # from the cached loader can go through here as often as it is loaded.
        for node in template.nodelist.get_nodes_by_type(VariableNode):
            node.__class__ = TexVariableNode
        return template

    def find_template(self, name, dirs=None, skip=None):
        # Also where ``{% extends %}`` and ``{% include %}`` load their templates.
        template, origin = super().find_template(name, dirs=dirs, skip=skip)
        return self._escape_variables(template), origin

    def from_string(self, template_code):
        return self._escape_variables(super().from_string(template_code))


class TexTemplates(DjangoTemplates):
    """The Django template backend, rendering with :class:`TexEngine`."""

    def __init__(self, params):
        params = params.copy()
        options = params.pop("OPTIONS").copy()
        options["autoescape"] = False
        options.setdefault("debug", settings.DEBUG)
        options.setdefault("file_charset", "utf-8")
        options["libraries"] = self.get_templatetag_libraries(options.get("libraries", {}))
        BaseEngine.__init__(self, params)
        self.engine = TexEngine(self.dirs, self.app_dirs, **options)
