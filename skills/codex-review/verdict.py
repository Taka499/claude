"""Keep each /codex-review round where a merge script can ask whether the review of a branch is finished.

    verdict.py --repo R begin --snapshot DIR --base BASE [--bar FILE] [--step-back FILE]
        step 2, just before Codex runs: register the round (R3) and write DIR/request.txt, the fixed part of its prompt;
        where it asks the session to step back first (below), FILE holds what the session decided and why
    verdict.py --repo R begin --snapshot DIR (--uncommitted [--only PATH...] | --base BASE --only PATH...) [--bar FILE]
        the same request for a review no merge relies on: the work not committed yet, or some paths; none is registered
    verdict.py --repo R record --snapshot DIR (--held [--moved-ref REF]... | --not-held WHY) [--no-answer]
        step 4b: save the round's result; prints its findings with their numbers (F12)
    verdict.py --repo R raise --round R3 --severity P1 --area other --title T --evidence E --fix F
        a blocking finding read by hand in R3's answer or log, which an UNREAD finding asked for
    verdict.py --repo R sort --finding F12 --round R3 [--round R5]... --as HOW --reason WHY
        step 5, before anything is fixed; the rounds are all those that raised it and are not settled. HOW is one of:
        fix --breaks WHAT   WHY says what reproduced it; WHAT quotes the bar, or is `correctness` or `security`
        leave --issue N     true, but breaks nothing written down: filed as issue N
        reject              wrong, or read (UNREAD): WHY is the evidence
        ask --issue N       outside the bar: filed for the user as job N, and open until it is sorted again
        --job N             the job whose answer by the user allows a sorting that needs one (below)
    verdict.py --repo R check --base BASE [--rev REV]
        may REV merge into BASE, as far as Codex's review goes?
    verdict.py --repo R show --base BASE [--rev REV]  |  show --round R3
        the rounds and where each finding stands; or one round's answer and log

BASE is what the branch merges into. DIR is the snapshot folder of /codex-review: DIR/repo the clean clone Codex reads,
DIR/last.txt its final message (`codex exec -o`, in the shape of review-schema.json), DIR/review.txt its log and
DIR/sandbox.txt step 4's sandbox check. The bar is what the change must do and keep true, and what is out of scope,
written before the first round; a later round takes it from the one before.

The record is one SQLite file, codex-review/reviews.db in R's common git directory, so every worktree shares it and
nothing is committed. Each step saves all of its rows or none. Rows are only ever added: the database refuses an
update or a delete. The verdict and findings come from the final message, which Codex writes itself, never from the
log, where command output could imitate them.

A review ends when no finding is left to fix, not when Codex finds nothing. What is open is never stored; every step
works it out from the rounds (`standing`):
- The rounds are those that reviewed a commit REV would bring into BASE, on a branch merged into it included. The one
  that answers for REV is the newest that reviewed REV itself, or what REV is but for merges of BASE that git makes on
  its own, with no hand in them (`covered`).
- A round FOLLOWS the newest earlier one that counts, on an older commit of the branch, with the same start and the same
  bar (so not across a merge of BASE): it reads only what changed since, and is asked only about the fixes. With none to follow, it reads the whole
  branch. So the rounds behind the one that answers for REV (`chain`) have between them read all that would merge.
- A round RAISES a finding by reporting it as P1 or P2, or by marking an earlier one NOT FIXED. An answer that is not
  wholly in the schema's shape, or a run that ended without one, raises one more, UNREAD: something in it may have been
  lost, so it has to be read.
- A raise is settled by being left or rejected, or, sorted as a fix, by a round of the chain marking it FIXED (or FIXED
  DIFFERENTLY), having been asked about it. Nothing else settles one.
`check` passes when no round has begun without a result; each round of the chain held its sandbox, was in shape, and
started from where the branch leaves BASE as BASE now stands (`why_not`); every raise is settled; and REV merges into
BASE without conflict. It answers for the moment it runs: merge at once, and the commits it names.

What a session cannot decide alone needs --job, a job on the task board that the user has answered: to leave a finding
Codex places in security, auth or data-loss; to reject one there that Codex raised again after it was settled; and to
sort one that was asked. No count of rounds needs the user. A review that may be in a rabbit hole needs the session to
step back instead: `begin` refuses the round after one that closed none of its fixes, and every EVERY-th round of a
branch after the first (the 11th, the 21st, ...), until it is given --step-back with the session's decision. The
decision is kept with the round, and `show` prints it.

It resists honest mistakes, rounds run side by side, interrupted steps and answers off the schema. It is not
tamper-proof against a process that rewrites the record or the snapshot on purpose, and a rewritten history (an amend,
a rebase) starts the branch's review afresh.

Exit status: 0 done or passing; 1 refused, or `check` failing, with the reason; 2 bad usage; 3 `check` found no round
of REV itself. Plans 0046 and 0047, issues #78 and #79.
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
AREAS = ("security", "auth", "data-loss", "other")
HOWS = ("fix", "leave", "reject", "ask")
TEXTS = ("title", "evidence", "fix")
NUMBER = r"[1-9][0-9]{0,8}"
NONE_COVERS = 3
EVERY = 10  # rounds of one branch; the next one waits for the session to step back
BOARD = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "task-board", "board.py")

REQUEST = """\
Review ONLY the change described below in this repository ({where}).
To see it: {how}. Read surrounding files for context. Do NOT modify anything, and do not commit.

