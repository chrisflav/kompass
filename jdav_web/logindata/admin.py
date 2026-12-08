from django import forms
from django.contrib import admin
from django.contrib.admin.utils import unquote
from django.contrib.auth.admin import GroupAdmin as BaseAuthGroupAdmin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.forms import UserChangeForm
from django.contrib.auth.models import Group as BaseAuthGroup
from django.contrib.auth.models import Permission
from django.contrib.auth.models import User as BaseUser
from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _
from members.models import Member

from . import two_factor
from .forms import AdminLoginDatumCreationForm
from .forms import AdminPasswordChangeForm
from .models import AuthGroup
from .models import LoginDatum
from .models import RegistrationPassword
from .models import TwoFactorRequirement
from .rights import account_refusal
from .rights import credential_refusal
from .rights import group_deletion_refusal
from .rights import group_requirement_change_refusal
from .rights import MISSING_PERMISSIONS
from .rights import missing_permissions
from .rights import requirement_change_refusal


def _check_granted(form, request, field, permissions):
    """Add an error to ``field`` for every permission the caller cannot grant."""
    missing = missing_permissions(request.user, permissions)
    if missing:
        form.add_error(
            field, ValidationError(MISSING_PERMISSIONS % {"permissions": ", ".join(missing)})
        )


def _requirement_field():
    """Whether a second factor is mandatory; left empty, the setting stays as it is."""
    return forms.ChoiceField(
        label=_("Two-factor authentication"),
        choices=TwoFactorRequirement.choices,
        required=False,
        help_text=_(
            "Whether signing in needs a second factor. An account's own setting comes "
            "first, then its permission groups (required before not required), then "
            "the configured default."
        ),
    )


class AuthGroupForm(forms.ModelForm):
    two_factor_requirement = _requirement_field()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.initial["two_factor_requirement"] = two_factor.group_requirement(self.instance)


class AuthGroupAdmin(BaseAuthGroupAdmin):
    form = AuthGroupForm
    fields = ("name", "permissions", "two_factor_requirement")

    def get_form(self, request, obj=None, **kwargs):
        base = super().get_form(request, obj, **kwargs)

        class Form(base):
            def clean(self):
                cleaned = super().clean()
                if "permissions" in cleaned:
                    added = cleaned["permissions"]
                    if self.instance.pk:
                        added = added.exclude(group=self.instance)
                    _check_granted(self, request, "permissions", added)
                if self.instance.pk:
                    refusal = group_requirement_change_refusal(
                        request.user, self.instance, cleaned.get("two_factor_requirement")
                    )
                    if refusal:
                        self.add_error("two_factor_requirement", refusal)
                return cleaned

        return Form

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if form.cleaned_data.get("two_factor_requirement"):
            two_factor.set_group_requirement(obj, form.cleaned_data["two_factor_requirement"])

    def has_delete_permission(self, request, obj=None):
        # Also what the changelist's bulk delete asks of every selected group.
        if obj is not None and group_deletion_refusal(request.user, obj):
            return False
        return super().has_delete_permission(request, obj)


class UserInline(admin.StackedInline):
    model = Member
    can_delete = False
    verbose_name_plural = "member"


class LoginDatumForm(UserChangeForm):
    two_factor_requirement = _requirement_field()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial["two_factor_requirement"] = two_factor.own_requirement(self.instance)


class LoginDatumAdmin(BaseUserAdmin):
    form = LoginDatumForm
    add_form = AdminLoginDatumCreationForm
    change_password_form = AdminPasswordChangeForm
    list_display = ("username", "is_superuser")
    # inlines = [UserInline]
    fieldsets = (
        (None, {"fields": ("username", "password")}),
        (
            _("Permissions"),
            {
                "fields": (
                    "is_active",
                    "is_staff",
                    "is_superuser",
                    "groups",
                    "user_permissions",
                    "two_factor_requirement",
                ),
            },
        ),
        (_("Important dates"), {"fields": ("last_login", "date_joined")}),
    )
    superuser_only_fields = ("is_superuser", "user_permissions")
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("username", "password1", "password2"),
            },
        ),
    )

    # Only a superuser may make anyone one, or hand out a single permission;
    # an account holding rights the caller lacks is theirs to look at only.

    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        if request.user.is_superuser:
            return fields
        return tuple(fields) + self.superuser_only_fields

    def has_change_permission(self, request, obj=None):
        if obj is not None and account_refusal(request.user, obj):
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        # Also what the changelist's bulk delete asks of every selected account.
        if obj is not None and account_refusal(request.user, obj):
            return False
        return super().has_delete_permission(request, obj)

    def user_change_password(self, request, id, form_url=""):
        # Setting a password is a takeover, so rights through the member record
        # count as well (see ``logindata.rights``).
        user = self.get_object(request, unquote(id))
        if user is not None and credential_refusal(request.user, user):
            raise PermissionDenied
        return super().user_change_password(request, id, form_url)

    def get_form(self, request, obj=None, **kwargs):
        base = super().get_form(request, obj, **kwargs)

        class Form(base):
            def clean(self):
                cleaned = super().clean()
                # The account's own groups need no exception: had it any
                # permission the caller lacks, it could not be changed at all.
                if "groups" in cleaned:
                    _check_granted(
                        self,
                        request,
                        "groups",
                        Permission.objects.filter(group__in=cleaned["groups"]),
                    )
                # Exempting an account (by its own setting or its groups') is
                # checked like resetting its factors; a new one has nothing to lose.
                if self.instance.pk:
                    refusal = requirement_change_refusal(
                        request.user,
                        self.instance,
                        cleaned.get("two_factor_requirement"),
                        cleaned.get("groups"),
                    )
                    if refusal:
                        self.add_error("two_factor_requirement", refusal)
                return cleaned

        return Form

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if change and form.cleaned_data.get("two_factor_requirement"):
            two_factor.set_own_requirement(obj, form.cleaned_data["two_factor_requirement"])


admin.site.unregister(BaseUser)
admin.site.unregister(BaseAuthGroup)
admin.site.register(LoginDatum, LoginDatumAdmin)
admin.site.register(AuthGroup, AuthGroupAdmin)
admin.site.register(RegistrationPassword)
