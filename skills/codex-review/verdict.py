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
(step 4's result; anything but `yes`, or no file, is a sandbox not shown to hold). It refuses a snapshot whose
repo has no commit. Its exit status says the round was saved, not that it passed.

Everything lives in R's common git directory, under codex-review/, so every worktree of one repository shares it
and nothing is committed: logs/<id>.last and logs/<id>.log, copies of the final message and the log, and
verdicts.jsonl, one line per round and per answer. The verdict and findings are read from the final message,
which Codex writes itself, never from the log, where command output could imitate them. `check` re-reads the
kept message against its hash and re-checks every field it relies on. It resists honest mistakes and model
output that imitates the format; it is not tamper-proof against a process that rewrites both files.

Which round counts: the commits on REV's first-parent line that are not in BASE, nearest REV first; the first
of them with a recorded round, and of its rounds the last recorded. A review on a branch merged in from the
side does not count. `check` passes when that round's snapshot was a clean commit, its sandbox held, its final
message parses, and every blocking finding (P1 or P2) has an answer: a commit after the reviewed one that REV
still contains, or a non-blank reason. Commits made after the reviewed one are counted, not judged.

The final message parses when, outside code fences (which must close): its last non-blank line is the verdict;
every line that opens like a finding (`F3`, or `[P1]` / `[P2]` at the start, after any list marker) is a whole
finding header `F3 [P1|P2|P3|UNVERIFIED]` or a status of an earlier round's finding (`F3: FIXED`); and no finding
number repeats. Anything else is INCONCLUSIVE and does not pass.

Exit status: 0 done or passing; 1 refused, or `check` failing, with the reason; 2 bad usage; 3 no round on REV's
own commits. Plan 0046, issue #78.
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
LEAD = r"^[ \t]*(?:[-*+][ \t]+|\d+[.)][ \t]+)?" + DECOR
VERDICT = re.compile(r"^[ \t]*" + DECOR + r"CODEX VERDICT: (LGTM|CHANGES REQUESTED)" + DECOR + r"\.?" + DECOR
                     + r"[ \t]*$")
HEADER = re.compile(LEAD + r"(F\d+)" + DECOR + r":?" + DECOR + r"[ \t]*" + DECOR + r"\[(P1|P2|P3|UNVERIFIED)\]")
STATUS = re.compile(LEAD + r"(?:Earlier[ \t]+)?F\d+" + DECOR + r":?" + DECOR + r"[ \t]*" + DECOR
                    + r"(FIXED DIFFERENTLY|NOT FIXED|FIXED)\b")
OPENS_LIKE_FINDING = re.compile(LEAD + r"(?:F\d+\b|\[?P[12]\b)")
FENCE = re.compile(r"^[ \t]*(```|~~~)")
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
    """The verdict and findings of a round, read from its final message alone."""
    lines, fence = [], None
    for line in last.splitlines():
        line = line.rstrip("\r")
        opened = FENCE.match(line)
        if fence is None and opened:
            fence = opened.group(1)
        elif fence is not None and line.strip().startswith(fence):
            fence = None
        elif fence is None:
            lines.append(line)
    trouble = []
    if fence is not None:
        trouble.append("a code fence never closes")
    body = [line for line in lines if line.strip()]
    verdict = VERDICT.match(body[-1]) if body else None
    if not verdict:
        trouble.append("its last line is not the verdict")
    findings: dict[str, str] = {}
    for line in body[:-1] if verdict else body:
        header = HEADER.match(line)
        if header:
            name, severity = header.groups()
            if name in findings:
                trouble.append(f"{name} is used twice")
            findings[name] = severity
        elif OPENS_LIKE_FINDING.match(line) and not STATUS.match(line):
            trouble.append(f"a line opens like a finding but is not one: {line.strip()[:60]}")
    blocking = sorted((n for n, s in findings.items() if s in BLOCKING), key=lambda n: int(n[1:]))
    return {"verdict": "INCONCLUSIVE" if trouble else verdict.group(1), "trouble": trouble,
            "findings": findings, "blocking": blocking}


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
                records.append(record)
    return records


def append(directory: str, record: dict) -> None:
    os.makedirs(directory, exist_ok=True)
    with open(os.path.join(directory, "verdicts.jsonl"), "a") as handle:
        handle.write(json.dumps(record, sort_keys=True) + "\n")


def covering(repo: str, records: list[dict], base: str, rev: str) -> dict | None:
    """The round that counts for rev: on its first-parent line outside base, nearest rev, last recorded."""
    rounds: dict[str, dict] = {}
    for record in records:
        if record["kind"] == "verdict" and isinstance(record.get("head"), str):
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
    except OSError:
        last = ""  # Codex wrote no final message: the round is inconclusive, and recorded as such
    try:
        held = read(os.path.join(snapshot, "held.txt")).strip() == "yes"
    except OSError:
        held = False
    result = parse(last)
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    ident = f"{now}-{head[:12]}"
    logs = os.path.join(directory, "logs")
    os.makedirs(logs, exist_ok=True)
    try:
        shutil.copyfile(os.path.join(snapshot, "review.txt"), os.path.join(logs, f"{ident}.log"))
    except OSError:
        pass  # the log is for a reader; the verdict comes from the final message
    with open(os.path.join(logs, f"{ident}.last"), "w", encoding="utf-8") as handle:
        handle.write(last)
    append(directory, {
        "kind": "verdict", "id": ident, "time": now, "head": head, "clean": clean, "held": held,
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
    if args.fixed:
        fixed = commit(args.repo, args.fixed)
        if not fixes(args.repo, record["head"], fixed, head):
            print(f"{args.fixed} is not a commit on this branch after the reviewed {record['head'][:12]}",
                  file=sys.stderr)
            return 1
        answer = {"fixed": fixed}
    elif args.rejected.strip():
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
