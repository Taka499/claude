"""Keep each /codex-review round where a merge script can ask whether Codex's review leaves anything open.

    verdict.py --repo R begin --snapshot DIR --base BASE
        step 2, just before Codex runs: register the round (R3) and write DIR/request.txt, the fixed part of its prompt
    verdict.py --repo R begin --snapshot DIR (--uncommitted [--only PATH...] | --base BASE --only PATH...)
        the same request for a review no merge relies on: the work not committed yet, or some paths; none is registered
    verdict.py --repo R record --snapshot DIR (--held [--moved-ref REF]... | --not-held WHY) [--no-answer]
        step 4b: save the round's result; prints its findings with their numbers (F12)
    verdict.py --repo R raise --round R3 --severity P1 --title T --evidence E --fix F
        a blocking finding read by hand in R3's answer or log, which an UNREAD finding asked for
    verdict.py --repo R reject --finding F12 --round R3 [--round R5]... --reason WHY
        step 5: a blocking finding that will not be fixed; the rounds are all those that raised it
    verdict.py --repo R check --base BASE [--rev REV]
        may REV merge into BASE, as far as Codex's review goes?
    verdict.py --repo R show --base BASE [--rev REV]  |  show --round R3
        the rounds and where each finding stands; or one round's answer and log

BASE is what the branch merges into. DIR is the snapshot folder of /codex-review: DIR/repo the clean clone Codex reads,
DIR/last.txt its final message (`codex exec -o`, in the shape of review-schema.json), DIR/review.txt its log and
DIR/sandbox.txt step 4's sandbox check.

The record is one SQLite file, codex-review/rounds.db in R's common git directory, so every worktree shares it and
nothing is committed. Each step saves all of its rows or none. Rows are only ever added: the database refuses an
update or a delete. The verdict and findings come from the final message, which Codex writes itself, never from the
log, where command output could imitate them.

What is open is never stored; every step works it out from the rounds (`standing`):
- The rounds are those that reviewed a commit REV would bring into BASE, on a branch merged into it included. The one
  that answers for REV is the newest that reviewed REV itself, or what REV is but for merges of BASE that git makes on
  its own, with no hand in them (`covered`).
- A round RAISES a finding by reporting it as P1 or P2, or by marking an earlier one NOT FIXED. An answer that is not
  wholly in the schema's shape, or a run that ended without one, raises one more, UNREAD: something in it may have been
  lost, so it has to be read.
- A finding is closed by a reason for rejecting it, which covers the raises it names and no later one, or by the round
  that answers for REV marking it FIXED (or FIXED DIFFERENTLY), having been asked about every raise of it. Every round
  is asked about all that are not rejected, so a fix undone since is seen. Nothing else closes one: not silence, not
  what an older round said, not a claim that a commit fixes it.
`check` passes when no round has begun without a result; the round that answers for REV held its sandbox, was in
shape, and reviewed the diff from where the branch leaves BASE as BASE now stands (`why_not`); no finding is open; and
REV merges into BASE without conflict. It answers for the moment it runs: merge at once, and the commits it names.

It resists honest mistakes, rounds run side by side, interrupted steps and answers off the schema. It is not
tamper-proof against a process that rewrites the record or the snapshot on purpose, and a rewritten history (an amend,
a rebase) starts the branch's review afresh.

Exit status: 0 done or passing; 1 refused, or `check` failing, with the reason; 2 bad usage; 3 `check` found no round
of REV itself. Plan 0046, issue #78.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shlex
import sqlite3
import subprocess
import sys
import tempfile
import urllib.parse
from typing import TextIO

SEVERITIES = ("P1", "P2", "P3", "UNVERIFIED")
STATES = ("FIXED", "NOT FIXED", "FIXED DIFFERENTLY")
VERDICTS = ("LGTM", "CHANGES REQUESTED", "INCOMPLETE")
TEXTS = ("title", "evidence", "fix")
NUMBER = r"[1-9][0-9]{0,8}"
NONE_COVERS = 3

REQUEST = """\
Review ONLY the change described below in this repository ({where}).
To see it: {how}. Read surrounding files for context. Do NOT modify anything, and do not commit.

Report every finding in this one pass, and with each one every other place the same mistake occurs.
Give each a severity: P1 (must fix), P2 (should fix before merge) or P3 (a nit).
For each, evidence: a command you ran and what it printed, a chain of file:line references that proves it, or a rule
quoted from the repository; and fix: the smallest change that resolves it. A finding you cannot back with evidence has
severity UNVERIFIED, and does not block.

{earlier}

