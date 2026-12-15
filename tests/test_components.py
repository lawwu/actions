import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

RELEASE = Path(__file__).resolve().parents[1] / "scripts" / "release.py"


class ComponentReleases(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        self.git("init", "-q", "-b", "main")
        self.git("init", "-q", "--bare", "-b", "main", "remote.git")
        self.git("remote", "add", "origin", "remote.git")
        self.git("config", "user.name", "Release test")
        self.git("config", "user.email", "release@example.org")
        self.git("config", "commit.gpgsign", "false")
        self.write("example/action.yml", "name: Example\n")
        self.write(".github/workflows/demo.yml", "on:\n  workflow_call:\n")
        self.write(".github/workflows/ci.yml", "on: push\n")
        self.write("internal/helper/action.yml", "name: Helper\n")
        self.git("commit", "-qm", "First revision")
        self.git("push", "-q", "origin", "main")

    def git(self, *args):
        return subprocess.check_output(
            ["git", *args], cwd=self.repo, text=True, stderr=subprocess.PIPE
        ).strip()

    def write(self, file, value):
        path = self.repo / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value)
        self.git("add", file)

    def publish(self, name, version, *, preview=False, success=True):
        cmd = [sys.executable, str(RELEASE), name, version]
        if not preview:
            cmd.append("--publish")
        run = subprocess.run(
            cmd, check=False, cwd=self.repo, text=True, capture_output=True
        )
        self.assertEqual(run.returncode == 0, success, run.stderr)

    def target(self, tag, suffix="^{commit}"):
        return self.git("--git-dir=remote.git", "rev-parse", f"refs/tags/{tag}{suffix}")

    def test_separate_shas_for_one_tree(self):
        self.publish("example", "v1.0.0")
        self.publish("demo", "v1.0.0")
        self.assertNotEqual(self.target("example/v1"), self.target("demo/v1"))
        for name in ("example", "demo"):
            self.assertEqual(self.target(f"{name}/v1"), self.target(f"{name}/v1.0.0"))
            self.assertEqual(
                self.target(f"{name}/v1", "^{tree}"),
                self.git("rev-parse", "HEAD^{tree}"),
            )
            self.assertEqual(
                self.target(f"{name}/v1", "^1"), self.git("rev-parse", "HEAD")
            )

    def test_patch_moves_one_major_only(self):
        self.publish("example", "v1.0.0")
        self.publish("demo", "v1.0.0")
        first = self.target("example/v1")
        other = self.target("demo/v1")
        self.write("example/action.yml", "name: Changed\n")
        self.git("commit", "-qm", "Change the example action")
        self.git("push", "-q", "origin", "main")
        self.publish("example", "v1.0.1")
        self.assertNotEqual(self.target("example/v1"), first)
        self.assertEqual(self.target("example/v1"), self.target("example/v1.0.1"))
        self.assertEqual(self.target("example/v1.0.0"), first)
        self.assertEqual(self.target("demo/v1"), other)
        self.assertEqual(self.target("example/v1", "^2"), first)
        self.publish("example", "v2.0.0")
        self.assertEqual(self.target("example/v1"), self.target("example/v1.0.1"))

    def test_no_overwrites_or_version_regressions(self):
        self.publish("demo", "v1.2.0")
        first = self.target("demo/v1")
        for tag in ("v1.2.0", "v1.1.9", "v1", "v1.02.0"):
            self.publish("demo", tag, success=False)
        self.assertEqual(self.target("demo/v1"), first)

    def test_preview_and_invalid_components_create_no_tags(self):
        self.publish("example", "v1.0.0", preview=True)
        for name in ("internal/helper", "absent", "ci", "../example"):
            self.publish(name, "v1.0.0", success=False)
        self.git("commit", "--allow-empty", "-qm", "Local only")
        self.publish("demo", "v1.0.0", success=False)
        self.assertEqual(self.git("ls-remote", "--tags", "origin"), "")
