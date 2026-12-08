"""The behaviour ``mailer/tests/admin.py`` pins down, asked of the REST API.

Removing the admin deletes its tests, so whatever they guarantee has to be
guaranteed through the API first. Most of it already is; this module holds the
cases nothing else asked.

Each admin test, and the API test that now asks the same (``MA`` is
``mailer.api.tests.MailerApiTestCase``, ``DA`` is
``mailer.api.tests.DeliveryApiTestCase``, unqualified names are here):

MessageAdminTestCase
  - ``test_save_model_sets_created_by``: MA ``test_create_message_sets_creator``
  - ``test_save_model_does_not_change_created_by_on_update``:
    ``test_an_update_keeps_the_author``
  - ``test_submit_message_success``: MA ``test_submit_sends_and_marks_sent``
  - ``test_submit_message_not_sent``, ``test_submit_message_partly_sent``:
    MA ``test_submit_reports_each_outcome``, ``test_submit_reports_failure``
  - ``test_submit_message_user_has_no_member``: ``test_an_account_without_a_member_cannot_send``
  - ``test_submit_message_user_has_external_email``:
    MA ``test_submit_forbidden_without_internal_email``
  - ``test_send_message_action_*``, ``test_response_{add,change}_*``: the SPA sends
    one message per request, MA ``test_submit_*``
  - ``test_get_form_*`` (``?members=`` pre-fill): the SPA's compose route,
    ``frontend/src/features/mailer/mailer.integration.test.tsx`` ("Nachricht an Auswahl")

MessageChangeListTestCase
  - ``test_queries_do_not_grow_with_messages``:
    MA ``test_message_list_queries_do_not_grow_with_messages``

MailDeliveryStateAdminTestCase
  - ``test_reactivate_clears_suspension_and_counters``:
    DA ``test_reactivate_clears_suspension_and_counters``
  - ``test_reactivate_reports_how_many``: DA ``test_reactivate_only_touches_the_selection``

DeliveryAttemptAdminTestCase
  - ``test_attempts_are_a_read_only_audit_trail``: DA ``test_delivery_attempts_are_read_only``
"""

import datetime
import uuid
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from mailer.api.tests import AccessToken
from mailer.api.tests import Application
from mailer.api.tests import grant
from mailer.api.tests import internal_email
from mailer.api.tests import make_member_user
from mailer.models import Message


class MailerAdminParityApiTestCase(TestCase):
    def setUp(self):
        self.application = Application.objects.create(
            name="test-client-admin-parity",
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_PASSWORD,
            client_secret="test-secret",
        )
        self.author_user, self.author = make_member_user("aauthor", internal_email("aauthor"))
        self.author_user = grant(self.author_user, "add_global_message")
        self.editor_user, self.editor = make_member_user("aeditor", internal_email("aeditor"))
        self.editor_user = grant(self.editor_user, "view_global_message", "change_global_message")
        self.message = Message.objects.create(
            subject="Hallo", content="Text", created_by=self.author
        )
        self.message.to_members.add(self.author)

    def auth(self, user):
        token = AccessToken.objects.create(
            user=user,
            application=self.application,
            token="tok-{}-{}".format(user.username, uuid.uuid4().hex[:8]),
            expires=timezone.now() + datetime.timedelta(days=1),
            scope="read write kompass-api",
        )
        return {"HTTP_AUTHORIZATION": "Bearer {}".format(token.token)}

    def test_an_update_keeps_the_author(self):
        # Somebody else editing the message does not make it theirs.
        r = self.client.put(
            "/api/mailer/messages/{}".format(self.message.pk),
            data={"subject": "Geändert", "content": "Text", "to_members": [self.author.pk]},
            content_type="application/json",
            **self.auth(self.editor_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.message.refresh_from_db()
        self.assertEqual(self.message.subject, "Geändert")
        self.assertEqual(self.message.created_by, self.author)

    @mock.patch("mailer.models.send")
    def test_an_account_without_a_member_cannot_send(self, mock_send):
        # Allowed to change every message, but there is no member to send as.
        user = User.objects.create_user(username="nomember", password="secret", is_staff=True)
        user = grant(user, "view_global_message", "change_global_message")
        r = self.client.post(
            "/api/mailer/messages/{}/submit".format(self.message.pk), **self.auth(user)
        )
        self.assertEqual(r.status_code, 403, r.content)
        self.assertEqual(r.json()["detail"], str(_("No member is linked to this account.")))
        self.assertFalse(mock_send.called)
        self.message.refresh_from_db()
        self.assertFalse(self.message.sent)