Your final answer is JSON in the schema you were given. Set verdict to INCOMPLETE when you could not read all of the
change: the command above failed or was cut short, or the change points to something you do not have, such as a
file kept elsewhere. Otherwise set it to CHANGES REQUESTED for an evidenced P1 or P2, or an earlier finding that is NOT
FIXED, and to LGTM when there is none.

"""
# The commits themselves are judged, as git-hooks/pre-push does: no replacement, graft or cache of their parents.
HISTORY = {"GIT_NO_REPLACE_OBJECTS": "1", "GIT_GRAFT_FILE": os.devnull}
GIT = ("git", "-c", "core.commitGraph=false", "-c", "advice.graftFileDeprecated=false")
# Whatever the repository's settings hide is shown, and a path is a name, not a pattern.
DIFF = "git --literal-pathspecs diff --ignore-submodules=none --no-ext-diff --no-textconv"
STATUS = "git --literal-pathspecs status --short --untracked-files=all"
NO_EARLIER = "There are no earlier findings: leave `earlier` empty."
EARLIER = """Earlier findings of this branch. Give each its status under `earlier`, by its number: FIXED, NOT FIXED or FIXED
DIFFERENTLY, with a note: what is still open and the evidence for it, or what settles it. One you see as still open is
NOT FIXED there, not a new finding.
"""

TABLES = ("round", "result", "finding", "offered", "status", "rejection")
SCHEMA = [
    """create table round (
        id integer primary key,
        begun text not null,
        snapshot text not null unique,
        head text not null,              -- the reviewed commit
        base text not null               -- where its diff starts: the merge base of head and the branch it merges into
    ) strict""",
    """create table result (                -- none yet: the round is still running, or was interrupted
        round integer primary key references round,
        recorded text not null,
        not_held text not null,          -- why its sandbox was not shown to hold; empty when it was
        verdict text,                    -- null when the answer gives none
        trouble text not null,           -- why the answer does not count; empty when it does
        message text not null,
        log text not null
    ) strict""",
    f"""create table finding (
        id integer primary key,
        round integer not null references result,
        severity text not null check (severity in {SEVERITIES + ("UNREAD",)}),
        title text not null,
        evidence text not null,
        fix text not null
    ) strict""",
    """create table offered (               -- the raises a round was asked about
        round integer not null references round,
        finding integer not null references finding,
        raised_by integer not null references result,
        primary key (round, finding, raised_by)
    ) strict""",
    f"""create table status (
        round integer not null references result,
        finding integer not null references finding,
        state text not null check (state in {STATES}),
        note text not null,
        primary key (round, finding)
    ) strict""",
    """create table rejection (
        finding integer not null references finding,
        raised_by integer not null references result,
        recorded text not null,
        reason text not null check (trim(reason) <> ''),
        primary key (finding, raised_by)
    ) strict""",
    """create view raised as
        select id as finding, round from finding where severity in ('P1', 'P2', 'UNREAD')
        union all select finding, round from status where state = 'NOT FIXED'""",
    *(f"""create trigger {table}_{verb} before {verb} on {table}
        begin select raise(abort, 'the review record only grows'); end"""
      for table in TABLES for verb in ("update", "delete")),
    "pragma user_version = 1",
]
# Every raise by a round in `here`, and whether it is rejected, or marked fixed by the round `answering`, which was asked
# about it.
STANDING = """
    select finding.id, finding.severity, finding.title, raised.round, rejection.reason,
           exists (select 1 from status join offered using (round, finding)
                   where status.round = :answering and status.finding = raised.finding
                     and offered.raised_by = raised.round and status.state <> 'NOT FIXED') as fixed
    from raised join here using (round) join finding on finding.id = raised.finding
         left join rejection on rejection.finding = raised.finding and rejection.raised_by = raised.round
    order by finding.id, raised.round"""


class Refused(Exception):
    pass


def read(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except FileNotFoundError:
        return None


def git(repo: str, *args: str) -> str:
    return subprocess.run([*GIT, "-C", repo, *args], capture_output=True, text=True, check=True).stdout.strip()


def answers(repo: str, *args: str, env: dict | None = None) -> tuple[bool, str]:
    """A git command whose exit status 0 or 1 is its answer; any other (a bad name, a broken repository) stops us."""
    result = subprocess.run([*GIT, "-C", repo, *args], capture_output=True, text=True, env=env)
    if result.returncode not in (0, 1):
        raise Refused(f"git {' '.join(args)}: {result.stderr.strip()}")
    return result.returncode == 0, result.stdout.strip()


def commit(repo: str, rev: str) -> str:
    found, sha = answers(repo, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}")
    if not found:
        raise Refused(f"{rev!r} is not a commit in {repo}")
    return sha


def is_ancestor(repo: str, older: str, newer: str) -> bool:
    return answers(repo, "merge-base", "--is-ancestor", older, newer)[0]


def merge_bases(repo: str, one: str, other: str) -> list[str]:
    return answers(repo, "merge-base", "--all", one, other)[1].split()


def merged_tree(repo: str, one: str, other: str) -> str | None:
    """The tree git makes of merging two commits on its own; None when they conflict. The objects it makes go to a
    folder of their own: in the repository, step 4 of a review running meanwhile would list them."""
    objects = git(repo, "rev-parse", "--path-format=absolute", "--git-path", "objects")
    with tempfile.TemporaryDirectory() as scratch:
        env = dict(os.environ, GIT_OBJECT_DIRECTORY=scratch, GIT_ALTERNATE_OBJECT_DIRECTORIES=objects)
        clean, tree = answers(repo, "merge-tree", "--write-tree", one, other, env=env)
    return tree if clean else None


def refs(repo: str) -> str:
    return git(repo, "for-each-ref", "--format=%(refname) %(objectname)")


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def printable(text: str) -> str:
    """One line with no control characters: a title comes from a model and goes to a terminal and a prompt."""
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


# The record

def open_record(repo: str, write: bool = False) -> sqlite3.Connection | None:
    """The repository's record; None when there is none and nothing is to be written."""
    directory = os.path.join(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir"), "codex-review")
    path = os.path.join(directory, "rounds.db")
    if write:
        os.makedirs(directory, exist_ok=True)
    elif not os.path.exists(path):
        return None
    db = sqlite3.connect(f"file:{urllib.parse.quote(path)}?mode={'rwc' if write else 'ro'}", uri=True, timeout=30,
                         isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("pragma foreign_keys = on")
    if write:
        db.execute("begin immediate")  # held until the step commits: one writer at a time, all or nothing
        if db.execute("pragma user_version").fetchone()[0] == 0:
            for statement in SCHEMA:
                db.execute(statement)
    else:
        db.execute("begin")  # every read of the step sees one state of the record
    version = db.execute("pragma user_version").fetchone()[0]
    if version == 0:
        return None  # created by a step that then saved nothing
    if version != 1:
        raise Refused(f"{path} has version {version}, which this verdict.py does not read")
    return db


def unique_keys(pairs: list[tuple[str, object]]) -> dict:
    """json.loads keeps the last of a repeated key; a reader that kept the first would see another message."""
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)):
        raise ValueError("a repeated key")
    return dict(pairs)


