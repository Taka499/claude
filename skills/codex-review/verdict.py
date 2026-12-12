"""Keep each /codex-review verdict, tied to the commit it reviewed, where a merge script can check it.

    verdict.py record --log REVIEW.TXT --head SHA --held yes|no   after step 4: keep the run's log and verdict
    verdict.py answer --finding F2 (--fixed SHA | --rejected REASON)   step 5: answer a blocking finding
    verdict.py check [--rev REV]                                    is REV covered by a verdict with nothing open?

Everything lives in the repository's common git directory, under codex-review/, so every worktree of one
repository shares it and nothing is committed: logs/<time>-<head>.txt (Codex's own log, copied) and
verdicts.jsonl (one line per verdict and per answer). `check` re-reads the copied log rather than trusting
the line written beside it, so a record needs a whole Codex log behind it.

A verdict covers the commit it reviewed. `check` takes the newest verdict whose commit is REV or an ancestor
of REV, and passes when that run's sandbox held and its verdict is LGTM, or when every blocking finding in it
has an answer. A blocking finding is one marked P1 or P2; P3 and UNVERIFIED do not block. Commits made after
the reviewed one are listed, not judged: deciding whether they needed another round stays with the session.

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


def git(repo: str, *args: str) -> str:
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=True).stdout.strip()


def store(repo: str) -> str:
    return os.path.join(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir"), "codex-review")


def final_answer(log: str) -> str:
    """Codex's last message: after the last line that is only `codex`, before `tokens used`."""
    lines = log.splitlines()
    starts = [i for i, line in enumerate(lines) if line.strip() == "codex"]
    body = lines[starts[-1] + 1:] if starts else lines
    for i, line in enumerate(body):
        if line.strip() == "tokens used":
            body = body[:i]
            break
    return "\n".join(body)


def parse(log: str) -> dict:
    """The verdict and findings of a run, read from its log alone."""
    answer = final_answer(log)
    verdicts = VERDICT.findall(answer)
    findings: dict[str, str] = {}
    for name, severity in FINDING.findall(answer):
        findings.setdefault(name, severity)
    return {
        "verdict": verdicts[-1] if verdicts else "INCONCLUSIVE",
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


def covering(repo: str, records: list[dict], rev: str) -> dict | None:
    """The newest verdict whose reviewed commit is rev or an ancestor of it."""
    for record in reversed(records):
        if record["kind"] == "verdict" and is_ancestor(repo, record["head"], rev):
            return record
    return None


def cmd_record(args: argparse.Namespace) -> int:
    directory = store(args.repo)
    head = git(args.repo, "rev-parse", "--verify", f"{args.head}^{{commit}}")
    with open(args.log, encoding="utf-8", errors="replace") as handle:
        text = handle.read()
    result = parse(text)
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    logs = os.path.join(directory, "logs")
    os.makedirs(logs, exist_ok=True)
    kept = os.path.join(logs, f"{now}-{head[:12]}.txt")
    shutil.copyfile(args.log, kept)
    append(directory, {
        "kind": "verdict", "time": now, "head": head, "tree": git(args.repo, "rev-parse", f"{head}^{{tree}}"),
        "held": args.held == "yes", "log": os.path.relpath(kept, directory),
        "log_sha256": hashlib.sha256(text.encode("utf-8", "replace")).hexdigest(),
        "verdict": result["verdict"], "blocking": result["blocking"],
    })
    print(f"recorded {result['verdict']} for {head[:12]}; blocking: {', '.join(result['blocking']) or 'none'};"
          f" sandbox {'held' if args.held == 'yes' else 'NOT SHOWN'}")
    return 0


def cmd_answer(args: argparse.Namespace) -> int:
    directory = store(args.repo)
    record = covering(args.repo, read_records(directory), git(args.repo, "rev-parse", "HEAD"))
    if record is None:
        print("no verdict covers HEAD to answer", file=sys.stderr)
        return 2
    if args.finding not in record["blocking"]:
        print(f"{args.finding} is not a blocking finding of the verdict on {record['head'][:12]}"
              f" (blocking: {', '.join(record['blocking']) or 'none'})", file=sys.stderr)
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
                       "head": record["head"], "finding": args.finding, **answer})
    print(f"answered {args.finding} of the verdict on {record['head'][:12]}")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    directory = store(args.repo)
    rev = git(args.repo, "rev-parse", "--verify", f"{args.rev}^{{commit}}")
    records = read_records(directory)
    record = covering(args.repo, records, rev)
    if record is None:
        print(f"no Codex verdict covers {args.rev}", file=sys.stderr)
        return 2
    # Re-read the kept log: the line in verdicts.jsonl is only an index to it.
    try:
        with open(os.path.join(directory, record["log"]), encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    except OSError:
        print(f"the log of the verdict on {record['head'][:12]} is missing", file=sys.stderr)
        return 1
    if hashlib.sha256(text.encode("utf-8", "replace")).hexdigest() != record["log_sha256"]:
        print(f"the log of the verdict on {record['head'][:12]} has changed since it was recorded", file=sys.stderr)
        return 1
    result = parse(text)
    later = git(args.repo, "rev-list", "--count", f"{record['head']}..{rev}")
    where = f"verdict on {record['head'][:12]} ({later} commit(s) since)"
    if not record["held"]:
        print(f"{where}: the run's sandbox was not shown to hold", file=sys.stderr)
        return 1
    if result["verdict"] == "INCONCLUSIVE":
        print(f"{where}: no verdict line in the log, so the run is inconclusive", file=sys.stderr)
        return 1
    if result["verdict"] == "LGTM":
        print(f"{where}: LGTM")
        return 0
    # An answer counts while its fix is still in rev; a rejection always does.
    answered = {r["finding"] for r in records if r["kind"] == "answer" and r["head"] == record["head"]
                and ("rejected" in r or is_ancestor(args.repo, r["fixed"], rev))}
    open_findings = [name for name in result["blocking"] if name not in answered]
    if not result["blocking"]:
        print(f"{where}: CHANGES REQUESTED with no finding marked P1 or P2, so nothing to answer", file=sys.stderr)
        return 1
    if open_findings:
        print(f"{where}: CHANGES REQUESTED; open: {', '.join(open_findings)}", file=sys.stderr)
        return 1
    print(f"{where}: CHANGES REQUESTED; every blocking finding answered ({', '.join(result['blocking'])})")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--repo", default=".")
    steps = parser.add_subparsers(dest="step", required=True)
    record = steps.add_parser("record")
    record.add_argument("--log", required=True)
    record.add_argument("--head", required=True, help="the commit the snapshot reviewed")
    record.add_argument("--held", required=True, choices=("yes", "no"), help="step 4: SANDBOX HELD or not")
    answer = steps.add_parser("answer")
    answer.add_argument("--finding", required=True)
    how = answer.add_mutually_exclusive_group(required=True)
    how.add_argument("--fixed", help="the commit that fixes it")
    how.add_argument("--rejected", help="why it is not changed")
    check = steps.add_parser("check")
    check.add_argument("--rev", default="HEAD")
    args = parser.parse_args(argv)
    try:
        return {"record": cmd_record, "answer": cmd_answer, "check": cmd_check}[args.step](args)
    except subprocess.CalledProcessError as error:
        print(f"git failed: {' '.join(error.cmd)}: {error.stderr.strip()}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
