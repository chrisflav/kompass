import json
from http import HTTPStatus
from unittest.mock import patch

from django.conf import settings
from django.contrib.admin.sites import AdminSite
from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.contrib.messages.middleware import MessageMiddleware
from django.contrib.messages.storage.fallback import FallbackStorage
from django.contrib.sessions.middleware import SessionMiddleware
from django.db import connection
from django.http import HttpResponseRedirect
from django.test import RequestFactory
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from members.models import DIVERSE
from members.models import Freizeit
from members.models import GEMEINSCHAFTS_TOUR
from members.models import Group
from members.models import Member
from members.models import MemberNoteList
from members.models import MUSKELKRAFT_ANREISE
from members.tests.utils import create_custom_user

from ..admin import AttachmentInline
from ..admin import DeliveryAttemptAdmin
from ..admin import MailDeliveryStateAdmin
from ..admin import MessageAdmin
from ..admin import submit_message
from ..models import DeliveryAttempt
from ..models import EmailAddress
from ..models import MailDeliveryState
from ..models import Message


class AdminTestCase(TestCase):
    def setUp(self, model, admin):
        self.factory = RequestFactory()
        self.model = model
        if model is not None and admin is not None:
            self.admin = admin(model, AdminSite())
        User.objects.create_superuser(username="superuser", password="secret")
        create_custom_user("standard", ["Standard"], "Paul", "Wulter")
        create_custom_user("trainer", ["Standard", "Trainings"], "Lise", "Lotte")

    def _add_middleware(self, request):
        """Add required middleware to request."""
        # Session middleware
        middleware = SessionMiddleware(lambda x: None)
        middleware.process_request(request)
        request.session.save()

        # Messages middleware
        messages_middleware = MessageMiddleware(lambda x: None)
        messages_middleware.process_request(request)
        request._messages = FallbackStorage(request)