def add_status(statuses: dict[int, tuple[str, str]], number: int, state: str, note: str) -> None:
    """Of two statuses for one finding, NOT FIXED wins, and both notes of two of those are kept."""
    before, noted = statuses.get(number, ("", ""))
    if before == state == "NOT FIXED":
        note = "; ".join(part for part in (noted, note) if part)
    if state == "NOT FIXED" or before != "NOT FIXED":
        statuses[number] = (state, note)


def parse(last: str) -> dict:
    """The verdict, findings and statuses in a final message, and the trouble with it: anything off the shape of
    review-schema.json. Checked here too, since a schema is a request to the model. What is in shape is kept even
    when something else is not."""
    trouble: list[str] = []
    findings: list[tuple[str, str, str, str]] = []
    statuses: dict[int, tuple[str, str]] = {}
    try:
        data = json.loads(last, object_pairs_hook=unique_keys)
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict):
        return {"verdict": None, "trouble": ["the final message is not a JSON object with each key once"],
                "findings": findings, "statuses": statuses}
    if set(data) != {"earlier", "findings", "verdict"}:
        trouble.append(f"its fields are {sorted(data)}, not earlier, findings and verdict")
    verdict = data.get("verdict") if data.get("verdict") in VERDICTS else None
    if verdict is None:
        trouble.append(f"its verdict is {data.get('verdict')!r}")
    elif verdict == "INCOMPLETE":
        trouble.append("Codex could not read all of the change")
    for key, fields in (("findings", {"severity", "title", "evidence", "fix"}), ("earlier", {"id", "status", "note"})):
        items = data.get(key)
        if not isinstance(items, list):
            trouble.append(f"{key} is not a list")
            continue
        for item in items:
            if not isinstance(item, dict) or set(item) != fields \
                    or not all(isinstance(value, str) and printable(value) for value in item.values()):
                trouble.append(f"an entry of {key} is not in the schema's shape: {str(item)[:60]}")
                if key == "findings" and isinstance(item, dict) and item.get("severity") in SEVERITIES:
                    findings.append((item["severity"], *(printable(str(item.get(f, ""))) for f in TEXTS)))
                elif key == "earlier" and isinstance(item, dict) and item.get("status") == "NOT FIXED" \
                        and re.fullmatch(f"F{NUMBER}", str(item.get("id"))):
                    add_status(statuses, int(item["id"][1:]), "NOT FIXED", printable(str(item.get("note", ""))))
            elif key == "findings":
                if item["severity"] in SEVERITIES:
                    findings.append((item["severity"], *(printable(item[f]) for f in TEXTS)))
                else:
                    trouble.append(f"a finding has severity {item['severity']!r}")
            elif not re.fullmatch(f"F{NUMBER}", item["id"]) or item["status"] not in STATES:
                trouble.append(f"earlier gives {item['id']!r} the status {item['status']!r}")
            else:
                number = int(item["id"][1:])
                if number in statuses:
                    trouble.append(f"{item['id']} has two statuses")
                add_status(statuses, number, item["status"], printable(item["note"]))
    if verdict == "CHANGES REQUESTED" and not any(state == "NOT FIXED" for state, _ in statuses.values()) \
            and not any(severity in ("P1", "P2") for severity, *_ in findings):
        trouble.append("CHANGES REQUESTED with nothing marked P1, P2 or NOT FIXED, so nothing says what is open")
    return {"verdict": verdict, "trouble": trouble, "findings": findings, "statuses": statuses}


