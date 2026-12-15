"""Exercise the complete decision with simulated GitHub responses and no write token."""

import copy
import json
import os
import subprocess
import unittest
from unittest.mock import call, patch

from internal.dependabot import merge

REPO = "lawwu/example"
SHA = "a" * 40
PATCH = """Bump libraries in the patch group

---
updated-dependencies:
- dependency-name: first
  dependency-version: 1.3.2
  dependency-type: direct:development
  update-type: version-update:semver-patch
  dependency-group: patch
- dependency-name: second
  update-type: version-update:semver-patch
...
"""
MIXED = PATCH.replace("semver-patch", "semver-minor", 1)


def check(status="COMPLETED", conclusion="SUCCESS", run=41):
    return {
        "__typename": "CheckRun",
        "status": status,
        "conclusion": conclusion,
        "checkSuite": {"workflowRun": {"databaseId": run}},
    }


def status(state):
    return {"__typename": "StatusContext", "state": state}


def page(**fields):
    return {"data": {"repository": fields}}


def report(*checks, more=False, **changes):
    commit = {
        "oid": SHA,
        "statusCheckRollup": {
            "contexts": {"nodes": checks, "pageInfo": {"hasNextPage": more}}
        },
    }
    pr = {
        "state": "OPEN",
        "isDraft": False,
        "reviewDecision": None,
        "baseRefName": "develop",
        "headRefOid": SHA,
        "commits": {"nodes": [{"commit": commit}]},
    }
    return page(pullRequest={**pr, **changes})


def alerts(*numbers, more=False):
    nodes = [{"dependabotUpdate": {"pullRequest": {"number": n}}} for n in numbers]
    return page(
        vulnerabilityAlerts={
            "nodes": [{"dependabotUpdate": None}, *nodes],
            "pageInfo": {"hasNextPage": more},
        }
    )


