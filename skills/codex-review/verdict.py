"""Keep each /codex-review verdict, tied to the commit it reviewed, where a merge script can check it.

    verdict.py record --log REVIEW.TXT --last LAST.TXT --head SHA --held yes|no
        after step 4: keep the run's log, its final message (codex exec -o LAST.TXT) and its verdict
    verdict.py answer --base BASE --finding F2 (--fixed SHA | --rejected REASON)
        step 5: answer a blocking finding of the verdict covering HEAD
    verdict.py check --base BASE [--rev REV]
        is REV's branch covered by a verdict with nothing open?

Everything lives in the repository's common git directory, under codex-review/, so every worktree of one
repository shares it and nothing is committed: logs/<id>.log and logs/<id>.last (copies of Codex's log and of
its final message) and verdicts.jsonl (one line per verdict and per answer). The verdict and findings are read
from the final message, which Codex writes itself, never from the log, where command output could imitate
them; `check` re-reads the kept copy, checked against its hash, rather than trusting the line beside it.

A verdict covers a branch when the commit it reviewed is in BASE..REV: on the branch, not already in its base,
so a verdict on a commit the branch inherited covers nothing. Of those, `check` takes the one nearest REV. It
passes when that run's sandbox held and every blocking finding has an answer (none for a clean LGTM). A
blocking finding is one marked P1 or P2; P3 and UNVERIFIED do not block. A final message whose last line is not
a verdict, or with a P1 or P2 tag outside a numbered finding, is inconclusive. Answers belong to one verdict,
by its id. Commits made after the reviewed one are counted, not judged: whether they needed another round
stays with the session, and a merge rule that wants none can read the count.

Exit status: 0 done or passing; 1 bad usage, or `check` failing with the reason; 2 no verdict covers REV.
Plan 0046, issue #78.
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

# The verdict line, anchored, tolerating what a model adds around a line it was told to emit verbatim; the
# prompt's own `'CODEX VERDICT: LGTM' or 'CODEX VERDICT: CHANGES REQUESTED'.` line never matches.
VERDICT = re.compile(r"""^[ \t]*['"*]*CODEX VERDICT: (LGTM|CHANGES REQUESTED)['"*.]*[ \t]*$""", re.M)
# A finding's first line: `F3 [P2] …`, perhaps as a bullet or in bold.
FINDING = re.compile(r"^[ \t]*(?:[-*][ \t]+)?\**(F\d+)\**[ \t]*\**\[(P1|P2|P3|UNVERIFIED)\]", re.M)
BLOCKING = ("P1", "P2")


def read(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace") as handle:
        return handle.read()


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def git(repo: str, *args: str) -> str:
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=True).stdout.strip()


def store(repo: str) -> str:
    return os.path.join(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir"), "codex-review")


RANK = {"P1": 3, "P2": 2, "P3": 1, "UNVERIFIED": 0}
TAG = re.compile(r"\[(P1|P2)\]")


def parse(last: str) -> dict:
    """The verdict and findings of a run, read from its final message alone."""
    lines = [line for line in last.splitlines() if line.strip()]
    match = VERDICT.match(lines[-1]) if lines else None
    findings: dict[str, str] = {}
    for name, severity in FINDING.findall(last):
        if name not in findings or RANK[severity] > RANK[findings[name]]:  # a repeated label keeps its highest
            findings[name] = severity
    tagged = len(TAG.findall(last))
    attached = sum(1 for _, severity in FINDING.findall(last) if severity in BLOCKING)
    verdict = match.group(1) if match else "INCONCLUSIVE"
    if tagged != attached:
        verdict = "INCONCLUSIVE"  # a P1 or P2 this parser did not tie to a numbered finding
    return {
        "verdict": verdict,
        "findings": findings,
        "blocking": sorted((n for n, s in findings.items() if s in BLOCKING), key=lambda n: int(n[1:])),
    }


def read_records(directory: str) -> list[dict]:
    path = os.path.join(directory, "verdicts.jsonl")
    if not os.path.exists(path):
        return []
    with open(path) as handle:
        return [json.loads(line) for line in handle if line.strip()]


def append(directory: str, record: dict) -> None:
    os.makedirs(directory, exist_ok=True)
    with open(os.path.join(directory, "verdicts.jsonl"), "a") as handle:
        handle.write(json.dumps(record, sort_keys=True) + "\n")


def is_ancestor(repo: str, older: str, newer: str) -> bool:
    return subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", older, newer],
                          capture_output=True).returncode == 0


def covering(repo: str, records: list[dict], base: str, rev: str) -> dict | None:
    """Of the verdicts on commits in base..rev, the one nearest rev; the later record on a tie."""
    best, best_distance = None, None
    for record in records:
        if record["kind"] != "verdict" or not is_ancestor(repo, record["head"], rev) \
                or is_ancestor(repo, record["head"], base):
            continue
        distance = int(git(repo, "rev-list", "--count", f"{record['head']}..{rev}"))
        if best_distance is None or distance <= best_distance:
            best, best_distance = record, distance
    return best