# What the record says about a branch

def why_not(repo: str, entry: sqlite3.Row, base: str) -> str | None:
    """Why `check` cannot rely on a round for a merge into base; None when it can."""
    if entry["recorded"] is None:
        return f"it has no result yet ({entry['snapshot']})"
    bases = merge_bases(repo, base, entry["head"])
    if bases != [entry["base"]]:
        return (f"its diff starts from {entry['base'][:12]}, and the branch now leaves the merge target at"
                f" {', '.join(sha[:12] for sha in bases) or 'no commit'}, so the merge would change what it did not see")
    if entry["not_held"]:
        return f"its sandbox was not shown to hold: {entry['not_held']}"
    if entry["trouble"]:
        return f"inconclusive: {entry['trouble']}"
    return None


def rounds_of(db: sqlite3.Connection | None, repo: str, base: str, rev: str) -> list[sqlite3.Row]:
    """The rounds that reviewed a commit rev would bring into base, in the order they began."""
    if db is None:
        return []
    if git(repo, "rev-parse", "--is-shallow-repository") == "true":
        raise Refused("this repository's history is cut short (a shallow fetch), so it may hide a round: run"
                      " git fetch --unshallow")
    brought = set(git(repo, "rev-list", f"{base}..{rev}").split())
    rows = db.execute("select id, begun, snapshot, head, base, recorded, not_held, verdict, trouble"
                      " from round left join result on result.round = round.id order by id")
    return [row for row in rows if row["head"] in brought]


def standing(db: sqlite3.Connection | None, rounds: list[sqlite3.Row], answering: int | None) -> list[dict]:
    """Every finding those rounds raised: whether it is open, rejected or fixed, and the rounds whose raise of it is in
    that state. `answering` is the round whose word on a fix is taken."""
    if db is None:
        return []
    db.execute("create temp table if not exists here (round integer primary key)")
    db.execute("delete from temp.here")
    db.executemany("insert into temp.here values (?)", [(entry["id"],) for entry in rounds])
    found: dict[int, dict] = {}
    for row in db.execute(STANDING, {"answering": answering}):
        item = found.setdefault(row["id"], {"id": row["id"], "label": f"F{row['id']} [{row['severity']}] {row['title']}",
                                            "severity": row["severity"], "open": [], "fixed": [], "rejected": [], "reasons": {}})
        if row["reason"] is not None:
            item["rejected"].append(row["round"])
            item["reasons"].setdefault(row["reason"], []).append(f"R{row['round']}")
        else:
            item["fixed" if row["fixed"] else "open"].append(row["round"])
    for item in found.values():
        item["raised"] = unrejected(db, item["id"])
        item["state"] = "open" if item["open"] else "fixed" if item["fixed"] else "rejected"
    return list(found.values())


def unrejected(db: sqlite3.Connection, finding: int) -> list[int]:
    """Every round whose raise of a finding stands unrejected, on whatever branch: those a rejection must name."""
    return [row["round"] for row in db.execute(
        "select round from raised left join rejection on rejection.finding = raised.finding"
        " and rejection.raised_by = raised.round where raised.finding = ? and reason is null order by round", (finding,))]


def answers_for(repo: str, rounds: list[sqlite3.Row], base: str, rev: str) -> sqlite3.Row | None:
    """The newest of those rounds that reviewed rev, or what rev is but for clean merges of base."""
    commits = covered(repo, base, rev)
    own = [entry for entry in rounds if entry["head"] in commits]
    return own[-1] if own else None


