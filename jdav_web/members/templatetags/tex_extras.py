from datetime import timedelta

from contrib.tex import tex_escape
from contrib.tex import tex_text
from contrib.tex import TexSafe
from django import template

register = template.Library()


@register.simple_tag
def checked_if_true(name, value):
    if name == value:
        return "\\tickedbox {} \\qquad \\qquad".format(tex_escape(name))
    else:
        return "\\checkbox \\enspace \\enspace {} \\qquad \\qquad".format(tex_escape(name))


@register.filter
def esc_all(val):
    """`val` escaped for LaTeX.

    The ``.tex`` templates escape every ``{{ value }}`` on their own (see
    ``contrib/tex.py``), so this is only for templates written before that.
    """
    return tex_text(val)


@register.filter
def esc_lines(val):
    """Like ``esc_all``, keeping each line of a multi-line text as its own line.

    A single newline is only a space to LaTeX, and pandoc drops ``\\newline``
    inside a table cell, so the lines are separated as paragraphs instead.
    """
    return TexSafe("\\par ".join(tex_escape(line) for line in str(val).splitlines()))


@register.filter
def index(sequence, position):
    try:
        return sequence[position]
    except (IndexError, TypeError):
        return ""


@register.filter
def datetime_short(date):
    return date.strftime("%d.%m.%Y %H:%M")


@register.filter
def date_short(date):
    return date.strftime("%d.%m.%y")


@register.filter
def date_vs(date):
    return date.strftime("%d.%m.")


@register.filter
def time_short(date):
    return date.strftime("%H:%M")


@register.filter
def add(date, days):
    if days:
        return date + timedelta(days=days)
    return date


@register.filter
def plus(num1, num2):
    if num2:
        return num1 + num2
    return num1
