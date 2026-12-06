"""Tests for release_tags.py: `python3 -m unittest discover .github/scripts`."""

import io
import unittest
from unittest import mock

from release_tags import main
from release_tags import release_tags
from release_tags import tag_name

TAGS = ["v2.0.1", "v2.0.2", "v2.0.3", "v2.1.0-rc.1", "v2.1.0", "not-a-version"]


class ReleaseTagsTest(unittest.TestCase):
    def test_newest_release_moves_line_and_stable(self):
        self.assertEqual(release_tags("refs/tags/v2.1.0", TAGS), ["2.1.0", "2.1", "stable"])

    def test_first_release_ever(self):
        self.assertEqual(release_tags("refs/tags/v2.0.1", []), ["2.0.1", "2.0", "stable"])

    def test_current_tag_need_not_be_listed(self):
        self.assertEqual(release_tags("refs/tags/v2.1.1", TAGS), ["2.1.1", "2.1", "stable"])

    def test_backport_moves_its_line_but_not_stable(self):
        self.assertEqual(release_tags("refs/tags/v2.0.4", TAGS + ["v2.0.4"]), ["2.0.4", "2.0"])

    def test_rebuild_of_an_old_release_moves_nothing(self):
        self.assertEqual(release_tags("refs/tags/v2.0.2", TAGS), ["2.0.2"])

    def test_semver_not_lexical_order(self):
        tags = ["v2.9.0", "v2.10.0", "v2.10.1"]
        self.assertEqual(release_tags("refs/tags/v2.10.1", tags), ["2.10.1", "2.10", "stable"])
        self.assertEqual(release_tags("refs/tags/v2.9.0", tags), ["2.9.0", "2.9"])

    def test_release_candidate_moves_nothing(self):
        self.assertEqual(release_tags("refs/tags/v2.2.0-rc.1", TAGS), ["2.2.0-rc.1"])

    def test_release_candidates_are_ignored_for_stable(self):
        tags = TAGS + ["v3.0.0-rc.1", "v2.1.0-rc.2"]
        self.assertEqual(release_tags("refs/tags/v2.1.1", tags), ["2.1.1", "2.1", "stable"])

    def test_branches_and_other_tags_get_nothing(self):
        self.assertEqual(release_tags("refs/heads/main", TAGS), [])
        self.assertEqual(release_tags("refs/pull/12/merge", TAGS), [])
        self.assertEqual(release_tags("refs/tags/v2.1", TAGS), [])
        self.assertEqual(release_tags("refs/tags/v2.1.0-beta", TAGS), [])
        self.assertEqual(release_tags("refs/tags/agent-image", TAGS), [])

    def test_tag_name_reads_git_and_ls_remote_output(self):
        self.assertEqual(tag_name("v2.0.1"), "v2.0.1")
        self.assertEqual(tag_name("abc123\trefs/tags/v2.0.1"), "v2.0.1")
        self.assertEqual(tag_name("abc123\trefs/tags/v2.0.1^{}"), "v2.0.1")

    def test_main_prints_metadata_action_rules(self):
        stdin = io.StringIO("a\trefs/tags/v2.0.3\nb\trefs/tags/v2.0.3^{}\nc\trefs/tags/v2.1.0\n")
        with mock.patch("sys.stdin", stdin), mock.patch("sys.stdout", new=io.StringIO()) as out:
            self.assertEqual(main(["release_tags.py", "refs/tags/v2.0.3"]), 0)
        self.assertEqual(out.getvalue(), "type=raw,value=2.0.3\ntype=raw,value=2.0\n")


if __name__ == "__main__":
    unittest.main()
