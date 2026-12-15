"""Publish one action or workflow without moving another component's tags."""

import argparse
import re
import subprocess


def git(*args, text=None):
    return subprocess.run(
        ["git", *args], check=True, text=True, input=text, stdout=subprocess.PIPE
    ).stdout.strip()


def semver(tag):
    if not re.fullmatch(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", tag):
        raise ValueError("Expected a stable version such as v1.0.0")
    return tuple(map(int, tag[1:].split(".")))


def public_component(source, name):
    if not re.fullmatch(r"[a-z][a-z0-9-]*", name):
        return False
    action = f"{name}/action.yml"
    workflow = f".github/workflows/{name}.yml"
    files = git(
        "ls-tree", "-r", "--name-only", source, "--", action, workflow
    ).splitlines()
    if files == [action]:
        return True
    if files == [workflow]:
        return bool(
            re.search(r"(?m)^  workflow_call:", git("show", f"{source}:{workflow}"))
        )
    return False


def release(name, version, ref, publish=False):
    number = semver(version)
    source = git("rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}")
    if not public_component(source, name):
        raise ValueError(
            "Choose a top-level action or a reusable workflow in this revision"
        )

    fixed = f"{name}/{version}"
    major = f"{name}/v{number[0]}"
    prefix = "refs/tags/"
    remote = {}
    for line in git(
        "ls-remote", "--refs", "origin", "refs/heads/main", f"{prefix}{name}/v*"
    ).splitlines():
        oid, key = line.split()
        remote[key] = oid
    main = remote["refs/heads/main"]
    git("merge-base", "--is-ancestor", source, main)

    previous = remote.get(prefix + major, "")
    published = [
        key.rsplit("/", 1)[-1] for key in remote if key.startswith(prefix + major + ".")
    ]
    if published and number <= max(map(semver, published)):
        raise ValueError("Use a higher version in this component's major line")
    if bool(published) != bool(previous):
        raise ValueError("Check the existing major tag and version history")

    print(f"{source} -> {fixed} and {major}", flush=True)
    if not publish:
        print("Preview only. Pass --publish to create the release.")
        return

    # Use a distinct SHA for each component, even when they share a source tree.
    # This lets a SHA-based updater identify exactly one family of version tags.
    parents = ["-p", source]
    if previous:
        git("fetch", "--no-tags", "origin", prefix + major)
        last_source = git("rev-parse", f"{previous}^1")
        git("merge-base", "--is-ancestor", last_source, source)
        parents.extend(["-p", previous])
    tree = git("rev-parse", f"{source}^{{tree}}")
    commit = git("commit-tree", tree, *parents, "-m", f"Release {fixed} from {source}")
    annotation = git(
        "mktag",
        text=(
            f"object {commit}\ntype commit\ntag {fixed}\n"
            f"tagger {git('var', 'GIT_COMMITTER_IDENT')}\n\n{fixed}\n"
        ),
    )
    # Publish both refs together. The exact tag must be absent, and the major
    # alias must still point to the commit observed above.
    git(
        "push",
        "--atomic",
        f"--force-with-lease={prefix}{fixed}:",
        f"--force-with-lease={prefix}{major}:{previous}",
        "origin",
        f"{annotation}:{prefix}{fixed}",
        f"{commit}:{prefix}{major}",
    )
    print(f"{commit} # {fixed}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("component")
    parser.add_argument("version")
    parser.add_argument("--source", default="HEAD", help="Tested revision on main")
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    try:
        release(args.component, args.version, args.source, args.publish)
    except (ValueError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
