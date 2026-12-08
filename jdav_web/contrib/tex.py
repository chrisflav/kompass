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

``autoescape`` is off in this engine, so that the LaTeX a tag like
``checked_if_true`` produces is not mangled by HTML escaping. Django's own tags
that output a value (``firstof``, ``cycle``, ``translate`` and
``blocktranslate``, ``debug``) would then output it unescaped, so the engine
swaps them for variants that escape it for LaTeX, see ``TEX_NODES``. Any other
tag that outputs data has to escape it itself.
"""

import itertools
from decimal import Decimal

from django.conf import settings
from django.template import TemplateSyntaxError
from django.template.backends.base import BaseEngine
from django.template.backends.django import DjangoTemplates
from django.template.base import render_value_in_context
from django.template.base import VariableNode
from django.template.defaulttags import CycleNode
from django.template.defaulttags import DebugNode
from django.template.defaulttags import FirstOfNode
from django.template.engine import Engine
from django.templatetags.i18n import BlockTranslateNode
from django.templatetags.i18n import TranslateNode
from django.utils import translation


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


def tex_value(value, context):
    """`value` as the default engine would output it, escaped for LaTeX."""
    if isinstance(value, TexSafe):
        return value
    return tex_escape(render_value_in_context(value, context))


class TexFirstOfNode(FirstOfNode):
    """``{% firstof %}``, escaping the value it outputs."""

    def render(self, context):
        first = ""
        for var in self.vars:
            value = var.resolve(context, ignore_failures=True)
            if value:
                first = tex_value(value, context)
                break
        if self.asvar:
            context[self.asvar] = first
            return ""
        return first


class TexCycleNode(CycleNode):
    """``{% cycle %}``, escaping the value it outputs."""

    def render(self, context):
        if self not in context.render_context:
            context.render_context[self] = itertools.cycle(self.cyclevars)
        value = next(context.render_context[self]).resolve(context)
        if self.variable_name:
            context.set_upward(self.variable_name, value)
        if self.silent:
            return ""
        return tex_value(value, context)


class TexTranslateNode(TranslateNode):
    """``{% translate %}``, escaping a translated value from a variable.

    The translation of a string written in the template is part of the template
    and is output as it is, like the text around it.
    """

    def render(self, context):
        expression = self.filter_expression
        if expression.var.literal is not None and not expression.filters:
            return super().render(context)
        output = super().render(context)
        if self.asvar:
            context[self.asvar] = tex_text(context[self.asvar])
            return ""
        return tex_escape(output)


class TexBlockTranslateNode(BlockTranslateNode):
    """``{% blocktranslate %}``, escaping the values it puts into the translation.

    The same as Django's ``BlockTranslateNode.render`` except for how the
    values are output.
    """

    def render(self, context, nested=False):
        if self.message_context:
            message_context = self.message_context.resolve(context)
        else:
            message_context = None
        context.update({var: val.resolve(context) for var, val in self.extra_context.items()})
        singular, vars = self.render_token_list(self.singular)
        if self.plural and self.countervar and self.counter:
            count = self.counter.resolve(context)
            if not isinstance(count, (Decimal, float, int)):
                raise TemplateSyntaxError(
                    f"{self.countervar!r} argument to {self.tag_name!r} tag must be a number."
                )
            context[self.countervar] = count
            plural, plural_vars = self.render_token_list(self.plural)
            if message_context:
                result = translation.npgettext(message_context, singular, plural, count)
            else:
                result = translation.ngettext(singular, plural, count)
            vars.extend(plural_vars)
        else:
            if message_context:
                result = translation.pgettext(message_context, singular)
            else:
                result = translation.gettext(singular)
        default_value = context.template.engine.string_if_invalid

        def render_value(key):
            if key in context:
                val = context[key]
            else:
                val = default_value % key if "%s" in default_value else default_value
            return tex_value(val, context)

        data = {v: render_value(v) for v in vars}
        context.pop()
        try:
            result %= data
        except (KeyError, ValueError):
            if nested:
                raise TemplateSyntaxError(
                    f"{self.tag_name!r} is unable to format string returned by gettext: "
                    f"{result!r} using {data!r}"
                ) from None
            with translation.override(None):
                result = self.render(context, nested=True)
        if self.asvar:
            context[self.asvar] = TexSafe(result)
            return ""
        return result


class TexDebugNode(DebugNode):
    """``{% debug %}``, escaping the context it outputs."""

    def render(self, context):
        return tex_escape(super().render(context))


#: The node classes of Django's tags that output a value, and the variant of
#: each that escapes it for LaTeX. ``{{ value }}`` is one of them.
TEX_NODES = {
    VariableNode: TexVariableNode,
    FirstOfNode: TexFirstOfNode,
    CycleNode: TexCycleNode,
    TranslateNode: TexTranslateNode,
    BlockTranslateNode: TexBlockTranslateNode,
    DebugNode: TexDebugNode,
}


class TexEngine(Engine):
    """A template engine whose variables are escaped for LaTeX instead of HTML."""

    @staticmethod
    def _escape_variables(template):
        # Swapping the class of the compiled nodes is idempotent, so a template
        # from the cached loader can go through here as often as it is loaded.
        for node_class, tex_class in TEX_NODES.items():
            for node in template.nodelist.get_nodes_by_type(node_class):
                node.__class__ = tex_class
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
