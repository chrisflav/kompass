import re
from functools import wraps
from urllib.parse import quote

from audit import reads as audit_reads
from contrib.api.auth import has_kompass_access
from contrib.uploads import accept_upload
from django.conf import settings
from django.contrib import admin
from django.contrib.auth import logout
from django.contrib.auth.views import LoginView
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import NON_FIELD_ERRORS
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.http import HttpResponse
from django.http import HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views.static import serve
from finance.models import Bill
from logindata import two_factor
from logindata.login_limit import LimitedAuthenticationForm
from logindata.login_views import begin_second_step
from logindata.login_views import LOCKED
from mailer.models import Attachment
from markdownx.forms import ImageForm
from markdownx.views import ImageUploadView
from members.models import Group
from members.models import Member
from members.models import MemberDocument
from members.models import MemberTraining
from startpage.models import Link
from startpage.models import MemberOnPost
from startpage.models import Post


class BuiltinLoginView(LoginView):
    """Django's own login form, served only where no identity provider exists.

    The OAuth2 authorization endpoint sends an anonymous visitor to
    ``settings.LOGIN_URL``, and the admin's login is no use there: it lives
    under ``/kompass``, which the new frontend's router owns on its domain, and
    anything inside ``i18n_patterns`` is answered with a locale redirect into
    that router. So this form stands in — but only where sign-in is not already
    handled by a provider.

    Where OIDC is configured this must not exist at all: ``ModelBackend`` is
    always in ``AUTHENTICATION_BACKENDS``, so a reachable password form would be
    a way around the provider's MFA and deprovisioning for anyone still holding
    a local password. The check is here rather than in the urlconf so it is
    decided per request, which is both testable in either mode and impossible to
    leave behind by editing a route.
    """

    form_class = LimitedAuthenticationForm

    def dispatch(self, request, *args, **kwargs):
        if settings.OIDC_ENABLED:
            raise Http404("No local login form where an identity provider is configured.")
        return super().dispatch(request, *args, **kwargs)

    def form_invalid(self, form):
        # Too many wrong passwords (see logindata.login_limit): say so, and
        # answer 429 rather than the usual 200 with the form.
        if form.has_error(NON_FIELD_ERRORS, "locked"):
            return self.render_to_response(
                self.get_context_data(form=form, locked=LOCKED), status=429
            )
        return super().form_invalid(form)

    def form_valid(self, form):
        # The password alone does not log in a user with a second factor: the
        # session only notes them as half way, and the second step logs them in.
        # One who must have a factor and has none sets one up first instead.
        user = form.get_user()
        if two_factor.enabled_for(user):
            begin_second_step(self.request, user, self.get_success_url())
            return HttpResponseRedirect(reverse("login-two-factor"))
        if two_factor.mandatory_for(user):
            begin_second_step(
                self.request, user, self.get_success_url(), settings.TWO_FACTOR_SETUP_SECONDS
            )
            return HttpResponseRedirect(reverse("login-two-factor-setup"))
        return super().form_valid(form)


def superuser_only(view):
    """Answer 403 to a signed-in user who is not a superuser.

    Wraps django-oauth-toolkit's application management views, which on their
    own let any signed-in user register an OAuth2 client — with the password
    grant or any redirect URI. An anonymous visitor is passed through to the
    view, whose ``LoginRequiredMixin`` sends them to sign in first.
    """

    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if request.user.is_authenticated and not request.user.is_superuser:
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return wrapped


def frontend_needs_kompass_access(view):
    """Refuse to sign a user without Kompass access in to the frontend.

    Wraps ``/o/authorize/``. The API refuses such an account's token anyway
    (see ``contrib.api.auth``), so minting one for the frontend's own client
    would only lead to a "no access" screen there. Instead the browser's session
    is ended, so that the next attempt asks who is signing in, and a page says
    why. Every other client is authorized as before: who may use a third-party
    application is not Kompass access.
    """

    @wraps(view)
    def wrapped(request, *args, **kwargs):
        client_id = request.POST.get("client_id") or request.GET.get("client_id")
        user = request.user
        if (
            client_id == settings.FRONTEND_OAUTH_CLIENT_ID
            and user.is_authenticated
            and not has_kompass_access(user)
        ):
            logout(request)
            return render(request, "registration/no_access.html", status=403)
        return view(request, *args, **kwargs)

    return wrapped


