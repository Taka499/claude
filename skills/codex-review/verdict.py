"""Keep each /codex-review round where a merge script can ask whether a branch's review leaves anything open.

    verdict.py --repo R record --snapshot DIR
        step 4b: keep the round; prints its number (R3) and its findings with theirs (F12)
    verdict.py --repo R answer --base BASE --round R3 --finding F12 (--fixed SHA | --rejected REASON)
        step 5: answer a blocking finding, as round R3 raised it
    verdict.py --repo R owed --base BASE
        step 3: the earlier findings the next round's prompt must list
    verdict.py --repo R check --base BASE [--rev REV]
        may REV merge into BASE, as far as Codex's review goes?
    verdict.py --repo R show --base BASE [--rev REV]  |  show --round R3
        the branch's rounds and where each finding stands; or one round's answer and log

BASE is what the branch merges into. `record` takes nothing typed by hand: it reads the snapshot folder of
/codex-review steps 2 to 4. DIR/repo is the clone Codex read (its HEAD is the reviewed commit), DIR/base.txt the
commit its diff starts from, DIR/prompt.txt what it was asked, DIR/last.txt its final message (`codex exec -o`, in
the shape of review-schema.json), DIR/review.txt its whole log and DIR/held.txt step 4's result. Its exit status
says the round was saved, not that it passed.

The record is one SQLite file, codex-review/rounds.db in R's common git directory, so every worktree shares it and
nothing is committed. A round is saved whole or not at all. Rows are only ever added: the database refuses an
update or a delete. The verdict and findings come from the final message, which Codex writes itself, never from the
log, where command output could imitate them.

What is open is never stored. Every step works it out again from all the branch's rounds (`standing`), so no round
can pass on a wrong list, whatever order rounds were recorded in:
- The branch's rounds are those on a commit of REV's first-parent line outside BASE, ordered by commit, then by when
  the run ended. One on an inherited commit, or on a branch merged in from the side, is not among them.
- A round COUNTS (`why_not`) when its diff was the whole branch, from a commit BASE contains, over a clean commit,
  its sandbox held and its answer was in shape.
- A round RAISES a finding by reporting it as P1 or P2, or by marking an earlier one NOT FIXED, counting or not.
- A raised finding is closed by a later round that counts and marks it FIXED (or FIXED DIFFERENTLY), or by an answer
  to that raise: a reason for rejecting it, or a fix, a commit after the round that raised it. A fix the last round
  had in front of it needs that round's word; one made since does not. Silence closes nothing.
`check` passes when the last of the branch's rounds counts and nothing is open. It counts the commits since, and does
not judge them.

It resists honest mistakes, rounds run side by side and answers off the schema. It is not tamper-proof against a
process that rewrites the file on purpose.

Exit status: 0 done or passing; 1 refused, or `check` failing, with the reason; 2 bad usage; 3 no round on the
branch's own commits. Plan 0046, issue #78.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import urllib.parse

SEVERITIES = ("P1", "P2", "P3", "UNVERIFIED")
STATES = ("FIXED", "NOT FIXED", "FIXED DIFFERENTLY")
VERDICTS = ("LGTM", "CHANGES REQUESTED")
NUMBER = r"[1-9][0-9]{0,8}"
NONE_COVERS = 3

TABLES = ("round", "finding", "status", "answer")
SCHEMA = [
    """create table round (
        id integer primary key,
        recorded text not null,
        ran integer not null,            -- when the run ended, in ns: the last write of its log or its answer
        snapshot text not null,
        head text not null,              -- the reviewed commit
        base text not null,              -- the commit its diff starts from
        whole integer not null check (whole in (0, 1)),  -- the prompt asked for the whole diff from base to head
        clean integer not null check (clean in (0, 1)),
        held integer not null check (held in (0, 1)),
        verdict text,                    -- null when the answer gives none
        trouble text not null,           -- why the answer is off the schema; empty when it is not
        message text not null,
        log text not null,
        unique (snapshot, ran)
    ) strict""",
    f"""create table finding (
        id integer primary key,
        round integer not null references round,
        severity text not null check (severity in {SEVERITIES}),
        title text not null
    ) strict""",
    f"""create table status (
        round integer not null references round,
        finding integer not null references finding,
        state text not null check (state in {STATES}),
        primary key (round, finding)
    ) strict""",
    """create table answer (
        id integer primary key,
        recorded text not null,
        finding integer not null references finding,
        round integer not null references round,         -- the round whose raise it answers
        fixed text,
        rejected text check (trim(rejected) <> ''),
        check ((fixed is null) <> (rejected is null))
    ) strict""",
    """create view raised as
        select id as finding, round from finding where severity in ('P1', 'P2')
        union all select finding, round from status where state = 'NOT FIXED'""",
    *(f"""create trigger {table}_{verb} before {verb} on {table}
        begin select raise(abort, 'the review record only grows'); end"""
      for table in TABLES for verb in ("update", "delete")),
    "pragma user_version = 1",
]
# Each finding raised on the branch, by its last raise, and whether a later round that counts marked it fixed. A NOT
# FIXED is itself a raise, so any status after the last raise says fixed.
WHERE_RAISED = """
    with last as (select raised.finding, max(line.place) as place
                  from raised join line on line.round = raised.round group by raised.finding)
    select finding.id, finding.severity, finding.title, line.round, round.head,
           exists (select 1 from status join line as later on later.round = status.round
                   where status.finding = finding.id and later.counts and later.place > last.place) as settled
    from last join line on line.place = last.place join round on round.id = line.round
         join finding on finding.id = last.finding
    order by finding.id"""


class Refused(Exception):
    pass


def read(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except FileNotFoundError:
        return None


def git(repo: str, *args: str) -> str:
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=True).stdout.strip()


def commit(repo: str, rev: str) -> str:
    result = subprocess.run(["git", "-C", repo, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}"],
                            capture_output=True, text=True)
    if result.returncode != 0:
        raise Refused(f"{rev!r} is not a commit in {repo}")
    return result.stdout.strip()


def is_ancestor(repo: str, older: str, newer: str) -> bool:
    """True or False from git; any other answer (a bad name, a broken repository) stops the step."""
    result = subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", older, newer],
                            capture_output=True, text=True)
    if result.returncode not in (0, 1):
        raise Refused(f"git merge-base --is-ancestor {older} {newer}: {result.stderr.strip()}")
    return result.returncode == 0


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


def parse(last: str) -> dict:
    """The verdict, findings and statuses in a final message, and the trouble with it: anything off the shape of
    review-schema.json. Checked here too, since a schema is a request to the model. What is in shape is kept even
    when something else is not, so an inconclusive round still raises what it found."""
    trouble: list[str] = []
    findings: list[tuple[str, str]] = []
    statuses: dict[int, str] = {}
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
    for key, fields in (("findings", {"severity", "title", "evidence", "fix"}), ("earlier", {"id", "status"})):
        items = data.get(key)
        if not isinstance(items, list):
            trouble.append(f"{key} is not a list")
            continue
        for item in items:
            if not isinstance(item, dict) or set(item) != fields \
                    or not all(isinstance(value, str) for value in item.values()):
                trouble.append(f"an entry of {key} is not in the schema's shape: {str(item)[:60]}")
            elif key == "findings":
                if item["severity"] in SEVERITIES:
                    findings.append((item["severity"], printable(item["title"])))
                else:
                    trouble.append(f"a finding has severity {item['severity']!r}")
            elif not re.fullmatch(f"F{NUMBER}", item["id"]) or item["status"] not in STATES:
                trouble.append(f"earlier gives {item['id']!r} the status {item['status']!r}")
            else:
                number = int(item["id"][1:])
                if number in statuses:
                    trouble.append(f"{item['id']} has two statuses")
                if statuses.get(number) != "NOT FIXED":
                    statuses[number] = item["status"]
    return {"verdict": verdict, "trouble": trouble, "findings": findings, "statuses": statuses}


# What the record says about a branch

def why_not(repo: str, entry: sqlite3.Row, base: str) -> str | None:
    """Why a round does not count for a merge into base; None when it does. The one definition: `check` uses it for
    the last round, and `standing` for every round that marks a finding fixed."""
    if not is_ancestor(repo, entry["base"], base):
        return (f"its diff starts from {entry['base'][:12]}, which the merge target does not contain, so the merge"
                " would bring in commits it did not see")
    if not entry["whole"]:
        return "its prompt did not ask for the whole diff from that commit to HEAD"
    if not entry["clean"]:
        return "it reviewed uncommitted work, which is not what merges"
    if not entry["held"]:
        return "the run's sandbox was not shown to hold"
    if entry["trouble"]:
        return f"inconclusive: {entry['trouble']}"
    return None


def branch_rounds(db: sqlite3.Connection, repo: str, base: str, rev: str) -> list[sqlite3.Row]:
    """The rounds on rev's first-parent line outside base, in order: by commit, then by when the run ended."""
    place = {sha: n for n, sha in
             enumerate(git(repo, "rev-list", "--first-parent", "--reverse", f"{base}..{rev}").split())}
    rows = db.execute("select id, recorded, ran, head, base, whole, clean, held, verdict, trouble from round")
    return sorted((row for row in rows if row["head"] in place),
                  key=lambda row: (place[row["head"]], row["ran"], row["id"]))