class MessageAdminTestCase(AdminTestCase):
    def setUp(self):
        super().setUp(Message, MessageAdmin)

        # Create test data
        self.group = Group.objects.create(name="Test Group")
        self.email_address = EmailAddress.objects.create(name="testmail")

        # Create test member with internal email
        self.internal_member = Member.objects.create(
            prename="Internal",
            lastname="User",
            birth_date=timezone.now().date(),
            email=f"internal@{settings.ALLOWED_EMAIL_DOMAINS_FOR_INVITE_AS_USER[0]}",
            gender=DIVERSE,
        )

        # Create test member with external email
        self.external_member = Member.objects.create(
            prename="External",
            lastname="User",
            birth_date=timezone.now().date(),
            email="external@example.com",
            gender=DIVERSE,
        )

        # Create users for testing
        self.user_with_internal_member = User.objects.create_user(
            username="testuser", password="secret"
        )
        self.user_with_internal_member.member = self.internal_member
        self.user_with_internal_member.save()

        self.user_with_external_member = User.objects.create_user(
            username="external_user", password="secret"
        )
        self.user_with_external_member.member = self.external_member
        self.user_with_external_member.save()

        self.user_without_member = User.objects.create_user(
            username="no_member_user", password="secret"
        )

        # Create test message
        self.message = Message.objects.create(subject="Test Message", content="Test content")
        self.message.to_groups.add(self.group)
        self.message.to_members.add(self.internal_member)

    def test_a_message_being_sent_is_neither_changed_nor_deleted(self):
        """D-T3: the admin keeps its hands off a message on its way out, attachments included."""
        request = self.factory.get("/admin/mailer/message/")
        request.user = User.objects.get(username="superuser")
        inline = AttachmentInline(Message, AdminSite())
        for state, allowed in (("", True), (Message.FAILED, True)) + tuple(
            (busy, False) for busy in Message.BUSY
        ):
            self.message.send_state = state
            self.assertEqual(self.admin.has_change_permission(request, self.message), allowed)
            self.assertEqual(self.admin.has_delete_permission(request, self.message), allowed)
            self.assertEqual(inline.has_add_permission(request, self.message), allowed)
            self.assertEqual(inline.has_change_permission(request, self.message), allowed)
            self.assertEqual(inline.has_delete_permission(request, self.message), allowed)
        self.assertTrue(self.admin.has_change_permission(request))
        self.assertTrue(inline.has_add_permission(request, None))

    def test_save_model_sets_created_by(self):
        """Test that save_model sets created_by when creating new message."""
        request = self.factory.post("/admin/mailer/message/add/")
        request.user = self.user_with_internal_member

        # Create new message
        new_message = Message(subject="New Message", content="New content")

        # Test save_model for new object (change=False)
        self.admin.save_model(request, new_message, None, change=False)

        self.assertEqual(new_message.created_by, self.internal_member)

    def test_save_model_does_not_change_created_by_on_update(self):
        """Test that save_model doesn't change created_by when updating."""
        request = self.factory.post("/admin/mailer/message/1/change/")
        request.user = self.user_with_internal_member

        # Message already has created_by set
        self.message.created_by = self.external_member

        # Test save_model for existing object (change=True)
        self.admin.save_model(request, self.message, None, change=True)

        self.assertEqual(self.message.created_by, self.external_member)

    @patch("mailer.models.Message.enqueue", return_value=True)
    def test_submit_message_success(self, mock_enqueue):
        """The message is queued; a Celery task sends it (D-T3)."""
        request = self.factory.post("/admin/mailer/message/")
        request.user = self.user_with_internal_member
        self._add_middleware(request)

        submit_message(self.message, request)

        # Verify the message was queued with the correct sender
        mock_enqueue.assert_called_once_with(self.internal_member)
        messages_list = list(get_messages(request))
        self.assertEqual(len(messages_list), 1)
        self.assertIn(str(_("The message is being sent.")), str(messages_list[0]))

    @patch("mailer.models.Message.enqueue", return_value=False)
    def test_submit_message_already_being_sent(self, mock_enqueue):
        """A message already on its way out is not queued again."""
        request = self.factory.post("/admin/mailer/message/")
        request.user = self.user_with_internal_member
        self._add_middleware(request)

        submit_message(self.message, request)

        messages_list = list(get_messages(request))
        self.assertEqual(len(messages_list), 1)
        self.assertIn(str(_("This message is already being sent.")), str(messages_list[0]))

    def test_submit_message_user_has_no_member(self):
        """Test submit_message when user has no associated member."""
        request = self.factory.post("/admin/mailer/message/")
        request.user = self.user_without_member
        self._add_middleware(request)

        # Test submit_message
        submit_message(self.message, request)

        # Check error message
        messages_list = list(get_messages(request))
        self.assertEqual(len(messages_list), 1)
        self.assertIn(
            str(
                _(
                    "Your account is not connected to a member. Please contact your system administrator."
                )
            ),
            str(messages_list[0]),
        )

    def test_submit_message_user_has_external_email(self):
        """Test submit_message when user has external email."""
        request = self.factory.post("/admin/mailer/message/")
        request.user = self.user_with_external_member
        self._add_middleware(request)

        # Test submit_message
        submit_message(self.message, request)

        # Check error message
        messages_list = list(get_messages(request))
        self.assertEqual(len(messages_list), 1)
        self.assertIn(
            str(
                _(
                    "Your email address is not an internal email address. Please use an email address with one of the following domains: %(domains)s."
                )
                % {"domains": ", ".join(settings.ALLOWED_EMAIL_DOMAINS_FOR_INVITE_AS_USER)}
            ),
            str(messages_list[0]),
        )

    @patch("mailer.admin.submit_message")
    def test_send_message_action_confirmed(self, mock_submit_message):
        """Test send_message action when confirmed."""
        request = self.factory.post("/admin/mailer/message/", {"confirmed": "true"})
        request.user = self.user_with_internal_member
        self._add_middleware(request)

        queryset = Message.objects.filter(pk=self.message.pk)

        # Test send_message action
        result = self.admin.send_message(request, queryset)

        # Verify submit_message was called for each message
        mock_submit_message.assert_called_once_with(self.message, request)

        # Should return None when confirmed (no template response)
        self.assertIsNone(result)

    def test_send_message_action_not_confirmed(self):
        """Test send_message action when not confirmed (shows confirmation page)."""
        request = self.factory.post("/admin/mailer/message/")
        request.user = self.user_with_internal_member
        self._add_middleware(request)

        queryset = Message.objects.filter(pk=self.message.pk)

        # Test send_message action
        result = self.admin.send_message(request, queryset)

        # Should return HttpResponse with confirmation template
        self.assertIsNotNone(result)
        self.assertEqual(result.status_code, HTTPStatus.OK)

    @patch("mailer.admin.submit_message")
    def test_response_change_with_send(self, mock_submit_message):
        """Test response_change when _send is in POST."""
        request = self.factory.post("/admin/mailer/message/1/change/", {"_send": "Send"})
        request.user = self.user_with_internal_member
        self._add_middleware(request)

        # Test response_change
        with patch.object(self.admin.__class__.__bases__[2], "response_change") as mock_super:
            mock_super.return_value = HttpResponseRedirect("/admin/")
            self.admin.response_change(request, self.message)

            # Verify submit_message was called
            mock_submit_message.assert_called_once_with(self.message, request)

            # Verify super method was called
            mock_super.assert_called_once()

    @patch("mailer.admin.submit_message")
    def test_response_change_without_send(self, mock_submit_message):
        """Test response_change when _send is not in POST."""
        request = self.factory.post("/admin/mailer/message/1/change/", {"_save": "Save"})
        request.user = self.user_with_internal_member
        self._add_middleware(request)

        # Test response_change
        with patch.object(self.admin.__class__.__bases__[2], "response_change") as mock_super:
            mock_super.return_value = HttpResponseRedirect("/admin/")
            self.admin.response_change(request, self.message)

            # Verify submit_message was NOT called
            mock_submit_message.assert_not_called()

            # Verify super method was called
            mock_super.assert_called_once()

    @patch("mailer.admin.submit_message")
    def test_response_add_with_send(self, mock_submit_message):
        """Test response_add when _send is in POST."""
        request = self.factory.post("/admin/mailer/message/add/", {"_send": "Send"})
        request.user = self.user_with_internal_member
        self._add_middleware(request)

        # Test response_add
        with patch.object(self.admin.__class__.__bases__[2], "response_add") as mock_super:
            mock_super.return_value = HttpResponseRedirect("/admin/")
            self.admin.response_add(request, self.message)

            # Verify submit_message was called
            mock_submit_message.assert_called_once_with(self.message, request)

            # Verify super method was called
            mock_super.assert_called_once()

    def test_get_form_with_members_param(self):
        """Test get_form when members parameter is provided."""
        # Create request with members parameter
        members_ids = [self.internal_member.pk, self.external_member.pk]
        request = self.factory.get(f"/admin/mailer/message/add/?members={json.dumps(members_ids)}")
        request.user = self.user_with_internal_member

        # Test get_form
        form_class = self.admin.get_form(request)
        form = form_class()

        # Verify initial members are set
        self.assertEqual(
            list(form.fields["to_members"].initial), [self.internal_member, self.external_member]
        )

    def test_get_form_with_invalid_members_param(self):
        """Test get_form when members parameter is not a list."""
        # Create request with invalid members parameter
        request = self.factory.get('/admin/mailer/message/add/?members="not_a_list"')
        request.user = self.user_with_internal_member

        # Test get_form
        form_class = self.admin.get_form(request)

        # Should return form without modification
        self.assertIsNotNone(form_class)

    def test_get_form_without_members_param(self):
        """Test get_form when no members parameter is provided."""
        # Create request without members parameter
        request = self.factory.get("/admin/mailer/message/add/")
        request.user = self.user_with_internal_member

        # Test get_form
        form_class = self.admin.get_form(request)

        # Should return form without modification
        self.assertIsNotNone(form_class)