# Uploaded files a browser may show in place: the raster images and PDFs that
# ``contrib.uploads`` accepts. Anything else is offered as a download, so that a
# file which slipped through (or predates those checks) never renders as a page
# on this origin.
INLINE_MEDIA = re.compile(r"\.(jpe?g|png|gif|webp|pdf)$", re.IGNORECASE)
# Uploaded files get no script, no plugins, no requests and a unique origin of
# their own. PDFs are exempt: browsers refuse to show a sandboxed PDF, and a
# file served as ``application/pdf`` is shown by the PDF viewer, not as a page.
# The nginx ``/protected`` locations in ``docker/production`` send the same.
MEDIA_CONTENT_SECURITY_POLICY = (
    "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; sandbox"
)


def media_headers(response, path):
    """Set the headers that keep an uploaded file from running as active content.

    ``Content-Disposition`` is kept by nginx across ``X-Accel-Redirect``; the
    others are dropped there and sent by nginx itself.
    """
    response["X-Content-Type-Options"] = "nosniff"
    if not path.lower().endswith(".pdf"):
        response["Content-Security-Policy"] = MEDIA_CONTENT_SECURITY_POLICY
    if not INLINE_MEDIA.search(path):
        response["Content-Disposition"] = "attachment"
    return response


def media_unprotected(request, path):
    if settings.DEBUG:
        # if DEBUG is enabled, directly serve file
        return media_headers(serve(request, path, document_root=settings.MEDIA_ROOT), path)
    # otherwise create a redirect to the internal nginx endpoint at /protected
    response = HttpResponse()
    # Content-type will be detected by nginx
    del response["Content-Type"]
    response["X-Accel-Redirect"] = "/protected/" + quote(path, safe="/")
    return media_headers(response, path)


def _may_use_kompass(user):
    # The same test ``@staff_member_required`` makes, but redirecting at
    # ``LOGIN_URL`` rather than ``admin:login``. The admin's login lives under
    # ``/kompass``, which the new frontend's router owns on its domain — a
    # protected file requested there would otherwise bounce to a URL that
    # renders that router instead of asking anyone to sign in.
    return user.is_authenticated and has_kompass_access(user)


def media_protected(request, path):
    """Serve a file that is not personal data to anyone with Kompass access."""
    if not _may_use_kompass(request.user):
        return redirect_to_login(request.get_full_path(), settings.LOGIN_URL)
    return media_unprotected(request, path)


def _published_member(member):
    """Whether the public website shows ``member``'s photo.

    These are the portraits ``startpage`` (and its public API) puts on the
    site: the youth leaders of a group shown on the website, the members of a
    group a post is about, and the people credited on a post. Like the site,
    this leaves out unconfirmed registrations.
    """
    # A post without a section has no page on the site.
    posts = Post.objects.filter(section__isnull=False)
    return member.confirmed and (
        Group.objects.filter(show_website=True, leiters=member).exists()
        or posts.filter(groups__member=member).exists()
        or MemberOnPost.objects.filter(members=member, post__in=posts).exists()
    )


def _member_permissions(member):
    # An unconfirmed registration is also shown to who manages registrations.
    if member.confirmed:
        return [("members.view_obj_member", member)]
    return [
        ("members.view_obj_member", member),
        ("members.view_obj_memberunconfirmedproxy", member),
    ]