{scope}

Give each finding a severity: P1 (must fix), P2 (should fix before merge) or P3 (a nit); and an area: security, auth,
data-loss, or other.
For each, evidence: a command you ran and what it printed, a chain of file:line references that proves it, or a rule
quoted from the repository; and fix: the smallest change that resolves it. A finding you cannot back with evidence has
severity UNVERIFIED, and does not block.
Where the change loosens a rule that work here is checked by (a lint, type, test or CI setting, a limit, a test removed,
skipped or weakened), report that as a P2 and say what now gets through, even where the change gives a reason.

{bar}{earlier}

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
WHOLE = "Report every finding in this one pass, and with each one every other place the same mistake occurs."
FOLLOWING = """\
This is a later round. The change above is only what came after {head}, which round R{id} reviewed; what came before it
has been read. Judge two things: whether each fix asked about below resolves its finding, and whether these changes
break anything. Report as a new finding only what these changes introduce, all of it in this one pass."""
BAR = """THE BAR this change is judged by, written before the review. P1 and P2 are for what breaks it, or is a bug in
correctness or security; what is merely better otherwise is P3.
{bar}

"""
NO_EARLIER = "There are no earlier findings: leave `earlier` empty."
EARLIER = """Earlier findings of this branch to be fixed. Give each its status under `earlier`, by its number: FIXED, NOT FIXED
or FIXED DIFFERENTLY, with a note: what is still open and the evidence for it, or what settles it. One you see as still
open is NOT FIXED there, not a new finding.
"""
SETTLED = """Findings already settled, with the reason. Do not report them again, and leave them out of `earlier`. Only if you have
evidence that a reason is wrong, give that finding NOT FIXED under `earlier`, with the evidence.
"""

TABLES = ("round", "result", "finding", "offered", "status", "sorting")
SCHEMA = [
    """create table round (
        id integer primary key,
        begun text not null,
        snapshot text not null unique,
        head text not null,              -- the reviewed commit
        base text not null,              -- the merge base of head and the branch it merges into
        follows integer references round, -- its diff starts at that round's commit; null when it starts at base
        bar text not null,
        job integer unique               -- the user's answer that let it begin, in records from before 2026-12-22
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
        area text not null,
        title text not null,
        evidence text not null,
        fix text not null
    ) strict""",
    """create table offered (               -- the raises a round was told of
        round integer not null references round,
        finding integer not null references finding,
        raised_by integer not null references result,
        settled integer not null,        -- 0: is it fixed? 1: it was left, rejected or with the user
        primary key (round, finding, raised_by)
    ) strict""",
    f"""create table status (
        round integer not null references result,
        finding integer not null references finding,
        state text not null check (state in {STATES}),
        note text not null,
        primary key (round, finding)
    ) strict""",
    f"""create table sorting (              -- the newest of a raise counts
        id integer primary key,
        finding integer not null references finding,
        raised_by integer not null references result,
        recorded text not null,
        how text not null check (how in {HOWS}),
        reason text not null check (trim(reason) <> ''),
        breaks text not null,            -- fix: what it breaks
        issue integer,                   -- leave: where it is filed; ask: the job it is asked in
        job integer                      -- the user's answer that allowed it, where one was needed
    ) strict""",
    """create view raised as
        select id as finding, round from finding where severity in ('P1', 'P2', 'UNREAD')
        union all select finding, round from status where state = 'NOT FIXED'""",
    """create view sorted as
        select * from sorting where id in (select max(id) from sorting group by finding, raised_by)""",
    *(f"""create trigger {table}_{verb} before {verb} on {table}
        begin select raise(abort, 'the review record only grows'); end"""
      for table in TABLES for verb in ("update", "delete")),
    "pragma user_version = 1",
]
# Added to version 1 since it began; an older record gets them at its next write.
ADDED = [
    """create table if not exists step_back (  -- what the session decided where begin asked it to step back
        round integer primary key references round,
        why text not null,               -- what begin named; empty when the session stepped back unasked
        decided text not null check (trim(decided) <> '')
    ) strict""",
    *(f"""create trigger if not exists step_back_{verb} before {verb} on step_back
        begin select raise(abort, 'the review record only grows'); end""" for verb in ("update", "delete")),
]
STEP_BACK = ("Read what Codex said of each finding below, and whether the rounds are converging. Then decide: go on as"
             " before, change the approach (fix the class, not the site), sort a finding again (rejected with evidence, left"
             " with an issue, or asked of the user), or stop. Write the decision and its reasons to a file, and begin again"
             " with --step-back FILE (SKILL.md, step 6).")
