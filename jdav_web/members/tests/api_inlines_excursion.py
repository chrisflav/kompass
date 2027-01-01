"""End-to-end tests for the excursion / note-list inline REST endpoints.

These cover the participant (``NewMemberOnList``) inline shared by ``Freizeit``
and ``MemberNoteList`` plus the ``LJPProposal`` / ``Intervention`` inlines,
exercising the real OAuth2 bearer auth path and the parent-scoped permission
gates (authorized write, unauthorized 403, validation 422).
"""

import datetime
from functools import partial

from contrib.permissions import scope_queryset
from contrib.testing import ApiTestMixin
from contrib.testing import grant_permissions
from contrib.testing import make_member_user
from django.conf import settings
from django.contrib.auth.models import User
from django.db import connection
from django.http import Http404
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from members.api.inlines_excursion import _authorize_participant_parent
from members.api.inlines_excursion import _validate_ljp_combination
from members.api.router import MEMBER_REF_LIMIT
from members.models import DIVERSE
from members.models import Freizeit
from members.models import GEMEINSCHAFTS_TOUR
from members.models import Group
from members.models import Intervention
from members.models import LJPProposal
from members.models import Member
from members.models import MemberNoteList
from members.models import NewMemberOnList
from members.models import PermissionMember


def group_of(*members):
    """A group of ``members``, for an access list: they name groups only (the
    lists naming single members were dropped, decision D4)."""
    group = Group.objects.create(name="Benannt {}".format(Group.objects.count()))
    for member in members:
        member.group.add(group)
    return group


grant = partial(grant_permissions, app_label="members")