# Uploaded personal data, by the directory its field uploads to: the model and
# field holding the file, and for an object of that model the permissions and
# objects to check — the same ``view_obj`` permission the API checks before it
# lists the file. A file is served to whoever holds one of them for one of the
# objects that hold it, and to nobody when no object does.
OWNED_MEDIA = {
    "member_documents": (MemberDocument, "f", lambda d: _member_permissions(d.member)),
    "registration_forms": (Member, "registration_form", _member_permissions),
    "training_forms": (
        MemberTraining,
        "certificate",
        # The training's permission is evaluated against the member, like the
        # inline it was made for; the member's page lists the trainings too.
        lambda t: [("members.view_obj_membertraining", t.member)] + _member_permissions(t.member),
    ),
    "bill_images": (Bill, "proof", lambda b: [("finance.view_obj_statement", b.statement)]),
    "attachments": (Attachment, "f", lambda a: [("mailer.view_obj_message", a.msg)]),
    "people": (Member, "image", _member_permissions),
}
# Served to anyone: post images and material photos.
PUBLIC_MEDIA = {"images"}
# Served to anyone with Kompass access: equipment photos and manuals, link
# icons and images uploaded into markdown texts. Directories in none of these
# lists are not served at all; generated documents (``memberlists``, see
# ``contrib.media``) are handed out in the response that made them.
STAFF_MEDIA = {"equipment", "icons", "markdownx"}


def may_view_file(user, directory, owner):
    """Whether ``user`` may open the file ``owner`` holds in ``directory``.

    ``directory`` is one of ``OWNED_MEDIA``. ``GET /api/finance/bills`` and
    ``GET /api/members/trainings`` decide the same for many rows at once.
    """
    _model, _field, permissions = OWNED_MEDIA[directory]
    return any(user.has_perm(*p) for p in permissions(owner))


def media_owned(request, path, directory):
    model, field, _permissions = OWNED_MEDIA[directory]
    # The base manager: ``Member.objects`` leaves out unconfirmed registrations.
    owners = [
        owner
        for owner in model._base_manager.filter(**{field: path})
        # The database may compare names ignoring case and accents (MySQL's
        # usual collations do), the file system does not: ``people/Foto.jpg``
        # is not ``people/foto.jpg``, and holding one says nothing about the other.
        if getattr(owner, field).name == path
    ]
    if directory == "people" and any(_published_member(m) for m in owners):
        return media_unprotected(request, path)
    user = request.user
    if not _may_use_kompass(user):
        return redirect_to_login(request.get_full_path(), settings.LOGIN_URL)
    if not any(may_view_file(user, directory, owner) for owner in owners):
        # Not 403: whether a file of that name exists is none of their business.
        raise Http404
    audit_reads.media(request, path, owners)
    return media_unprotected(request, path)


def media_access(request, path):
    parts = path.split("/")
    # ``..`` (or an empty or ``.`` part) could lead out of the directory that
    # was checked, in Django's ``serve`` or in nginx's ``/protected`` alias.
    if len(parts) < 2 or any(part in ("", ".", "..") for part in parts):
        raise Http404
    directory = parts[0]
    if directory in PUBLIC_MEDIA:
        return media_unprotected(request, path)
    if directory in OWNED_MEDIA:
        return media_owned(request, path, directory)
    if directory in STAFF_MEDIA:
        return media_protected(request, path)
    raise Http404


class MarkdownxImageForm(ImageForm):
    """markdownx's image upload, with the type decided by the file's content.

    markdownx trusts the content type the browser sends and keeps the uploaded
    file's extension. Here the content has to be of the type claimed, and the
    file is renamed to that type's extension.
    """

    def clean(self):
        upload = super().clean()
        return accept_upload(upload, [upload.content_type])


class MarkdownxImageUploadView(ImageUploadView):
    form_class = MarkdownxImageForm


_APP_DOCUMENTATION_URLS = {
    "members": "user_manual/members.html",
    "finance": "user_manual/finance.html",
}


def custom_admin_view(request):
    """
    this methods provides access to models in order to render a custom admin page index site.
    """
    app_list = admin.site.get_app_list(request)
    context = {
        "app_list": app_list,
        "site_header": admin.site.site_header,
        "site_title": admin.site.site_title,
        "external_links": Link.objects.all(),
        "documentation_url": "user_manual/getstarted.html",
    }
    return render(request, "admin/index.html", context)


_original_app_index = admin.site.__class__.app_index


def custom_app_index(request, app_label):
    extra_context = {}
    if app_label in _APP_DOCUMENTATION_URLS:
        extra_context["documentation_url"] = _APP_DOCUMENTATION_URLS[app_label]
    return _original_app_index(admin.site, request, app_label, extra_context)


admin.site.index = custom_admin_view
admin.site.app_index = custom_app_index
