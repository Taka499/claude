"""Keep each /codex-review verdict, tied to the commit it reviewed, where a merge script can check it.

    verdict.py --repo R record --snapshot DIR
        after step 4: keep the round's verdict; prints the round's id
    verdict.py --repo R answer --base BASE --verdict ID --finding F2 (--fixed SHA | --rejected REASON)
        step 5: answer a blocking finding of that round
    verdict.py --repo R check --base BASE [--rev REV]
        may REV merge into BASE, as far as Codex's review goes?

`record` reads the snapshot folder of /codex-review step 2 to 4, not paths the caller names one by one:
DIR/repo (the clone Codex read: its HEAD is the reviewed commit, and it must hold no uncommitted change),
DIR/last.txt (Codex's final message, from `codex exec -o`), DIR/review.txt (its whole log) and DIR/held.txt
(step 4's result; anything but `yes`, no file, or no log beside it, is a sandbox not shown to hold). It refuses a snapshot whose
repo has no commit. Its exit status says the round was saved, not that it passed.

Everything lives in R's common git directory, under codex-review/, so every worktree of one repository shares it
and nothing is committed: logs/<id>.last and logs/<id>.log, copies of the final message and the log, and
verdicts.jsonl, one line per round and per answer. The verdict and findings are read from the final message,
which Codex writes itself, never from the log, where command output could imitate them. `check` re-reads the
kept message against its hash, refuses a verdicts.jsonl line whose seal (a hash over its fields) no longer
matches, and re-checks every field it relies on. It resists honest mistakes and model
output that imitates the format; it is not tamper-proof against a process that rewrites both files.

Which round counts: the commits on REV's first-parent line that are not in BASE, nearest REV first; the first
of them with a recorded round, and of its rounds the one Codex ran last (when it wrote last.txt). Recording the
same snapshot twice is a no-op. A review on a branch merged in from the
side does not count. `check` passes when that round's snapshot was a clean commit, its sandbox held, its final
message parses, and every blocking finding (P1 or P2) has an answer: a commit after the reviewed one that REV
still contains, or a non-blank reason. Commits made after the reviewed one are counted, not judged.

The final message parses when, outside code fences (which must close, and hold nothing that looks like a
finding): its last non-blank line is the verdict; every line that opens like a finding (`F3`, or `[P1]` / `[P2]`,
after any heading, quote, table, list or box marker) is a whole finding header `F3 [P1|P2|P3|UNVERIFIED]` or an
earlier round's status (`Earlier F3: FIXED`); no number repeats; and every other `[P1]` or `[P2]` sits in backticks.
Anything else is INCONCLUSIVE and does not pass. `Earlier F3: NOT FIXED` blocks as `Earlier-F3`, answered like a
finding of this round.

Exit status: 0 done or passing; 1 refused, or `check` failing, with the reason; 2 bad usage; 3 no round on REV's
own commits (for `answer`, on HEAD's). Plan 0046, issue #78.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

DECOR = r"[*_`'\"]*"
# What may open a line before a finding: indentation, a heading, a blockquote, a table cell, a list marker, a box.
LEAD = (r"^[ \t]*(?:#{1,6}[ \t]+)?(?:>[ \t]*)*(?:\|[ \t]*)?(?:[-*+][ \t]+|\d+[.)][ \t]+)?(?:\[[ xX]\][ \t]+)?"
        + DECOR)
LIST = r"(?:[-*+][ \t]+|\d+[.)][ \t]+)?"
SEP = DECOR + r"[ \t]*(?:[:\u2014\u2013-][ \t]*)?" + DECOR + r"[ \t]*" + DECOR  # F1 [P1], F1: [P1], F1 — [P1], **F1**: **[P1]**
VERDICT = re.compile(r"^[ \t]*" + LIST + DECOR + r"CODEX VERDICT: (LGTM|CHANGES REQUESTED)" + DECOR + r"\.?" + DECOR
                     + r"[ \t]*$")
HEADER = re.compile(LEAD + r"(F[1-9]\d*)" + SEP + r"\[(P1|P2|P3|UNVERIFIED)\]")  # F01 is not a number
STATUS = re.compile(LEAD + r"(?:Earlier[ \t]+)?(F[1-9]\d*)" + SEP
                    + r"(FIXED DIFFERENTLY|NOT FIXED|FIXED)\b")
OPENS_LIKE_FINDING = re.compile(LEAD + r"(?:F\d+\b|\[?P[12]\b)")
FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")  # CommonMark: a backtick fence's info string has no backtick
TAG = re.compile(r"\[(P1|P2)\]")
BACKTICKS = re.compile(r"`+")
BLOCKING = ("P1", "P2")
NONE_COVERS = 3


class Refused(Exception):
    pass


def read(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace") as handle:
        return handle.read()


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def git(repo: str, *args: str) -> str:
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=True).stdout.strip()


def commit(repo: str, rev: str) -> str:
    result = subprocess.run(["git", "-C", repo, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}"],
                            capture_output=True, text=True)
    if result.returncode != 0:
        raise Refused(f"{rev} is not a commit in {repo}")
    return result.stdout.strip()


def is_ancestor(repo: str, older: str, newer: str) -> bool:
    """True or False from git; any other answer (a bad name, a broken repository) stops the step."""
    result = subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", older, newer],
                            capture_output=True, text=True)
    if result.returncode not in (0, 1):
        raise Refused(f"git merge-base --is-ancestor {older} {newer}: {result.stderr.strip()}")
    return result.returncode == 0


def store(repo: str) -> str:
    return os.path.join(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir"), "codex-review")


def parse(last: str) -> dict:
    """The verdict and findings of a round, read from its final message alone. Fails closed: anything that may
    hide a blocking finding makes the round INCONCLUSIVE rather than clean."""
    lines, trouble, fence = [], [], None
    for line in last.splitlines():
        line = line.rstrip("\r")
        if fence is not None:
            if re.fullmatch(r" {0,3}" + re.escape(fence[0]) + "{" + str(len(fence)) + r",}[ \t]*", line):
                fence = None
            elif HEADER.match(line) or OPENS_LIKE_FINDING.match(line) or TAG.search(line):
                trouble.append(f"a finding inside a code fence: {line.strip()[:60]}")
            continue
        opened = FENCE_OPEN.match(line)
        if opened and not (opened.group(1)[0] == "`" and "`" in opened.group(2)):
            fence = opened.group(1)
            continue
        lines.append(line)
    if fence is not None:
        trouble.append("a code fence never closes")
    body = [line for line in lines if line.strip()]
    raw = [line.rstrip("\r") for line in last.splitlines() if line.strip()]
    verdict = VERDICT.match(body[-1]) if body and raw and raw[-1] == body[-1] else None
    if not verdict:
        trouble.append("its last line is not the verdict")
    if any(VERDICT.match(line) for line in body[:-1]):
        trouble.append("more than one verdict line")
    findings: dict[str, str] = {}
    statuses: dict[str, str] = {}
    for line in body[:-1] if verdict else body:
        header, status = HEADER.match(line), STATUS.match(line)
        if header:
            name, severity = header.groups()
            if name in findings:
                trouble.append(f"{name} is used twice")
            findings[name] = severity
            rest = line[header.end():]
        elif status:
            name, state = status.groups()
            if name in statuses:
                trouble.append(f"earlier {name} is given twice")
            statuses[name] = state
            rest = line[status.end():]
        elif OPENS_LIKE_FINDING.match(line):
            trouble.append(f"a line opens like a finding but is not one: {line.strip()[:60]}")
            continue
        else:
            rest = line
        if TAG.search(without_code_spans(rest)):
            trouble.append(f"a [P1] or [P2] outside a finding header and outside backticks: {line.strip()[:60]}")
    # An earlier finding Codex still sees open blocks this round too, until it is answered here.
    blocking = sorted((n for n, s in findings.items() if s in BLOCKING), key=lambda n: int(n[1:]))
    blocking += sorted((f"Earlier-{n}" for n, state in statuses.items() if state == "NOT FIXED"),
                       key=lambda n: int(n[len("Earlier-F"):]))
    return {"verdict": "INCONCLUSIVE" if trouble else verdict.group(1), "trouble": trouble,
            "findings": findings, "blocking": blocking}


def seal(record: dict) -> str:
    """A hash over every field but itself, so an accidental edit of one field is caught, not obeyed."""
    return digest(json.dumps({k: v for k, v in record.items() if k != "seal"}, sort_keys=True))


def without_code_spans(line: str) -> str:
    """The line with its inline code removed, as CommonMark pairs it: a run of n backticks opens a span that the
    next run of exactly n closes; a run with no partner is literal text."""
    out, at = [], 0
    while True:
        opener = BACKTICKS.search(line, at)
        if not opener:
            return "".join(out) + line[at:]
        closer = next((run for run in BACKTICKS.finditer(line, opener.end())
                       if len(run.group()) == len(opener.group())), None)
        if closer is None:
            out.append(line[at:opener.end()])
            at = opener.end()
        else:
            out.append(line[at:opener.start()])
            at = closer.end()


def read_records(directory: str) -> list[dict]:
    path = os.path.join(directory, "verdicts.jsonl")
    if not os.path.exists(path):
        return []
    records = []
    with open(path) as handle:
        for number, line in enumerate(handle, 1):
            if line.strip():
                try:
                    record = json.loads(line)
                except ValueError:
                    raise Refused(f"verdicts.jsonl line {number} is not JSON") from None
                if not isinstance(record, dict) or record.get("kind") not in ("verdict", "answer"):
                    raise Refused(f"verdicts.jsonl line {number} is neither a round nor an answer")
                if record.get("seal") != seal(record):
                    raise Refused(f"verdicts.jsonl line {number} has changed since it was written")
                records.append(record)
    return records


def append(directory: str, record: dict) -> None:
    os.makedirs(directory, exist_ok=True)
    with open(os.path.join(directory, "verdicts.jsonl"), "a") as handle:
        handle.write(json.dumps(dict(record, seal=seal(record)), sort_keys=True) + "\n")


def covering(repo: str, records: list[dict], base: str, rev: str) -> dict | None:
    """The round that counts for rev: on its first-parent line outside base, nearest rev, and of the rounds on
    that commit the one Codex ran last (by when it wrote its final message), not the one recorded last."""
    rounds: dict[str, dict] = {}
    for record in records:
        if record["kind"] == "verdict" and isinstance(record.get("head"), str) \
                and (record["head"] not in rounds or record.get("ran", 0) >= rounds[record["head"]].get("ran", 0)):
            rounds[record["head"]] = record
    for sha in git(repo, "rev-list", "--first-parent", f"{base}..{rev}").split():
        if sha in rounds:
            return rounds[sha]
    return None


def cmd_record(args: argparse.Namespace) -> int:
    directory = store(args.repo)
    snapshot = os.path.abspath(args.snapshot)
    clone = os.path.join(snapshot, "repo")
    head = commit(clone, "HEAD")
    commit(args.repo, head)  # the reviewed commit must be one of this repository's
    clean = git(clone, "status", "--porcelain", "--untracked-files=all") == ""
    try:
        last = read(os.path.join(snapshot, "last.txt"))
        ran = os.stat(os.path.join(snapshot, "last.txt")).st_mtime_ns
    except OSError:
        last, ran = "", 0  # Codex wrote no final message: the round is inconclusive, and recorded as such
    for earlier in read_records(directory):
        if earlier["kind"] == "verdict" and earlier.get("snapshot") == snapshot and earlier.get("ran") == ran:
            print(f"already recorded as round {earlier['id']}")
            return 0
    log = os.path.join(snapshot, "review.txt")
    try:
        held = read(os.path.join(snapshot, "held.txt")).strip() == "yes" and os.path.isfile(log)
    except OSError:
        held = False  # no step 4 result, or no log whose header it read: not shown to hold
    result = parse(last)
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    ident = f"{now}-{head[:12]}"
    logs = os.path.join(directory, "logs")
    os.makedirs(logs, exist_ok=True)
    if os.path.isfile(log):
        shutil.copyfile(log, os.path.join(logs, f"{ident}.log"))
    with open(os.path.join(logs, f"{ident}.last"), "w", encoding="utf-8") as handle:
        handle.write(last)
    append(directory, {
        "kind": "verdict", "id": ident, "time": now, "ran": ran, "snapshot": snapshot, "head": head,
        "clean": clean, "held": held,
        "last": f"logs/{ident}.last", "last_sha256": digest(last),
        "verdict": result["verdict"], "blocking": result["blocking"],
    })
    print(f"recorded round {ident}: {result['verdict']}; blocking: {', '.join(result['blocking']) or 'none'};"
          f" sandbox {'held' if held else 'NOT SHOWN'}{'' if clean else '; uncommitted work, so no merge counts it'}")
    for reason in result["trouble"]:
        print(f"  inconclusive: {reason}")
    return 0


def kept_message(directory: str, record: dict) -> str:
    try:
        text = read(os.path.join(directory, record["last"]))
    except (OSError, KeyError, TypeError):
        raise Refused(f"the final message of round {record.get('id')} is missing") from None
    if digest(text) != record.get("last_sha256"):
        raise Refused(f"the final message of round {record.get('id')} has changed since it was recorded")
    return text


def cmd_answer(args: argparse.Namespace) -> int:
    directory = store(args.repo)
    base, head = commit(args.repo, args.base), commit(args.repo, "HEAD")
    records = read_records(directory)
    record = covering(args.repo, records, base, head)
    if record is None:
        print(f"no round on this branch's own commits to answer", file=sys.stderr)
        return NONE_COVERS
    if record.get("id") != args.verdict:
        print(f"round {args.verdict} is not the one that counts for this branch now ({record.get('id')})",
              file=sys.stderr)
        return 1
    blocking = parse(kept_message(directory, record))["blocking"]
    if args.finding not in blocking:
        print(f"{args.finding} is not a blocking finding of round {record['id']}"
              f" (blocking: {', '.join(blocking) or 'none'})", file=sys.stderr)
        return 1
    if args.fixed is not None:
        fixed = commit(args.repo, args.fixed)
        if not fixes(args.repo, record["head"], fixed, head):
            print(f"{args.fixed} is not a commit on this branch after the reviewed {record['head'][:12]}",
                  file=sys.stderr)
            return 1
        answer = {"fixed": fixed}
    elif (args.rejected or "").strip():
        answer = {"rejected": args.rejected.strip()}
    else:
        print("a rejection needs its reason", file=sys.stderr)
        return 1
    append(directory, {"kind": "answer", "time": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                       "verdict": record["id"], "head": record["head"], "finding": args.finding, **answer})
    print(f"answered {args.finding} of round {record['id']}")
    return 0


def fixes(repo: str, reviewed: str, fixed: str, rev: str) -> bool:
    """A fix is a commit after the reviewed one that rev still contains."""
    return fixed != reviewed and is_ancestor(repo, reviewed, fixed) and is_ancestor(repo, fixed, rev)


def counts(repo: str, answer: dict, record: dict, rev: str) -> bool:
    if answer.get("verdict") != record["id"] or answer.get("head") != record["head"]:
        return False
    if "rejected" in answer:
        return isinstance(answer["rejected"], str) and answer["rejected"].strip() != ""
    fixed = answer.get("fixed")
    return isinstance(fixed, str) and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", fixed) is not None \
        and fixes(repo, record["head"], fixed, rev)


def cmd_check(args: argparse.Namespace) -> int:
    directory = store(args.repo)
    base, rev = commit(args.repo, args.base), commit(args.repo, args.rev)
    records = read_records(directory)
    record = covering(args.repo, records, base, rev)
    if record is None:
        print(f"no Codex round on a commit of {args.rev}'s own line outside {args.base}", file=sys.stderr)
        return NONE_COVERS
    result = parse(kept_message(directory, record))
    later = git(args.repo, "rev-list", "--count", f"{record['head']}..{rev}")
    where = f"round {record['id']} ({later} commit(s) since)"
    if record.get("clean") is not True:
        print(f"{where}: it reviewed uncommitted work, which is not what merges", file=sys.stderr)
        return 1
    if record.get("held") is not True:
        print(f"{where}: the run's sandbox was not shown to hold", file=sys.stderr)
        return 1
    if result["verdict"] == "INCONCLUSIVE":
        print(f"{where}: inconclusive: {'; '.join(result['trouble'])}", file=sys.stderr)
        return 1
    if result["verdict"] == "CHANGES REQUESTED" and not result["blocking"]:
        print(f"{where}: CHANGES REQUESTED with no finding marked P1 or P2, so nothing to answer", file=sys.stderr)
        return 1
    # An LGTM beside a P1 or P2 finding is held to the finding.
    answered = {a.get("finding") for a in records if a["kind"] == "answer" and counts(args.repo, a, record, rev)}
    open_findings = [name for name in result["blocking"] if name not in answered]
    if open_findings:
        print(f"{where}: {result['verdict']}; open: {', '.join(open_findings)}", file=sys.stderr)
        return 1
    answered_note = f"; every blocking finding answered ({', '.join(result['blocking'])})" if result["blocking"] else ""
    print(f"{where}: {result['verdict']}{answered_note}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--repo", default=".")
    steps = parser.add_subparsers(dest="step", required=True)
    record = steps.add_parser("record")
    record.add_argument("--snapshot", required=True, help="the review's snapshot folder from step 2")
    answer = steps.add_parser("answer")
    answer.add_argument("--base", required=True, help="the branch this one merges into")
    answer.add_argument("--verdict", required=True, help="the round's id, as record printed it")
    answer.add_argument("--finding", required=True)
    how = answer.add_mutually_exclusive_group(required=True)
    how.add_argument("--fixed", help="the commit that fixes it")
    how.add_argument("--rejected", help="why it is not changed")
    check = steps.add_parser("check")
    check.add_argument("--base", required=True, help="the branch this one merges into")
    check.add_argument("--rev", default="HEAD")
    args = parser.parse_args(argv)
    try:
        return {"record": cmd_record, "answer": cmd_answer, "check": cmd_check}[args.step](args)
    except Refused as refusal:
        print(refusal, file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as error:
        print(f"git failed: {' '.join(error.cmd)}: {error.stderr.strip()}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