def relied_on(repo: str, rounds: list[sqlite3.Row], base: str, rev: str) -> tuple[sqlite3.Row | None, str]:
    """The round whose word on rev is taken; or none, and why, the reason empty when no round reviewed rev."""
    for entry in rounds:
        if entry["recorded"] is None:
            return None, (f"round R{entry['id']} has begun and has no result: {entry['snapshot']}. Record it; if it was"
                          " interrupted, with --not-held and --no-answer")
    last = answers_for(repo, rounds, base, rev)
    reason = last and why_not(repo, last, base)
    return (None, f"round R{last['id']}: {reason}") if reason else (last, "")


def covered(repo: str, base: str, rev: str) -> list[str]:
    """The commits whose review is a review of rev: rev, and back from it past each merge of a commit base contains
    that is exactly what git makes of its two parents on its own."""
    commits = [rev]
    while True:
        parents = git(repo, "rev-list", "--parents", "-n", "1", commits[-1]).split()[1:]
        if len(parents) != 2 or not is_ancestor(repo, parents[1], base):
            return commits
        if merged_tree(repo, *parents) != git(repo, "rev-parse", f"{commits[-1]}^{{tree}}"):
            return commits
        commits.append(parents[0])


def line(item: dict) -> str:
    """Where a finding stands, and every round that a rejection of it must name."""
    rejected = item["state"] == "rejected"
    by = ", ".join(f"R{number}" for number in item["rejected" if rejected else "raised"])
    more = "; raised again on another branch, by " + ", ".join(f"R{number}" for number in item["raised"]) \
        if rejected and item["raised"] else ""
    reasons = item["reasons"]
    why = "; ".join(reason if len(reasons) == 1 else f"{reason} ({', '.join(of)})" for reason, of in reasons.items())
    return f"  {item['label']} ({by}): {item['state']}" + (f", {why}" if rejected else "") + more


def as_begun(clone: str, head: str) -> bool:
    """Whether the snapshot Codex read is still there and clean at head."""
    try:
        return commit(clone, "HEAD") == head and not git(clone, "status", "--porcelain", "--untracked-files=all")
    except (Refused, subprocess.CalledProcessError):
        return False


def in_full(db: sqlite3.Connection, item: dict) -> str:
    """A finding as the next round is asked about it: what was said of it, not its title alone."""
    row = db.execute("select round, evidence, fix from finding where id = ?", (item["id"],)).fetchone()
    lines = [item["label"], f"  evidence (R{row['round']}): {row['evidence']}", f"  fix proposed: {row['fix']}"]
    for said in db.execute("select round, note from status where finding = ? and state = 'NOT FIXED' order by round",
                           (item["id"],)):
        if said["round"] in item["open"]:
            lines.append(f"  NOT FIXED, said R{said['round']}: {said['note']}")
    return "\n".join(lines)


# The steps

def content(path: str) -> bytes | str | None:
    """What is at path: a file's bytes, where a link points; None for anything else, or nothing."""
    if os.path.islink(path):
        return os.readlink(path)
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as handle:
        return handle.read()


def copied(repo: str, snapshot: str, paths: list[str]) -> str:
    """The untracked files step 2 copied into the snapshot, those under some paths only if any are given. Asked of the
    clone, git would leave out any that the clone's own ignore rules name. Each is a JSON string: a name can hold a line
    break, which must not become a line of the prompt."""
    try:
        with open(os.path.join(snapshot, "untracked.list"), "rb") as handle:
            names = [os.fsdecode(name) for name in handle.read().split(b"\0") if name]
    except FileNotFoundError:
        raise Refused("step 2 has not copied the uncommitted work (untracked.list)") from None
    for name in names:
        if content(os.path.join(repo, name)) != content(os.path.join(snapshot, "repo", name)):
            raise Refused(f"{json.dumps(name)} changed while it was copied: start again with a fresh snapshot")
    under = [(os.path.normpath(path), path.endswith("/")) for path in paths]
    return ", ".join(json.dumps(name) for name in names if not under or any(
        path == "." or name.startswith(path + "/") or (name == path and not folder) for path, folder in under))


def claim(snapshot: str) -> TextIO:
    """The request file, opened by the first begin in a snapshot and refused to any other."""
    try:
        return open(os.path.join(snapshot, "request.txt"), "x", encoding="utf-8")
    except FileExistsError:
        raise Refused("this snapshot already has its request: take a fresh one for another run") from None


