from django import template
from django.conf import settings
from django.utils.html import format_html

register = template.Library()


# settings value
@register.simple_tag
def settings_value(name):
    return getattr(settings, name, "")


@register.simple_tag
def kompass_url():
    """The start page of the administration: the frontend's, wherever it is served."""
    return "{}/kompass".format(settings.FRONTEND_BASE_URL.rstrip("/"))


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
