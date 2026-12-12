"""Keep each /codex-review verdict, tied to the commit it reviewed, where a merge script can check it.

    verdict.py --repo R record --snapshot DIR --base BASE
        after step 4: keep the round's verdict; prints the round's id
    verdict.py --repo R answer --base BASE --verdict ID --finding F2 (--fixed SHA | --rejected REASON)
        step 5: answer a blocking finding of that round
    verdict.py --repo R check --base BASE [--rev REV]
        may REV merge into BASE, as far as Codex's review goes?

`record` reads the snapshot folder of /codex-review steps 2 to 4, not paths the caller names one by one:
DIR/repo (the clone Codex read: its HEAD is the reviewed commit, and it must hold no uncommitted change),
DIR/last.txt (Codex's final message, from `codex exec -o`, in the shape of review-schema.json), DIR/review.txt
(its whole log) and DIR/held.txt (step 4's final result; anything but `yes`, no file, or no log beside it, is a
sandbox not shown to hold). BASE is what Codex diffed against, resolved and kept. It refuses a snapshot whose
repo has no commit. Its exit status says the round was saved, not that it passed.

Everything lives in R's common git directory, under codex-review/, so every worktree of one repository shares it
and nothing is committed: logs/<id>.last and logs/<id>.log, copies of the final message and the log, and
verdicts.jsonl, one line per round and per answer. The verdict and findings are read from the final message,
which Codex writes itself, never from the log, where command output could imitate them. Every step refuses a
verdicts.jsonl line whose seal (a hash over its fields) no longer matches, a key given twice, and a kept message
in logs/ with no line, so an edited or lost line stops the gate instead of changing its answer. `check` re-reads
the kept message against its hash and re-checks every field it relies on. It resists honest mistakes, answers off
the schema and accidental edits; it is not tamper-proof against a process that rewrites the files on purpose.

Which round counts: the commits on REV's first-parent line that are not in BASE, nearest REV first; the first of
them with a recorded round, and of its rounds the one that ended last (the last write of its log or answer).
Recording the same snapshot twice is a no-op. A review on a branch merged in from the side does not count.
`check` passes when that round reviewed the diff against a commit BASE contains, from a clean commit, with its
sandbox held, its answer in the schema's shape, and every blocking finding answered: by a commit after the
reviewed one that REV still contains, or by a non-blank reason. Commits made after the reviewed one are counted,
not judged.

The final message is JSON in the shape of review-schema.json, beside this file, which step 3 hands to
`codex exec --output-schema`: earlier (each previous-round finding's status), findings (id F<n>, severity P1, P2,
P3 or UNVERIFIED, title, evidence, fix) and verdict. It is checked again here, since a schema is a request to the
model: any other shape, a repeated number, a key given twice, an unknown value, or an `earlier` that does not
give exactly the round before's findings is INCONCLUSIVE and does not pass. Blocking: a finding marked P1 or P2,
and an earlier one marked NOT FIXED, as `Earlier-F3`, answered like a finding of this round. CHANGES REQUESTED
with nothing blocking does not pass, since nothing tells what is open.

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
import time

SEVERITIES = ("P1", "P2", "P3", "UNVERIFIED")
STATES = ("FIXED", "NOT FIXED", "FIXED DIFFERENTLY")
VERDICTS = ("LGTM", "CHANGES REQUESTED")
FINDING_ID = re.compile(r"F[1-9][0-9]*")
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


def unique_keys(pairs: list[tuple[str, object]]) -> dict:
    """json.loads keeps the last of a repeated key; a reader that kept the first would see another message."""
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)):
        raise ValueError(f"a repeated key: {sorted(k for k in set(keys) if keys.count(k) > 1)}")
    return dict(pairs)


def parse(last: str, expected: list[str] | None = None, first_number: int = 1) -> dict:
    """The verdict and findings of a round, from its final message: JSON in the shape of review-schema.json, which
    `codex exec --output-schema` asks Codex for. Checked again here, field by field, since the schema is a request
    to the model; anything off makes the round INCONCLUSIVE."""
    trouble: list[str] = []
    findings: dict[str, str] = {}
    statuses: dict[str, str] = {}
    try:
        data = json.loads(last, object_pairs_hook=unique_keys)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        return {"verdict": "INCONCLUSIVE", "trouble": ["the final message is not a JSON object"],
                "findings": findings, "earlier": statuses, "blocking": []}
    if set(data) != {"earlier", "findings", "verdict"}:
        trouble.append(f"its fields are {sorted(data)}, not earlier, findings and verdict")
    if data.get("verdict") not in VERDICTS:
        trouble.append(f"its verdict is {data.get('verdict')!r}")
    for key, fields, kind, into in (("findings", {"id", "severity", "title", "evidence", "fix"}, "severity",
                                     findings),
                                    ("earlier", {"id", "status"}, "status", statuses)):
        items = data.get(key)
        if not isinstance(items, list):
            trouble.append(f"{key} is not a list")
            continue
        for item in items:
            if not isinstance(item, dict) or set(item) != fields \
                    or not all(isinstance(value, str) for value in item.values()):
                trouble.append(f"an entry of {key} is not in the schema's shape: {str(item)[:60]}")
                continue
            if not FINDING_ID.fullmatch(item["id"]):
                trouble.append(f"{item['id']!r} in {key} is not a finding number")
            elif item[kind] not in (SEVERITIES if kind == "severity" else STATES):
                trouble.append(f"{item['id']} in {key} has {kind} {item[kind]!r}")
            elif item["id"] in into:
                trouble.append(f"{item['id']} is used twice in {key}")
            else:
                into[item["id"]] = item[kind]
    # Every finding still owed from earlier rounds must get its status, so a later round cannot drop one. A status
    # for another earlier finding is allowed; a new finding takes a number no earlier round used.
    if expected is not None and not trouble and not set(expected) <= set(statuses):
        trouble.append(f"earlier leaves out {sorted(set(expected) - set(statuses))}, still owed from earlier rounds")
    if expected is not None and not trouble:  # None: a round recorded before owed sets existed
        for name in statuses:
            if int(name[1:]) >= first_number:
                trouble.append(f"earlier gives a status to {name}, which no earlier round found")
        for name in findings:
            if int(name[1:]) < first_number:
                trouble.append(f"{name} reuses a number an earlier round used; this round numbers from F{first_number}")
    # An earlier finding Codex still sees open blocks this round too, until it is answered here.
    blocking = sorted((n for n, s in findings.items() if s in BLOCKING), key=lambda n: int(n[1:]))
    blocking += sorted((f"Earlier-{n}" for n, state in statuses.items() if state == "NOT FIXED"),
                       key=lambda n: int(n[len("Earlier-F"):]))
    return {"verdict": "INCONCLUSIVE" if trouble else data["verdict"], "trouble": trouble,
            "findings": findings, "earlier": statuses, "blocking": blocking}


def seal(record: dict) -> str:
    """A hash over every field but itself, so an accidental edit of one field is caught, not obeyed."""
    return digest(json.dumps({k: v for k, v in record.items() if k != "seal"}, sort_keys=True))


def read_records(directory: str) -> list[dict]:
    path = os.path.join(directory, "verdicts.jsonl")
    if not os.path.exists(path):
        return []
    records = []
    with open(path) as handle:
        for number, line in enumerate(handle, 1):
            if line.strip():
                try:
                    record = json.loads(line, object_pairs_hook=unique_keys)
                except ValueError:
                    raise Refused(f"verdicts.jsonl line {number} is not JSON with each key once") from None
                if not isinstance(record, dict) or record.get("kind") not in ("verdict", "answer"):
                    raise Refused(f"verdicts.jsonl line {number} is neither a round nor an answer")
                if record.get("seal") != seal(record):
                    raise Refused(f"verdicts.jsonl line {number} has changed since it was written")
                records.append(record)
    # Every kept message has its line: a line lost by accident must not revive the round before it.
    ids = {record.get("id") for record in records if record["kind"] == "verdict"}
    logs = os.path.join(directory, "logs")
    kept = {name[:-len(".last")] for name in os.listdir(logs) if name.endswith(".last")} if os.path.isdir(logs) else set()
    if kept - ids:
        raise Refused(f"round {sorted(kept - ids)[0]} has its message in logs/ but no line in verdicts.jsonl")
    return records


def append(directory: str, record: dict) -> None:
    os.makedirs(directory, exist_ok=True)
    with open(os.path.join(directory, "verdicts.jsonl"), "a") as handle:
        handle.write(json.dumps(dict(record, seal=seal(record)), sort_keys=True) + "\n")


def rounds_on_line(repo: str, records: list[dict], base: str, rev: str) -> list[dict]:
    """The rounds on rev's first-parent line outside base: nearest rev first, and on one commit, the one that ended
    last first."""
    by_head: dict[str, list[dict]] = {}
    for record in records:
        if record["kind"] == "verdict" and isinstance(record.get("head"), str):
            by_head.setdefault(record["head"], []).append(record)
    ordered = []
    for sha in git(repo, "rev-list", "--first-parent", f"{base}..{rev}").split():
        ordered += sorted(by_head.get(sha, []), key=lambda r: r.get("ran", 0) if isinstance(r.get("ran"), int) else 0,
                          reverse=True)
    return ordered


def covering(repo: str, records: list[dict], base: str, rev: str) -> dict | None:
    """The round that counts for rev."""
    rounds = rounds_on_line(repo, records, base, rev)
    return rounds[0] if rounds else None


def counts_for(repo: str, record: dict, base: str) -> bool:
    """A round can count for a merge into base: a clean commit, its sandbox held, its diff against what base contains."""
    return record.get("clean") is True and record.get("held") is True and isinstance(record.get("base"), str) \
        and is_ancestor(repo, record["base"], base)


def owed_after(repo: str, directory: str, records: list[dict], before: dict, base: str) -> tuple[list[str], int]:
    """What the round after `before` owes, and the first number it may give a new finding.

    Owed: the blocking items a later round must give a status to. From `before`: what it owed itself and did not
    mark FIXED or FIXED DIFFERENTLY (all of it, if `before` was inconclusive, or is a round `check` would not count:
    dirty, not shown to hold, or against a base the merge target does not contain, since such
    a round settles nothing), any earlier item it marked NOT FIXED, and its own findings marked P1 or P2; less any
    the session rejected with a reason in `before`, each rejection clearing only its own kind. Fixes
    stay owed until a later round marks them FIXED, which is its check of the fix. Numbers run on across rounds, so
    a carried F1 is never confused with a new one."""
    owed_before = before.get("expected_earlier") or []
    first_before = number_of(before)
    result = parse(kept_message(directory, before), owed_before, first_before)
    answers = [r for r in records if r["kind"] == "answer" and r.get("verdict") == before.get("id") and "rejected" in r]
    rejected_earlier = {str(r.get("finding", "")).removeprefix("Earlier-") for r in answers
                        if str(r.get("finding", "")).startswith("Earlier-")}
    rejected_new = {r.get("finding") for r in answers if not str(r.get("finding", "")).startswith("Earlier-")}
    # Carried items: a round settles one only by marking it FIXED, and only if it was conclusive, reviewed a clean
    # commit against a base the merge target contains and held its sandbox: the rounds `check` would count. Any earlier item it marks NOT FIXED is owed again, owed before or not.
    settles = result["verdict"] != "INCONCLUSIVE" and counts_for(repo, before, base)
    carried = {name for name, state in result["earlier"].items() if state == "NOT FIXED"}
    if settles:
        carried |= {name for name in owed_before if result["earlier"].get(name) == "NOT FIXED"}
    else:
        carried |= set(owed_before)
    # Rejections clear only their own kind: Earlier-F3 a carried item, F3 a new finding of that round.
    owed = (carried - rejected_earlier) | ({name for name, severity in result["findings"].items()
                                           if severity in BLOCKING} - rejected_new)
    used = [int(name[1:]) for name in (*owed_before, *result["findings"], *result["earlier"])]
    return sorted(owed, key=lambda n: int(n[1:])), max([first_before, *(n + 1 for n in used)])


def cmd_owed(args: argparse.Namespace) -> int:
    """For the next round's prompt: the earlier findings to list, and where its numbering starts."""
    directory = store(args.repo)
    base, head = commit(args.repo, args.base), commit(args.repo, "HEAD")
    records = read_records(directory)
    before = rounds_on_line(args.repo, records, base, head)
    owed, first_number = owed_after(args.repo, directory, records, before[0], base) if before else ([], 1)
    print(f"earlier: {', '.join(owed) or 'none'}")
    print(f"number new findings from F{first_number}")
    return 0