def cmd_begin(args: argparse.Namespace) -> int:
    snapshot = os.path.realpath(args.snapshot)
    clone = os.path.join(snapshot, "repo")
    if not os.path.isdir(snapshot):
        raise Refused(f"there is no snapshot folder {snapshot}")
    only = f" -- {shlex.join(args.only)}" if args.only else ""
    where, earlier, said, db = clone, NO_EARLIER, "a review no merge can rely on; nothing is registered", None
    if args.uncommitted:
        if os.path.isdir(clone):
            how = f"`{DIFF} HEAD{only}`, and these untracked files, as JSON strings: {copied(args.repo, snapshot, args.only) or 'none'}"
        elif answers(args.repo, "rev-parse", "--verify", "--quiet", "HEAD")[0]:
            raise Refused(f"{snapshot} holds no clone: step 2 has not finished there")
        else:  # a repository with no commit, reviewed in place
            where = os.path.realpath(args.repo)
            how = (f"`{STATUS}{only}`, `{DIFF} --cached{only}`, `{DIFF}{only}`, and each untracked file the first one"
                   " lists")
        request = claim(snapshot)
    else:
        head, target = commit(clone, "HEAD"), commit(args.repo, args.base)
        commit(args.repo, head)  # the reviewed commit must be one of this repository's
        if git(clone, "status", "--porcelain", "--untracked-files=all"):
            raise Refused("the snapshot holds uncommitted work, which is not what merges: commit it first, or begin"
                          " with --uncommitted")
        if is_ancestor(args.repo, head, target):
            raise Refused(f"{args.base} already contains {head[:12]}: there is nothing to review")
        bases = merge_bases(args.repo, target, head)
        if len(bases) != 1:
            raise Refused(f"the branch and {args.base} have {len(bases)} merge bases, so no one diff shows what would"
                          f" merge: merge {args.base} into the branch first")
        base = bases[0]
        # Codex is to run this in the clone, under the same settings: one that breaks it stops the round here.
        diff = subprocess.run([*GIT, "-C", clone, *DIFF.split()[1:], "--raw", "--patch", base, head, "--",
                               *args.only], capture_output=True, text=True, errors="replace", check=True).stdout
        if re.search(r"^:(160000|[0-9]+ 160000) ", diff, re.M):
            raise Refused("the branch changes a submodule, and the snapshot does not hold a submodule's commits: a"
                          " person has to review this merge")
        how = f"`{DIFF} {base} {head}{only}`" + ("" if only else ", the whole of it")
        request = claim(snapshot)
        if not only:
            db = open_record(args.repo, write=True)
            number = db.execute("insert into round (begun, snapshot, head, base) values (?, ?, ?, ?)",
                                (now(), snapshot, head, base)).lastrowid
            rounds = rounds_of(db, args.repo, target, head)
            asked = [item for item in standing(db, rounds, None) if item["open"] and item["severity"] != "UNREAD"]
            db.executemany("insert into offered values (?, ?, ?)",
                           [(number, item["id"], raised) for item in asked for raised in item["open"]])
            earlier = EARLIER + "\n".join(in_full(db, item) for item in asked) if asked else NO_EARLIER
            said = f"round R{number} on {head[:12]}, from {base[:12]}; earlier findings asked about: {len(asked)}"
    with request:
        request.write(REQUEST.format(where=where, how=how, earlier=earlier))
    for name, text in (("refs.txt", refs(args.repo) + "\n"), ("started", "")):
        with open(os.path.join(snapshot, name), "w", encoding="utf-8") as handle:
            handle.write(text)
    if db:
        db.execute("commit")
    print(f"began {said}")
    return 0


