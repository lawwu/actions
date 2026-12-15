"""Exercise tag selection and writes against a disposable file-only Git remote."""

import json
import subprocess
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path

from internal.release import release


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(chdir(root))
        self.remote = str(root / "origin.git")
        git = release.git
        git("init", "-q", "--bare", "-b", "main", self.remote)
        git("init", "-q", "-b", "main")
        git("config", "user.name", "Test")
        git("config", "user.email", "test@example.invalid")
        git("config", "commit.gpgsign", "false")
        git("config", "tag.gpgsign", "false")
        git("remote", "add", "origin", self.remote)
        self.first = self.change("0.9.1")
        git("update-ref", "refs/remotes/origin/main", self.first)
        self.env = {
            "DEFAULT_BRANCH": "main",
            "GITHUB_EVENT_NAME": "push",
            "GITHUB_REF_TYPE": "tag",
            "GITHUB_REF_NAME": "v0.9.1",
            "GITHUB_SHA": self.first,
            "MANIFEST": "package.json",
        }

    def change(self, version):
        Path("package.json").write_text(json.dumps({"version": version}))
        Path("pyproject.toml").write_text(f'[project]\nversion = "{version}"\n')
        release.git("add", "package.json", "pyproject.toml")
        release.git("commit", "-qm", version)
        return release.git("rev-parse", "HEAD")

    def origin(self, *args):
        return release.git("--git-dir", self.remote, *args)

    def test_no_stable_release_leaves_remote_untouched(self):
        for name in ("v1.0.0-rc.1", "v2", "1.2.3", "v1x2x3", "v3.0.1+build"):
            release.git("tag", name)
        self.assertIsNone(release.newest())
        release.move_latest()
        self.assertEqual(self.origin("tag"), "")

    def test_advances_by_version_not_tag_date_and_skips_repeat(self):
        release.git("tag", "v0.9.1")
        release.move_latest()
        self.assertEqual(self.origin("rev-parse", "latest^{commit}"), self.first)
        second = self.change("0.10.0")
        release.git("tag", "-a", "v0.10.0", "-m", "New stable")
        self.change("0.9.2")
        release.git("tag", "v0.9.2")
        release.git("tag", "v2.0.0-beta")
        self.assertEqual(release.newest(), "v0.10.0")
        release.move_latest()
        self.assertEqual(self.origin("rev-parse", "latest^{commit}"), second)
        self.assertEqual(self.origin("cat-file", "-t", "latest"), "tag")
        # Make any accidental network or local push fail on a no-op.
        release.git("remote", "remove", "origin")
        release.move_latest()

    def test_cannot_overwrite_a_concurrent_tag_update(self):
        release.git("tag", "v0.9.1")
        release.move_latest()
        self.change("0.10.0")
        release.git("tag", "v0.10.0")
        self.origin("update-ref", "refs/tags/latest", self.first)
        with self.assertRaises(subprocess.CalledProcessError):
            release.move_latest()
        self.assertEqual(self.origin("rev-parse", "refs/tags/latest"), self.first)

    def test_pr_only_tests_the_merge_commit(self):
        self.assertEqual(
            release.docker(
                {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_SHA": self.first}
            ),
            {"revision": self.first, "publish": "false"},
        )

    def test_tag_is_resolved_to_a_commit_for_both_manifest_types(self):
        release.git("tag", "-a", "v0.9.1", "-m", "First")
        for manifest in ("package.json", "pyproject.toml"):
            with self.subTest(manifest=manifest):
                result = release.docker({**self.env, "MANIFEST": manifest})
                self.assertEqual(
                    result,
                    {
                        "ref": "v0.9.1",
                        "revision": self.first,
                        "version": "0.9.1",
                        "publish": "true",
                        "latest": "true",
                    },
                )

    def test_manual_backfill_uses_tagged_files_and_preserves_latest(self):
        release.git("tag", "v0.9.1")
        second = self.change("0.10.0")
        release.git("tag", "v0.10.0")
        release.git("update-ref", "refs/remotes/origin/main", second)
        env = {
            **self.env,
            "GITHUB_EVENT_NAME": "workflow_dispatch",
            "GITHUB_SHA": second,
            "GITHUB_REF": "refs/heads/main",
            "INPUT_TAG": "v0.9.1",
        }
        result = release.docker(env)
        self.assertEqual(result["latest"], "false")
        self.assertEqual(result["revision"], self.first)
        self.assertEqual(result["version"], "0.9.1")
        with self.assertRaisesRegex(ValueError, "default branch"):
            release.docker({**env, "GITHUB_REF": "refs/heads/dev"})

    def test_invalid_events_or_tags_stop_before_build(self):
        for overrides in (
            {"GITHUB_REF_NAME": "v0.9.1-rc1"},
            {"GITHUB_REF_NAME": "v0.9.1\nlatest=true"},
            {"GITHUB_REF_TYPE": "branch"},
            {"GITHUB_EVENT_NAME": "pull_request_target"},
            {"GITHUB_EVENT_NAME": "release"},
        ):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                release.docker({**self.env, **overrides})

    def test_stale_push_and_unmerged_release_fail(self):
        second = self.change("0.9.2")
        release.git("tag", "v0.9.1")
        with self.assertRaisesRegex(ValueError, "tag changed"):
            release.docker(self.env)
        with self.assertRaises(subprocess.CalledProcessError):
            release.docker({**self.env, "GITHUB_SHA": second})

    def test_mismatched_or_unsupported_manifest_fails(self):
        release.git("tag", "v0.9.2")
        for manifest in ("package.json", "pyproject.toml", "other"):
            with self.subTest(manifest=manifest), self.assertRaises(ValueError):
                release.docker(
                    {**self.env, "GITHUB_REF_NAME": "v0.9.2", "MANIFEST": manifest}
                )
