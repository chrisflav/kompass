from finance.tests.migrations import MigrationTestCase


class ConfirmMissingAlternativeEmailMigrationTestCase(MigrationTestCase):
    """``0069`` drops the pending flag of registrations without an alternative
    email, which blocked their confirmation, and leaves the others alone."""

    migrate_from = [("members", "0068_invitation_note")]
    migrate_to = [("members", "0069_confirm_missing_alternative_email")]

    @classmethod
    def setUpOldData(cls, apps):
        Member = apps.get_model("members", "Member")

        def member(name, alternative_email, confirmed_alternative_mail):
            return Member.objects.create(
                prename=name,
                lastname="Test",
                email=f"{name}@example.com",
                gender=0,
                confirmed=False,
                alternative_email=alternative_email,
                confirmed_alternative_mail=confirmed_alternative_mail,
                confirm_alternative_mail_key="pending",
            ).pk

        cls.stuck = {member("empty", "", False), member("null", None, False)}
        cls.pending = member("pending", "alt@example.com", False)

    def test_stuck_registrations_unblocked(self):
        Member = self.apps.get_model("members", "Member")
        for pk in self.stuck:
            row = Member.objects.get(pk=pk)
            self.assertTrue(row.confirmed_alternative_mail)
            self.assertEqual(row.confirm_alternative_mail_key, "")

    def test_pending_alternative_email_kept(self):
        row = self.apps.get_model("members", "Member").objects.get(pk=self.pending)
        self.assertFalse(row.confirmed_alternative_mail)
        self.assertEqual(row.confirm_alternative_mail_key, "pending")