class Policy(unittest.TestCase):
    def setUp(self):
        self.pr = {
            "state": "open",
            "draft": False,
            "user": {"login": merge.BOT},
            "head": {
                "sha": SHA,
                "ref": "dependabot/npm/group",
                "repo": {"full_name": REPO},
            },
            "base": {"ref": "develop"},
            "commits": 1,
        }
        self.commit = {
            "sha": SHA,
            "author": {"login": merge.BOT},
            "committer": {"login": "web-flow"},
            "commit": {"message": PATCH, "verification": {"verified": True}},
        }
        self.commits = [[self.commit]]
        self.alerts = [[alerts(11)]] * 3
        self.reports = [[report(check())]]
        self.auto = True
        self.env = {
            "GITHUB_REPOSITORY": REPO,
            "MERGE_POLICY": "patch-or-security",
            "DEFAULT_BRANCH": "develop",
            "GITHUB_RUN_ID": "42",
            "PR_NUMBER": "17",
            "EVENT_HEAD": SHA,
        }
        self.enterContext(patch.dict(os.environ, self.env, clear=True))
        self.gh = self.enterContext(
            patch.object(subprocess, "check_output", self.respond)
        )
        self.write = self.enterContext(patch.object(subprocess, "run"))
        self.sleep = self.enterContext(patch.object(merge.time, "sleep"))

    def respond(self, args, **kwargs):
        self.assertEqual(args[:2], ["gh", "api"])
        url = f"repos/{REPO}"
        if args[2:] == [f"{url}/pulls/17"]:
            return json.dumps(self.pr)
        if args[2:] == ["--paginate", "--slurp", f"{url}/pulls/17/commits"]:
            return json.dumps(self.commits)
        if args[2:] == [url]:
            return json.dumps({"allow_auto_merge": self.auto})
        self.assertEqual(args[2:5], ["graphql", "--paginate", "--slurp"])
        self.assertIn("owner=lawwu", args)
        self.assertIn("name=example", args)
        if f"query={merge.ALERTS}" in args:
            return json.dumps(self.alerts.pop(0))
        self.assertIn(f"query={merge.CHECKS}", args)
        self.assertIn("pr=17", args)
        security_only = os.environ["MERGE_POLICY"] == "security-only"
        self.assertIn("securityOnly=" + str(security_only).lower(), args)
        return json.dumps(self.reports.pop(0))

    def assert_merged(self):
        cmd = [
            "gh",
            "pr",
            "merge",
            "17",
            "--repo",
            REPO,
            "--squash",
            "--match-head-commit",
            SHA,
        ]
        if self.auto:
            cmd.append("--auto")
        self.write.assert_called_once_with(cmd, check=True)

    def assert_stopped(self):
        with self.assertRaises(SystemExit):
            merge.main()
        self.write.assert_not_called()

    def test_security_caller_never_merges_an_unlinked_patch(self):
        os.environ["MERGE_POLICY"] = "security-only"
        merge.main()
        self.write.assert_not_called()
        self.assertFalse(self.alerts)

    def test_security_caller_can_merge_a_linked_fix_and_ignores_only_itself(self):
        os.environ["MERGE_POLICY"] = "security-only"
        self.alerts = [[alerts(17)]]
        self.commit["commit"]["message"] = MIXED
        own = check("IN_PROGRESS", None)
        own["checkSuite"] = {"app": {"slug": "github-actions"}}
        own["detailsUrl"] = "https://github.com/lawwu/example/actions/runs/42/job/10"
        other = copy.deepcopy(own)
        other["detailsUrl"] = own["detailsUrl"].replace("/42/", "/420/")
        imposter = copy.deepcopy(own)
        imposter["checkSuite"]["app"]["slug"] = "another-app"
        self.reports = [
            [report(own, other)],
            [report(own, imposter)],
            [report(own, status("SUCCESS"))],
        ]
        merge.main()
        self.assertFalse(self.reports)
        self.assert_merged()

    def test_security_caller_requires_auto_merge(self):
        os.environ["MERGE_POLICY"] = "security-only"
        self.alerts = [[alerts(17)]]
        self.auto = False
        self.assert_stopped()

    def test_unrecognized_policy_stops_before_querying_github(self):
        with patch.object(merge, "api") as read:
            for mode in ("", "anything", "security"):
                os.environ["MERGE_POLICY"] = mode
                self.assert_stopped()
            del os.environ["MERGE_POLICY"]
            self.assert_stopped()
            read.assert_not_called()

    def test_all_patches_wait_for_every_other_check(self):
        own = check("IN_PROGRESS", None, run=42)
        self.reports = [
            [report(own, check("QUEUED", None))],
            [report(own, check(), more=True), report(status("EXPECTED"))],
            [report(own, status("PENDING"))],
            [
                report(
                    own,
                    check(conclusion="SKIPPED"),
                    check(conclusion="NEUTRAL"),
                    status("SUCCESS"),
                )
            ],
        ]
        merge.main()
        self.assertEqual(self.sleep.call_args_list, [call(30)] * 4)
        self.assert_merged()

    def test_no_other_checks_and_no_auto_merge_setting(self):
        self.auto = False
        self.reports = [[report()]]
        merge.main()
        self.assert_merged()

    def test_manual_recheck_of_linked_security_fix_after_delay(self):
        os.environ["EVENT_HEAD"] = ""
        self.commit["commit"]["message"] = MIXED
        self.alerts = [[alerts()], [alerts(4, more=True), alerts(17)]]
        merge.main()
        self.assertEqual(self.sleep.call_args_list, [call(0), call(15), call(30)])
        self.assert_merged()

    def test_mixed_group_without_link_waits_for_a_person(self):
        self.commit["commit"]["message"] = MIXED
        merge.main()
        self.write.assert_not_called()
        self.assertFalse(self.alerts)

    def test_cannot_hide_non_patch_behind_last_commit(self):
        first = copy.deepcopy(self.commit)
        first["sha"] = "b" * 40
        first["commit"]["message"] = MIXED
        self.pr["commits"] = 2
        self.commits = [[first], [self.commit]]
        merge.main()
        self.write.assert_not_called()

    def test_reject_incomplete_or_ambiguous_metadata(self):
        for message in (
            "",
            "title says patch",
            PATCH + PATCH,
            PATCH.replace("...", ""),
            PATCH.replace("semver-patch", "semver-major"),
            PATCH.replace(merge.PATCH, ""),
            PATCH.replace(merge.PATCH, "", 1).replace(
                merge.PATCH, merge.PATCH + "\n" + merge.PATCH
            ),
        ):
            with self.subTest(message=message):
                self.assertFalse(merge.patches_only(message))

    def test_invalid_manual_number_and_wrong_owner_never_reach_github(self):
        with patch.object(merge, "api") as read:
            for number in ("0", "-1", "1; echo hi", "1\n", "01", ""):
                os.environ["PR_NUMBER"] = number
                self.assert_stopped()
            os.environ.update(PR_NUMBER="17", GITHUB_REPOSITORY="elsewhere/example")
            self.assert_stopped()
            read.assert_not_called()

    def test_wrong_pr_identity_or_changed_revision(self):
        for obj, key, value in (
            (self.pr, "state", "closed"),
            (self.pr, "draft", True),
            (self.pr["user"], "login", "person"),
            (self.pr["head"], "sha", "b" * 40),
            (self.pr["head"], "ref", "feature"),
            (self.pr["head"]["repo"], "full_name", "fork/example"),
            (self.pr["base"], "ref", "main"),
            (self.pr, "commits", 2),
        ):
            with self.subTest(key=key), patch.dict(obj, {key: value}):
                self.assert_stopped()

    def test_wrong_commit_identity_or_missing_verification(self):
        for change in (
            {"author": None},
            {"author": {"login": "person"}},
            {"committer": {"login": "person"}},
            {"sha": "b" * 40},
            {"commit": {"verification": {"verified": False}}},
        ):
            with self.subTest(change=change), patch.dict(self.commit, change):
                self.assert_stopped()

    def test_failures_on_later_pages_block_merge(self):
        for failed in (
            check(conclusion="FAILURE"),
            check(conclusion="CANCELLED"),
            status("ERROR"),
        ):
            self.reports = [[report(check(), more=True), report(failed)]]
            self.assert_stopped()

    def test_changes_while_waiting(self):
        for change in (
            {"headRefOid": "b" * 40},
            {"baseRefName": "main"},
            {"state": "CLOSED"},
            {"isDraft": True},
            {"reviewDecision": "CHANGES_REQUESTED"},
        ):
            self.reports = [[report(status("PENDING"))], [report(**change)]]
            self.assert_stopped()

    def test_incomplete_api_response_cannot_authorize_merge(self):
        for response in ([], [{"errors": [{"message": "access denied"}]}]):
            self.reports = [response]
            self.assert_stopped()

    def test_unknown_merge_setting_does_not_fall_back_to_direct_merge(self):
        self.auto = None
        self.assert_stopped()

    def test_truncated_check_rollup_is_never_success(self):
        self.reports = [[report(check(), more=True)]]
        self.assert_stopped()

    def test_null_rollup_in_repo_without_checks(self):
        empty = report()
        empty["data"]["repository"]["pullRequest"]["commits"]["nodes"][0]["commit"][
            "statusCheckRollup"
        ] = None
        self.reports = [[empty]]
        merge.main()
        self.assert_merged()

    def test_refuse_unverified_earlier_commit_even_for_security_update(self):
        first = copy.deepcopy(self.commit)
        first["sha"] = "b" * 40
        first["commit"]["verification"]["verified"] = False
        self.pr["commits"] = 2
        self.commits = [[first], [self.commit]]
        self.alerts = [[alerts(17)]]
        self.assert_stopped()
