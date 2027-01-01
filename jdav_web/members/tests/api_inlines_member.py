"""End-to-end tests for the member-inline REST endpoints.

Exercises the real OAuth2 bearer auth path and the object-level permission
model for the ``EmergencyContact`` / ``MemberDocument`` / ``PermissionMember``
inlines nested under a member (authorized 200/201, unauthorized 403, and a
validation 422).
"""

import uuid

from contrib.testing import ApiTestMixin
from contrib.testing import html_upload
from contrib.testing import image_bytes
from contrib.testing import make_member_user
from contrib.testing import PDF_BYTES
from contrib.testing import pdf_upload
from contrib.testing import png_upload
from contrib.testing import svg_upload
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from members.models import DIVERSE
from members.models import EmergencyContact
from members.models import Group
from members.models import Member
from members.models import MemberDocument
from members.models import MemberTraining
from members.models import PermissionMember
from members.models import TrainingCategory

from .api import grant


class MemberInlineApiTestCase(ApiTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        # A member may view/change themselves (is_oneself), so the owner is
        # authorized on their own nested rows but not on another member's.
        cls.owner_user, cls.owner = make_member_user("owner")
        cls.other_user, cls.other = make_member_user("other")
        cls.group = Group.objects.create(name="Gemsen")
        cls.other.group.add(cls.group)
        cls.second = Group.objects.create(name="Steinböcke")

    # --- emergency contacts ----------------------------------------------

    def test_create_and_list_emergency_contact_self(self):
        r = self.client.post(
            "/api/members/{}/emergency-contacts".format(self.owner.pk),
            data={"prename": "Mom", "lastname": "Owner", "phone_number": "+49 1"},
            content_type="application/json",
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 201, r.content)
        self.assertTrue(EmergencyContact.objects.filter(member=self.owner, prename="Mom").exists())

        r = self.client.get(
            "/api/members/{}/emergency-contacts".format(self.owner.pk),
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual({c["prename"] for c in r.json()}, {"Mom"})

    def test_create_emergency_contact_other_forbidden(self):
        r = self.client.post(
            "/api/members/{}/emergency-contacts".format(self.other.pk),
            data={"prename": "Dad", "lastname": "Other", "phone_number": "+49 2"},
            content_type="application/json",
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 403)
        self.assertFalse(EmergencyContact.objects.filter(member=self.other).exists())

    def test_create_emergency_contact_validation(self):
        # ``prename`` max_length is 20 → full_clean raises → 422.
        r = self.client.post(
            "/api/members/{}/emergency-contacts".format(self.owner.pk),
            data={"prename": "x" * 21, "lastname": "Owner", "phone_number": "+49 1"},
            content_type="application/json",
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertFalse(EmergencyContact.objects.filter(member=self.owner).exists())

    def test_update_and_delete_emergency_contact(self):
        contact = EmergencyContact.objects.create(
            member=self.owner, prename="Mom", lastname="Owner", phone_number="+49 1"
        )
        r = self.client.patch(
            "/api/members/emergency-contacts/{}".format(contact.pk),
            data={"phone_number": "+49 999"},
            content_type="application/json",
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        contact.refresh_from_db()
        self.assertEqual(contact.phone_number, "+49 999")

        # Another member cannot touch it.
        r = self.client.patch(
            "/api/members/emergency-contacts/{}".format(contact.pk),
            data={"phone_number": "+49 000"},
            content_type="application/json",
            **self.auth(self.other_user),
        )
        self.assertEqual(r.status_code, 403)

        r = self.client.delete(
            "/api/members/emergency-contacts/{}".format(contact.pk),
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 204)
        self.assertFalse(EmergencyContact.objects.filter(pk=contact.pk).exists())

    # --- member documents ------------------------------------------------

    def test_create_member_document_self(self):
        upload = pdf_upload("form.pdf")
        r = self.client.post(
            "/api/members/{}/documents".format(self.owner.pk),
            data={"f": upload},
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 201, r.content)
        self.assertTrue(MemberDocument.objects.filter(member=self.owner).exists())

    def test_create_member_document_other_forbidden(self):
        upload = pdf_upload("form.pdf")
        r = self.client.post(
            "/api/members/{}/documents".format(self.other.pk),
            data={"f": upload},
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 403)
        self.assertFalse(MemberDocument.objects.filter(member=self.other).exists())

    def test_create_member_document_wrong_type(self):
        upload = SimpleUploadedFile("evil.exe", b"MZ", content_type="application/octet-stream")
        r = self.client.post(
            "/api/members/{}/documents".format(self.owner.pk),
            data={"f": upload},
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 422, r.content)

    # --- permission (ACL) rows -------------------------------------------

    # The owner may change their own record, so the ACL additionally needs the
    # global ``PermissionMember`` model permissions the admin inline required.
    ACL_PERMS = (
        "view_permissionmember",
        "add_permissionmember",
        "change_permissionmember",
        "delete_permissionmember",
    )

    def acl_admin(self):
        return grant(self.owner_user, *self.ACL_PERMS)

    def viewer_of_everyone(self):
        """An ACL admin who views every member and registration: may hand
        out the ``view`` level on any group."""
        return grant(
            self.owner_user, *self.ACL_PERMS, "view_global_member", "may_manage_all_registrations"
        )

    def test_create_and_list_permission_member_self(self):
        user = self.viewer_of_everyone()
        r = self.client.post(
            "/api/members/{}/permission-members".format(self.owner.pk),
            data={"view_group_ids": [self.group.pk]},
            content_type="application/json",
            **self.auth(user),
        )
        self.assertEqual(r.status_code, 201, r.content)
        permission = PermissionMember.objects.get(member=self.owner)
        self.assertEqual(set(permission.view_groups.values_list("pk", flat=True)), {self.group.pk})

        r = self.client.get(
            "/api/members/{}/permission-members".format(self.owner.pk),
            **self.auth(user),
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()[0]["view_group_ids"], [self.group.pk])

    def test_list_permission_member_with_change_only(self):
        # Like the admin, ``change`` admits viewing without ``view``.
        PermissionMember.objects.create(member=self.owner)
        user = grant(self.owner_user, "change_permissionmember")
        r = self.client.get(
            "/api/members/{}/permission-members".format(self.owner.pk),
            **self.auth(user),
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()), 1)

    def test_own_acl_needs_model_permissions(self):
        # Changing oneself must not extend to granting oneself rights.
        r = self.client.get(
            "/api/members/{}/permission-members".format(self.owner.pk),
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 403)

        r = self.client.post(
            "/api/members/{}/permission-members".format(self.owner.pk),
            data={"change_group_ids": [self.group.pk]},
            content_type="application/json",
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 403)
        self.assertFalse(PermissionMember.objects.filter(member=self.owner).exists())

        permission = PermissionMember.objects.create(member=self.owner)
        r = self.client.patch(
            "/api/members/permission-members/{}".format(permission.pk),
            data={"change_group_ids": [self.group.pk]},
            content_type="application/json",
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 403)
        self.assertEqual(list(permission.change_members.all()), [])

        r = self.client.delete(
            "/api/members/permission-members/{}".format(permission.pk),
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 403)
        self.assertTrue(PermissionMember.objects.filter(pk=permission.pk).exists())

    def test_changeable_members_acl_needs_model_permissions(self):
        # A youth leader granted change rights over a member may edit that
        # member, but not that member's ACL.
        leader_acl = PermissionMember.objects.create(member=self.owner)
        leader_acl.change_members.add(self.other)
        self.assertTrue(self.owner_user.has_perm("members.change_obj_member", self.other))

        r = self.client.get(
            "/api/members/{}/permission-members".format(self.other.pk),
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 403)

        r = self.client.post(
            "/api/members/{}/permission-members".format(self.other.pk),
            data={"view_group_ids": [self.group.pk]},
            content_type="application/json",
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 403)
        self.assertFalse(PermissionMember.objects.filter(member=self.other).exists())

        permission = PermissionMember.objects.create(member=self.other)
        r = self.client.patch(
            "/api/members/permission-members/{}".format(permission.pk),
            data={"view_group_ids": [self.group.pk]},
            content_type="application/json",
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 403)
        self.assertEqual(list(permission.view_members.all()), [])

        r = self.client.delete(
            "/api/members/permission-members/{}".format(permission.pk),
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 403)
        self.assertTrue(PermissionMember.objects.filter(pk=permission.pk).exists())

    def test_permission_member_other_forbidden(self):
        # The model permissions do not lift the parent ``change`` gate: another
        # member's ACL stays out of reach.
        user = self.acl_admin()
        r = self.client.get(
            "/api/members/{}/permission-members".format(self.other.pk),
            **self.auth(user),
        )
        self.assertEqual(r.status_code, 403)

        r = self.client.post(
            "/api/members/{}/permission-members".format(self.other.pk),
            data={"change_group_ids": [self.group.pk]},
            content_type="application/json",
            **self.auth(user),
        )
        self.assertEqual(r.status_code, 403)
        self.assertFalse(PermissionMember.objects.filter(member=self.other).exists())

    def test_acl_refuses_single_members(self):
        user = self.acl_admin()
        r = self.client.post(
            "/api/members/{}/permission-members".format(self.owner.pk),
            data={"view_member_ids": [self.other.pk]},
            content_type="application/json",
            **self.auth(user),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("view_member_ids", r.json()["errors"])
        self.assertFalse(PermissionMember.objects.filter(member=self.owner).exists())

        permission = PermissionMember.objects.create(member=self.owner)
        r = self.client.patch(
            "/api/members/permission-members/{}".format(permission.pk),
            data={"change_member_ids": [self.other.pk], "list_member_ids": []},
            content_type="application/json",
            **self.auth(user),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertEqual(list(r.json()["errors"]), ["change_member_ids"])
        self.assertEqual(list(permission.change_members.all()), [])

    def test_acl_grants_only_what_the_caller_holds(self):
        # Managing the access lists and editing oneself is not holding rights
        # over a group's members: no access list may hand those out.
        user = self.acl_admin()
        r = self.client.post(
            "/api/members/{}/permission-members".format(self.owner.pk),
            data={"view_group_ids": [self.group.pk]},
            content_type="application/json",
            **self.auth(user),
        )
        self.assertEqual(r.status_code, 403, r.content)
        detail = r.json()["detail"]
        self.assertIn("members.view", detail)
        self.assertIn("Gemsen", detail)
        self.assertFalse(PermissionMember.objects.filter(member=self.owner).exists())

        permission = PermissionMember.objects.create(member=self.owner)
        for level in ("list", "view", "change", "delete"):
            with self.subTest(level=level):
                r = self.client.patch(
                    "/api/members/permission-members/{}".format(permission.pk),
                    data={f"{level}_group_ids": [self.group.pk]},
                    content_type="application/json",
                    **self.auth(user),
                )
                self.assertEqual(r.status_code, 403, r.content)
                self.assertEqual(list(getattr(permission, f"{level}_groups").all()), [])

    def test_acl_grants_another_member_only_what_the_caller_holds(self):
        # Editing every member lets a caller hand out the change level, whose
        # registration part it holds too, but not the delete level.
        user = grant(
            self.owner_user, *self.ACL_PERMS, "change_global_member", "may_manage_all_registrations"
        )
        permission = PermissionMember.objects.create(member=self.other)
        url = "/api/members/permission-members/{}".format(permission.pk)
        r = self.client.patch(
            url,
            data={"delete_group_ids": [self.group.pk]},
            content_type="application/json",
            **self.auth(user),
        )
        self.assertEqual(r.status_code, 403, r.content)
        detail = r.json()["detail"]
        self.assertIn("members.delete", detail)
        self.assertIn("Gemsen", detail)
        self.assertEqual(list(permission.delete_groups.all()), [])

        r = self.client.patch(
            url,
            data={"change_group_ids": [self.group.pk]},
            content_type="application/json",
            **self.auth(user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(list(permission.change_groups.all()), [self.group])

    def test_acl_grants_what_an_access_list_gives_the_caller(self):
        # Viewing the members of one group through one's own access list: the
        # list may name that group again, but no other one.
        user = self.acl_admin()
        permission = PermissionMember.objects.create(member=self.owner)
        permission.view_groups.add(self.group)
        url = "/api/members/permission-members/{}".format(permission.pk)
        r = self.client.patch(
            url,
            data={"view_group_ids": [self.group.pk, self.second.pk]},
            content_type="application/json",
            **self.auth(user),
        )
        self.assertEqual(r.status_code, 403, r.content)
        detail = r.json()["detail"]
        self.assertIn("members.view", detail)
        self.assertIn("Steinböcke", detail)
        self.assertNotIn("Gemsen", detail)
        self.assertEqual(list(permission.view_groups.all()), [self.group])

        # ``view`` implies ``list``; taking entries away needs nothing.
        r = self.client.patch(
            url,
            data={"list_group_ids": [self.group.pk], "view_group_ids": []},
            content_type="application/json",
            **self.auth(user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(list(permission.list_groups.all()), [self.group])
        self.assertEqual(list(permission.view_groups.all()), [])

    def test_create_permission_member_duplicate_rejected(self):
        PermissionMember.objects.create(member=self.owner)
        r = self.client.post(
            "/api/members/{}/permission-members".format(self.owner.pk),
            data={},
            content_type="application/json",
            **self.auth(self.acl_admin()),
        )
        self.assertEqual(r.status_code, 422, r.content)

    # --- file inlines: upload, replace and clear --------------------------
    #
    # Each of these three fields has its own content-type and size limit copied
    # from the model, so each is checked to accept what it declares and refuse
    # what it does not — the limits are easy to drift apart from the model.

    def _training(self, member=None):
        category = TrainingCategory.objects.create(
            name="Kat {}".format(uuid.uuid4().hex[:6]), permission_needed=False
        )
        return MemberTraining.objects.create(
            member=member or self.owner, title="Kletterkurs", category=category
        )

    def test_upload_and_clear_training_certificate(self):
        training = self._training()
        pdf = pdf_upload("urkunde.pdf")
        r = self.client.post(
            "/api/members/trainings/{}/certificate".format(training.pk),
            data={"f": pdf},
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        training.refresh_from_db()
        self.assertTrue(training.certificate)

        r = self.client.delete(
            "/api/members/trainings/{}/certificate".format(training.pk),
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(r.json()["certificate"])
        training.refresh_from_db()
        self.assertFalse(training.certificate)

    def test_upload_training_certificate_rejects_wrong_content_type(self):
        training = self._training()
        bad = SimpleUploadedFile("urkunde.txt", b"text", content_type="text/plain")
        r = self.client.post(
            "/api/members/trainings/{}/certificate".format(training.pk),
            data={"f": bad},
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 422, r.content)
        training.refresh_from_db()
        self.assertFalse(training.certificate)

    def test_upload_training_certificate_for_another_member_forbidden(self):
        training = self._training(member=self.other)
        pdf = pdf_upload("urkunde.pdf")
        r = self.client.post(
            "/api/members/trainings/{}/certificate".format(training.pk),
            data={"f": pdf},
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 403)

    def test_upload_and_clear_registration_form(self):
        pdf = pdf_upload("anmeldung.pdf")
        r = self.client.post(
            "/api/members/{}/registration-form".format(self.owner.pk),
            data={"f": pdf},
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.registration_form)

        r = self.client.delete(
            "/api/members/{}/registration-form".format(self.owner.pk),
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(r.json()["registration_form"])
        self.owner.refresh_from_db()
        self.assertFalse(self.owner.registration_form)

    def test_upload_registration_form_rejects_wrong_content_type(self):
        bad = SimpleUploadedFile("anmeldung.txt", b"text", content_type="text/plain")
        r = self.client.post(
            "/api/members/{}/registration-form".format(self.owner.pk),
            data={"f": bad},
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.owner.refresh_from_db()
        self.assertFalse(self.owner.registration_form)

    def test_upload_registration_form_rejects_oversized_file(self):
        oversized = SimpleUploadedFile(
            "anmeldung.pdf",
            PDF_BYTES + b"x" * (5 * 1024 * 1024),
            content_type="application/pdf",
        )
        r = self.client.post(
            "/api/members/{}/registration-form".format(self.owner.pk),
            data={"f": oversized},
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("MiB", str(r.json()["detail"]))

    def test_upload_and_clear_member_image(self):
        png = png_upload("portrait.png")
        r = self.client.post(
            "/api/members/{}/image".format(self.owner.pk),
            data={"f": png},
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.image)

        r = self.client.delete(
            "/api/members/{}/image".format(self.owner.pk), **self.auth(self.owner_user)
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(r.json()["image"])
        self.owner.refresh_from_db()
        self.assertFalse(self.owner.image)

    def test_own_photo_cannot_be_an_html_or_svg_page(self):
        # Photos are served to anyone (`media_access`): a page uploaded as one
        # would run script on this origin with every visitor's session.
        for bad in (html_upload("x.html"), svg_upload("x.svg")):
            r = self.client.post(
                "/api/members/{}/image".format(self.owner.pk),
                data={"f": bad},
                **self.auth(self.owner_user),
            )
            self.assertEqual(r.status_code, 422, r.content)
        self.owner.refresh_from_db()
        self.assertFalse(self.owner.image)

    def test_own_photo_is_stored_under_a_random_name_of_its_type(self):
        # A real image named like a page is accepted, but never stored as one.
        r = self.client.post(
            "/api/members/{}/image".format(self.owner.pk),
            data={"f": png_upload("x.html", "text/html")},
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertRegex(r.json()["image"], r"^/media/people/[0-9a-f]{32}\.png$")

    def test_upload_member_image_rejects_a_pdf(self):
        # A portrait is an image; the registration form is the field that takes
        # a PDF. Mixing the two up is the mistake worth catching here.
        bad = pdf_upload("portrait.pdf")
        r = self.client.post(
            "/api/members/{}/image".format(self.owner.pk),
            data={"f": bad},
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.owner.refresh_from_db()
        self.assertFalse(self.owner.image)

    # --- documents --------------------------------------------------------

    def test_list_and_delete_member_document(self):
        document = MemberDocument.objects.create(
            member=self.owner,
            f=pdf_upload("attest.pdf"),
        )
        listed = self.client.get(
            "/api/members/{}/documents".format(self.owner.pk), **self.auth(self.owner_user)
        )
        self.assertEqual(listed.status_code, 200, listed.content)
        self.assertIn(document.pk, {row["id"] for row in listed.json()})

        r = self.client.delete(
            "/api/members/member-documents/{}".format(document.pk), **self.auth(self.owner_user)
        )
        self.assertEqual(r.status_code, 204, r.content)
        self.assertFalse(MemberDocument.objects.filter(pk=document.pk).exists())

    def test_delete_another_members_document_forbidden(self):
        document = MemberDocument.objects.create(
            member=self.other,
            f=pdf_upload("attest.pdf"),
        )
        r = self.client.delete(
            "/api/members/member-documents/{}".format(document.pk), **self.auth(self.owner_user)
        )
        self.assertEqual(r.status_code, 403)
        self.assertTrue(MemberDocument.objects.filter(pk=document.pk).exists())

    def test_upload_document_rejects_oversized_file(self):
        oversized = SimpleUploadedFile(
            "attest.pdf", PDF_BYTES + b"x" * (10 * 1024 * 1024), content_type="application/pdf"
        )
        r = self.client.post(
            "/api/members/{}/documents".format(self.owner.pk),
            data={"f": oversized},
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("MiB", str(r.json()["detail"]))

    # --- ACL rows ---------------------------------------------------------

    def test_update_and_delete_permission_member(self):
        permission = PermissionMember.objects.create(member=self.owner)
        user = self.viewer_of_everyone()
        r = self.client.patch(
            "/api/members/permission-members/{}".format(permission.pk),
            data={"view_group_ids": [self.group.pk]},
            content_type="application/json",
            **self.auth(user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(list(permission.view_groups.all()), [self.group])

        r = self.client.delete(
            "/api/members/permission-members/{}".format(permission.pk),
            **self.auth(user),
        )
        self.assertEqual(r.status_code, 204, r.content)
        self.assertFalse(PermissionMember.objects.filter(pk=permission.pk).exists())

    def test_edit_another_members_acl_forbidden(self):
        # These rows grant object permissions, so the escalation guard matters
        # more here than anywhere else in the inline surface.
        permission = PermissionMember.objects.create(member=self.other)
        user = self.acl_admin()
        r = self.client.patch(
            "/api/members/permission-members/{}".format(permission.pk),
            data={"view_group_ids": [self.group.pk]},
            content_type="application/json",
            **self.auth(user),
        )
        self.assertEqual(r.status_code, 403)
        self.assertEqual(list(permission.view_members.all()), [])

        r = self.client.delete(
            "/api/members/permission-members/{}".format(permission.pk),
            **self.auth(user),
        )
        self.assertEqual(r.status_code, 403)
        self.assertTrue(PermissionMember.objects.filter(pk=permission.pk).exists())

    def test_upload_member_image_rejects_an_oversized_file(self):
        oversized = SimpleUploadedFile(
            "portrait.png", image_bytes("PNG") + b"x" * (5 * 1024 * 1024), content_type="image/png"
        )
        r = self.client.post(
            "/api/members/{}/image".format(self.owner.pk),
            data={"f": oversized},
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("MiB", str(r.json()["detail"]))
        self.owner.refresh_from_db()
        self.assertFalse(self.owner.image)

    def test_upload_training_certificate_rejects_an_oversized_file(self):
        training = self._training()
        oversized = SimpleUploadedFile(
            "urkunde.pdf", PDF_BYTES + b"x" * (5 * 1024 * 1024), content_type="application/pdf"
        )
        r = self.client.post(
            "/api/members/trainings/{}/certificate".format(training.pk),
            data={"f": oversized},
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("MiB", str(r.json()["detail"]))
        training.refresh_from_db()
        self.assertFalse(training.certificate)

    def test_list_a_registration_s_emergency_contacts(self):
        # A registration is excluded from `Member.objects`, so its contacts are
        # reached through the unconfirmed proxy rather than the member route.
        registration = Member.all_objects.create(
            prename="Neu",
            lastname="Angemeldet",
            gender=DIVERSE,
            email=settings.TEST_MAIL,
            confirmed=False,
        )
        EmergencyContact.objects.create(
            member=registration, prename="Mama", lastname="Angemeldet", phone_number="+49 1"
        )
        manager = grant(self.owner_user, "may_manage_all_registrations")
        r = self.client.get(
            "/api/members/registrations/{}/emergency-contacts".format(registration.pk),
            **self.auth(manager),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual({row["prename"] for row in r.json()}, {"Mama"})
