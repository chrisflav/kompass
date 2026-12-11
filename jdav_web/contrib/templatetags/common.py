from django import template
from django.conf import settings
from django.utils.html import format_html
from mailer import mailutils

register = template.Library()


# settings value
@register.simple_tag
def settings_value(name):
    return getattr(settings, name, "")


@register.simple_tag
def frontend_url(path=""):
    """An address in the frontend, as the mails link it (see ``mailutils.frontend_url``)."""
    return mailutils.frontend_url(path)


@register.simple_tag
def instance_banner():
    """The banner marking a test or development instance (``[django] instance_label``),
    as the frontend shows it; nothing in production, where the label is empty."""
    if not settings.INSTANCE_LABEL:
        return ""
    return format_html(
        '<div class="instance-banner" style="background: {}">{} · Kompass {}</div>',
        settings.INSTANCE_COLOR,
        settings.INSTANCE_LABEL,
        settings.KOMPASS_VERSION,
    )


_DOCUMENTATION_URL_PREFIX = "/static/docs/"


@register.simple_tag(takes_context=True)
def get_documentation_url(context):
    url = context.get("documentation_url")
    if not url:
        request = context.get("request")
        if request:
            url = getattr(request, "documentation_url", None)
    if url:
        return _DOCUMENTATION_URL_PREFIX + url
    return ""
