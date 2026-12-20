"""``/api/anonymised/``: the stored tables behind the global guards, and feedback masked."""

import datetime
import uuid

from contrib.testing import grant_permissions
from dateutil.relativedelta import relativedelta
from django.conf import settings
from django.contrib.auth.models import User
from django.test import override_settings
from django.test import TestCase
from django.utils import timezone
from feedback.models import Feedback
from feedback.models import FeedbackResponse
from logindata.models import PersonalAccessToken
from members import anonymised
from members.api.anonymised import mask_contacts
from members.models import AnonymisedSnapshot
from members.models import KlettertreffAttendee
from members.models.anonymised import TABLES
from oauth2_provider.models import get_access_token_model
from oauth2_provider.models import get_application_model

from .anonymised_snapshots import AnonymisedDataMixin
from .anonymised_snapshots import at
from .anonymised_snapshots import CANARY

AccessToken = get_access_token_model()
Application = get_application_model()

BASE = "/api/anonymised"
RIGHTS = {
    "members.list_global_member": ["members-group-age", "members-group-gender"],
    "members.view_klettertreff": ["klettertreff"],
    "members.view_global_freizeit": ["excursions", "excursion-participants"],
}
#: Fields of a person that no answer may hold.
PERSON_KEYS = {
    "member",
    "member_id",
    "prename",
    "lastname",
    "birth_date",
    "email",
    "submitted_by",
    "resolved_by",
    "author",
    "page_url",
    "user_agent",
    "resolved_at",
}


def query(name):
    if name.startswith("members"):
        return "quarter=2026-Q3"
    # Only a complete year has its participants.
    return "year=2025" if name == "excursion-participants" else "year=2026"