def cmd_record(args: argparse.Namespace) -> int:
    directory = store(args.repo)
    snapshot = os.path.abspath(args.snapshot)
    clone = os.path.join(snapshot, "repo")
    head = commit(clone, "HEAD")
    commit(args.repo, head)  # the reviewed commit must be one of this repository's
    clean = git(clone, "status", "--porcelain", "--untracked-files=all") == ""
    base = commit(args.repo, args.base)
    log = os.path.join(snapshot, "review.txt")
    try:
        last = read(os.path.join(snapshot, "last.txt"))
    except OSError:
        last = ""  # Codex wrote no final message: the round is inconclusive, and recorded as such
    # When the run ended: the last write of its log or its answer. A run that wrote neither is ordered by now.
    times = [os.stat(path).st_mtime_ns for path in (log, os.path.join(snapshot, "last.txt")) if os.path.isfile(path)]
    ran = max(times) if times else time.time_ns()
    records = read_records(directory)
    for earlier in records:
        if earlier["kind"] == "verdict" and earlier.get("snapshot") == snapshot and earlier.get("ran") == ran:
            print(f"already recorded as round {earlier['id']}")
            return 0
    try:
        held = read(os.path.join(snapshot, "held.txt")).strip() == "yes" and os.path.isfile(log)
    except OSError:
        held = False  # no step 4 result, or no log whose header it read: not shown to hold
    before = rounds_on_line(args.repo, records, base, head)
    expected, first_number = owed_after(args.repo, directory, records, before[0], base) if before else ([], 1)
    result = parse(last, expected, first_number)
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    ident = f"{now}-{head[:12]}"
    logs = os.path.join(directory, "logs")
    os.makedirs(logs, exist_ok=True)
    if os.path.isfile(log):
        shutil.copyfile(log, os.path.join(logs, f"{ident}.log"))
    with open(os.path.join(logs, f"{ident}.last"), "w", encoding="utf-8") as handle:
        handle.write(last)
    append(directory, {
        "kind": "verdict", "id": ident, "time": now, "ran": ran, "snapshot": snapshot, "head": head, "base": base,
        "expected_earlier": expected, "first_number": first_number,
        "clean": clean, "held": held,
        "last": f"logs/{ident}.last", "last_sha256": digest(last),
        "verdict": result["verdict"], "blocking": result["blocking"],
    })
    print(f"recorded round {ident}: {result['verdict']}; blocking: {', '.join(result['blocking']) or 'none'};"
          f" sandbox {'held' if held else 'NOT SHOWN'}{'' if clean else '; uncommitted work, so no merge counts it'}")
    for reason in result["trouble"]:
        print(f"  inconclusive: {reason}")
    print("  for the next round, see `verdict.py ... owed --base BASE` once its answers are in")
    return 0


