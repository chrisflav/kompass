from contrib.api.throttling import PUBLIC_FORM_THROTTLE
from contrib.api.throttling import SECRET_KEY_THROTTLE
from contrib.api.throttling import throttle_posts
from contrib.api.throttling import too_many_requests
from django.conf import settings
from django.http import HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from members.models import is_blank_key
from members.models import Member

from .mailutils import get_unsubscribe_link
from .mailutils import send as send_mail


def index(request):
    return HttpResponseRedirect(reverse("mailer:unsubscribe"))


def render_unsubscribe(request, error_message=""):
    context = {}
    if error_message:
        context["error_message"] = error_message
    return render(request, "mailer/unsubscribe.html", context)


def render_unsubscribed(request, email):
    return render(request, "mailer/unsubscribed.html", {"email": email})


# A POST may send a mail. Its answer is the same whether or not the address
# belongs to a member, and a member gets at most one such mail an hour.
@never_cache
@throttle_posts(PUBLIC_FORM_THROTTLE)
def unsubscribe(request):
    if request.method == "GET" and "key" in request.GET:
        # The key is a secret sent by mail, guessed as often as the API's.
        if not SECRET_KEY_THROTTLE.allow_request(request):
            return too_many_requests(request)
        key = request.GET["key"]
        member = None
        if not is_blank_key(key):
            member = Member.objects.filter(unsubscribe_key=key).first()
        if member is None or not member.unsubscribe(key):
            return render_unsubscribe(request, _("Can't verify this link. Try again!"))
        return render_unsubscribed(request, member.email)
    elif not request.POST.get("post", False):
        # just calling up unsubscribe page
        return render_unsubscribe(request)
    email = request.POST.get("email", "").strip()
    if not email:
        return render_unsubscribe(request, _("Please fill in every field"))
    member = Member.objects.filter(email=email).first()
    if member is not None and member.may_request_unsubscribe_link():
        send_mail(
            _("Unsubscription confirmation"),
            settings.UNSUBSCRIBE_CONFIRMATION_TEXT.format(link=get_unsubscribe_link(member)),
            settings.DEFAULT_SENDING_MAIL,
            member.email,
        )
    return render_confirmation_sent(request, email)


def render_confirmation_sent(request, email):
    return render(request, "mailer/confirmation_sent.html", {"email": email})