def standing(db: sqlite3.Connection, repo: str, rounds: list[sqlite3.Row], base: str, rev: str) -> list[dict]:
    """Every finding raised on the branch: the round that raised it last, and whether it is open, fixed (Codex's
    word), rejected, or claimed fixed by a commit made since the last round."""
    db.execute("create temp table if not exists line (round integer, place integer, counts integer)")
    db.execute("delete from temp.line")
    db.executemany("insert into temp.line values (?, ?, ?)",
                   [(entry["id"], place, why_not(repo, entry, base) is None) for place, entry in enumerate(rounds)])
    found = []
    for row in db.execute(WHERE_RAISED).fetchall():
        state, note = ("fixed", "") if row["settled"] else ("open", "")
        for answer in db.execute("select fixed, rejected from answer where finding = ? and round = ? order by id",
                                 (row["id"], row["round"])).fetchall() if state == "open" else ():
            if answer["rejected"] is not None:
                state, note = "rejected", answer["rejected"]
                break
            if not fixes(repo, row["head"], answer["fixed"], rev):
                continue
            if is_ancestor(repo, answer["fixed"], rounds[-1]["head"]):
                note = f"the last round had its fix {answer['fixed'][:12]} in front of it and did not mark it FIXED"
            else:
                state, note = "claimed", f"by {answer['fixed'][:12]}, after the last round"
        found.append({"id": row["id"], "severity": row["severity"], "title": row["title"], "round": row["round"],
                      "head": row["head"], "state": state, "note": note})
    return found


