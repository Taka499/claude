"""Merge a reviewed branch into develop without asking the user, when every condition below holds (plans 0047 and 0048).

    merge.py --repo R --branch B --issue N [--job J] [--dry-run]

A project opts in with .agent-merge.json, committed on develop:

    {"verify": ["uv", "run", "pytest"], "ask": ["billing/", "deploy/"]}

verify is the project's whole gate, as a list of words, run at the root of a fresh checkout of the merged result, so it
has to set up what it needs. ask lists further paths, a folder with its slash, whose change still takes the user's go.

What a merge into develop changes can be undone, so little takes the user's go. A project whose develop deploys or
publishes when it is pushed should not opt in.

It stops at the first condition that does not hold, and says which:
1. develop's own .agent-merge.json opts the project in. The branch's copy does not count.
2. develop is checked out, where this also finds the task board's settings; origin pushes where it fetches from; develop
   and the branch are here as they are on origin; and the branch is not itself a protected one.
3. The user's go is not needed, or given: the merge changes none of ASK or the project's own, nor a
   workflow that a push starts, which the push of develop would run, nor any CI where develop is the default branch,
   from which scheduled jobs run. Otherwise --job names the job in which the user approved it: one to
   approve, which holds up issue N and names the branch's commit in its title, by its first 12 characters.
4. The branch holds the claim on issue N, and no open issue, a job for the user included, blocks it.
5. verdict.py check passes: the review read all that would merge, and nothing is left to fix.
6. verify passes on the merge commit itself, made apart from any branch, and leaves no tracked file changed. Nothing of
   the branch runs before this, a hook included.
7. 2 to 5 still hold after verify, which can take long.
Then develop moves to that very commit, and is pushed. With --dry-run it stops before that.

The release of develop to main is never done here. Exit status: 0 merged, or would; 1 not merged, with the reason; 2 bad
usage; 3 merged here, but the push failed.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # -I leaves this file's folder off
import verdict
from verdict import Refused, answers, commit, git

INTO = "develop"
PROTECTED = ("main", "master", "develop")
CONFIG = ".agent-merge.json"
# Names in a path that say the change runs code on the user's machine, holds secrets, or sets these conditions. A folder
# ends in a slash.
ASK = (CONFIG, ".claude/", ".mcp.json", ".githooks/", ".husky/", "git-hooks/", "secrets/")
CI = ".github/"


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


def touched(paths: set[str], ask: list[str]) -> list[str]:
    """The paths that take the user's go: under one of the project's own, or with a part of ASK or a .env in them."""
    def needs(path: str) -> bool:
        parts = path.split("/")
        return parts[-1].startswith(".env") or any(
            name[:-1] in parts[:-1] if name.endswith("/") else name == parts[-1] for name in ASK) or any(
            path.startswith(name) if name.endswith("/") else path == name for name in ask)
    return sorted(path for path in paths if needs(path))


def on_push(workflow: str) -> bool:
    """Whether a push starts it: its `on`, up to the next key at the margin, names push as a key or an item."""
    text = re.sub(r"(^|\s)#.*", r"\1", workflow, flags=re.M)
    on = re.search(r"""^["']?on["']?\s*:(.*?)(?=^[\w"']|\Z)""", text, re.M | re.S)
    return bool(on and re.search(r"""(^|[\s\[{,"'])push(?=[\s\]},:"']|$)""", on[1]))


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
    place = next((entry.splitlines()[0][len("worktree "):] for entry in
                  git(args.repo, "worktree", "list", "--porcelain").split("\n\n")
                  if f"branch refs/heads/{INTO}" in entry.splitlines()), None)
    if place is None:
        raise Refused(f"no checkout has {INTO}: switch the main one to it")
    source, target = (git(place, "remote", "get-url", *push, "origin") for push in ((), ("--push", "--all")))
    if source != target:  # the branch may not be there yet, so this would publish it
        raise Refused(f"origin pushes to {target}, not only to where it fetches from, {source}")
    git(place, "fetch", "--quiet", "--prune", "origin")
    base = tip(place, INTO)
    config = settings(place, base)
    if args.branch in PROTECTED:
        raise Refused(f"{args.branch} is a protected branch, not a feature branch")
    rev = tip(place, args.branch)
    clean, tree = answers(place, "merge-tree", "--write-tree", base, rev)
    if not clean:
        raise Refused(f"{args.branch} conflicts with {INTO}: merge {INTO} into it first")
    merged = git(place, "commit-tree", tree, "-p", base, "-p", rev, "-m",
                 f"Merge branch '{args.branch}' into {INTO} (#{args.issue})")
    allowed(args, place, base, rev, merged, config)

    with tempfile.TemporaryDirectory() as folder:
        tried = os.path.join(os.path.realpath(folder), "merged")
        git(place, "worktree", "add", "--quiet", "--detach", tried, merged)
        try:
            verify(tried, merged, config["verify"])
        finally:
            git(place, "worktree", "remove", "--force", tried)
    git(place, "fetch", "--quiet", "--prune", "origin")
    said = allowed(args, place, base, rev, merged, config)
    if (tip(place, INTO), tip(place, args.branch)) != (base, rev):
        raise Refused(f"{INTO} or {args.branch} moved while verify ran: run this again")
    if git(place, "branch", "--show-current") != INTO:
        raise Refused(f"{place} is no longer on {INTO}")
    if args.dry_run:
        print(f"{said}\nwould merge {args.branch} as {merged[:12]}")
        return 0
    git(place, "merge", "--quiet", "--ff-only", merged)  # stops if work there is in the way
    if commit(place, f"refs/heads/{INTO}") != merged:
        print(f"merged here, NOT pushed: {INTO} has moved on from {merged[:12]}, which is what was tested", file=sys.stderr)
        return 3
    print(f"{said}\nmerged {args.branch} into {INTO}: {merged[:12]}")
    push = subprocess.run(["git", "-C", place, "push", "--quiet", "--no-follow-tags", "--no-recurse-submodules",
                           "origin", f"refs/heads/{INTO}:refs/heads/{INTO}"], capture_output=True, text=True)
    if push.returncode:
        print(f"merged here, NOT pushed: {push.stderr.strip()}", file=sys.stderr)
        return 3
    print(f"pushed {INTO}")
    return 0


def allowed(args: argparse.Namespace, place: str, base: str, rev: str, merged: str, config: dict) -> str:
    """Conditions 3 to 5; what they rest on, to be printed."""
    name, default = gh(place, "repo", "view", git(place, "remote", "get-url", "origin"), "--json",
                       "nameWithOwner,defaultBranchRef", "--jq", '"\\(.nameWithOwner) \\(.defaultBranchRef.name)"').split()
    holds = [line.split(" ", 2) for line in gh(
        place, "api", "--paginate", f"repos/{name}/issues/{args.issue}/dependencies/blocked_by", "--jq",
        '.[] | "\\(.number) \\(.state) \\(.title)"').splitlines()]
    changed = {path for path in git(place, "diff", "--no-renames", "--name-only", "-z", base, merged).split("\0") if path}
    workflows = git(place, "diff", "--no-renames", "--diff-filter=d", "--name-only", "-z", base, merged, "--",
                    CI + "workflows/").split("\0")
    pushed = [path for path in workflows
              if path.endswith((".yml", ".yaml")) and on_push(git(place, "show", f"{merged}:{path}"))]
    risky = sorted({*touched(changed, config["ask"] + [CI] * (default == INTO)), *pushed})
    if risky:
        why = "it takes the user's go: it changes " + ", ".join(risky)
        if args.job is None:
            raise Refused(f"{why}. File a job to approve it, holding up #{args.issue} and naming {rev[:12]} in its title, and"
                          " give it with --job")
        job = verdict.job_state(place, args.job)
        if (job["kind"], job["answer"]) != ("approve", "approve") or not any(
                number == str(args.job) and rev[:12] in title for number, _, title in holds):
            raise Refused(f"{why}. Job #{args.job} is not the user's approval of #{args.issue}: it is a job to"
                          f" {job['kind']}, answered {job['answer']}, and has to hold up that issue and name the commit, {rev[:12]}, in its title")
    holder = verdict.board(place, "holder", args.issue).rstrip("\n")
    if holder != f"{name}#{args.issue} {args.branch}":
        raise Refused(f"{args.branch} has to hold the claim on {name}#{args.issue}; the board says: {holder}")
    waits = [f"#{number} {title}" for number, state, title in holds if state == "open"]
    if waits:
        raise Refused(f"#{args.issue} waits for " + "; ".join(waits))
    check = subprocess.run([sys.executable, "-I", os.path.realpath(verdict.__file__), "--repo", place, "check", "--base",
                            base, "--rev", rev], capture_output=True, text=True)
    if check.returncode:
        raise Refused(f"the review is not finished: {(check.stderr or check.stdout).strip()}")
    return check.stdout.strip() + (f"\nwith the user's go in job #{args.job}" if risky else "")


def verify(tried: str, merged: str, command: list[str]) -> None:
    """The project's gate, on the merge commit, in a checkout of its own."""
    try:
        run = subprocess.run(command, cwd=tried, capture_output=True, text=True, errors="replace")
    except OSError as error:
        raise Refused(f"verify could not run: {error}") from None
    if run.returncode:
        raise Refused(f"verify failed on the merged result (exit {run.returncode}):\n"
                      + (run.stdout + run.stderr).strip()[-3000:])
    if commit(tried, "HEAD") != merged or git(tried, "status", "--porcelain", "--untracked-files=no"):
        raise Refused("verify changed what it was to judge: commit what it generates on the branch")


if __name__ == "__main__":
    sys.exit(main())