class MessageChangeListTestCase(TestCase):
    """The recipients column of the message list."""

    @classmethod
    def setUpTestData(cls):
        User.objects.create_superuser(username="superuser", password="secret")
        cls.group = Group.objects.create(name="Alpenfuechse")
        cls.freizeit = Freizeit.objects.create(
            name="Hüttentour",
            kilometers_traveled=120,
            tour_type=GEMEINSCHAFTS_TOUR,
            tour_approach=MUSKELKRAFT_ANREISE,
            difficulty=1,
        )
        cls.notelist = MemberNoteList.objects.create(title="Kletterliste")
        cls.members = [
            Member.objects.create(
                prename="Member{}".format(i),
                lastname="Test",
                birth_date=timezone.now().date(),
                email=settings.TEST_MAIL,
                gender=DIVERSE,
            )
            for i in range(3)
        ]

    def make_messages(self, count):
        for i in range(count):
            message = Message.objects.create(
                subject="Hello {}".format(i),
                content="Body",
                to_freizeit=self.freizeit,
                to_notelist=self.notelist,
            )
            message.to_groups.add(self.group)
            message.to_members.add(*(self.members if i % 2 else self.members[:1]))

    def get_changelist(self):
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(reverse("admin:mailer_message_changelist"))
        self.assertEqual(response.status_code, HTTPStatus.OK, response.get("Location"))
        return response, len(queries)

    def test_queries_do_not_grow_with_messages(self):
        self.assertTrue(self.client.login(username="superuser", password="secret"))
        self.make_messages(2)
        _response, few_queries = self.get_changelist()
        self.make_messages(4)
        response, many_queries = self.get_changelist()

        self.assertEqual(many_queries, few_queries)
        self.assertContains(response, "Alpenfuechse, Hüttentour, Kletterliste, Member0 Test")
        self.assertContains(
            response,
            "Alpenfuechse, Hüttentour, Kletterliste, {}".format(_("Some other members")),
        )


