"""Merge a pull request into develop without asking the user, when every condition below holds (plans 0047, 0048, 0050).

    merge.py --repo R --pr N [--dry-run]

A project opts in with .agent-merge.json, committed on develop:

    {"verify": ["uv", "run", "pytest"], "ask": ["billing/", "deploy/"]}

verify is the project's whole gate, as a list of words, run at the root of a fresh checkout of the merged result, so it
has to set up what it needs. ask lists further paths, a folder with its slash, whose change still takes the user's go.

What a merge into develop changes can be undone, so little takes the user's go. A project whose develop deploys or
publishes when it is pushed should not opt in.

It stops at the first condition that does not hold, and says which. The pull request then stays open, until the cause is
fixed or the user merges it:
1. develop's own .agent-merge.json opts the project in. The branch's copy does not count.
2. The pull request is open and no draft, and goes from a feature branch of this repository into develop, the default branch, so
   that GitHub closes its one issue. The branch is here as it is there.
3. The merge changes nothing that takes the user's go: ASK, or the project's own.
4. The branch holds the claim on that issue, and no open issue, a job for the user included, blocks it.
5. verdict.py check passes: the review read all that would merge, and nothing is left to fix.
6. verify passes on the merge commit, made apart from any branch, and leaves no tracked file changed.
7. 2 to 5 still hold after verify, which can take long, and develop has not moved.
Then GitHub merges it, and refuses if the branch has moved since. It cannot refuse because develop has, so where develop
moved in that moment, verify judges what GitHub made. With --dry-run it stops before the merge.

The release of develop to main is never done here. Exit status: 0 merged, or would; 1 not merged, with the reason; 2 bad
usage; 3 merged, or perhaps, with something the user has to hear.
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
from verdict import Refused, answers, commit, git

INTO = "develop"
PROTECTED = ("main", "master", "develop")
CONFIG = ".agent-merge.json"
# Names in a path that say the change runs code on the user's machine or in CI, holds secrets, or sets these conditions.
# A folder ends in a slash.
ASK = (CONFIG, ".claude/", ".mcp.json", ".githooks/", ".husky/", "git-hooks/", ".github/", "secrets/")
PULL = "state,isDraft,isCrossRepository,baseRefName,headRefName,headRefOid,closingIssuesReferences"


def gh(repo: str, *args: str) -> str:
    run = subprocess.run(["gh", *args], cwd=repo, capture_output=True, text=True, encoding="utf-8")
    if run.returncode:
        raise Refused(f"gh {' '.join(args)}: {run.stderr.strip()}")
    return run.stdout.strip()


def pull(repo: str, number: int) -> dict:
    return json.loads(gh(repo, "pr", "view", str(number), "--repo", origin(repo), "--json", PULL))


def origin(repo: str) -> str:
    return git(repo, "remote", "get-url", "origin")


def named(repo: str) -> list[str]:
    """The repository's name with its owner, and its default branch."""
    return gh(repo, "repo", "view", origin(repo), "--json", "nameWithOwner,defaultBranchRef", "--jq",
              '"\\(.nameWithOwner) \\(.defaultBranchRef.name)"').split()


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


def why(error: Exception) -> str:
    if isinstance(error, subprocess.CalledProcessError):
        return f"{' '.join(error.cmd)}: {(error.stderr or '').strip()}"
    return str(error)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--repo", required=True)
    parser.add_argument("--pr", required=True, type=int, help="the number of the pull request")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    os.environ.update(verdict.HISTORY)
    try:
        return merge(args.repo, args.pr, args.dry_run)
    except (Refused, subprocess.CalledProcessError) as error:
        print(f"not merged: {why(error)}", file=sys.stderr)
        return 1


def merge(repo: str, number: int, dry_run: bool) -> int:
    base = develop(repo)
    config = settings(repo, base)
    merged, said = allowed(repo, number, base, config)
    verify(repo, merged, config["verify"])
    rev = commit(repo, f"{merged}^2")
    name = named(repo)[0]
    again, said = allowed(repo, number, base, config)
    if (develop(repo), commit(repo, f"{again}^2")) != (base, rev):
        raise Refused(f"{INTO} or the branch moved while verify ran: run this again")
    print(said)
    if dry_run:
        print(f"would merge pull request #{number}")
        return 0
    try:  # this call merges at once or not at all, where gh pr merge can also leave it to happen later
        made = gh(repo, "api", "--method", "PUT", f"repos/{name}/pulls/{number}/merge", "-f", "merge_method=merge",
                  "-f", f"sha={rev}", "--jq", ".sha")
    except Refused as error:
        try:
            state = pull(repo, number)["state"]
        except Refused as silence:
            state = str(silence)
        if state == "OPEN":
            raise
        print(f"perhaps merged, look at pull request #{number}: {state}\n{error}", file=sys.stderr)
        return 3
    print(f"merged pull request #{number}: {made[:12]}")
    try:
        if made not in git(repo, "rev-list", f"{base}..{develop(repo)}").split():
            raise Refused(f"it is not in {INTO}")
        if git(repo, "rev-parse", f"{made}^{{tree}}") != git(repo, "rev-parse", f"{merged}^{{tree}}"):
            verify(repo, made, config["verify"])
    except (Refused, subprocess.CalledProcessError) as error:
        print(f"merged, but what GitHub made was not shown to pass: {why(error)}", file=sys.stderr)
        return 3
    return 0


