"""Mail texts with ``{placeholder}`` fields, filled in safely.

The syntax is the one of ``texts.toml``, but only bare names are allowed: no
attributes, indexes, conversions or format specs. ``str.format`` would follow
``{member.user.password}``, and a user-editable Django template can reach
anything in its context (M8, #454). Values come from a flat dict of strings.

Which placeholders a text may use depends on its **context kind**, declared
here in code. See
``docs/source/development_manual/design-mail-notifications-registration.rst``,
section 1.2.
"""

import re
import string
from dataclasses import dataclass

from django.utils import timezone
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from .mailutils import kompass_link


class TemplateError(ValueError):
    """A text that is not a valid template, or misses a value."""


class SafeFormatter(string.Formatter):
    """A ``string.Formatter`` that accepts only bare placeholder names."""

    def parse(self, format_string):
        try:
            fields = list(super().parse(format_string))
        except ValueError as e:
            raise TemplateError(gettext("Invalid template: %(error)s") % {"error": e}) from e
        for literal, name, spec, conversion in fields:
            if name is not None and (not name.isidentifier() or spec or conversion):
                raise TemplateError(
                    gettext("Invalid placeholder {%(field)s}: only plain names are allowed.")
                    % {"field": _field_text(name, spec, conversion)}
                )
            yield literal, name, spec, conversion

    def get_value(self, key, args, kwargs):
        try:
            return str(kwargs[key])
        except KeyError:
            raise TemplateError(
                gettext("No value for placeholder {%(name)s}.") % {"name": key}
            ) from None


def _field_text(name, spec, conversion):
    """The field as it was written, for error messages."""
    text = name
    if conversion:
        text += "!" + conversion
    if spec:
        text += ":" + spec
    return text


_formatter = SafeFormatter()


def placeholders_in(text):
    """The placeholder names ``text`` uses, in order, each once."""
    names = [field[1] for field in _formatter.parse(text) if field[1] is not None]
    return list(dict.fromkeys(names))


def render(text, values):
    """``text`` with its placeholders filled from ``values``, a dict of strings."""
    return _formatter.vformat(text, (), values)


@dataclass(frozen=True)
class Placeholder:
    """A placeholder of a context kind.

    ``value`` takes the kind's object and returns the text. Without it the
    value is given at send time, for example a recipient's personal link.
    """

    name: str
    label: str
    value: object = None


@dataclass(frozen=True)
class ContextKind:
    name: str
    label: str
    placeholders: tuple


RECIPIENT = "recipient"

KINDS = {}


def register(name, label, placeholders, *, extends=None):
    """Declare a context kind, optionally with all placeholders of ``extends``."""
    if name in KINDS:
        raise ValueError(f"context kind {name!r} is already registered")
    inherited = KINDS[extends].placeholders if extends else ()
    kind = ContextKind(name, label, tuple(inherited) + tuple(placeholders))
    names = [p.name for p in kind.placeholders]
    if len(set(names)) != len(names):
        raise ValueError(f"context kind {name!r} declares a placeholder twice")
    KINDS[name] = kind
    return kind


def available(kind):
    """The placeholders a text of ``kind`` may use: the recipient's and the kind's."""
    if kind == RECIPIENT:
        return KINDS[RECIPIENT].placeholders
    return KINDS[RECIPIENT].placeholders + KINDS[kind].placeholders


def check(text, kind):
    """Raise ``TemplateError`` if ``text`` is invalid or uses a placeholder ``kind`` lacks."""
    allowed = {p.name for p in available(kind)}
    unknown = [name for name in placeholders_in(text) if name not in allowed]
    if unknown:
        raise TemplateError(
            gettext("Unknown placeholders: %(names)s")
            % {"names": ", ".join("{%s}" % name for name in unknown)}
        )


def values_for(kind, obj):
    """The values of the placeholders of ``kind`` that are read from ``obj``."""
    return {p.name: str(p.value(obj)) for p in KINDS[kind].placeholders if p.value is not None}


def _recipient_field():
    names = "|".join(re.escape(p.name) for p in KINDS[RECIPIENT].placeholders)
    return re.compile(r"\{(?:%s)\}" % names)


def personalisable(*texts):
    """Whether any of ``texts`` names a recipient placeholder, ``{prename}`` or ``{name}``.

    A message made from a template is sent personalised when this holds (D-T2).
    Only these exact fields count; any other brace is plain text.
    """
    field = _recipient_field()
    return any(field.search(text) for text in texts)


def recipient_template(text):
    """``text`` as a template whose only fields are the recipient placeholders.

    Every other brace is escaped, so it is sent as written. A message draft is
    not a template: a rendered value or the user may have put any brace into
    it, and sending must neither fail nor change it.
    """
    parts = []
    end = 0
    for match in _recipient_field().finditer(text):
        parts.append(_escape(text[end : match.start()]))
        parts.append(match.group())
        end = match.end()
    parts.append(_escape(text[end:]))
    return "".join(parts)


def _escape(text):
    return text.replace("{", "{{").replace("}", "}}")


def _date(value):
    return timezone.localtime(value).strftime("%d.%m.%Y")


register(
    RECIPIENT,
    _("Recipient"),
    [
        Placeholder("prename", _("Prename of the recipient"), lambda m: m.prename),
        Placeholder("name", _("Full name of the recipient"), lambda m: m.name),
    ],
)

register(
    "excursion",
    _("Excursion"),
    [
        Placeholder("excursion", _("Name of the excursion"), lambda e: e.name),
        Placeholder("place", _("Place of the excursion"), lambda e: e.place),
        Placeholder("begin", _("Begin of the excursion"), lambda e: _date(e.date)),
        Placeholder("end", _("End of the excursion"), lambda e: _date(e.end)),
        Placeholder(
            "excursion_link",
            _("Link to the excursion in the Kompass"),
            lambda e: kompass_link(f"/excursions/{e.pk}"),
        ),
        Placeholder(
            "leaders",
            _("Youth leaders of the excursion"),
            lambda e: ", ".join(leader.name for leader in e.jugendleiter.all()),
        ),
    ],
)

register(
    "excursion_invitation",
    _("Excursion invitation"),
    [
        Placeholder("registration_link", _("Personal registration link")),
        Placeholder("registration_deadline", _("Registration deadline")),
    ],
    extends="excursion",
)

register(
    "group",
    _("Group"),
    [
        Placeholder("group", _("Name of the group"), lambda g: g.name),
        Placeholder("group_time", _("Meeting time of the group"), lambda g: g.get_time_info()),
        Placeholder(
            "contact_email",
            _("Contact email of the group"),
            lambda g: g.contact_email.email if g.contact_email else "",
        ),
    ],
)