@override_settings(API_ANONYMISED_ENABLED=True, API_ANONYMISED_MIN_CELL_SIZE=3)
class AnonymisedApiTestCase(AnonymisedDataMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.frontend = Application.objects.create(
            name="Kompass",
            client_id=settings.FRONTEND_OAUTH_CLIENT_ID,
            client_type=Application.CLIENT_PUBLIC,
            authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
        )
        cls.reader = grant_permissions(
            User.objects.create_user("reader", password="secret", is_staff=True),
            *RIGHTS,
            "feedback.view_feedback",
        )
        cls.nobody = User.objects.create_user("nobody", password="secret", is_staff=True)
        with override_settings(API_ANONYMISED_ENABLED=True, API_ANONYMISED_MIN_CELL_SIZE=3):
            anonymised.take_snapshots(at(2026, 10, 1))
            anonymised.take_snapshots(at(2026, 10, 15))

    def token(self, user, anonymised=True):
        token = AccessToken.objects.create(
            user=user,
            token=f"tok-{uuid.uuid4().hex}",
            expires=timezone.now() + datetime.timedelta(days=1),
            scope="read",
        )
        PersonalAccessToken.objects.create(
            access_token=token, name="Agent", read_only=True, anonymised=anonymised
        )
        return {"HTTP_AUTHORIZATION": f"Bearer {token.token}"}

    def get(self, path, user=None, anonymised=True):
        return self.client.get(BASE + path, **self.token(user or self.reader, anonymised))

    def ok(self, path, user=None, anonymised=True):
        r = self.get(path, user, anonymised)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def routes(self):
        return ["/catalogue", "/feedback"] + [f"/tables/{name}?{query(name)}" for name in TABLES]


class AnonymisedTablesTestCase(AnonymisedApiTestCase):
    def test_a_member_table(self):
        data = self.ok("/tables/members-group-age?quarter=2026-Q3")
        self.assertEqual(data["table"], "members-group-age")
        self.assertEqual(data["period"], "2026-Q3")
        self.assertEqual(data["revision"], 1)
        self.assertEqual(data["measures"], ["members"])
        self.assertEqual([s["period"] for s in data["snapshots"]], ["2026-Q3"])
        stored = AnonymisedSnapshot.objects.get(table="members-group-age", period="2026-Q3")
        self.assertEqual(data["cells"], stored.cells)

    def test_an_event_table_of_a_year_so_far(self):
        data = self.ok("/tables/klettertreff?year=2026")
        self.assertEqual(
            [s["period"] for s in data["snapshots"]], ["2026-Q1", "2026-Q2", "2026-Q3"]
        )
        self.assertEqual(data["measures"], ["sessions", "attendances", "attendees"])
        self.assertEqual({c["column"] for c in data["cells"]}, {"2026-Q1", "2026-Q2", "2026-Q3"})
        # The year's participants only once it is complete.
        self.assertEqual(self.get("/tables/excursion-participants?year=2026").status_code, 404)

    def test_a_period_without_a_snapshot_is_a_404(self):
        for path in (
            "/tables/members-group-age?quarter=2026-Q2",
            "/tables/excursions?year=2027",
            "/tables/klettertreff?year=2026&revision=2",
            "/tables/nonsense?year=2026",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.get(path).status_code, 404)
        self.assertEqual(self.ok("/tables/klettertreff?year=2026&revision=1")["revision"], 1)

    def test_errors_name_the_parameter_never_its_value(self):
        for path, parameter in (
            ("/tables/members-group-age?quarter=Q3-2026xyz", "quarter"),
            ("/tables/members-group-age", "quarter"),
            ("/tables/klettertreff?year=20x6xyz", "year"),
            ("/tables/klettertreff?year=2026&revision=newestxyz", "revision"),
            ("/feedback?limit=500xyz", "limit"),
            ("/feedback?limit=500", "limit"),
            ("/feedback?offset=-1xyz", "offset"),
        ):
            with self.subTest(path=path):
                r = self.get(path)
                self.assertEqual(r.status_code, 422, r.content)
                self.assertEqual(list(r.json()["errors"]), [parameter])
                self.assertNotIn("xyz", r.content.decode())

    def test_only_ascii_digits_and_nothing_after_them(self):
        # "²" and "٢" are digits to str.isdigit() and int(); a trailing
        # newline passes a "$" anchor.
        for path, parameter in (
            ("/tables/klettertreff?year=2026&revision=%C2%B2", "revision"),
            ("/tables/klettertreff?year=2026&revision=%D9%A2", "revision"),
            ("/feedback?limit=%C2%B2", "limit"),
            ("/feedback?offset=%C2%B2", "offset"),
            ("/tables/klettertreff?year=2026%0A", "year"),
            ("/tables/klettertreff?year=%D9%A2%D9%A0%D9%A2%D9%A6", "year"),
            ("/tables/members-group-age?quarter=2026-Q3%0A", "quarter"),
        ):
            with self.subTest(path=path):
                r = self.get(path)
                self.assertEqual(r.status_code, 422, r.content)
                self.assertEqual(list(r.json()["errors"]), [parameter])

    def test_at_most_nine_digits(self):
        # Longer ones overflow a database integer, or pass Python's limit
        # on the digits ``int`` converts.
        long = "9" * 5000
        for path, parameter in (
            ("/feedback?offset=9999999999999999999", "offset"),
            ("/feedback?offset=1000000000", "offset"),
            (f"/feedback?limit={long}", "limit"),
            (f"/feedback?offset={long}", "offset"),
            (f"/tables/klettertreff?year=2026&revision={long}", "revision"),
            ("/tables/klettertreff?year=2026&revision=9999999999999999999", "revision"),
        ):
            with self.subTest(path=path[:60]):
                r = self.get(path)
                self.assertEqual(r.status_code, 422, r.content[:200])
                self.assertEqual(list(r.json()["errors"]), [parameter])
        self.assertEqual(self.ok("/feedback?offset=999999999")["items"], [])
        self.assertEqual(
            self.get("/tables/klettertreff?year=2026&revision=999999999").status_code, 404
        )

    def test_latest_never_mixes_revisions(self):
        anonymised.revise_events("2026", "Korrektur", at(2026, 10, 16))
        anonymised.take_snapshots(at(2027, 1, 15))
        latest = self.ok("/tables/excursions?year=2026")
        self.assertEqual(latest["revision"], 2)
        self.assertEqual({s["revision"] for s in latest["snapshots"]}, {2})
        self.assertEqual(
            [s["period"] for s in latest["snapshots"]],
            ["2026-Q1", "2026-Q2", "2026-Q3", "2026-Q4", "2026"],
        )
        self.assertEqual(latest["reason"], "Korrektur")
        first = self.ok("/tables/excursions?year=2026&revision=1")
        self.assertEqual(
            [s["period"] for s in first["snapshots"]], ["2026-Q1", "2026-Q2", "2026-Q3"]
        )
        self.assertEqual({s["revision"] for s in first["snapshots"]}, {1})
        self.assertEqual(self.ok("/tables/excursion-participants?year=2026")["revision"], 2)

    def test_editing_data_afterwards_changes_no_answer(self):
        before = [self.ok(path) for path in self.routes()[:1] + self.routes()[2:]]
        KlettertreffAttendee.objects.create(member=self.counted[4], klettertreff=self.treff)
        self.counted[0].delete()
        self.internal.name = "Umbenannt"
        self.internal.save()
        after = [self.ok(path) for path in self.routes()[:1] + self.routes()[2:]]
        self.assertEqual(after, before)

    def test_no_person_field_id_or_name_in_any_answer(self):
        Feedback.objects.create(message="Hallo", submitted_by=self.counted[0])
        for path in self.routes():
            with self.subTest(path=path):
                r = self.get(path)
                self.assertEqual(r.status_code, 200, r.content)
                self.assertNotIn(CANARY, r.content.decode())
                self.assertFalse(PERSON_KEYS & keys(r.json()))
        groups = self.ok("/catalogue")["groups"]
        self.assertIn({"id": self.j1.pk, "name": "J1"}, groups)
        self.assertIn({"id": self.internal.pk, "name": f"Gruppe {self.internal.pk}"}, groups)

    def test_the_catalogue(self):
        data = self.ok("/catalogue")
        self.assertEqual(data["tables"], list(TABLES))
        self.assertTrue(data["feedback"])
        self.assertEqual([b["key"] for b in data["age_bands"]], anonymised.BANDS)
        self.assertEqual([g["key"] for g in data["genders"]], ["male", "female", "diverse"])
        self.assertIn(
            {"table": "klettertreff", "period": "2026-Q1", "revision": 1},
            [{k: s[k] for k in ("table", "period", "revision")} for s in data["snapshots"]],
        )
        self.assertNotIn("cells", str(data))


def keys(value):
    if isinstance(value, dict):
        return set(value) | set().union(*(keys(v) for v in value.values()))
    if isinstance(value, list):
        return set().union(*(keys(v) for v in value))
    return set()


class AnonymisedGuardsTestCase(AnonymisedApiTestCase):
    def test_each_table_needs_its_global_right(self):
        for right, readable in RIGHTS.items():
            user = grant_permissions(
                User.objects.create_user(right, password="secret", is_staff=True), right
            )
            for anonymised_token in (True, False):
                for name in TABLES:
                    with self.subTest(right=right, table=name, anonymised=anonymised_token):
                        r = self.get(f"/tables/{name}?{query(name)}", user, anonymised_token)
                        self.assertEqual(r.status_code, 200 if name in readable else 403)
                catalogue = self.ok("/catalogue", user, anonymised_token)
                self.assertEqual(catalogue["tables"], readable)
                self.assertEqual({s["table"] for s in catalogue["snapshots"]}, set(readable))
                self.assertFalse(catalogue["feedback"])
                self.assertEqual(self.get("/feedback", user, anonymised_token).status_code, 403)

    def test_without_any_right_nothing(self):
        for path in self.routes():
            for anonymised_token in (True, False):
                with self.subTest(path=path, anonymised=anonymised_token):
                    self.assertEqual(self.get(path, self.nobody, anonymised_token).status_code, 403)

    def test_feedback_alone_opens_the_catalogue(self):
        user = grant_permissions(
            User.objects.create_user("fb", password="secret", is_staff=True),
            "feedback.view_feedback",
        )
        catalogue = self.ok("/catalogue", user)
        self.assertEqual((catalogue["tables"], catalogue["feedback"]), ([], True))

    def test_an_ordinary_token_gets_the_same_answers(self):
        Feedback.objects.create(message="Mail an a@b.de")
        for path in self.routes():
            with self.subTest(path=path):
                self.assertEqual(self.ok(path), self.ok(path, anonymised=False))


class AnonymisedFeedbackTestCase(AnonymisedApiTestCase):
    def test_only_the_listed_fields(self):
        note = Feedback.objects.create(
            message="Die Seite lädt nicht.",
            submitted_by=self.counted[0],
            page_url="/members/1",
            user_agent="Firefox",
            resolved_at=timezone.now(),
            resolved_by=self.counted[1],
        )
        FeedbackResponse.objects.create(feedback=note, author=self.counted[1], message="Behoben.")
        Feedback.objects.create(message="Offen")
        data = self.ok("/feedback")
        self.assertEqual(data["count"], 2)
        self.assertEqual(
            data["items"][1],
            {
                "id": note.pk,
                "message": "Die Seite lädt nicht.",
                "date": timezone.localdate(note.created).isoformat(),
                "status": "resolved",
                "responses": [{"message": "Behoben.", "date": timezone.localdate().isoformat()}],
            },
        )
        self.assertEqual(data["items"][0]["status"], "open")
        page = self.ok("/feedback?limit=1&offset=1")
        self.assertEqual((page["count"], [n["id"] for n in page["items"]]), (2, [note.pk]))

    def test_masks_contacts_in_notes_and_responses(self):
        note = Feedback.objects.create(message="Schreib an anna.berg@example.org oder 0621 123 456")
        FeedbackResponse.objects.create(feedback=note, message="Ruf +49 (0)621/123-456 an")
        item = self.ok("/feedback")["items"][0]
        self.assertEqual(item["message"], "Schreib an [E-Mail] oder [Telefon]")
        self.assertEqual(item["responses"][0]["message"], "Ruf [Telefon] an")

    def test_masking(self):
        for text, masked in (
            ("a.b@example.org", "[E-Mail]"),
            ("Mail: x@y.de.", "Mail: [E-Mail]."),
            ("Tel. 06221 / 12 34 56", "Tel. [Telefon]"),
            ("+49 170 1234567", "[Telefon]"),
            # Dates with dots stay.
            ("Am 24.12.2026 um 10:30", "Am 24.12.2026 um 10:30"),
            ("12345 Stadt", "12345 Stadt"),
            # Accepted over-masking: other runs of six digits and more.
            ("Saison 2024 2025", "Saison [Telefon]"),
            ("Bestellung 1234567", "Bestellung [Telefon]"),
        ):
            with self.subTest(text=text):
                self.assertEqual(mask_contacts(text), masked)

    def test_resolved_notes_older_than_the_cut_off_are_left_out(self):
        old = timezone.now() - relativedelta(months=13)
        resolved = Feedback.objects.create(message="alt, erledigt", resolved_at=old)
        still_open = Feedback.objects.create(message="alt, offen")
        recent = Feedback.objects.create(message="neu, erledigt", resolved_at=timezone.now())
        Feedback.objects.filter(pk__in=[resolved.pk, still_open.pk]).update(created=old)
        ids = [n["id"] for n in self.ok("/feedback")["items"]]
        self.assertEqual(ids, [recent.pk, still_open.pk])
        with override_settings(API_ANONYMISED_FEEDBACK_MONTHS=24):
            self.assertEqual(self.ok("/feedback")["count"], 3)