def cmd_record(args: argparse.Namespace) -> int:
    snapshot = os.path.realpath(args.snapshot)
    db = open_record(args.repo, write=True)
    entry = db.execute("select id, head, message from round left join result on result.round = round.id"
                       " where snapshot = ?", (snapshot,)).fetchone()
    if entry is None:
        raise Refused(f"no round was begun for {snapshot}")
    log, last = (read(os.path.join(snapshot, name)) for name in ("review.txt", "last.txt"))
    if entry["message"] is not None:
        if entry["message"] == (last or ""):
            print(f"round R{entry['id']} is already recorded")
            return 0
        raise Refused(f"round R{entry['id']} is already recorded, with another answer: take a fresh snapshot and run"
                      " Codex again")
    if not last and not args.no_answer:
        raise Refused("last.txt is missing or empty: Codex is still running, or ended without an answer. Only if it has ended,"
                      " add --no-answer")
    if args.held:
        if log is None or (read(os.path.join(snapshot, "sandbox.txt")) or "").strip() != "yes":
            raise Refused("step 4's sandbox check did not say it held (sandbox.txt, review.txt): use --not-held")
        before = read(os.path.join(snapshot, "refs.txt"))
        written = read(os.path.join(snapshot, "written.txt")) or ""
        if before is None or written.splitlines()[-1:] != ["LISTED"]:
            raise Refused("step 4 has not listed all that was written (written.txt, refs.txt): finish it, or use"
                          " --not-held")
        moved = {ref.split()[0] for ref in set(before.splitlines()) ^ set(refs(args.repo).splitlines()) if ref}
        if moved - set(args.moved_ref):
            raise Refused("moved since the round began: " + ", ".join(sorted(moved - set(args.moved_ref))) + "\nName"
                          " each one you can explain with --moved-ref, or use --not-held")
    result = parse(last) if last else {"verdict": None, "trouble": [], "findings": [], "statuses": {}}
    trouble = result["trouble"]
    if last and not as_begun(os.path.join(snapshot, "repo"), entry["head"]):
        trouble.append("the snapshot is gone, or not as it was when the round began")
    asked = {row["finding"] for row in db.execute("select finding from offered where round = ?", (entry["id"],))}
    for finding in sorted(set(result["statuses"]) - asked):
        trouble.append(f"it gives a status to F{finding}, which it was not asked about")
        del result["statuses"][finding]
    if trouble:
        result["findings"].append(("UNREAD", printable(f"the answer of round R{entry['id']} is off its contract, so"
                                                       f" read it whole: {'; '.join(trouble)}"), "", ""))
    elif not last:
        result["findings"].append(("UNREAD", f"round R{entry['id']} ended without an answer, " + (
            "so read its log" if log else "and its log is gone, with whatever it had found"), "", ""))
    db.execute("insert into result values (?, ?, ?, ?, ?, ?, ?)",
               (entry["id"], now(), "" if args.held else printable(args.not_held), result["verdict"],
                printable("; ".join(trouble)) if last else "Codex gave no answer", last or "", log or ""))
    print(f"recorded round R{entry['id']} on {entry['head'][:12]}:"
          f" {'INCONCLUSIVE' if trouble or not last else result['verdict']}")
    for found in result["findings"]:
        print(f"  F{add_finding(db, entry['id'], *found)} [{found[0]}] {found[1]}")
    for finding, (state, note) in result["statuses"].items():
        db.execute("insert into status values (?, ?, ?, ?)", (entry["id"], finding, state, note))
        print(f"  F{finding} {state}: {note}")
    for finding in sorted(asked - set(result["statuses"])):
        print(f"  F{finding}: no status, so it stays open")
    db.execute("commit")
    return 0


def add_finding(db: sqlite3.Connection, number: int, severity: str, title: str, evidence: str, fix: str) -> int:
    return db.execute("insert into finding (round, severity, title, evidence, fix) values (?, ?, ?, ?, ?)",
                      (number, severity, title, evidence, fix)).lastrowid


def cmd_raise(args: argparse.Namespace) -> int:
    db = open_record(args.repo, write=True)
    if not db.execute("select 1 from finding where round = ? and severity = 'UNREAD'", (args.round,)).fetchone():
        raise Refused(f"there is no round R{args.round} whose answer had to be read by hand (UNREAD)")
    finding = add_finding(db, args.round, args.severity, *(printable(getattr(args, name)) for name in TEXTS))
    db.execute("commit")
    print(f"raised F{finding} [{args.severity}] {printable(args.title)}, as a finding of round R{args.round}")
    return 0


