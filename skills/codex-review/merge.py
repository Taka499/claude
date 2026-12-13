"""Merge a reviewed branch into develop without asking the user, when every condition of plan 0047 holds.

    merge.py --repo R --branch B --issue N [--job J] [--dry-run]

A project opts in with .agent-merge.json, committed on develop:

    {"verify": ["uv", "run", "pytest"], "ask": ["billing/", "deploy/"]}

verify is the project's whole gate, as a list of words, run at the root of a fresh checkout of the merged result, so it
has to set up what it needs. ask lists further paths, a folder with its slash, whose change still takes the user's go.

It stops at the first condition that does not hold, and says which:
1. develop's own .agent-merge.json opts the project in. The branch's copy does not count.
2. develop and the branch are here as they are on origin, and the branch is not itself a protected one.
3. The user's go is not needed, or given: the repository is private, since a push to a public one publishes; and the
   branch touches none of ASK or the project's own ask. Otherwise --job names the job, filed to approve it, in which the
   user did.
4. No open issue, a job for the user included, blocks issue N.
5. verdict.py check passes: the review read all that would merge, and nothing is left to fix.
6. verify passes on the merge commit itself, made apart from any branch, and leaves no tracked file changed.
Then develop moves to that very commit, and is pushed. With --dry-run it stops before that.

The release of develop to main is never done here. Exit status: 0 merged, or would; 1 not merged, with the reason; 2 bad
usage; 3 merged here, but the push failed.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # -I leaves this file's folder off
import verdict
from verdict import Refused, commit, git

INTO = "develop"
PROTECTED = ("main", "master", "develop")
CONFIG = ".agent-merge.json"
# Where a name in a path says that the change is to what guards the work, or to secrets. A folder ends in a slash.
ASK = (CONFIG, ".claude/", ".github/", ".githooks/", ".husky/", "git-hooks/", "secrets/", "CLAUDE.md", "AGENTS.md",
       ".mcp.json", ".gitattributes", ".gitmodules", "CODEOWNERS")


def gh(repo: str, *args: str) -> str:
    run = subprocess.run(["gh", *args], cwd=repo, capture_output=True, text=True)
    if run.returncode:
        raise Refused(f"gh {' '.join(args)}: {run.stderr.strip()}")
    return run.stdout.strip()


def settings(repo: str, base: str) -> dict:
    if not git(repo, "ls-tree", "--full-tree", base, "--", CONFIG):
        raise Refused(f"this project has not opted in: there is no {CONFIG} on {INTO}")
    try:
        config = json.loads(git(repo, "show", f"{base}:{CONFIG}"))
    except ValueError:
        config = None
    words = [config.get(key) for key in ("verify", "ask")] if isinstance(config, dict) else [None]
    if not all(isinstance(value, list) and all(isinstance(word, str) and word for word in value) for value in words) \
            or not words[0] or set(config) != {"verify", "ask"}:
        raise Refused(f"{CONFIG} on {INTO} has to hold verify, a list of words, and ask, a list of paths, and no more")
    return config


def touched(paths: list[str], ask: list[str]) -> list[str]:
    """The paths that take the user's go: under one of the project's own, or with a part of ASK or a .env in them."""
    def needs(path: str) -> bool:
        parts = path.split("/")
        return parts[-1].startswith(".env") or any(
            name[:-1] in parts[:-1] if name.endswith("/") else name == parts[-1] for name in ASK) or any(
            path.startswith(name) if name.endswith("/") else path == name for name in ask)
    return [path for path in paths if needs(path)]


def tip(repo: str, branch: str) -> str:
    here, there = commit(repo, f"refs/heads/{branch}"), commit(repo, f"refs/remotes/origin/{branch}")
    if here != there:
        raise Refused(f"{branch} is {here[:12]} here and {there[:12]} on origin: pull or push first")
    return here


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    for name in ("repo", "branch"):
        parser.add_argument(f"--{name}", required=True)
    parser.add_argument("--issue", required=True, type=int, help="the issue the branch is for")
    parser.add_argument("--job", type=int, help="the job in which the user approved this merge")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    os.environ.update(verdict.HISTORY)
    try:
        return merge(args)
    except Refused as refusal:
        print(f"not merged: {refusal}", file=sys.stderr)
    except subprocess.CalledProcessError as error:
        print(f"not merged: {' '.join(error.cmd)}: {(error.stderr or '').strip()}", file=sys.stderr)
    return 1


def merge(args: argparse.Namespace) -> int:
    repo = git(args.repo, "rev-parse", "--show-toplevel")
    git(repo, "fetch", "--quiet", "origin")
    base = tip(repo, INTO)
    config = settings(repo, base)
    if args.branch in PROTECTED:
        raise Refused(f"{args.branch} is a protected branch, not a feature branch")
    rev = tip(repo, args.branch)

    changed = git(repo, "diff", "--no-renames", "--name-only", "-z", f"{base}...{rev}").split("\0")
    reasons = [f"it changes {path}" for path in touched([path for path in changed if path], config["ask"])]
    if gh(repo, "repo", "view", "--json", "visibility", "--jq", ".visibility") != "PRIVATE":
        reasons.append("the repository is not private, so the push publishes")
    if reasons and args.job is None:
        raise Refused("it takes the user's go, in a job to approve it (--job): " + "; ".join(reasons))
    go = verdict.answer(repo, args.job) if reasons else ""
    if reasons and not go.endswith(" approve"):
        raise Refused(f"job {go}: that is not an approval")

    blocking = gh(repo, "api", "--paginate", f"repos/{{owner}}/{{repo}}/issues/{args.issue}/dependencies/blocked_by", "--jq",
                  '.[] | select(.state == "open") | "#\\(.number) \\(.title)"')
    if blocking:
        raise Refused(f"#{args.issue} waits for " + "; ".join(blocking.splitlines()))

    check = subprocess.run([sys.executable, "-I", os.path.realpath(verdict.__file__), "--repo", repo, "check", "--base", base,
                            "--rev", rev], capture_output=True, text=True)
    if check.returncode:
        raise Refused(f"the review is not finished: {(check.stderr or check.stdout).strip()}")
    print(check.stdout.strip())

    merged = verified(repo, base, rev, args, config["verify"])
    if args.dry_run:
        print(f"would merge {args.branch} as {merged[:12]}")
        return 0
    place = next((entry.splitlines()[0][len("worktree "):] for entry in git(repo, "worktree", "list", "--porcelain")
                  .split("\n\n") if f"branch refs/heads/{INTO}" in entry.splitlines()), None)
    if place:  # moves its files too, and stops if work there is in the way
        git(place, "merge", "--quiet", "--ff-only", merged)
    else:
        git(repo, "update-ref", f"refs/heads/{INTO}", merged, base)
    print(f"merged {args.branch} into {INTO}: {merged[:12]}" + (f", with the user's go in job {go}" if go else ""))
    push = subprocess.run(["git", "-C", repo, "push", "--quiet", "origin", f"refs/heads/{INTO}:refs/heads/{INTO}"],
                          capture_output=True, text=True)
    if push.returncode:
        print(f"merged here, NOT pushed: {push.stderr.strip()}", file=sys.stderr)
        return 3
    print(f"pushed {INTO}")
    return 0


def verified(repo: str, base: str, rev: str, args: argparse.Namespace, command: list[str]) -> str:
    """The merge commit of rev into base, once the project's gate passes on it, in a checkout of its own."""
    with tempfile.TemporaryDirectory() as folder:
        place = os.path.join(os.path.realpath(folder), "merged")
        git(repo, "worktree", "add", "--quiet", "--detach", place, base)
        try:
            git(place, "merge", "--quiet", "--no-ff", "-m", f"Merge branch '{args.branch}' into {INTO} (#{args.issue})", rev)
            merged = commit(place, "HEAD")
            try:
                run = subprocess.run(command, cwd=place, capture_output=True, text=True, errors="replace")
            except OSError as error:
                raise Refused(f"verify could not run: {error}") from None
            if run.returncode:
                raise Refused(f"verify failed on the merged result (exit {run.returncode}):\n"
                              + (run.stdout + run.stderr).strip()[-3000:])
            if commit(place, "HEAD") != merged or git(place, "status", "--porcelain", "--untracked-files=no"):
                raise Refused("verify changed what it was to judge: commit what it generates on the branch")
        finally:
            git(repo, "worktree", "remove", "--force", place)
    return merged


if __name__ == "__main__":
    sys.exit(main())
