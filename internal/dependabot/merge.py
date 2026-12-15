"""Handle a single Dependabot PR without checking out or running proposed code."""

import json
import os
import re
import subprocess
import time

BOT = "dependabot[bot]"
PATCH = "  update-type: version-update:semver-patch"

ALERTS = """
query($owner:String!, $name:String!, $endCursor:String) {
  repository(owner:$owner, name:$name) {
    vulnerabilityAlerts(first:100, after:$endCursor, states:[OPEN]) {
      nodes { dependabotUpdate { pullRequest { number } } }
      pageInfo { hasNextPage endCursor }
    }
  }
}"""

# Check the whole rollup, including non-required checks and commit statuses.
# Match this run by ID, since reusable workflow calls change check names.
CHECKS = """
query($owner:String!, $name:String!, $pr:Int!, $endCursor:String, $securityOnly:Boolean!) {
  repository(owner:$owner, name:$name) {
    pullRequest(number:$pr) {
      state isDraft reviewDecision headRefOid baseRefName
      commits(last:1) {
        nodes { commit {
          oid
          statusCheckRollup {
            contexts(first:100, after:$endCursor) {
              nodes {
                __typename
                ... on CheckRun {
                  status conclusion
                  detailsUrl @include(if:$securityOnly)
                  checkSuite {
                    app @include(if:$securityOnly) { slug }
                    workflowRun @skip(if:$securityOnly) { databaseId }
                  }
                }
                ... on StatusContext { state }
              }
              pageInfo { hasNextPage endCursor }
            }
          }
        } }
      }
    }
  }
}"""


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def api(*args):
    return json.loads(subprocess.check_output(["gh", "api", *args], text=True))


def pages(repo, query, *variables):
    owner, name = repo.split("/")
    response = api(
        "graphql",
        "--paginate",
        "--slurp",
        "-f",
        f"query={query}",
        "-f",
        f"owner={owner}",
        "-f",
        f"name={name}",
        *variables,
    )
    require(response, "GitHub returned no pages.")
    for index, page in enumerate(response):
        require(not page.get("errors"), "GitHub returned incomplete data.")
        yield page["data"]["repository"], index < len(response) - 1


def verify(repo, number, branch, expected_head):
    url = f"repos/{repo}/pulls/{number}"
    pr = api(url)
    head = pr["head"]["sha"]
    require(
        pr["state"] == "open"
        and pr["draft"] is False
        and pr["user"]["login"] == BOT
        and pr["head"]["repo"]["full_name"] == repo
        and pr["head"]["ref"].startswith("dependabot/")
        and pr["base"]["ref"] == branch
        and (not expected_head or head == expected_head),
        "Expected an open, same-repository Dependabot PR at the requested revision.",
    )
    commits = [
        c for page in api("--paginate", "--slurp", f"{url}/commits") for c in page
    ]
    require(
        len(commits) == pr["commits"] > 0
        and commits[-1]["sha"] == head
        and all(
            (c["author"] or {}).get("login") == BOT
            and (c["committer"] or {}).get("login") in (BOT, "web-flow")
            and c["commit"]["verification"]["verified"] is True
            for c in commits
        ),
        "The commit list is incomplete, changed or contains unverified changes.",
    )
    return head, [c["commit"]["message"] for c in commits]


def patches_only(message):
    """Require exactly one patch marker per entry in Dependabot's metadata."""
    blocks = re.findall(r"^updated-dependencies:\n(.*?)^\.\.\.$", message, re.MULTILINE | re.DOTALL)
    if len(blocks) != 1:
        return False
    entries = []
    for line in blocks[0].splitlines():
        if (
            line.startswith("- dependency-name: ")
            and line.removeprefix("- dependency-name: ").strip()
        ):
            entries.append([])
        elif not entries or not line.startswith("  "):
            return False
        elif line.lstrip().startswith("update-type:"):
            entries[-1].append(line)
    return bool(entries) and all(types == [PATCH] for types in entries)