def cmd_reject(args: argparse.Namespace) -> int:
    db = open_record(args.repo, write=True)
    still = unrejected(db, args.finding)
    if not still:
        raise Refused(f"F{args.finding} is already rejected, or is not a blocking finding of any round")
    if set(args.round) != set(still):
        raise Refused(f"F{args.finding} was raised by {', '.join(f'R{n}' for n in still)}: read what each says of it"
                      " (show --round), then name exactly those")
    db.executemany("insert into rejection values (?, ?, ?, ?)",
                   [(args.finding, number, now(), printable(args.reason)) for number in still])
    db.execute("commit")
    print(f"rejected F{args.finding}")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    base, rev = commit(args.repo, args.base), commit(args.repo, args.rev)
    db = open_record(args.repo)
    rounds = rounds_of(db, args.repo, base, rev)
    last, reason = relied_on(args.repo, rounds, base, rev)
    if reason:
        raise Refused(reason)
    if last is None:
        print(f"no Codex round reviewed {args.rev} ({rev[:12]})" + (
            f"; the newest of the {len(rounds)} before it, R{rounds[-1]['id']}, reviewed {rounds[-1]['head'][:12]}"
            if rounds else ""), file=sys.stderr)
        return NONE_COVERS
    found = standing(db, rounds, last["id"])
    if any(item["open"] for item in found):
        raise Refused("\n".join([f"round R{last['id']}: {last['verdict']}"] + [line(i) for i in found if i["open"]]))
    if merged_tree(args.repo, base, rev) is None:
        raise Refused(f"{args.rev} conflicts with {args.base}: merge {args.base} into it, then have the result reviewed")
    print(f"round R{last['id']}, on {last['head'][:12]}: {last['verdict']}; nothing open. {rev} may merge into {base}")
    for item in found:
        print(line(item))
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    db = open_record(args.repo)
    if args.round is not None:
        row = db and db.execute("select message, log from result where round = ?", (args.round,)).fetchone()
        if not row:
            raise Refused(f"there is no result of a round R{args.round}")
        for item in db.execute("select id, severity, title, evidence, fix from finding where round = ?", (args.round,)):
            print(f"F{item['id']} [{item['severity']}] {item['title']}\n  evidence: {item['evidence']}\n"
                  f"  fix proposed: {item['fix']}")
        print(f"\n---- Codex's answer ----\n{row['message']}\n\n---- Codex's log ----\n{row['log']}")
        return 0
    base, rev = commit(args.repo, args.base), commit(args.repo, args.rev)
    rounds = rounds_of(db, args.repo, base, rev)
    for entry in rounds:
        reason = why_not(args.repo, entry, base)
        print(f"R{entry['id']} {entry['begun']} on {entry['head'][:12]}: {entry['verdict'] or 'no verdict'}"
              f"{'; cannot be relied on: ' + reason if reason else ''}")
    last, reason = relied_on(args.repo, rounds, base, rev)
    print(f"R{last['id']} answers for {rev[:12]}" if last else
          f"no round answers for {rev[:12]}: {reason or 'none reviewed it'}")
    for item in standing(db, rounds, last and last["id"]):
        print(line(item))
    return 0


def numbered(letter: str):
    def number(text: str) -> int:
        if not re.fullmatch(letter + NUMBER, text):
            raise argparse.ArgumentTypeError(f"{text!r} is not a number like {letter}3")
        return int(text[1:])
    return number


def path(text: str) -> str:
    if not text.isprintable():
        raise argparse.ArgumentTypeError(f"{text!r} cannot be written into the prompt as it is: review the folder it is in")
    return text


def said(text: str) -> str:
    if not printable(text):
        raise argparse.ArgumentTypeError("it needs its text")
    return text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--repo", default=".")
    steps = parser.add_subparsers(dest="step", required=True)
    names = ("begin", "record", "raise", "reject", "check", "show")
    begin, record, raised, reject, check, show = (steps.add_parser(name) for name in names)
    for step in (begin, record):
        step.add_argument("--snapshot", required=True, type=said, help="the review's snapshot folder")
    scope = begin.add_mutually_exclusive_group(required=True)
    scope.add_argument("--uncommitted", action="store_true", help="the work not committed yet; nothing is registered")
    begin.add_argument("--only", nargs="+", default=[], metavar="PATH", type=path, help="these paths; nothing is registered")
    sandbox = record.add_mutually_exclusive_group(required=True)
    sandbox.add_argument("--held", action="store_true", help="step 4 said SANDBOX HELD, and you explained every write")
    sandbox.add_argument("--not-held", type=said, metavar="WHY")
    record.add_argument("--moved-ref", action="append", default=[], help="a ref that moved meanwhile, explained")
    record.add_argument("--no-answer", action="store_true", help="the run has ended, and last.txt is missing or empty")
    raised.add_argument("--round", required=True, type=numbered("R"), help="the round it was read in")
    raised.add_argument("--severity", required=True, choices=("P1", "P2"))
    for name in TEXTS:
        raised.add_argument(f"--{name}", required=True, type=said)
    reject.add_argument("--finding", required=True, type=numbered("F"))
    reject.add_argument("--round", required=True, type=numbered("R"), action="append", help="a round that raised it")
    reject.add_argument("--reason", required=True, type=said, help="why it will not be fixed")
    which = show.add_mutually_exclusive_group(required=True)
    which.add_argument("--round", type=numbered("R"), help="print this round's answer and log")
    for step in (scope, check, which):
        step.add_argument("--base", required=step is check, help="what the branch merges into")
    for step in (check, show):
        step.add_argument("--rev", default="HEAD")
    args = parser.parse_args(argv)
    os.environ.update(HISTORY)
    try:
        return {"begin": cmd_begin, "record": cmd_record, "raise": cmd_raise, "reject": cmd_reject, "check": cmd_check,
                "show": cmd_show}[args.step](args)
    except Refused as refusal:
        print(refusal, file=sys.stderr)
    except sqlite3.Error as error:
        print(f"the review record: {error}", file=sys.stderr)
    except subprocess.CalledProcessError as error:
        print(f"git failed: {' '.join(error.cmd)}: {error.stderr.strip()}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