def fixes(repo: str, reviewed: str, fixed: str, rev: str) -> bool:
    """A fix is a commit after the reviewed one that rev still contains."""
    return fixed != reviewed and is_ancestor(repo, reviewed, fixed) and is_ancestor(repo, fixed, rev)


def label(item: dict) -> str:
    return f"F{item['id']} [{item['severity']}] {item['title']}"


# The steps

def cmd_record(args: argparse.Namespace) -> int:
    snapshot = os.path.realpath(args.snapshot)
    clone = os.path.join(snapshot, "repo")
    head = commit(clone, "HEAD")
    commit(args.repo, head)  # the reviewed commit must be one of this repository's
    pinned = (read(os.path.join(snapshot, "base.txt")) or "").strip()
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", pinned):
        raise Refused(f"{snapshot}/base.txt does not hold the full hash of the commit the diff starts from (step 2)")
    base = commit(args.repo, pinned)
    commit(clone, pinned)  # Codex could not have diffed against a commit its clone lacks
    whole = f"`git diff {base}...HEAD`" in (read(os.path.join(snapshot, "prompt.txt")) or "")
    clean = git(clone, "status", "--porcelain", "--untracked-files=all") == ""
    paths = [os.path.join(snapshot, name) for name in ("review.txt", "last.txt")]
    log, last = read(paths[0]), read(paths[1])
    # No log, so no header step 4 could have read: not shown to hold.
    held = log is not None and (read(os.path.join(snapshot, "held.txt")) or "").strip() == "yes"
    times = [os.stat(path).st_mtime_ns for path in paths if os.path.isfile(path)]
    result = parse(last or "")

    db = open_record(args.repo, write=True)
    ran = max(times) if times else time.time_ns()
    again = db.execute("select id from round where snapshot = ? and ran = ?", (snapshot, ran)).fetchone()
    if again:
        print(f"already recorded as round R{again['id']}")
        return 0
    for number in list(result["statuses"]):
        row = db.execute("select head from finding join round on round.id = finding.round where finding.id = ?",
                         (number,)).fetchone()
        if row is None or not is_ancestor(args.repo, row["head"], head):
            result["trouble"].append(f"earlier gives a status to F{number}, which no round of this branch found")
            del result["statuses"][number]
    number = db.execute(
        "insert into round (recorded, ran, snapshot, head, base, whole, clean, held, verdict, trouble, message, log)"
        " values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (now(), ran, snapshot, head, base, whole, clean, held, result["verdict"],
         printable("; ".join(result["trouble"])), last or "", log or "")).lastrowid
    lines = []
    for severity, title in result["findings"]:
        finding = db.execute("insert into finding (round, severity, title) values (?, ?, ?)",
                             (number, severity, title)).lastrowid
        lines.append(f"  F{finding} [{severity}] {title}")
    for finding, state in result["statuses"].items():
        db.execute("insert into status values (?, ?, ?)", (number, finding, state))
        lines.append(f"  F{finding} {state}")
    db.execute("commit")
    print(f"recorded round R{number} on {head[:12]}: {'INCONCLUSIVE' if result['trouble'] else result['verdict']}")
    for reason in result["trouble"]:
        print(f"  inconclusive: {printable(reason)}")
    for flag, reason in ((whole, "its prompt does not ask for `git diff <base.txt's commit>...HEAD`"),
                         (clean, "it reviewed uncommitted work"), (held, "its sandbox was not shown to hold")):
        if not flag:
            print(f"  no merge counts it: {reason}")
    print("\n".join(lines) or "  no findings")
    return 0