def security_fix(repo, number):
    # New alerts may take a moment to link to their PR.
    for delay in (0, 15, 30):
        time.sleep(delay)
        for page, more in pages(repo, ALERTS):
            alerts = page["vulnerabilityAlerts"]
            require(alerts["pageInfo"]["hasNextPage"] == more, "Incomplete alert list.")
            for alert in alerts["nodes"]:
                update = alert["dependabotUpdate"] or {}
                if (update.get("pullRequest") or {}).get("number") == number:
                    return True
    return False


def own_check(check, repo, run_id, security_only):
    suite = check["checkSuite"] or {}
    if security_only:
        # Preserve the smaller token scope of the original security-only job.
        # Only an actual Actions check may identify itself by a GitHub run URL.
        prefix = f"https://github.com/{repo}/actions/runs/{run_id}/"
        return (suite.get("app") or {}).get("slug") == "github-actions" and (
            check.get("detailsUrl") or ""
        ).startswith(prefix)
    run = suite.get("workflowRun")
    return bool(run) and str(run["databaseId"]) == run_id


def checks_ready(repo, number, branch, head, run_id, security_only=False):
    pending = False
    for page, more in pages(
        repo,
        CHECKS,
        "-F",
        f"pr={number}",
        "-F",
        f"securityOnly={str(security_only).lower()}",
    ):
        pr = page["pullRequest"]
        commit = pr["commits"]["nodes"][0]["commit"]
        require(
            pr["state"] == "OPEN"
            and pr["isDraft"] is False
            and pr["headRefOid"] == head == commit["oid"]
            and pr["baseRefName"] == branch
            and pr["reviewDecision"] != "CHANGES_REQUESTED",
            "The PR changed or a reviewer requested changes.",
        )
        rollup = commit["statusCheckRollup"]
        if rollup is None:
            require(not more, "Missing check list.")
            continue  # Some repositories have no checks.
        contexts = rollup["contexts"]
        require(contexts["pageInfo"]["hasNextPage"] == more, "Incomplete check list.")
        for check in contexts["nodes"]:
            if check["__typename"] == "CheckRun":
                if own_check(check, repo, run_id, security_only):
                    continue
                status = (
                    check["conclusion"] if check["status"] == "COMPLETED" else "PENDING"
                )
            else:
                status = check["state"]
            if status in ("EXPECTED", "PENDING"):
                pending = True
            else:
                require(
                    status in ("SUCCESS", "NEUTRAL", "SKIPPED"), "A check did not pass."
                )
    return not pending


def main():
    repo = os.environ["GITHUB_REPOSITORY"]
    branch = os.environ["DEFAULT_BRANCH"]
    run_id = os.environ["GITHUB_RUN_ID"]
    raw = os.environ["PR_NUMBER"]
    require(repo.startswith("lawwu/") and branch and run_id, "Missing caller context.")
    require(
        re.fullmatch(r"[1-9][0-9]*", raw), "Expected a positive pull request number."
    )
    policy = os.environ.get("MERGE_POLICY")
    require(policy in ("patch-or-security", "security-only"), "Unknown merge policy.")
    security_only = policy == "security-only"
    number = int(raw)
    head, messages = verify(repo, number, branch, os.environ["EVENT_HEAD"])
    if not security_only and all(patches_only(message) for message in messages):
        print(f"PR #{number} contains only patch updates.", flush=True)
    elif security_fix(repo, number):
        print(f"PR #{number} fixes an open security alert.", flush=True)
    else:
        print(f"PR #{number} needs manual review.")
        return

    # Let other CI jobs register. The workflow timeout bounds the entire wait.
    time.sleep(30)
    while not checks_ready(repo, number, branch, head, run_id, security_only):
        time.sleep(30)

    auto = api(f"repos/{repo}")["allow_auto_merge"]
    require(isinstance(auto, bool), "Could not determine the repository merge policy.")
    require(
        not security_only or auto,
        "Security-only updates require repository auto-merge.",
    )
    command = [
        "gh",
        "pr",
        "merge",
        raw,
        "--repo",
        repo,
        "--squash",
        "--match-head-commit",
        head,
    ]
    if auto:
        command.append("--auto")
    subprocess.run(command, check=True)


if __name__ == "__main__":
    main()