class ExcursionInlineApiTestCase(ApiTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.leader_user, cls.leader = make_member_user("leader")
        cls.other_user, cls.other = make_member_user("other")
        cls.participant = Member.objects.create(
            prename="Pat",
            lastname="Participant",
            birth_date=timezone.now().date(),
            email=settings.TEST_MAIL,
            gender=DIVERSE,
        )
        cls.excursion = Freizeit.objects.create(
            name="Zugspitze",
            tour_type=GEMEINSCHAFTS_TOUR,
            kilometers_traveled=10,
            difficulty=1,
        )
        # The leader leads the excursion (is_leader -> change_obj_freizeit).
        cls.excursion.jugendleiter.add(cls.leader)
        cls.notelist = MemberNoteList.objects.create(title="Notes")

    # --- excursion participants -------------------------------------------

    def test_add_excursion_participant_authorized(self):
        r = self.client.post(
            "/api/members/excursions/{}/participants".format(self.excursion.pk),
            data={"member_id": self.participant.pk, "comments": "brings tent"},
            content_type="application/json",
            **self.auth(self.leader_user),
        )
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["member"]["id"], self.participant.pk)
        self.assertTrue(
            NewMemberOnList.objects.filter(
                member=self.participant, object_id=self.excursion.pk
            ).exists()
        )

    def test_add_excursion_participant_forbidden(self):
        r = self.client.post(
            "/api/members/excursions/{}/participants".format(self.excursion.pk),
            data={"member_id": self.participant.pk},
            content_type="application/json",
            **self.auth(self.other_user),
        )
        self.assertEqual(r.status_code, 403)
        self.assertFalse(NewMemberOnList.objects.filter(object_id=self.excursion.pk).exists())

    def test_adding_members_already_on_the_list_lists_them_once(self):
        self.excursion.add_members([self.participant])
        self.excursion.add_members(
            Member.objects.filter(pk__in=[self.participant.pk, self.other.pk])
        )
        entries = NewMemberOnList.objects.filter(object_id=self.excursion.pk)
        self.assertEqual(
            sorted(entries.values_list("member_id", flat=True)),
            sorted([self.participant.pk, self.other.pk]),
        )

    def test_list_excursion_participants_authorized(self):
        self.excursion.add_members([self.participant])
        r = self.client.get(
            "/api/members/excursions/{}/participants".format(self.excursion.pk),
            **self.auth(self.leader_user),
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual({p["member"]["id"] for p in r.json()}, {self.participant.pk})

    def test_a_participant_row_carries_the_age_on_the_excursion(self):
        # The age is taken on the first day, not today: the participant turns
        # 14 a few days into the trip and is far older by now.
        self.excursion.date = timezone.make_aware(datetime.datetime(2020, 8, 10, 9, 0))
        self.excursion.save()
        self.participant.birth_date = datetime.date(2006, 8, 12)
        self.participant.save()
        undated = Member.objects.create(
            prename="Una", lastname="Dated", email=settings.TEST_MAIL, gender=DIVERSE
        )
        self.excursion.add_members([self.participant, undated])
        PermissionMember.objects.create(member=self.leader).view_groups.add(
            group_of(self.participant, undated)
        )
        r = self.client.get(
            "/api/members/excursions/{}/participants".format(self.excursion.pk),
            **self.auth(self.leader_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        ages = {row["member"]["id"]: row["age_at_excursion"] for row in r.json()}
        self.assertEqual(ages, {self.participant.pk: 13, undated.pk: None})

    def test_a_participant_the_viewer_may_not_open_is_named_only(self):
        # Leading the excursion shows who takes part, as the admin inline's
        # member select did, but not the participant's contact data, comments
        # or birth date: those are behind the member's own record.
        self.participant.phone_number = "+49 123 456"
        self.participant.comments = "private note"
        self.participant.save()
        self.excursion.add_members([self.participant])
        r = self.client.get(
            "/api/members/excursions/{}/participants".format(self.excursion.pk),
            **self.auth(self.leader_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        (row,) = r.json()
        self.assertFalse(row["may_view_member"])
        self.assertEqual(row["member"], {"id": self.participant.pk, "name": self.participant.name})
        self.assertIsNone(row["birth_date"])
        self.assertIsNone(row["age"])
        self.assertIsNone(row["age_at_excursion"])

    def test_a_participant_the_viewer_may_open_carries_their_birth_date_and_age(self):
        self.participant.birth_date = datetime.date(2006, 8, 12)
        self.participant.save()
        self.excursion.date = timezone.make_aware(datetime.datetime(2020, 8, 10, 9, 0))
        self.excursion.save()
        self.excursion.add_members([self.participant])
        PermissionMember.objects.create(member=self.leader).view_groups.add(
            group_of(self.participant)
        )
        r = self.client.get(
            "/api/members/excursions/{}/participants".format(self.excursion.pk),
            **self.auth(self.leader_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        (row,) = r.json()
        self.assertTrue(row["may_view_member"])
        self.assertEqual(row["member"], {"id": self.participant.pk, "name": self.participant.name})
        self.assertEqual(row["birth_date"], "2006-08-12")
        self.assertEqual(row["age"], self.participant.age())
        self.assertEqual(row["age_at_excursion"], 13)

    def test_a_participant_row_says_whether_the_viewer_may_open_the_member(self):
        # Leading the excursion shows its list, but a participant's record is
        # gated on the member ACL: only an explicit grant opens it.
        self.excursion.add_members([self.participant, self.other, self.leader])
        PermissionMember.objects.create(member=self.leader).view_groups.add(group_of(self.other))
        r = self.client.get(
            "/api/members/excursions/{}/participants".format(self.excursion.pk),
            **self.auth(self.leader_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        may_view = {row["member"]["id"]: row["may_view_member"] for row in r.json()}
        self.assertEqual(
            may_view, {self.participant.pk: False, self.other.pk: True, self.leader.pk: True}
        )

    def test_a_participant_whose_record_does_not_resolve_is_not_linked(self):
        # The member detail route serves confirmed members only; an unconfirmed
        # one would answer a link with a 404, grant or not.
        self.participant.confirmed = False
        self.participant.save()
        self.excursion.add_members([self.participant])
        PermissionMember.objects.create(member=self.leader).view_groups.add(
            group_of(self.participant)
        )
        r = self.client.get(
            "/api/members/excursions/{}/participants".format(self.excursion.pk),
            **self.auth(grant(self.leader_user, "view_global_member")),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(r.json()[0]["may_view_member"])

    def test_the_global_view_permission_opens_every_participant(self):
        self.excursion.add_members([self.participant, self.other])
        viewer = grant(self.leader_user, "view_global_member")
        r = self.client.get(
            "/api/members/excursions/{}/participants".format(self.excursion.pk),
            **self.auth(viewer),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(all(row["may_view_member"] for row in r.json()))

    def test_a_viewer_without_a_member_opens_no_participant(self):
        self.excursion.add_members([self.participant])
        reader = User.objects.create_user(username="reader", password="secret", is_staff=True)
        reader = grant(reader, "view_global_freizeit")
        r = self.client.get(
            "/api/members/excursions/{}/participants".format(self.excursion.pk),
            **self.auth(reader),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(r.json()[0]["may_view_member"])

    def test_listing_participants_costs_the_same_whatever_their_number(self):
        headers = self.auth(self.leader_user)
        url = "/api/members/excursions/{}/participants".format(self.excursion.pk)
        self.excursion.add_members([self.participant])
        self.client.get(url, **headers)  # warm the content-type and auth caches
        with CaptureQueriesContext(connection) as one:
            self.client.get(url, **headers)
        self.excursion.add_members([self.other, self.leader])
        with CaptureQueriesContext(connection) as three:
            r = self.client.get(url, **headers)
        self.assertEqual(len(r.json()), 3)
        self.assertEqual(len(three), len(one))

    def test_update_participant_comment_authorized(self):
        self.excursion.add_members([self.participant])
        row = NewMemberOnList.objects.get(object_id=self.excursion.pk)
        r = self.client.patch(
            "/api/members/participants/{}".format(row.pk),
            data={"comments": "updated"},
            content_type="application/json",
            **self.auth(self.leader_user),
        )
        self.assertEqual(r.status_code, 200)
        row.refresh_from_db()
        self.assertEqual(row.comments, "updated")

    def test_delete_participant_forbidden(self):
        self.excursion.add_members([self.participant])
        row = NewMemberOnList.objects.get(object_id=self.excursion.pk)
        r = self.client.delete(
            "/api/members/participants/{}".format(row.pk),
            **self.auth(self.other_user),
        )
        self.assertEqual(r.status_code, 403)
        self.assertTrue(NewMemberOnList.objects.filter(pk=row.pk).exists())

    def test_delete_participant_authorized(self):
        self.excursion.add_members([self.participant])
        row = NewMemberOnList.objects.get(object_id=self.excursion.pk)
        r = self.client.delete(
            "/api/members/participants/{}".format(row.pk),
            **self.auth(self.leader_user),
        )
        self.assertEqual(r.status_code, 204)
        self.assertFalse(NewMemberOnList.objects.filter(pk=row.pk).exists())

    # --- note-list participants -------------------------------------------

    def test_add_notelist_participant_requires_permission(self):
        # Without members.change_membernotelist the leader may not edit it.
        r = self.client.post(
            "/api/members/note-lists/{}/participants".format(self.notelist.pk),
            data={"member_id": self.participant.pk},
            content_type="application/json",
            **self.auth(self.leader_user),
        )
        self.assertEqual(r.status_code, 403)

        granted = grant(self.leader_user, "change_membernotelist")
        r = self.client.post(
            "/api/members/note-lists/{}/participants".format(self.notelist.pk),
            data={"member_id": self.participant.pk},
            content_type="application/json",
            **self.auth(granted),
        )
        self.assertEqual(r.status_code, 201, r.content)
        self.assertTrue(
            NewMemberOnList.objects.filter(
                member=self.participant, object_id=self.notelist.pk
            ).exists()
        )

    # --- participant scope -------------------------------------------------
    # The admin's participant inline offered every confirmed member
    # (``Member.objects``), not only those the editor may list, so any
    # confirmed member may be added by whoever may change the list.

    def add_participant(self, user, member, path="excursions", parent=None):
        parent = parent or self.excursion
        return self.client.post(
            "/api/members/{}/{}/participants".format(path, parent.pk),
            data={"member_id": member.pk},
            content_type="application/json",
            **self.auth(user),
        )

    def assertAdded(self, r, member, parent=None):
        parent = parent or self.excursion
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["member"], {"id": member.pk, "name": member.name})
        self.assertTrue(NewMemberOnList.objects.filter(member=member, object_id=parent.pk).exists())

    def assertOutOfScope(self, user, member):
        self.assertFalse(scope_queryset(user, Member.objects.filter(pk=member.pk)).exists())

    def test_an_excursion_leader_may_add_a_member_out_of_scope(self):
        self.assertOutOfScope(self.leader_user, self.participant)
        r = self.add_participant(self.leader_user, self.participant)
        self.assertAdded(r, self.participant)

    def test_a_global_excursion_editor_may_add_a_member_out_of_scope(self):
        editor = grant(self.other_user, "change_global_freizeit")
        self.assertOutOfScope(editor, self.participant)
        self.assertAdded(self.add_participant(editor, self.participant), self.participant)

    def test_an_editor_without_a_member_may_add_any(self):
        account = User.objects.create_user(username="account", password="secret", is_staff=True)
        editor = grant(account, "change_global_freizeit")
        self.assertOutOfScope(editor, self.participant)
        self.assertAdded(self.add_participant(editor, self.participant), self.participant)

    def test_a_note_list_editor_may_add_a_member_out_of_scope(self):
        editor = grant(self.leader_user, "change_membernotelist")
        self.assertOutOfScope(editor, self.participant)
        r = self.add_participant(editor, self.participant, "note-lists", self.notelist)
        self.assertAdded(r, self.participant, self.notelist)

    def test_adding_still_needs_the_change_permission(self):
        r = self.add_participant(self.other_user, self.participant)
        self.assertEqual(r.status_code, 403)
        self.assertFalse(NewMemberOnList.objects.exists())

    def test_adding_an_unknown_member_is_not_found(self):
        missing = Member(pk=Member.all_objects.order_by("-pk").first().pk + 1)
        editor = grant(self.leader_user, "change_membernotelist")
        self.assertEqual(self.add_participant(editor, missing).status_code, 404)
        r = self.add_participant(editor, missing, "note-lists", self.notelist)
        self.assertEqual(r.status_code, 404)

    def test_adding_an_unconfirmed_member_is_not_found(self):
        self.participant.confirmed = False
        self.participant.save()
        editor = grant(self.leader_user, "change_membernotelist")
        self.assertEqual(self.add_participant(editor, self.participant).status_code, 404)
        r = self.add_participant(editor, self.participant, "note-lists", self.notelist)
        self.assertEqual(r.status_code, 404)
        self.assertFalse(NewMemberOnList.objects.exists())

    # --- member search for the participant pickers ---------------------------

    def refs(self, user, **params):
        return self.client.get("/api/members/refs", params, **self.auth(user))

    def test_refs_of_an_excursion_name_any_confirmed_member(self):
        self.assertOutOfScope(self.leader_user, self.participant)
        r = self.refs(self.leader_user, excursion_id=self.excursion.pk, q="pat")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json(), [{"id": self.participant.pk, "name": "Pat Participant"}])

    def test_refs_of_an_excursion_need_its_change_permission(self):
        r = self.refs(self.other_user, excursion_id=self.excursion.pk)
        self.assertEqual(r.status_code, 403)

    def test_refs_of_an_unknown_excursion_are_not_found(self):
        missing = Freizeit.objects.order_by("-pk").first().pk + 1
        self.assertEqual(self.refs(self.leader_user, excursion_id=missing).status_code, 404)

    def test_refs_of_a_note_list_need_its_change_permission(self):
        self.assertEqual(self.refs(self.leader_user, notelist_id=self.notelist.pk).status_code, 403)
        editor = grant(self.leader_user, "change_membernotelist")
        r = self.refs(editor, notelist_id=self.notelist.pk, q="participant")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual([m["id"] for m in r.json()], [self.participant.pk])

    def test_refs_for_a_new_excursion_need_the_create_permission(self):
        self.assertEqual(self.refs(self.leader_user).status_code, 403)
        r = self.refs(grant(self.leader_user, "add_global_freizeit"), q="Pat")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual([m["id"] for m in r.json()], [self.participant.pk])

    def test_refs_match_every_word_in_either_name(self):
        r = self.refs(self.leader_user, excursion_id=self.excursion.pk, q="test LEA")
        self.assertEqual([m["id"] for m in r.json()], [self.leader.pk])
        r = self.refs(self.leader_user, excursion_id=self.excursion.pk, q="pat leader")
        self.assertEqual(r.json(), [])

    def test_refs_leave_out_unconfirmed_members(self):
        self.participant.confirmed = False
        self.participant.save()
        r = self.refs(self.leader_user, excursion_id=self.excursion.pk, q="pat")
        self.assertEqual(r.json(), [])

    def test_refs_are_ordered_by_name_and_capped(self):
        for i in range(MEMBER_REF_LIMIT + 1):
            Member.objects.create(
                prename="Zora{:02d}".format(i),
                lastname="Zett",
                birth_date=timezone.now().date(),
                email=settings.TEST_MAIL,
                gender=DIVERSE,
            )
        r = self.refs(self.leader_user, excursion_id=self.excursion.pk, q="zett")
        names = [m["name"] for m in r.json()]
        self.assertEqual(len(names), MEMBER_REF_LIMIT)
        self.assertEqual(names, sorted(names))
        self.assertEqual(names[0], "Zora00 Zett")
        # Without a search the first members by name.
        r = self.refs(self.leader_user, excursion_id=self.excursion.pk)
        self.assertEqual(len(r.json()), MEMBER_REF_LIMIT)
        self.assertEqual(r.json()[0]["name"], "Leader Test")

    def test_refs_cost_the_same_queries_for_one_or_many_results(self):
        self.refs(self.leader_user, excursion_id=self.excursion.pk)  # warm caches
        with CaptureQueriesContext(connection) as one:
            self.refs(self.leader_user, excursion_id=self.excursion.pk, q="pat")
        for i in range(MEMBER_REF_LIMIT):
            Member.objects.create(
                prename="Pat{:02d}".format(i),
                lastname="Many",
                birth_date=timezone.now().date(),
                email=settings.TEST_MAIL,
                gender=DIVERSE,
            )
        with CaptureQueriesContext(connection) as many:
            r = self.refs(self.leader_user, excursion_id=self.excursion.pk, q="pat")
        self.assertEqual(len(r.json()), MEMBER_REF_LIMIT)
        self.assertEqual(len(many), len(one))

    def test_refs_filter_on_the_first_words_only(self):
        q = "pat " + " ".join("x{}".format(i) for i in range(20))
        r = self.refs(self.leader_user, excursion_id=self.excursion.pk, q=q)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), [])
        r = self.refs(self.leader_user, excursion_id=self.excursion.pk, q="pat " + "y" * 500)
        self.assertEqual(r.status_code, 200)

    # --- LJP proposal + interventions -------------------------------------

    def test_create_ljp_proposal_authorized(self):
        r = self.client.post(
            "/api/members/excursions/{}/ljp-proposal".format(self.excursion.pk),
            data={
                "title": "Climbing course",
                "category": LJPProposal.LJP_EDUCATIONAL,
                "goal": LJPProposal.LJP_PARTICIPATION,
            },
            content_type="application/json",
            **self.auth(self.leader_user),
        )
        self.assertEqual(r.status_code, 201, r.content)
        proposal = LJPProposal.objects.get(excursion=self.excursion)
        self.assertEqual(proposal.title, "Climbing course")

    def test_create_ljp_proposal_with_methods_and_goals(self):
        r = self.client.post(
            "/api/members/excursions/{}/ljp-proposal".format(self.excursion.pk),
            data={
                "category": LJPProposal.LJP_EDUCATIONAL,
                "goal": LJPProposal.LJP_PARTICIPATION,
                "methods": "Vormachen und Ueben",
                "pedagogical_goals": "Verantwortung uebernehmen",
                "alpine_goals": "Sicher sichern",
            },
            content_type="application/json",
            **self.auth(self.leader_user),
        )
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["methods"], "Vormachen und Ueben")
        proposal = LJPProposal.objects.get(excursion=self.excursion)
        self.assertEqual(proposal.methods, "Vormachen und Ueben")
        self.assertEqual(proposal.pedagogical_goals, "Verantwortung uebernehmen")
        self.assertEqual(proposal.alpine_goals, "Sicher sichern")

    def test_create_ljp_proposal_falls_back_to_model_defaults(self):
        # Supplying neither leaves the model defaults in place — Qualification
        # with Educational programme — which the combination rule rejects. The
        # defaults are therefore not a usable pair, and that is worth knowing.
        r = self.client.post(
            "/api/members/excursions/{}/ljp-proposal".format(self.excursion.pk),
            data={"title": "Unvollstaendig"},
            content_type="application/json",
            **self.auth(self.leader_user),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("__all__", r.json()["errors"])

    def test_create_ljp_proposal_forbidden(self):
        r = self.client.post(
            "/api/members/excursions/{}/ljp-proposal".format(self.excursion.pk),
            data={
                "category": LJPProposal.LJP_EDUCATIONAL,
                "goal": LJPProposal.LJP_PARTICIPATION,
            },
            content_type="application/json",
            **self.auth(self.other_user),
        )
        self.assertEqual(r.status_code, 403)
        self.assertFalse(LJPProposal.objects.filter(excursion=self.excursion).exists())

    def test_create_ljp_proposal_invalid_combination_422(self):
        # goal=Qualification is only valid with category=Staff training.
        r = self.client.post(
            "/api/members/excursions/{}/ljp-proposal".format(self.excursion.pk),
            data={
                "category": LJPProposal.LJP_EDUCATIONAL,
                "goal": LJPProposal.LJP_QUALIFICATION,
            },
            content_type="application/json",
            **self.auth(self.leader_user),
        )
        self.assertEqual(r.status_code, 422)
        self.assertFalse(LJPProposal.objects.filter(excursion=self.excursion).exists())

    def test_add_intervention_authorized(self):
        proposal = LJPProposal.objects.create(
            excursion=self.excursion,
            category=LJPProposal.LJP_EDUCATIONAL,
            goal=LJPProposal.LJP_PARTICIPATION,
        )
        r = self.client.post(
            "/api/members/ljp-proposals/{}/interventions".format(proposal.pk),
            data={
                "date_start": "2026-07-12T10:00:00",
                "duration": "1.5",
                "activity": "Knots",
            },
            content_type="application/json",
            **self.auth(self.leader_user),
        )
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(proposal.intervention_set.count(), 1)

    def test_add_intervention_without_duration(self):
        proposal = LJPProposal.objects.create(
            excursion=self.excursion,
            category=LJPProposal.LJP_EDUCATIONAL,
            goal=LJPProposal.LJP_PARTICIPATION,
        )
        r = self.client.post(
            "/api/members/ljp-proposals/{}/interventions".format(proposal.pk),
            data={"date_start": "2026-07-12T10:00:00", "activity": "Pause"},
            content_type="application/json",
            **self.auth(self.leader_user),
        )
        self.assertEqual(r.status_code, 201, r.content)
        self.assertIsNone(r.json()["duration"])
        self.assertIsNone(proposal.intervention_set.get().duration)

    def test_add_intervention_forbidden(self):
        proposal = LJPProposal.objects.create(
            excursion=self.excursion,
            category=LJPProposal.LJP_EDUCATIONAL,
            goal=LJPProposal.LJP_PARTICIPATION,
        )
        r = self.client.post(
            "/api/members/ljp-proposals/{}/interventions".format(proposal.pk),
            data={
                "date_start": "2026-07-12T10:00:00",
                "duration": "1.5",
                "activity": "Knots",
            },
            content_type="application/json",
            **self.auth(self.other_user),
        )
        self.assertEqual(r.status_code, 403)
        self.assertEqual(proposal.intervention_set.count(), 0)

    # --- the rest of the LJP inline cycle ---------------------------------

    def _proposal(self):
        return LJPProposal.objects.create(
            excursion=self.excursion,
            title="Climbing course",
            category=LJPProposal.LJP_EDUCATIONAL,
            goal=LJPProposal.LJP_PARTICIPATION,
        )

    def _intervention(self, proposal):
        return Intervention.objects.create(
            ljp_proposal=proposal,
            date_start=timezone.now(),
            duration=2,
            activity="Knotenkunde",
        )

    def test_retrieve_ljp_proposal(self):
        proposal = self._proposal()
        r = self.client.get(
            "/api/members/excursions/{}/ljp-proposal".format(self.excursion.pk),
            **self.auth(self.leader_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["id"], proposal.pk)

    def test_retrieve_ljp_proposal_404_when_there_is_none(self):
        r = self.client.get(
            "/api/members/excursions/{}/ljp-proposal".format(self.excursion.pk),
            **self.auth(self.leader_user),
        )
        self.assertEqual(r.status_code, 404, r.content)

    def test_retrieve_ljp_proposal_forbidden(self):
        self._proposal()
        r = self.client.get(
            "/api/members/excursions/{}/ljp-proposal".format(self.excursion.pk),
            **self.auth(self.other_user),
        )
        self.assertEqual(r.status_code, 403)

    def test_update_ljp_proposal(self):
        proposal = self._proposal()
        r = self.client.patch(
            "/api/members/ljp-proposals/{}".format(proposal.pk),
            data={"title": "Kletterkurs", "goal_strategy": "Schrittweise"},
            content_type="application/json",
            **self.auth(self.leader_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        proposal.refresh_from_db()
        self.assertEqual(proposal.title, "Kletterkurs")
        self.assertEqual(proposal.goal_strategy, "Schrittweise")

    def test_retrieve_ljp_proposal_includes_methods_and_goals(self):
        proposal = self._proposal()
        proposal.methods = "Kleingruppen"
        proposal.pedagogical_goals = "Teamarbeit"
        proposal.alpine_goals = "Tourenplanung"
        proposal.save()
        r = self.client.get(
            "/api/members/excursions/{}/ljp-proposal".format(self.excursion.pk),
            **self.auth(self.leader_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertEqual(body["methods"], "Kleingruppen")
        self.assertEqual(body["pedagogical_goals"], "Teamarbeit")
        self.assertEqual(body["alpine_goals"], "Tourenplanung")

    def test_update_ljp_proposal_methods_and_goals(self):
        proposal = self._proposal()
        proposal.alpine_goals = "Abseilen"
        proposal.save()
        r = self.client.patch(
            "/api/members/ljp-proposals/{}".format(proposal.pk),
            data={"methods": "Spiele", "pedagogical_goals": "Mitbestimmung"},
            content_type="application/json",
            **self.auth(self.leader_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        proposal.refresh_from_db()
        self.assertEqual(proposal.methods, "Spiele")
        self.assertEqual(proposal.pedagogical_goals, "Mitbestimmung")
        # A field the patch leaves out stays as it was.
        self.assertEqual(proposal.alpine_goals, "Abseilen")

    def test_update_ljp_proposal_methods_and_goals_forbidden(self):
        proposal = self._proposal()
        r = self.client.patch(
            "/api/members/ljp-proposals/{}".format(proposal.pk),
            data={"methods": "Fremd", "pedagogical_goals": "Fremd", "alpine_goals": "Fremd"},
            content_type="application/json",
            **self.auth(self.other_user),
        )
        self.assertEqual(r.status_code, 403)
        proposal.refresh_from_db()
        self.assertEqual(proposal.methods, "")
        self.assertEqual(proposal.pedagogical_goals, "")
        self.assertEqual(proposal.alpine_goals, "")

    def test_update_ljp_proposal_rejects_an_invalid_combination(self):
        # The same rule the create path enforces: Qualification only pairs with
        # Staff training, and editing must not be a way around it.
        proposal = self._proposal()
        r = self.client.patch(
            "/api/members/ljp-proposals/{}".format(proposal.pk),
            data={"goal": LJPProposal.LJP_QUALIFICATION},
            content_type="application/json",
            **self.auth(self.leader_user),
        )
        self.assertEqual(r.status_code, 422, r.content)
        proposal.refresh_from_db()
        self.assertEqual(proposal.goal, LJPProposal.LJP_PARTICIPATION)

    def test_update_ljp_proposal_forbidden(self):
        proposal = self._proposal()
        r = self.client.patch(
            "/api/members/ljp-proposals/{}".format(proposal.pk),
            data={"title": "Fremd"},
            content_type="application/json",
            **self.auth(self.other_user),
        )
        self.assertEqual(r.status_code, 403)
        proposal.refresh_from_db()
        self.assertEqual(proposal.title, "Climbing course")

    def test_delete_ljp_proposal(self):
        proposal = self._proposal()
        r = self.client.delete(
            "/api/members/ljp-proposals/{}".format(proposal.pk), **self.auth(self.leader_user)
        )
        self.assertEqual(r.status_code, 204, r.content)
        self.assertFalse(LJPProposal.objects.filter(pk=proposal.pk).exists())

    def test_delete_ljp_proposal_forbidden(self):
        proposal = self._proposal()
        r = self.client.delete(
            "/api/members/ljp-proposals/{}".format(proposal.pk), **self.auth(self.other_user)
        )
        self.assertEqual(r.status_code, 403)
        self.assertTrue(LJPProposal.objects.filter(pk=proposal.pk).exists())

    def test_list_and_update_interventions(self):
        proposal = self._proposal()
        intervention = self._intervention(proposal)
        listed = self.client.get(
            "/api/members/ljp-proposals/{}/interventions".format(proposal.pk),
            **self.auth(self.leader_user),
        )
        self.assertEqual(listed.status_code, 200, listed.content)
        self.assertIn(intervention.pk, {row["id"] for row in listed.json()})

        r = self.client.patch(
            "/api/members/interventions/{}".format(intervention.pk),
            data={"activity": "Standplatzbau", "duration": 3},
            content_type="application/json",
            **self.auth(self.leader_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        intervention.refresh_from_db()
        self.assertEqual(intervention.activity, "Standplatzbau")

    def test_delete_intervention(self):
        proposal = self._proposal()
        intervention = self._intervention(proposal)
        r = self.client.delete(
            "/api/members/interventions/{}".format(intervention.pk),
            **self.auth(self.leader_user),
        )
        self.assertEqual(r.status_code, 204, r.content)
        self.assertFalse(Intervention.objects.filter(pk=intervention.pk).exists())

    def test_intervention_routes_forbidden(self):
        proposal = self._proposal()
        intervention = self._intervention(proposal)
        self.assertEqual(
            self.client.patch(
                "/api/members/interventions/{}".format(intervention.pk),
                data={"activity": "Fremd"},
                content_type="application/json",
                **self.auth(self.other_user),
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.delete(
                "/api/members/interventions/{}".format(intervention.pk),
                **self.auth(self.other_user),
            ).status_code,
            403,
        )
        self.assertTrue(Intervention.objects.filter(pk=intervention.pk).exists())

    def test_list_notelist_participants(self):
        # A note list is not an excursion: it has no leader to inherit from, so
        # the plain `view_membernotelist` permission is what opens it.
        self.notelist.add_members(Member.objects.filter(pk=self.participant.pk))
        reader = grant(self.leader_user, "view_membernotelist")
        r = self.client.get(
            "/api/members/note-lists/{}/participants".format(self.notelist.pk),
            **self.auth(reader),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual({row["member"]["id"] for row in r.json()}, {self.participant.pk})
        # The note list permission does not open the participant's record.
        (row,) = r.json()
        self.assertEqual(row["member"], {"id": self.participant.pk, "name": self.participant.name})
        self.assertIsNone(row["birth_date"])
        self.assertIsNone(row["age"])

    def test_notelist_participants_the_viewer_may_open_carry_their_age(self):
        self.notelist.add_members(Member.objects.filter(pk=self.participant.pk))
        reader = grant(self.leader_user, "view_membernotelist", "view_global_member")
        r = self.client.get(
            "/api/members/note-lists/{}/participants".format(self.notelist.pk),
            **self.auth(reader),
        )
        self.assertEqual(r.status_code, 200, r.content)
        (row,) = r.json()
        self.assertEqual(row["birth_date"], self.participant.birth_date.isoformat())
        self.assertEqual(row["age"], self.participant.age())
        # A note list has no excursion date to take an age on.
        self.assertIsNone(row["age_at_excursion"])

    def test_a_note_list_names_its_members_only(self):
        # The note list detail embeds its members; the global note list
        # permission does not open their records, so only names are shipped.
        self.notelist.add_members(Member.objects.filter(pk=self.participant.pk))
        reader = grant(self.leader_user, "view_membernotelist")
        r = self.client.get(
            "/api/members/note-lists/{}".format(self.notelist.pk), **self.auth(reader)
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(
            r.json()["members"], [{"id": self.participant.pk, "name": self.participant.name}]
        )

    def test_a_note_list_is_refused_without_the_view_permission(self):
        self.notelist.add_members(Member.objects.filter(pk=self.participant.pk))
        r = self.client.get(
            "/api/members/note-lists/{}".format(self.notelist.pk), **self.auth(self.leader_user)
        )
        self.assertEqual(r.status_code, 403, r.content)

    def test_an_excursion_names_its_youth_leaders_only(self):
        # Viewing the excursion does not open the youth leaders' records.
        r = self.client.get(
            "/api/members/excursions/{}".format(self.excursion.pk), **self.auth(self.other_user)
        )
        self.assertEqual(r.status_code, 403, r.content)
        r = self.client.get(
            "/api/members/excursions/{}".format(self.excursion.pk), **self.auth(self.leader_user)
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(
            r.json()["jugendleiter"], [{"id": self.leader.pk, "name": self.leader.name}]
        )

    def test_an_orphaned_proposal_falls_back_to_the_global_permission(self):
        # `excursion` is SET_NULL, so a proposal can outlive its excursion. With
        # no excursion to inherit from, the global permission is what governs it.
        proposal = self._proposal()
        proposal.excursion = None
        proposal.save()

        refused = self.client.patch(
            "/api/members/ljp-proposals/{}".format(proposal.pk),
            data={"title": "Verwaist"},
            content_type="application/json",
            **self.auth(self.leader_user),
        )
        self.assertEqual(refused.status_code, 403, refused.content)

        editor = grant(self.leader_user, "change_global_freizeit")
        allowed = self.client.patch(
            "/api/members/ljp-proposals/{}".format(proposal.pk),
            data={"title": "Verwaist"},
            content_type="application/json",
            **self.auth(editor),
        )
        self.assertEqual(allowed.status_code, 200, allowed.content)
        proposal.refresh_from_db()
        self.assertEqual(proposal.title, "Verwaist")

    def test_a_goal_that_is_not_qualification_needs_the_educational_category(self):
        # The other arm of the same rule the create path already checks.
        proposal = self._proposal()
        r = self.client.patch(
            "/api/members/ljp-proposals/{}".format(proposal.pk),
            data={"category": LJPProposal.LJP_STAFF_TRAINING},
            content_type="application/json",
            **self.auth(self.leader_user),
        )
        self.assertEqual(r.status_code, 422, r.content)
        proposal.refresh_from_db()
        self.assertEqual(proposal.category, LJPProposal.LJP_EDUCATIONAL)


class LjpValidationHelpersTest(TestCase):
    """The two helpers whose defensive arms no route can reach.

    ``goal`` and ``category`` both carry non-null model defaults, so a proposal
    always has both by the time a route validates it; and only a ``Freizeit`` or
    a ``MemberNoteList`` is ever passed as a participant list. Both helpers still
    accept the other case, and these pin what they do with it.
    """

    def test_a_missing_goal_or_category_has_no_combination_to_check(self):
        self.assertIsNone(_validate_ljp_combination(None, None))
        self.assertIsNone(_validate_ljp_combination(LJPProposal.LJP_QUALIFICATION, None))
        self.assertIsNone(_validate_ljp_combination(None, LJPProposal.LJP_EDUCATIONAL))

    def test_an_unknown_participant_list_is_a_404(self):
        with self.assertRaises(Http404):
            _authorize_participant_parent(None, object(), write=False)