def branch(args: argparse.Namespace, rev: str = "HEAD", write: bool = False):
    """The record, the branch's rounds and where its findings stand. The rounds are empty when none is on it."""
    base, tip = commit(args.repo, args.base), commit(args.repo, rev)
    db = open_record(args.repo, write)
    rounds = branch_rounds(db, args.repo, base, tip) if db else []
    return db, base, tip, rounds, standing(db, args.repo, rounds, base, tip) if rounds else []


def none_covers(args: argparse.Namespace) -> int:
    print(f"no Codex round on this branch's own commits outside {args.base}", file=sys.stderr)
    return NONE_COVERS


def cmd_owed(args: argparse.Namespace) -> int:
    _, _, _, _, found = branch(args)
    owed = [item for item in found if item["state"] in ("open", "claimed")]
    print("\n".join(label(item) for item in owed) or "none")
    return 0


def cmd_answer(args: argparse.Namespace) -> int:
    fixed = commit(args.repo, args.fixed) if args.fixed is not None else None
    if fixed is None and not args.rejected.strip():
        raise Refused("a rejection needs its reason")
    db, _, tip, rounds, found = branch(args, write=True)
    if not rounds:
        return none_covers(args)
    item = next((item for item in found if item["id"] == args.finding), None)
    if item is None or item["state"] == "fixed":
        raise Refused(f"F{args.finding} is not a blocking finding of this branch"
                      + (": a later round marked it fixed" if item else ""))
    if item["round"] != args.round:
        raise Refused(f"F{args.finding} was last raised by round R{item['round']}, not R{args.round}: read what that"
                      " round says before answering it")
    if fixed is not None and not fixes(args.repo, item["head"], fixed, tip):
        raise Refused(f"{args.fixed} is not a commit on this branch after {item['head'][:12]}, which R{args.round}"
                      " reviewed")
    db.execute("insert into answer (recorded, finding, round, fixed, rejected) values (?, ?, ?, ?, ?)",
               (now(), args.finding, args.round, fixed, None if fixed else printable(args.rejected)))
    db.execute("commit")
    print(f"answered F{args.finding}, as round R{args.round} raised it")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    _, base, tip, rounds, found = branch(args, args.rev)
    if not rounds:
        return none_covers(args)
    last = rounds[-1]
    since = git(args.repo, "rev-list", "--count", f"{last['head']}..{tip}")
    where = f"round R{last['id']} ({since} commit(s) since)"
    reason = why_not(args.repo, last, base)
    if reason:
        raise Refused(f"{where}: {reason}")
    still = [item for item in found if item["state"] == "open"]
    if still:
        raise Refused("\n".join([f"{where}: {last['verdict']}; open:"] + [
            f"  {label(item)} (R{item['round']}{'; ' + item['note'] if item['note'] else ''})" for item in still]))
    if last["verdict"] == "CHANGES REQUESTED" and not any(item["round"] == last["id"] for item in found):
        raise Refused(f"{where}: CHANGES REQUESTED with nothing marked P1, P2 or NOT FIXED, so nothing says what is"
                      " open")
    print(f"{where}: {last['verdict']}; nothing open"
          + "".join(f"\n  {label(item)}: {item['state']} {item['note']}".rstrip() for item in found))
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    if args.round is not None:
        db = open_record(args.repo)
        row = db and db.execute("select message, log from round where id = ?", (args.round,)).fetchone()
        if not row:
            raise Refused(f"there is no round R{args.round}")
        print(f"{row['message']}\n\n---- Codex's log ----\n{row['log']}")
        return 0
    _, base, _, rounds, found = branch(args, args.rev)
    if not rounds:
        return none_covers(args)
    for entry in rounds:
        reason = why_not(args.repo, entry, base)
        print(f"R{entry['id']} {entry['recorded']} on {entry['head'][:12]}: {entry['verdict'] or 'no verdict'}"
              f"{'; does not count: ' + reason if reason else ''}")
    for item in found:
        print(f"  {label(item)} (R{item['round']}): {item['state']} {item['note']}".rstrip())
    return 0