def develop(repo: str) -> str:
    git(repo, "fetch", "--quiet", "origin", f"+refs/heads/{INTO}:refs/remotes/origin/{INTO}")  # whatever is configured
    return commit(repo, f"refs/remotes/origin/{INTO}")


def allowed(repo: str, number: int, base: str, config: dict) -> tuple[str, str]:
    """Conditions 2 to 5: the merge commit they were judged on, and what they rest on, to be printed."""
    name, default = named(repo)
    request = pull(repo, number)
    branch, rev = request["headRefName"], request["headRefOid"]
    if request["state"] != "OPEN" or request["isDraft"]:
        raise Refused(f"pull request #{number} is " + ("a draft" if request["isDraft"] else f"{request['state'].lower()} already"))
    if branch in PROTECTED or request["isCrossRepository"] or request["baseRefName"] != INTO or default != INTO:
        raise Refused(f"pull request #{number} has to go from a feature branch of {name} into {INTO}, its default branch")
    here = commit(repo, f"refs/heads/{branch}")
    if here != rev:
        raise Refused(f"{branch} is {here[:12]} here and {rev[:12]} on GitHub: pull or push first")
    closes = [issue["url"].split("/")[-4:] for issue in request["closingIssuesReferences"]]
    if len(closes) != 1 or "/".join(closes[0][:2]) != name:
        raise Refused(f"pull request #{number} has to close one issue of {name}: write Closes #N in its text")
    issue = closes[0][3]

    clean, tree = answers(repo, "merge-tree", "--write-tree", base, rev)
    if not clean:
        raise Refused(f"{branch} conflicts with {INTO}: merge {INTO} into it first")
    merged = git(repo, "commit-tree", tree, "-p", base, "-p", rev, "-m", f"Pull request #{number}, as tested")
    changed = git(repo, "diff", "--no-renames", "--name-only", "-z", base, merged).split("\0")
    risky = touched({path for path in changed if path}, config["ask"])
    if risky:
        raise Refused(f"it takes the user's go: it changes {', '.join(risky)}. Leave pull request #{number} to the user")

    holder = verdict.board(repo, "holder", int(issue)).rstrip("\n")
    if holder != f"{name}#{issue} {branch}":
        raise Refused(f"{branch} has to hold the claim on {name}#{issue}; the board says: {holder}")
    waits = gh(repo, "api", "--paginate", f"repos/{name}/issues/{issue}/dependencies/blocked_by", "--jq",
               '.[] | select(.state == "open") | "#\\(.number) \\(.title)"').splitlines()
    if waits:
        raise Refused(f"#{issue} waits for " + "; ".join(waits))
    check = subprocess.run([sys.executable, "-I", os.path.realpath(verdict.__file__), "--repo", repo, "check", "--base",
                            base, "--rev", rev], capture_output=True, text=True, encoding="utf-8")
    if check.returncode:
        raise Refused(f"the review is not finished: {(check.stderr or check.stdout).strip()}")
    return merged, check.stdout.strip()


def verify(repo: str, merged: str, command: list[str]) -> None:
    """The project's gate, on the merge commit, in a checkout of its own."""
    with tempfile.TemporaryDirectory() as folder:
        tried = os.path.join(os.path.realpath(folder), "merged")
        git(repo, "worktree", "add", "--quiet", "--detach", tried, merged)
        try:
            run = subprocess.run(command, cwd=tried, capture_output=True, text=True, encoding="utf-8", errors="replace")
            if run.returncode:
                raise Refused(f"verify failed on the merged result (exit {run.returncode}):\n"
                              + (run.stdout + run.stderr).strip()[-3000:])
            if commit(tried, "HEAD") != merged or git(tried, "status", "--porcelain", "--untracked-files=no"):
                raise Refused("verify changed what it was to judge: commit what it generates on the branch")
        except OSError as error:
            raise Refused(f"verify could not run: {error}") from None
        finally:
            git(repo, "worktree", "remove", "--force", tried)


if __name__ == "__main__":
    verdict.utf8_stdio()
    sys.exit(main())