class MailDeliveryStateAdminTestCase(TestCase):
    """The admin action that puts a repaired address back into service."""

    def setUp(self):
        self.site = AdminSite()
        self.admin = MailDeliveryStateAdmin(MailDeliveryState, self.site)
        self.factory = RequestFactory()
        self.suspended = MailDeliveryState.objects.create(
            email="gone@foo.com", suspended=True, hard_bounces=5, soft_bounces=2
        )

    def request(self):
        request = self.factory.post("/")
        SessionMiddleware(lambda r: None).process_request(request)
        MessageMiddleware(lambda r: None).process_request(request)
        request.session.save()
        request._messages = FallbackStorage(request)
        return request

    def test_reactivate_clears_suspension_and_counters(self):
        request = self.request()
        self.admin.reactivate(request, MailDeliveryState.objects.all())

        self.suspended.refresh_from_db()
        self.assertFalse(self.suspended.suspended)
        self.assertEqual(self.suspended.hard_bounces, 0)
        self.assertEqual(self.suspended.soft_bounces, 0)

    def test_reactivate_reports_how_many(self):
        request = self.request()
        self.admin.reactivate(request, MailDeliveryState.objects.all())
        self.assertIn("1", str(list(get_messages(request))[0]))

    def test_reactivate_is_offered_only_with_change(self):
        viewer = User.objects.create_user("viewer", password="secret")
        viewer.user_permissions.add(Permission.objects.get(codename="view_maildeliverystate"))
        request = self.request()
        request.user = User.objects.get(pk=viewer.pk)
        self.assertNotIn("reactivate", self.admin.get_actions(request))
        changer = User.objects.create_user("changer", password="secret")
        changer.user_permissions.add(Permission.objects.get(codename="change_maildeliverystate"))
        request.user = User.objects.get(pk=changer.pk)
        self.assertIn("reactivate", self.admin.get_actions(request))


class DeliveryAttemptAdminTestCase(TestCase):
    def test_attempts_are_a_read_only_audit_trail(self):
        admin_view = DeliveryAttemptAdmin(DeliveryAttempt, AdminSite())
        self.assertFalse(admin_view.has_add_permission(RequestFactory().get("/")))