def numbered(letter: str):
    def number(text: str) -> int:
        if not re.fullmatch(letter + NUMBER, text):
            raise argparse.ArgumentTypeError(f"{text!r} is not a number like {letter}3")
        return int(text[1:])
    return number


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--repo", default=".")
    steps = parser.add_subparsers(dest="step", required=True)
    record = steps.add_parser("record")
    record.add_argument("--snapshot", required=True, help="the review's snapshot folder from step 2")
    answer = steps.add_parser("answer")
    answer.add_argument("--round", required=True, type=numbered("R"), help="the round that raised it last")
    answer.add_argument("--finding", required=True, type=numbered("F"))
    how = answer.add_mutually_exclusive_group(required=True)
    how.add_argument("--fixed", help="the commit that fixes it")
    how.add_argument("--rejected", help="why it is not changed")
    owed = steps.add_parser("owed")
    check = steps.add_parser("check")
    show = steps.add_parser("show")
    which = show.add_mutually_exclusive_group(required=True)
    which.add_argument("--round", type=numbered("R"), help="print this round's answer and log")
    for step in (answer, owed, check, which):
        step.add_argument("--base", required=step is not which, help="the branch this one merges into")
    for step in (check, show):
        step.add_argument("--rev", default="HEAD")
    args = parser.parse_args(argv)
    try:
        return {"record": cmd_record, "answer": cmd_answer, "owed": cmd_owed, "check": cmd_check,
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
