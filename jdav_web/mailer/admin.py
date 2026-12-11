import json

import audit
from contrib.admin import CommonAdminInlineMixin
from contrib.admin import CommonAdminMixin
from django.conf import settings
from django.contrib import admin
from django.contrib import messages
from django.contrib.admin import helpers
from django.contrib.admin.views.main import ChangeList
from django.shortcuts import render
from django.utils.translation import gettext_lazy as _
from members.admin import FilteredMemberFieldMixin
from members.models import Member
from rules.contrib.admin import ObjectPermissionsModelAdmin

from .models import Attachment
from .models import DeliveryAttempt
from .models import EmailAddress
from .models import EmailAddressForm
from .models import MailDeliveryState
from .models import Message
from .models import MessageForm


class AttachmentInline(CommonAdminInlineMixin, admin.TabularInline):
    model = Attachment
    extra = 0

    # ``obj`` is the message: its attachments are not touched while it is sent (D-T3).
    def has_add_permission(self, request, obj):
        return not (obj is not None and obj.busy) and super().has_add_permission(request, obj)

    def has_change_permission(self, request, obj=None):
        return not (obj is not None and obj.busy) and super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return not (obj is not None and obj.busy) and super().has_delete_permission(request, obj)


class EmailAddressAdmin(FilteredMemberFieldMixin, admin.ModelAdmin):
    list_display = ("email", "internal_only")
    fields = (
        "name",
        "to_members",
        "to_groups",
        "internal_only",
    )
    # formfield_overrides = {
    #    models.ManyToManyField: {'widget': forms.CheckboxSelectMultiple},
    #    models.ForeignKey: {'widget': apply_select2(forms.Select)}
    # }
    filter_horizontal = ("to_members",)
    form = EmailAddressForm


class MessageChangeList(ChangeList):
    def get_results(self, request):
        super().get_results(request)
        # the recipients column would otherwise query every row on its own
        Message.prefetch_recipients(self.result_list)


class MessageAdmin(
    FilteredMemberFieldMixin,
    CommonAdminMixin,
    ObjectPermissionsModelAdmin,
):
    """Message creation view"""

    exclude = (
        "created_by",
        "to_notelist",
        "template",
        "personalised",
        "send_state",
        "send_state_changed_at",
    )
    list_display = (
        "subject",
        "get_recipients",
        "sent",
        "send_state",
    )
    list_select_related = ("to_freizeit", "to_notelist")
    search_fields = ("subject",)
    list_filter = ("sent",)
    change_form_template = "mailer/change_form.html"
    readonly_fields = ("sent",)
    # formfield_overrides = {
    #    models.ManyToManyField: {'widget': forms.CheckboxSelectMultiple},
    #    models.ForeignKey: {'widget': apply_select2(forms.Select)}
    # }

    inlines = [AttachmentInline]
    actions = ["send_message"]
    form = MessageForm
    filter_horizontal = ("to_members", "reply_to")

    def get_changelist(self, request, **kwargs):
        return MessageChangeList

    # A message on its way out is neither changed nor deleted (D-T3).
    def has_change_permission(self, request, obj=None):
        return not (obj is not None and obj.busy) and super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return not (obj is not None and obj.busy) and super().has_delete_permission(request, obj)

    def save_model(self, request, obj, form, change):
        if not change and hasattr(request.user, "member"):
            obj.created_by = request.user.member
        super().save_model(request, obj, form, change)

    def send_message(self, request, queryset):
        if request.POST.get("confirmed"):
            for msg in queryset:
                submit_message(msg, request)
        else:
            context = {
                "action_checkbox_name": helpers.ACTION_CHECKBOX_NAME,
                "mails": queryset,
                "ids": queryset.values_list("id"),
                "some_sent": any(m.sent for m in queryset),
            }
            return render(
                request,
                "mailer/confirm_send.html",
                context,
            )

    send_message.short_description = _("Send message")

    def response_change(self, request, obj):
        if "_send" in request.POST:
            submit_message(obj, request)
        return super().response_change(request, obj)

    def response_add(self, request, obj):
        if "_send" in request.POST:
            submit_message(obj, request)
        return super().response_add(request, obj)

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        raw_members = request.GET.get("members", None)
        if raw_members is not None:
            m_ids = json.loads(raw_members)
            if type(m_ids) is not list:
                return form
            members = Member.objects.filter(pk__in=m_ids)
            form.base_fields["to_members"].initial = members
        return form


def submit_message(msg, request):
    sender = None
    if not hasattr(request.user, "member"):
        messages.error(
            request,
            _(
                "Your account is not connected to a member. Please contact your system administrator."
            ),
        )
        return
    sender = request.user.member
    if not sender.has_internal_email():
        messages.error(
            request,
            _(
                "Your email address is not an internal email address. Please use an email address with one of the following domains: %(domains)s."
            )
            % {"domains": ", ".join(settings.ALLOWED_EMAIL_DOMAINS_FOR_INVITE_AS_USER)},
        )
        return
    # Sent by a Celery task (D-T3): its outcome shows in the list afterwards.
    if msg.enqueue(sender):
        messages.success(request, _("The message is being sent."))
    else:
        messages.error(request, _("This message is already being sent."))


admin.site.register(Message, MessageAdmin)
admin.site.register(EmailAddress, EmailAddressAdmin)


class MailDeliveryStateAdmin(admin.ModelAdmin):
    """Which forwarding targets are failing, and why."""

    list_display = ("email", "suspended", "hard_bounces", "soft_bounces", "last_bounce_at")
    list_filter = ("suspended",)
    search_fields = ("email",)
    readonly_fields = ("last_bounce_at", "last_bounce_status", "last_bounce_detail")

    # It writes, so it asks for ``change``: without ``permissions`` the admin
    # offers an action to anybody who may look at the list.
    @admin.action(
        description=_("Reactivate forwarding to the selected addresses"), permissions=["change"]
    )
    def reactivate(self, request, queryset):
        updated = queryset.update(suspended=False, hard_bounces=0, soft_bounces=0)
        audit.event("delivery.reactivated", count=updated)
        messages.success(request, _("Reactivated %(count)d addresses.") % {"count": updated})

    actions = ["reactivate"]


class DeliveryAttemptAdmin(admin.ModelAdmin):
    """Audit trail of forwarded copies, one row per target address."""

    list_display = ("created_at", "address", "recipient", "subject", "sent_at", "bounced_at")
    list_filter = ("address",)
    search_fields = ("recipient", "subject", "message_id", "envelope_from")
    readonly_fields = tuple(
        field.name for field in DeliveryAttempt._meta.fields if field.name != "id"
    )

    def has_add_permission(self, request):
        return False


admin.site.register(MailDeliveryState, MailDeliveryStateAdmin)
admin.site.register(DeliveryAttempt, DeliveryAttemptAdmin)