def number_of(record: dict) -> int:
    return record["first_number"] if isinstance(record.get("first_number"), int) else 1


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
    blocking = parse(kept_message(directory, record), record.get("expected_earlier"), number_of(record))["blocking"]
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
    result = parse(kept_message(directory, record), record.get("expected_earlier"), number_of(record))
    later = git(args.repo, "rev-list", "--count", f"{record['head']}..{rev}")
    where = f"round {record['id']} ({later} commit(s) since)"
    if not isinstance(record.get("base"), str) or not is_ancestor(args.repo, record["base"], base):
        print(f"{where}: it reviewed the diff against {str(record.get('base'))[:12]}, which {args.base} does not"
              " contain, so the merge would bring in commits it did not see", file=sys.stderr)
        return 1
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
    record.add_argument("--base", required=True, help="what Codex diffed against: the branch this one merges into")
    answer = steps.add_parser("answer")
    answer.add_argument("--base", required=True, help="the branch this one merges into")
    answer.add_argument("--verdict", required=True, help="the round's id, as record printed it")
    answer.add_argument("--finding", required=True)
    how = answer.add_mutually_exclusive_group(required=True)
    how.add_argument("--fixed", help="the commit that fixes it")
    how.add_argument("--rejected", help="why it is not changed")
    owed = steps.add_parser("owed")
    owed.add_argument("--base", required=True, help="the branch this one merges into")
    check = steps.add_parser("check")
    check.add_argument("--base", required=True, help="the branch this one merges into")
    check.add_argument("--rev", default="HEAD")
    args = parser.parse_args(argv)
    try:
        return {"record": cmd_record, "answer": cmd_answer, "owed": cmd_owed, "check": cmd_check}[args.step](args)
    except Refused as refusal:
        print(refusal, file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as error:
        print(f"git failed: {' '.join(error.cmd)}: {error.stderr.strip()}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
