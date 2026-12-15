"""Resolve stable releases using only the caller's Git history and manifest data."""

import json
import os
import re
import subprocess
import tomllib

STABLE = re.compile(r"v([0-9]+)\.([0-9]+)\.([0-9]+)")


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def newest():
    versions = [
        (tuple(map(int, match.groups())), tag)
        for tag in git("tag", "--list", "v*").splitlines()
        if (match := STABLE.fullmatch(tag))
    ]
    return max(versions)[1] if versions else None


def commit(tag):
    return git("rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}")


def move_latest():
    tag = newest()
    if not tag:
        print("No stable releases yet.")
        return
    target = commit(tag)
    old = ""
    if git("tag", "--list", "latest"):
        old = git("rev-parse", "refs/tags/latest")
        if commit("latest") == target:
            print(f"latest already points to {tag}.")
            return
    git(
        "-c",
        "user.name=github-actions[bot]",
        "-c",
        "user.email=41898282+github-actions[bot]@users.noreply.github.com",
        "tag",
        "-fa",
        "latest",
        "-m",
        f"Latest stable release ({tag})",
        target,
    )
    # Don't overwrite a tag that changed on the remote since checkout.
    git(
        "push",
        f"--force-with-lease=refs/tags/latest:{old}",
        "origin",
        "refs/tags/latest",
    )
    print(f"latest now points to {tag}.")


def docker(env):
    event = env["GITHUB_EVENT_NAME"]
    if event == "pull_request":
        return {"revision": env["GITHUB_SHA"], "publish": "false"}
    if event == "push" and env["GITHUB_REF_TYPE"] == "tag":
        tag = env["GITHUB_REF_NAME"]
    elif (
        event == "workflow_dispatch"
        and env["GITHUB_REF"] == "refs/heads/" + env["DEFAULT_BRANCH"]
    ):
        tag = env["INPUT_TAG"]
    else:
        raise ValueError(
            "Expected a tag push, pull request or dispatch on the default branch."
        )
    if not STABLE.fullmatch(tag):
        raise ValueError("Expected a vX.Y.Z release tag.")
    revision = commit(tag)
    if event == "push" and revision != git(
        "rev-parse", "--verify", env["GITHUB_SHA"] + "^{commit}"
    ):
        raise ValueError("The tag changed since this run started.")
    git(
        "merge-base",
        "--is-ancestor",
        revision,
        "refs/remotes/origin/" + env["DEFAULT_BRANCH"],
    )
    manifest = env["MANIFEST"]
    if manifest == "package.json":
        version = json.loads(git("show", revision + ":package.json"))["version"]
    elif manifest == "pyproject.toml":
        version = tomllib.loads(git("show", revision + ":pyproject.toml"))["project"][
            "version"
        ]
    else:
        raise ValueError("Expected package.json or pyproject.toml.")
    if version != tag[1:]:
        raise ValueError(f"{manifest} version does not match {tag}.")
    return {
        "ref": tag,
        "revision": revision,
        "version": version,
        "latest": str(tag == newest()).lower(),
        "publish": "true",
    }


if __name__ == "__main__":
    operation = os.environ["OPERATION"]
    if operation == "latest":
        move_latest()
    elif operation == "docker":
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            for key, value in docker(os.environ).items():
                print(f"{key}={value}", file=output)
    else:
        raise ValueError("Unknown release operation.")