def cmd_record(args: argparse.Namespace) -> int:
    directory = store(args.repo)
    head = git(args.repo, "rev-parse", "--verify", f"{args.head}^{{commit}}")
    try:
        last = read(args.last)
    except OSError:
        last = ""  # Codex wrote no final message: the run is inconclusive, and recorded as such
    result = parse(last)
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    ident = f"{now}-{head[:12]}"
    logs = os.path.join(directory, "logs")
    os.makedirs(logs, exist_ok=True)
    shutil.copyfile(args.log, os.path.join(logs, f"{ident}.log"))
    with open(os.path.join(logs, f"{ident}.last"), "w", encoding="utf-8") as handle:
        handle.write(last)
    append(directory, {
        "kind": "verdict", "id": ident, "time": now, "head": head,
        "tree": git(args.repo, "rev-parse", f"{head}^{{tree}}"), "held": args.held == "yes",
        "last": f"logs/{ident}.last", "last_sha256": digest(last),
        "verdict": result["verdict"], "blocking": result["blocking"],
    })
    print(f"recorded {result['verdict']} for {head[:12]}; blocking: {', '.join(result['blocking']) or 'none'};"
          f" sandbox {'held' if args.held == 'yes' else 'NOT SHOWN'}")
    return 0


def cmd_answer(args: argparse.Namespace) -> int:
    directory = store(args.repo)
    record = covering(args.repo, read_records(directory), args.base, git(args.repo, "rev-parse", "HEAD"))
    if record is None:
        print("no verdict covers HEAD to answer", file=sys.stderr)
        return 2
    blocking = parse(read(os.path.join(directory, record["last"])))["blocking"]
    if args.finding not in blocking:
        print(f"{args.finding} is not a blocking finding of the verdict on {record['head'][:12]}"
              f" (blocking: {', '.join(blocking) or 'none'})", file=sys.stderr)
        return 1
    if args.fixed:
        fixed = git(args.repo, "rev-parse", "--verify", f"{args.fixed}^{{commit}}")
        if fixed == record["head"] or not is_ancestor(args.repo, record["head"], fixed) \
                or not is_ancestor(args.repo, fixed, "HEAD"):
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
    print(f"answered {args.finding} of the verdict on {record['head'][:12]}")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    directory = store(args.repo)
    rev = git(args.repo, "rev-parse", "--verify", f"{args.rev}^{{commit}}")
    records = read_records(directory)
    record = covering(args.repo, records, args.base, rev)
    if record is None:
        print(f"no Codex verdict on a commit in {args.base}..{args.rev}", file=sys.stderr)
        return 2
    # Re-read the kept final message: the line in verdicts.jsonl is only an index to it.
    try:
        text = read(os.path.join(directory, record["last"]))
    except OSError:
        print(f"the final message of the verdict on {record['head'][:12]} is missing", file=sys.stderr)
        return 1
    if digest(text) != record["last_sha256"]:
        print(f"the final message of the verdict on {record['head'][:12]} has changed since it was recorded",
              file=sys.stderr)
        return 1
    result = parse(text)
    later = git(args.repo, "rev-list", "--count", f"{record['head']}..{rev}")
    where = f"verdict on {record['head'][:12]} ({later} commit(s) since)"
    if not record["held"]:
        print(f"{where}: the run's sandbox was not shown to hold", file=sys.stderr)
        return 1
    if result["verdict"] == "INCONCLUSIVE":
        print(f"{where}: the final message ends in no verdict line, or has a P1/P2 tag outside a numbered"
              " finding, so the run is inconclusive", file=sys.stderr)
        return 1
    if result["verdict"] == "LGTM" and not result["blocking"]:
        print(f"{where}: LGTM")
        return 0
    if result["verdict"] == "CHANGES REQUESTED" and not result["blocking"]:
        print(f"{where}: CHANGES REQUESTED with no finding marked P1 or P2, so nothing to answer", file=sys.stderr)
        return 1
    # An LGTM beside a P1 or P2 finding is held to the findings. An answer counts while its fix is still in
    # rev; a rejection always does. Answers belong to this verdict alone, by its id.
    answered = {r["finding"] for r in records if r["kind"] == "answer" and r.get("verdict") == record["id"]
                and ("rejected" in r or is_ancestor(args.repo, r["fixed"], rev))}
    open_findings = [name for name in result["blocking"] if name not in answered]
    if open_findings:
        print(f"{where}: {result['verdict']}; open: {', '.join(open_findings)}", file=sys.stderr)
        return 1
    print(f"{where}: {result['verdict']}; every blocking finding answered ({', '.join(result['blocking'])})")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--repo", default=".")
    steps = parser.add_subparsers(dest="step", required=True)
    record = steps.add_parser("record")
    record.add_argument("--log", required=True, help="the run's whole log, kept for the reader")
    record.add_argument("--last", required=True, help="the run's final message, from codex exec -o")
    record.add_argument("--head", required=True, help="the commit the snapshot reviewed")
    record.add_argument("--held", required=True, choices=("yes", "no"), help="step 4: SANDBOX HELD or not")
    answer = steps.add_parser("answer")
    answer.add_argument("--base", required=True, help="the branch this one merges into")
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
    except subprocess.CalledProcessError as error:
        print(f"git failed: {' '.join(error.cmd)}: {error.stderr.strip()}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