# Every raise by a round in `here`, how it is sorted, and whether a round in `behind` that was asked marked it fixed.
STANDING = """
    select finding.id, finding.severity, finding.area, finding.title, raised.round, sorted.how, sorted.reason,
           sorted.issue,
           exists (select 1 from status join offered using (round, finding) join behind using (round)
                   where status.finding = raised.finding and offered.raised_by = raised.round and not offered.settled
                     and status.state <> 'NOT FIXED') as fixed
    from raised join here using (round) join finding on finding.id = raised.finding
         left join sorted on sorted.finding = raised.finding and sorted.raised_by = raised.round
    order by finding.id, raised.round"""
# Where a raise stands, the most open first, and as it is printed.
STATES_OF = {"unsorted": "not sorted yet", "ask": "waits for the user", "fix": "to fix", "fixed": "fixed", "leave": "left",
             "reject": "rejected"}
OPEN = ("unsorted", "ask", "fix")


class Refused(Exception):
    pass


def utf8_stdio() -> None:
    """Read and print UTF-8 whatever the machine's default is: on Windows it is the ANSI code page, and `-I` ignores
    PYTHONUTF8."""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors=stream.errors)


def read(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except FileNotFoundError:
        return None


def git(repo: str, *args: str) -> str:
    return subprocess.run([*GIT, "-C", repo, *args], capture_output=True, text=True, encoding="utf-8",
                          check=True).stdout.strip()


def answers(repo: str, *args: str, env: dict | None = None) -> tuple[bool, str]:
    """A git command whose exit status 0 or 1 is its answer; any other (a bad name, a broken repository) stops us."""
    result = subprocess.run([*GIT, "-C", repo, *args], capture_output=True, text=True, encoding="utf-8", env=env)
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
    path = os.path.join(directory, "reviews.db")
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
        for statement in ADDED:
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
    findings: list[tuple[str, ...]] = []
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
    for key, fields in (("findings", {"severity", "area", "title", "evidence", "fix"}), ("earlier", {"id", "status", "note"})):
        items = data.get(key)
        if not isinstance(items, list):
            trouble.append(f"{key} is not a list")
            continue
        for item in items:
            if not isinstance(item, dict) or set(item) != fields \
                    or not all(isinstance(value, str) and printable(value) for value in item.values()):
                trouble.append(f"an entry of {key} is not in the schema's shape: {str(item)[:60]}")
                if key == "findings" and isinstance(item, dict) and item.get("severity") in SEVERITIES:
                    findings.append((item["severity"], printable(str(item.get("area", ""))),
                                     *(printable(str(item.get(f, ""))) for f in TEXTS)))
                elif key == "earlier" and isinstance(item, dict) and item.get("status") == "NOT FIXED" \
                        and re.fullmatch(f"F{NUMBER}", str(item.get("id"))):
                    add_status(statuses, int(item["id"][1:]), "NOT FIXED", printable(str(item.get("note", ""))))
            elif key == "findings":
                if item["severity"] in SEVERITIES:
                    findings.append((item["severity"], printable(item["area"]), *(printable(item[f]) for f in TEXTS)))
                if item["severity"] not in SEVERITIES or item["area"] not in AREAS:
                    trouble.append(f"a finding has severity {item['severity']!r} and area {item['area']!r}")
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


ROUND = ("select id, begun, snapshot, head, base, follows, bar, recorded, not_held, verdict, trouble"
         " from round left join result on result.round = round.id")


def rounds_of(db: sqlite3.Connection | None, repo: str, base: str, rev: str) -> list[sqlite3.Row]:
    """The rounds that reviewed a commit rev would bring into base, in the order they began."""
    if db is None:
        return []
    if git(repo, "rev-parse", "--is-shallow-repository") == "true":
        raise Refused("this repository's history is cut short (a shallow fetch), so it may hide a round: run"
                      " git fetch --unshallow")
    brought = set(git(repo, "rev-list", f"{base}..{rev}").split())
    return [row for row in db.execute(ROUND + " order by id") if row["head"] in brought]


def chain(db: sqlite3.Connection, entry: sqlite3.Row | None) -> list[sqlite3.Row]:
    """A round, the one it follows, and so on back to one that read the whole branch. When the first counts, all do: a
    round follows only one that counts, with the same base, and what was recorded of it does not change."""
    behind = []
    while entry:
        behind.append(entry)
        entry = db.execute(ROUND + " where id = ?", (entry["follows"],)).fetchone()
    return behind


def standing(db: sqlite3.Connection | None, rounds: list[sqlite3.Row], behind: list[sqlite3.Row]) -> list[dict]:
    """Every finding those rounds raised, where each raise of it stands, and where that leaves the finding: at the most
    open of them. `behind` are the rounds whose word on a fix is taken."""
    if db is None:
        return []
    for table, entries in (("here", rounds), ("behind", behind)):
        db.execute(f"create temp table if not exists {table} (round integer primary key)")
        db.execute(f"delete from temp.{table}")
        db.executemany(f"insert into temp.{table} values (?)", [(entry["id"],) for entry in entries])
    found: dict[int, dict] = {}
    for row in db.execute(STANDING):
        item = found.setdefault(row["id"], {"id": row["id"], "severity": row["severity"], "raises": {}, "why": {},
                                            "label": f"F{row['id']} [{row['severity']}] {row['title']}"})
        state = "fixed" if row["how"] == "fix" and row["fixed"] else row["how"] or "unsorted"
        item["raises"][row["round"]] = state
        item["why"][row["round"]] = (f"#{row['issue']}: " if row["issue"] else "") + (row["reason"] or "")
    for item in found.values():
        item["state"] = min(item["raises"].values(), key=list(STATES_OF).index)
        item["unsettled"] = unsettled(db, item["id"])
    return list(found.values())


def unsettled(db: sqlite3.Connection, finding: int) -> list[int]:
    """Every round whose raise of a finding is not left or rejected, on whatever branch: those a sorting must name."""
    return [row["round"] for row in db.execute(
        "select round from raised left join sorted on sorted.finding = raised.finding and sorted.raised_by = raised.round"
        " where raised.finding = ? and coalesce(how, '') not in ('leave', 'reject') order by round", (finding,))]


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
    """Where a finding stands, and every round that a sorting of it must name."""
    by = [number for number, state in item["raises"].items() if state == item["state"]]
    closed = item["state"] in ("leave", "reject")
    more = "; raised again on another branch, by " + ", ".join(f"R{number}" for number in item["unsettled"]) \
        if closed and item["unsettled"] else ""
    reasons: dict[str, list[str]] = {}
    for number in by:
        reasons.setdefault(item["why"][number], []).append(f"R{number}")
    why = "; ".join(reason if len(reasons) == 1 else f"{reason} ({', '.join(of)})" for reason, of in reasons.items())
    return (f"  {item['label']} ({', '.join(f'R{number}' for number in (by if closed else item['unsettled']))}):"
            f" {STATES_OF[item['state']]}" + (f", {why}" if why else "") + more)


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
        if item["raises"].get(said["round"]) == "fix":
            lines.append(f"  NOT FIXED, said R{said['round']}: {said['note']}")
    return "\n".join(lines)


def board(repo: str, step: str, number: int, *more: str) -> str:
    run = subprocess.run([sys.executable, "-I", BOARD, step, str(number), *more], cwd=repo, capture_output=True, text=True,
                         encoding="utf-8")
    if run.returncode:
        raise Refused(f"the task board, {step} #{number}: {(run.stderr or run.stdout).strip()}")
    return run.stdout


def job_state(repo: str, job: int) -> dict:
    """The kind of a job of the task board, and what the user answered; the board checks that the words are theirs."""
    return json.loads(board(repo, "job-state", job, "--json"))


def answer(repo: str, job: int) -> str:
    said = job_state(repo, job)["answer"]
    if not said or said == "decline":
        raise Refused(f"job #{job}: the user has " + ("declined it" if said else "not answered it"))
    return f"#{job}: {said}"


def is_issue(repo: str, number: int) -> None:
    run = subprocess.run(["gh", "issue", "view", str(number), "--json", "number"], cwd=repo, capture_output=True, text=True,
                         encoding="utf-8")
    if run.returncode:
        raise Refused(f"issue #{number}: {run.stderr.strip()}")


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


def before_begin(db: sqlite3.Connection, rounds: list[sqlite3.Row], found: list[dict]) -> list[str]:
    """Refused while a finding is not sorted; else why the session should step back before another round, if it should."""
    unsorted = [line(item) for item in found if item["state"] == "unsorted" and item["severity"] != "UNREAD"]
    if unsorted:
        raise Refused("\n".join(["sort these first:", *unsorted]))
    why = [f"{len(rounds)} rounds of this branch have begun"] if rounds and len(rounds) % EVERY == 0 else []
    last = next((entry for entry in reversed(rounds) if entry["recorded"] and not entry["not_held"] + entry["trouble"]), None)
    if last is not None:
        asked, closed = db.execute(
            "select count(distinct finding), count(distinct case when state <> 'NOT FIXED' then finding end)"
            " from offered left join status using (round, finding) where round = ? and not settled", (last["id"],)).fetchone()
        why += [f"round R{last['id']} closed none of the {asked} it was asked about"] if asked and not closed else []
    return why


def cmd_begin(args: argparse.Namespace) -> int:
    snapshot = os.path.realpath(args.snapshot)
    clone = os.path.join(snapshot, "repo")
    if not os.path.isdir(snapshot):
        raise Refused(f"there is no snapshot folder {snapshot}")
    only = f" -- {shlex.join(args.only)}" if args.only else ""
    where, scope, earlier, said, db = clone, WHOLE, NO_EARLIER, "a review no merge can rely on; nothing is registered", None
    bar = read(args.bar) if args.bar else ""
    if args.bar and not printable(bar or ""):
        raise Refused(f"there is no bar in {args.bar}")
    decided = read(args.step_back) if args.step_back else ""
    if args.step_back and not printable(decided or ""):
        raise Refused(f"there is no decision in {args.step_back}")
    if args.step_back and (args.uncommitted or args.only):
        raise Refused("--step-back goes with a round that is registered: --base, without --only")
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
        base = start = bases[0]
        if not only:
            db = open_record(args.repo, write=True)
            rounds = rounds_of(db, args.repo, target, head)
            bar = bar or (rounds[-1]["bar"] if rounds else "")
            if not bar:
                raise Refused("write the bar first, and give it with --bar: what the change must do and keep true, and what"
                              " is out of scope")
            follows = next((entry for entry in reversed(rounds) if entry["bar"] == bar and entry["base"] == base and entry["head"] != head
                            and not why_not(args.repo, entry, target)), None)
            found = standing(db, rounds, chain(db, follows))
            why = before_begin(db, rounds, found)
            if why and not decided:
                raise Refused("\n".join([f"step back before another round: {'; '.join(why)}. {STEP_BACK}",
                                         *(line(item) for item in found if item["state"] in OPEN)]))
            if follows:
                start, scope = follows["head"], FOLLOWING.format(**dict(follows, head=follows["head"][:12]))
        # Codex is to run this in the clone, under the same settings: one that breaks it stops the round here.
        diff = subprocess.run([*GIT, "-C", clone, *DIFF.split()[1:], "--raw", "--patch", start, head, "--",
                               *args.only], capture_output=True, text=True, encoding="utf-8", errors="replace",
                              check=True).stdout
        if re.search(r"^:(160000|[0-9]+ 160000) ", diff, re.M):
            raise Refused("the branch changes a submodule, and the snapshot does not hold a submodule's commits: a"
                          " person has to review this merge")
        how = f"`{DIFF} {start} {head}{only}`" + ("" if only else ", the whole of it")
        request = claim(snapshot)
        if not only:
            number = db.execute("insert into round (begun, snapshot, head, base, follows, bar)"
                                " values (?, ?, ?, ?, ?, ?)",
                                (now(), snapshot, head, base, follows and follows["id"], bar)).lastrowid
            if decided:
                db.execute("insert into step_back values (?, ?, ?)", (number, "; ".join(why), decided.strip()))
            fixes = [item for item in found if item["state"] == "fix"]
            settled = [item for item in found if item["state"] in ("leave", "reject", "ask") and item["severity"] != "UNREAD"]
            db.executemany("insert into offered values (?, ?, ?, ?)",
                           [(number, item["id"], raised, items is settled) for items in (fixes, settled) for item in items
                            for raised, state in item["raises"].items() if state == "fix" or items is settled])
            parts = [EARLIER + "\n".join(in_full(db, item) for item in fixes)] if fixes else []
            parts += [SETTLED + "\n".join(line(item) for item in settled)] if settled else []
            earlier = "\n\n".join(parts) or NO_EARLIER
            said = (f"round R{number} on {head[:12]}, from {start[:12]}"
                    f" ({'what changed since R' + str(follows['id']) if follows else 'the whole branch'});"
                    f" fixes asked about: {len(fixes)}{'; stepped back' if decided else ''}")
    with request:
        request.write(REQUEST.format(where=where, how=how, scope=scope, earlier=earlier,
                                     bar=BAR.format(bar=bar.strip()) if bar else ""))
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
    told = dict(db.execute("select finding, settled from offered where round = ?", (entry["id"],)).fetchall())
    for finding in sorted(set(result["statuses"]) - set(told)):
        trouble.append(f"it gives a status to F{finding}, which it was not asked about")
        del result["statuses"][finding]
    if trouble:
        result["findings"].append(("UNREAD", "", printable(f"the answer of round R{entry['id']} is off its contract, so"
                                                       f" read it whole: {'; '.join(trouble)}"), "", ""))
    elif not last:
        result["findings"].append(("UNREAD", "", f"round R{entry['id']} ended without an answer, " + (
            "so read its log" if log else "and its log is gone, with whatever it had found"), "", ""))
    db.execute("insert into result values (?, ?, ?, ?, ?, ?, ?)",
               (entry["id"], now(), "" if args.held else printable(args.not_held), result["verdict"],
                printable("; ".join(trouble)) if last else "Codex gave no answer", last or "", log or ""))
    print(f"recorded round R{entry['id']} on {entry['head'][:12]}:"
          f" {'INCONCLUSIVE' if trouble or not last else result['verdict']}")
    for found in result["findings"]:
        print(f"  F{add_finding(db, entry['id'], *found)} [{found[0]}] {found[2]}")
    for finding, (state, note) in result["statuses"].items():
        db.execute("insert into status values (?, ?, ?, ?)", (entry["id"], finding, state, note))
        print(f"  F{finding} {state}: {note}")
    for finding in sorted(finding for finding, settled in told.items() if not settled and finding not in result["statuses"]):
        print(f"  F{finding}: no status, so it stays open")
    db.execute("commit")
    return 0


def add_finding(db: sqlite3.Connection, number: int, severity: str, area: str, *texts: str) -> int:
    return db.execute("insert into finding (round, severity, area, title, evidence, fix) values (?, ?, ?, ?, ?, ?)",
                      (number, severity, area, *texts)).lastrowid


def cmd_raise(args: argparse.Namespace) -> int:
    db = open_record(args.repo, write=True)
    if not db.execute("select 1 from finding where round = ? and severity = 'UNREAD'", (args.round,)).fetchone():
        raise Refused(f"there is no round R{args.round} whose answer had to be read by hand (UNREAD)")
    finding = add_finding(db, args.round, args.severity, args.area, *(printable(getattr(args, name)) for name in TEXTS))
    db.execute("commit")
    print(f"raised F{finding} [{args.severity}] {printable(args.title)}, as a finding of round R{args.round}")
    return 0


def cmd_sort(args: argparse.Namespace) -> int:
    db = open_record(args.repo, write=True)
    still = unsettled(db, args.finding)
    if not still:
        raise Refused(f"F{args.finding} is already left or rejected, or is not a blocking finding of any round")
    if set(args.round) != set(still):
        raise Refused(f"F{args.finding} was raised by {', '.join(f'R{n}' for n in still)}: read what each says of it"
                      " (show --round), then name exactly those")
    reason, breaks = printable(args.reason), printable(args.breaks or "")
    found = db.execute("select severity, area from finding where id = ?", (args.finding,)).fetchone()
    marks = ", ".join("?" * len(still))
    if found["severity"] == "UNREAD" and args.how != "reject":
        raise Refused(f"F{args.finding} asks for an answer to be read: raise what you find in it, then reject this one")
    if args.how == "fix" and breaks not in ("correctness", "security") and not any(
            breaks == printable(line) for row in db.execute(f"select bar from round where id in ({marks})", still)
            for line in row["bar"].splitlines()):
        raise Refused("--breaks is not a line of the bar of the round that raised it: quote the whole line, or say"
                      " correctness or security. If it breaks nothing written down, leave it")
    asked = [row["issue"] for row in db.execute(
        f"select issue from sorted where how = 'ask' and finding = ? and raised_by in ({marks})", (args.finding, *still))]
    again = db.execute(f"select 1 from offered where settled and finding = ? and round in ({marks})",
                       (args.finding, *still)).fetchone()
    needs = (f"it waits for the user's answer in job #{asked[0]}" if asked else
             "Codex raised it again after it was settled" if again and found["area"] != "other" and args.how == "reject" else
             f"its area is {found['area'] or 'not given'}" if args.how == "leave" and found["area"] != "other" else "")
    if needs:
        if args.job is None or asked and args.job not in asked:
            raise Refused(f"F{args.finding}: {needs}, so this takes the user's answer: --job")
        reason += f" ({answer(args.repo, args.job)})"
    if args.how == "leave":
        is_issue(args.repo, args.issue)
    if args.how == "ask" and job_state(args.repo, args.issue)["answer"]:
        raise Refused(f"job #{args.issue} is already answered: file one that asks about F{args.finding}")
    db.executemany("insert into sorting (finding, raised_by, recorded, how, reason, breaks, issue, job)"
                   " values (?, ?, ?, ?, ?, ?, ?, ?)",
                   [(args.finding, number, now(), args.how, reason, breaks, args.issue, needs and args.job or None)
                    for number in still])
    db.execute("commit")
    print(f"sorted F{args.finding}: {STATES_OF[args.how]}")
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
    found = standing(db, rounds, chain(db, last))
    if still := [line(item) for item in found if item["state"] in OPEN]:
        raise Refused("\n".join([f"round R{last['id']}: {last['verdict']}", *still]))
    if merged_tree(args.repo, base, rev) is None:
        raise Refused(f"{args.rev} conflicts with {args.base}: merge {args.base} into it, then have the result reviewed")
    print(f"round R{last['id']}, on {last['head'][:12]}: nothing left to fix. {rev} may merge into {base}")
    for item in found:
        print(line(item))
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    db = open_record(args.repo)
    if args.round is not None:
        row = db and db.execute("select message, log from result where round = ?", (args.round,)).fetchone()
        if not row:
            raise Refused(f"there is no result of a round R{args.round}")
        for item in db.execute("select id, severity, area, title, evidence, fix from finding where round = ?", (args.round,)):
            print(f"F{item['id']} [{item['severity']}] {item['title']}\n  area: {item['area']}\n  evidence: {item['evidence']}\n"
                  f"  fix proposed: {item['fix']}")
        print(f"\n---- Codex's answer ----\n{row['message']}\n\n---- Codex's log ----\n{row['log']}")
        return 0
    base, rev = commit(args.repo, args.base), commit(args.repo, args.rev)
    rounds = rounds_of(db, args.repo, base, rev)
    older = not db or not db.execute("select 1 from sqlite_master where name = 'step_back'").fetchone()
    backs = {} if older else {row["round"]: row for row in db.execute("select * from step_back")}
    for entry in rounds:
        reason = why_not(args.repo, entry, base)
        print(f"R{entry['id']} {entry['begun']} on {entry['head'][:12]}: {entry['verdict'] or 'no verdict'}"
              f"{'; cannot be relied on: ' + reason if reason else ''}")
        if entry["id"] in backs:
            back = backs[entry["id"]]
            print(f"  stepped back ({back['why'] or 'unasked'}): {printable(back['decided'])}")
    last, reason = relied_on(args.repo, rounds, base, rev)
    print(f"R{last['id']} answers for {rev[:12]}" if last else
          f"no round answers for {rev[:12]}: {reason or 'none reviewed it'}")
    for item in standing(db, rounds, chain(db, last) if last else []):
        print(line(item))
    return 0


def numbered(letter: str):
    def number(text: str) -> int:
        if not re.fullmatch(letter + NUMBER, text):
            raise argparse.ArgumentTypeError(f"{text!r} is not a number like {letter.rstrip('?')}3")
        return int(re.sub(r"\D", "", text))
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
    names = ("begin", "record", "raise", "sort", "check", "show")
    begin, record, raised, sort, check, show = (steps.add_parser(name) for name in names)
    for step in (begin, record):
        step.add_argument("--snapshot", required=True, type=said, help="the review's snapshot folder")
    scope = begin.add_mutually_exclusive_group(required=True)
    scope.add_argument("--uncommitted", action="store_true", help="the work not committed yet; nothing is registered")
    begin.add_argument("--only", nargs="+", default=[], metavar="PATH", type=path, help="these paths; nothing is registered")
    begin.add_argument("--bar", help="a file: what the change must do and keep true, and what is out of scope")
    begin.add_argument("--step-back", help="a file: what you decided, and why, where begin asked you to step back")
    sandbox = record.add_mutually_exclusive_group(required=True)
    sandbox.add_argument("--held", action="store_true", help="step 4 said SANDBOX HELD, and you explained every write")
    sandbox.add_argument("--not-held", type=said, metavar="WHY")
    record.add_argument("--moved-ref", action="append", default=[], help="a ref that moved meanwhile, explained")
    record.add_argument("--no-answer", action="store_true", help="the run has ended, and last.txt is missing or empty")
    raised.add_argument("--round", required=True, type=numbered("R"), help="the round it was read in")
    raised.add_argument("--severity", required=True, choices=("P1", "P2"))
    raised.add_argument("--area", required=True, choices=AREAS)
    for name in TEXTS:
        raised.add_argument(f"--{name}", required=True, type=said)
    sort.add_argument("--finding", required=True, type=numbered("F"))
    sort.add_argument("--round", required=True, type=numbered("R"), action="append", help="a round that raised it")
    sort.add_argument("--as", required=True, choices=HOWS, dest="how")
    sort.add_argument("--reason", required=True, type=said, help="fix: what reproduced it; reject: the evidence")
    sort.add_argument("--breaks", type=said, help="fix: the line of the bar it breaks, or correctness, or security")
    sort.add_argument("--issue", type=numbered("#?"), help="leave: the issue it is filed as; ask: the job for the user")
    sort.add_argument("--job", type=numbered("#?"), help="the job whose answer by the user allows this")
    which = show.add_mutually_exclusive_group(required=True)
    which.add_argument("--round", type=numbered("R"), help="print this round's answer and log")
    for step in (scope, check, which):
        step.add_argument("--base", required=step is check, help="what the branch merges into")
    for step in (check, show):
        step.add_argument("--rev", default="HEAD")
    args = parser.parse_args(argv)
    if args.step == "sort" and ((args.how == "fix") != bool(args.breaks) or (args.how in ("leave", "ask")) != bool(args.issue)):
        parser.error("--breaks goes with --as fix, and with no other; --issue with leave and ask, and with no other")
    os.environ.update(HISTORY)
    try:
        return {"begin": cmd_begin, "record": cmd_record, "raise": cmd_raise, "sort": cmd_sort, "check": cmd_check,
                "show": cmd_show}[args.step](args)
    except Refused as refusal:
        print(refusal, file=sys.stderr)
    except sqlite3.Error as error:
        print(f"the review record: {error}", file=sys.stderr)
    except subprocess.CalledProcessError as error:
        print(f"git failed: {' '.join(error.cmd)}: {error.stderr.strip()}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    utf8_stdio()
    sys.exit(main())
