#!/usr/bin/env python3
"""Run a project's GitHub board by name: ready, file, queue, claim, release, done, and check.

The task-board skill (SKILL.md beside this file) describes the workflow; this script is its only way to change the
board, so no session has to look up the board's internal IDs, and a wrong ID cannot set the wrong field. It reads
`.task-board.json` at the repository root, for example
    {"owner": "tia-tools", "project": 3, "repo": "tia-tools/gkms-hif-final-stats"}
and calls `gh` with whatever login gh has: the user's own while Claude Code's sandbox is off, or the project's token
from GH_CONFIG_DIR where it is on (~/.claude/docs/claude-code.md § gh and git under the sandbox). The owner may be an organization or a user.

What it relies on, and why (plans 0031 and 0033 in the Taka499/claude repo):
- the board through GitHub's GraphQL API only, via `gh api graphql`: GA since 2022, breaking changes announced at
  least three months ahead. Not `gh project …`, whose commands and JSON are gh's own and have changed;
- Priority: on an organization's board, the organization's issue field "Priority", through the REST API with the
  version pinned (REST_VERSION), so a change of gh's default cannot move it. A user has no issue fields, so on a
  user's board Priority is the board's own single-select field, ranked in the board's order;
- every shape it reads is checked, and anything unexpected stops with exit 2 instead of being read as a default.
Standard library only; Python 3.9 or later.

Usage:
    python3 -I board.py check                                   (read-only: is the board and the API as expected?)
    python3 -I board.py sync        (put the repository's open issues missing from the board in Triage, and every
                                     open job for the user in Needs you, labelled needs-you: plan 0039)
    python3 -I board.py ready [--json]
    python3 -I board.py file (--triage | --todo [--priority NAME]) --title TITLE [--body BODY] [--blocked-by 3,7]
                             [--goal NAME [--new]]
    python3 -I board.py goal N (--name NAME [--new] | --none)  (an issue's goal: a milestone, plan 0059)
    python3 -I board.py queue N [--priority NAME]               (on the user's ask or standing permission: Triage is their gate)
    python3 -I board.py claim N --branch BRANCH [--worktree PATH]
    python3 -I board.py release N --branch BRANCH --reason TEXT
    python3 -I board.py done N --branch BRANCH --evidence TEXT
    python3 -I board.py ask --kind KIND --title TITLE [--option "A|text|cost" ...] [--recommend "A|why"]
                            [--summary TEXT] [--holds-up 298,301] [--note TEXT]   (a job for the user: plan 0036)
    python3 -I board.py answer N --quote "the user's own words"   (closes a job, only on the user's typed words)
    python3 -I board.py job-state N [--json]
    python3 -I board.py holder N                                (OWNER/REPO#N, and the branch that holds the claim)
    python3 -I board.py progress N --branch BRANCH --goal TEXT --step S --of M --now TEXT --next TEXT
    python3 -I board.py note N (--decided | --finding) --text TEXT
    python3 -I board.py page                                    (draw the attention page, where .task-board.json names one:
                                                                 HTML for a page ending in .html, plan 0059)
Exit status: 0 done, 1 bad usage or configuration, 2 gh failed or answered in an unexpected shape, 3 refused (wrong
state, or another session's claim).
Tests: python3 -m unittest discover -s skills/task-board
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field as dataclass_field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

# -I leaves this file's folder off sys.path; jobs.py sits beside it.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import jobs  # noqa: E402  (after the path line above)
import page_html  # noqa: E402

CONFIG_FILE = ".task-board.json"
STATUS_FIELD, PRIORITY_FIELD = "Status", "Priority"
ORGANIZATION, USER = "Organization", "User"
# On by default on every new board, and sets Todo on every item added, so nothing would wait in Triage (plan 0033 D6).
ITEM_ADDED_WORKFLOW = "Item added to project"
# Each Status has one side to move it: Needs you and Triage are the user's, Todo and In Progress a session's (plan
# 0039). The order is the board's columns, left to right.
NEEDS_YOU, TRIAGE, TODO, IN_PROGRESS, DONE = "Needs you", "Triage", "Todo", "In Progress", "Done"
STATUSES = (NEEDS_YOU, TRIAGE, TODO, IN_PROGRESS, DONE)
# The label every job for the user carries, so one search lists the open jobs of every repository at once, which a
# board's column cannot: is:open label:needs-you. The column is per board; the label is set once and never changes.
JOB_LABEL, JOB_LABEL_COLOR = "needs-you", "D93F0B"
JOB_LABEL_TEXT = "A job for the user: decide, approve, capture or run (task-board)"
# Markers at the start of the comments this script writes, so a later run can read the claim history back.
CLAIM, RELEASE, DONE_MARK = "task-board claim:", "task-board release:", "task-board done:"
ANSWER_MARK = "task-board answer:"
NOTE_MARKS = {"decided": "task-board decided:", "finding": "task-board finding:"}
# The comments the page's "Since you last looked" shows, and how it words each.
EVENT_MARKS = ((ANSWER_MARK, "answered"), (DONE_MARK, "done"), (NOTE_MARKS["decided"], "coord decided"),
               (NOTE_MARKS["finding"], "found"))
STATE_DIR = "task-board"  # inside the main checkout's .git: the page's generated copy, the last-seen stamp, the log
SEEN = "seen.d"  # in it: when the user last typed, one file for each session
BLOCKS_TIMEOUT, BLOCKS_MAX_LINES = 30, 30
GOAL_MAX = 60  # a goal's name heads a card on the HTML page
MILESTONE_PAGES = 50  # of 100 milestones each: a list that does not end stops the run rather than looping
LIMIT = "1000"  # gh's list commands default to 30 items
# The REST version every REST call names. Supported until at least 2028-03-10; `check` warns when GitHub marks it
# deprecated or stops listing it.
REST_VERSION = "2022-11-28"
REST_HEADER = f"X-GitHub-Api-Version: {REST_VERSION}"
# GitHub's answer when an issue is added to a board that already holds it. It documents the mutation as returning the
# existing item instead, but measured 2026-10-29, while the board's auto-add was adding the same issue, it fails.
ALREADY_ON_BOARD = "Content already exists in this project"
ISSUE_URL = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/issues/(\d+)\s*$")

# The board's ID, its owner's kind, its fields (Status and Priority are picked out by name), and its items with their
# Status and Priority, asked for by name. The fields are listed rather than asked for with `field(name:)`, which
# answers a field the board lacks with an error instead of null (measured 2026-10-30, plan 0033); `fieldValueByName`
# answers null. On an organization's board, the Priority values here are the issue field's
# (ProjectV2ItemIssueFieldValue) and are not used: those are read per issue through REST.
BOARD_QUERY = """query($owner: String!, $number: Int!, $after: String) {
  repositoryOwner(login: $owner) {
    __typename
    ... on ProjectV2Owner {
      projectV2(number: $number) {
        id
        fields(first: 50) {
          nodes {
            __typename
            ... on ProjectV2FieldCommon { name }
            ... on ProjectV2SingleSelectField { id isIssueField options { id name } }
          }
        }
        items(first: 100, after: $after, archivedStates: [ARCHIVED, NOT_ARCHIVED]) {
          pageInfo { hasNextPage endCursor }
          nodes {
            id
            isArchived
            status: fieldValueByName(name: "Status") {
              __typename
              ... on ProjectV2ItemFieldSingleSelectValue { name }
            }
            priority: fieldValueByName(name: "Priority") {
              __typename
              ... on ProjectV2ItemFieldSingleSelectValue { name }
            }
            content { __typename ... on Issue { number title url repository { nameWithOwner } } }
          }
        }
      }
    }
  }
}"""
WORKFLOWS_QUERY = """query($owner: String!, $number: Int!) {
  repositoryOwner(login: $owner) {
    ... on ProjectV2Owner { projectV2(number: $number) { workflows(first: 50) { nodes { name enabled } } } }
  }
}"""
# Sets a single-select field of an item: Status on every board, and Priority on a user's board.
SET_OPTION_MUTATION = """mutation($project: ID!, $item: ID!, $field: ID!, $option: String!) {
  updateProjectV2ItemFieldValue(input: {projectId: $project, itemId: $item, fieldId: $field,
                                        value: {singleSelectOptionId: $option}}) {
    projectV2Item { id }
  }
}"""
# Who last edited an issue's text. `gh issue view --json` has no such field; GraphQL's Issue.editor does.
EDITOR_QUERY = """query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) { issue(number: $number) { editor { login } } }
}"""
ADD_ITEM_MUTATION = """mutation($project: ID!, $content: ID!) {
  addProjectV2ItemById(input: {projectId: $project, contentId: $content}) { item { id } }
}"""


class BoardError(Exception):
    """Bad usage or configuration (exit 1)."""


class GhError(Exception):
    """gh exited non-zero, or answered in a shape this script does not expect (exit 2)."""


class Refused(Exception):
    """The issue is not in a state that allows the step, or another session holds it (exit 3)."""


@dataclass(frozen=True)
class Config:
    owner: str
    project: int
    repo: str
    page: str | None = None  # the attention page, relative to the main checkout's root (plan 0036)
    page_blocks: tuple = ()  # a command, run from that root, whose output the page shows after Needs you
    id_pattern: str = jobs.DEFAULT_ID_PATTERN  # what counts as an internal ID that needs a plain explanation
    slots: int | None = None  # how many issues may run at once, which the HTML page's Running shows (plan 0059)


@dataclass(frozen=True)
class PriorityField:
    field_id: object  # the organization's issue field: its integer ID; a user's board field: its node ID
    priorities: tuple  # option names, most urgent first
    option_ids: dict = dataclass_field(default_factory=dict)  # a board field's option name -> option id

    def default_priority(self) -> str:
        """The middle option (Medium of Urgent, High, Medium, Low): what an issue without a Priority counts as."""
        return self.priorities[len(self.priorities) // 2]

    def priority(self, name: str | None) -> str:
        if name is None:
            return self.default_priority()
        if name not in self.priorities:
            raise BoardError(f"there is no Priority {name!r}; the options are {', '.join(self.priorities)}")
        return name


@dataclass(frozen=True)
class StatusField:
    project_id: str
    status_id: str
    status_options: dict  # option name -> option id
    owner_type: str = ORGANIZATION
    board_priority: PriorityField | None = None  # a user's board only: Priority as the board's own field


# ---- pure functions -------------------------------------------------------------------------------------------------

def parse_config(text: str) -> Config:
    try:
        data = json.loads(text)
        config = Config(owner=str(data["owner"]), project=int(data["project"]), repo=str(data["repo"]))
    except (ValueError, KeyError, TypeError) as error:
        raise BoardError(f"{CONFIG_FILE} must hold owner, project (a number) and repo: {error}") from None
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", config.repo):
        raise BoardError(f"{CONFIG_FILE}: repo must be owner/name, not {config.repo!r}")
    page, blocks, pattern = data.get("page"), data.get("page_blocks", []), data.get("id_pattern")
    slots = data.get("slots")
    if slots is not None and (isinstance(slots, bool) or not isinstance(slots, int) or slots < 1):
        raise BoardError(f"{CONFIG_FILE}: slots must be a whole number of 1 or more, not {slots!r}")
    if page is not None and (not isinstance(page, str) or not page or Path(page).is_absolute()
                             or ".." in Path(page).parts):
        raise BoardError(f"{CONFIG_FILE}: page must be a path inside the repository, not {page!r}")
    if not isinstance(blocks, list) or not all(isinstance(word, str) and word for word in blocks):
        raise BoardError(f"{CONFIG_FILE}: page_blocks must be a command as a list of words, not {blocks!r}")
    if pattern is not None:
        try:
            re.compile(pattern)
        except (re.error, TypeError) as error:
            raise BoardError(f"{CONFIG_FILE}: id_pattern is not a regular expression: {error}") from None
    return replace(config, page=page, page_blocks=tuple(blocks), id_pattern=pattern or jobs.DEFAULT_ID_PATTERN,
                   slots=slots)


def graphql_data(response_json: str) -> dict:
    """The `data` of a GraphQL response; its `errors` become a GhError."""
    response = json.loads(response_json)
    if not isinstance(response, dict):
        raise GhError(f"GraphQL answered with {type(response).__name__}, not an object")
    if response.get("errors"):
        raise GhError(f"GraphQL: {'; '.join(str(error.get('message', error)) for error in response['errors'])}")
    if not isinstance(response.get("data"), dict):
        raise GhError("GraphQL answered with no data")
    return response["data"]


def fields_by_name(board: dict) -> dict:
    """The board's fields from BOARD_QUERY's `fields`, by name."""
    nodes = (board.get("fields") or {}).get("nodes")
    if not isinstance(nodes, list):
        raise GhError("the board's fields came back without a list")
    fields = {}
    for node in nodes:
        if not isinstance(node, dict) or not isinstance(node.get("name"), str) or not node["name"]:
            raise GhError(f"a field of the board came back without a name: {node!r}")
        if node["name"] in fields:  # which one the steps meant could not be told
            raise GhError(f"the board has two fields named {node['name']!r}")
        fields[node["name"]] = node
    return fields


def parse_board_priority(field) -> PriorityField:
    """A user's board's own Priority field: a single-select field that is not an organization's issue field, its
    options ranked in the order they stand on the board, first most urgent."""
    if not field:
        raise BoardError(f"the board has no field named {PRIORITY_FIELD!r}; a user's board keeps Priority as a"
                         f" single-select field of its own (setup_board.py adds it)")
    if field.get("__typename") != "ProjectV2SingleSelectField" or field.get("isIssueField") is not False \
            or not field.get("options"):
        raise BoardError(f"the board's {PRIORITY_FIELD!r} field is not a single-select field of the board with"
                         f" options ({field.get('__typename')}, isIssueField {field.get('isIssueField')!r})")
    names = [option.get("name") for option in field["options"]]
    if not all(isinstance(name, str) and name for name in names) or len(set(names)) != len(names):
        raise GhError(f"the board's {PRIORITY_FIELD} field has an option without a name, or two with one name")
    return PriorityField(field["id"], tuple(names), {option["name"]: option["id"] for option in field["options"]})


def option_value(value, what: str, node_id) -> str:
    """A single-select value of an item: its option's name, or "" where the item has none. Any other shape stops
    the run rather than reading as none."""
    if value is None:
        return ""
    if value.get("__typename") == "ProjectV2ItemFieldSingleSelectValue" and value.get("name"):
        return value["name"]
    raise GhError(f"item {node_id!r} has a {what} of an unexpected shape: {value!r}")


def parse_board_page(page_json: str, project: int):
    """One page of BOARD_QUERY: (the Status field, the page's items, the cursor of the next page or None).

    Each item is {"id", "archived", "status", "priority", "content": {"type", "number", "title", "url",
    "repository"}}. Archived items are listed too, so `sync` does not add their issues again.
    "status" is the name of the item's Status option, or "" where the item has none. "priority" is its Priority on
    a user's board, or "" (none, or an organization's board, where Priority lives on the issue). Fails closed: a
    missing or renamed Status field, a missing option, or a value that is not a named single-select option stops
    the run, so nothing is silently read as Triage or as the default priority."""
    owner = graphql_data(page_json).get("repositoryOwner") or {}
    board = owner.get("projectV2")
    if board is None:
        raise BoardError(f"no board number {project} for this owner, or the login cannot read it")
    owner_type = owner.get("__typename")
    if owner_type not in (ORGANIZATION, USER):
        raise GhError(f"the board's owner is a {owner_type!r}, not an organization or a user")
    fields = fields_by_name(board)
    field = fields.get(STATUS_FIELD)
    if not field:
        raise BoardError(f"the board has no field named {STATUS_FIELD!r}; was it renamed? (wanted options:"
                         f" {', '.join(STATUSES)})")
    if field.get("__typename") != "ProjectV2SingleSelectField" or not field.get("options"):
        raise BoardError(f"the board's {STATUS_FIELD!r} field is a {field.get('__typename')}, not a single-select"
                         f" field with options")
    listed = field["options"]
    if not all(isinstance(option, dict) and isinstance(option.get("id"), str) and option["id"]
               and isinstance(option.get("name"), str) and option["name"] for option in listed) \
            or len({option["name"] for option in listed}) != len(listed):
        raise GhError(f"the board's {STATUS_FIELD} options came back with one without an ID or a name, or with two"
                      f" of one name")
    options = {option["name"]: option["id"] for option in listed}
    missing = [option for option in STATUSES if option not in options]
    if missing:
        raise BoardError(f"the board's {STATUS_FIELD} field lacks the option(s) {', '.join(missing)}; rerun the"
                         f" task-board skill's setup_board.py for this repository, which adds them and keeps the"
                         f" others")
    board_priority = parse_board_priority(fields.get(PRIORITY_FIELD)) if owner_type == USER else None
    status_field = StatusField(board["id"], field["id"], options, owner_type, board_priority)
    page = board.get("items")
    info = (page or {}).get("pageInfo")
    if not isinstance(page, dict) or not isinstance(page.get("nodes"), list) or not isinstance(info, dict) \
            or not isinstance(info.get("hasNextPage"), bool):
        raise GhError("the board's items came back without nodes or pageInfo.hasNextPage")
    if info["hasNextPage"] and not (isinstance(info.get("endCursor"), str) and info["endCursor"]):
        raise GhError("the board says there are more items but gives no cursor for them")
    items = []
    for node in page["nodes"]:
        status = option_value(node.get("status"), STATUS_FIELD, node.get("id"))
        priority = ""
        if board_priority is not None:
            priority = option_value(node.get("priority"), PRIORITY_FIELD, node.get("id"))
            if priority and priority not in board_priority.priorities:
                raise GhError(f"item {node.get('id')!r} has the {PRIORITY_FIELD} {priority!r}, which is not one of"
                              f" the board's options ({', '.join(board_priority.priorities)})")
        if not isinstance(node.get("isArchived"), bool):
            raise GhError(f"item {node.get('id')!r} came back without isArchived")
        content = node.get("content") or {}
        items.append({"id": node["id"], "archived": node["isArchived"], "status": status, "priority": priority,
                      "content": {"type": content.get("__typename", ""), "number": content.get("number"),
                                  "title": content.get("title", ""), "url": content.get("url", ""),
                                  "repository": (content.get("repository") or {}).get("nameWithOwner", "")}})
    return status_field, items, (info["endCursor"] if info["hasNextPage"] else None)


def mutation_id(response_json: str, *path: str) -> str:
    """The ID a mutation answered with, at `path` inside its data; anything else is a GhError."""
    value = graphql_data(response_json)
    for key in path:
        value = value.get(key) if isinstance(value, dict) else None
    if not isinstance(value, str) or not value:
        raise GhError(f"GraphQL mutation answered without {'.'.join(path)}")
    return value


def enabled_workflows(workflows_json: str) -> list:
    """The names of the board's workflows that are on, from WORKFLOWS_QUERY."""
    board = (graphql_data(workflows_json).get("repositoryOwner") or {}).get("projectV2")
    nodes = ((board or {}).get("workflows") or {}).get("nodes")
    if not isinstance(nodes, list) or not all(isinstance(node.get("name"), str) and
                                              isinstance(node.get("enabled"), bool) for node in nodes):
        raise GhError("the board's workflows came back without a list of names and enabled flags")
    return [node["name"] for node in nodes if node["enabled"]]


def parse_priority_field(issue_fields_json: str) -> PriorityField:
    """The organization's issue field "Priority", from `GET /orgs/{org}/issue-fields`. Its options are listed in no
    useful order (measured: High, Low, Medium, Urgent), so they are ranked by each option's own "priority" number,
    1 the most urgent. GitHub documents that number as nullable, but the ready list's order rests on it, so an option
    without an integer one stops the run: set the order in the organization's issue-field settings."""
    for field in json.loads(issue_fields_json):
        if field.get("name") == PRIORITY_FIELD and field.get("data_type") == "single_select" and field.get("options"):
            listed = list(enumerate(field["options"]))
            if not all(isinstance(option.get("name"), str) and option["name"] for _, option in listed):
                raise GhError(f"the organization's {PRIORITY_FIELD} field has an option without a name")
            if len({option["name"] for _, option in listed}) != len(listed):
                raise GhError(f"the organization's {PRIORITY_FIELD} field has two options of one name")
            unranked = [option["name"] for _, option in listed
                        if not isinstance(option.get("priority"), int) or isinstance(option["priority"], bool)]
            if unranked:
                raise GhError(f"the organization's {PRIORITY_FIELD} option(s) {', '.join(unranked)} have no priority"
                              f" number to rank by; set the order in the organization's issue-field settings")
            ranked = sorted(listed, key=lambda pair: (pair[1]["priority"], pair[0]))
            return PriorityField(int(field["id"]), tuple(option["name"] for _, option in ranked))
    raise BoardError(f"the organization has no single-select issue field {PRIORITY_FIELD!r} with options (the"
                     f" token needs Organization permissions: Issue Fields, read)")


def priority_value(values_json: str, field: PriorityField) -> str:
    """An issue's Priority from `GET …/issues/{n}/issue-field-values`, or "" if it has none. An entry for the field
    without an option name, or with a name that is not one of the field's options, stops the run rather than
    counting as the default or sorting last."""
    for entry in json.loads(values_json):
        if entry.get("issue_field_id") == field.field_id:
            name = (entry.get("single_select_option") or {}).get("name")
            if not isinstance(name, str) or not name:
                raise GhError(f"the issue's {PRIORITY_FIELD} value has an unexpected shape: {entry!r}")
            if name not in field.priorities:
                raise GhError(f"the issue's {PRIORITY_FIELD} {name!r} is not one of the field's options"
                              f" ({', '.join(field.priorities)})")
            return name
    return ""


def parse_headers(response: str) -> dict:
    """The headers of `gh api -i` output, lower-cased: the lines after the status line, up to the first blank."""
    headers = {}
    for line in response.replace("\r\n", "\n").split("\n\n", 1)[0].split("\n")[1:]:
        name, _, value = line.partition(":")
        if value:
            headers[name.strip().lower()] = value.strip()
    return headers


def response_body(response: str) -> str:
    """The body of `gh api -i` output: everything after the first blank line."""
    parts = response.replace("\r\n", "\n").split("\n\n", 1)
    return parts[1] if len(parts) == 2 else ""


def full_name(repo_json: str) -> str:
    """A repository's current owner/name, from `GET /repos/{owner}/{repo}`. GitHub answers for a renamed
    repository under its old name too, so this is how a stale `.task-board.json` is noticed."""
    name = json.loads(repo_json).get("full_name")
    if not isinstance(name, str) or not re.fullmatch(r"[\w.-]+/[\w.-]+", name):
        raise GhError(f"the repository came back without a full_name: {name!r}")
    return name


def status_of(item: dict) -> str:
    """An item with no Status yet counts as Triage: the board's auto-add puts new issues there without one."""
    status = item.get("status")
    return status if isinstance(status, str) and status else TRIAGE


def repo_of(content: dict) -> str:
    repository = content.get("repository") or ""
    if isinstance(repository, dict):
        repository = repository.get("nameWithOwner", "")
    match = re.search(r"github\.com/([^/]+/[^/]+)", repository or content.get("url", ""))
    return match.group(1) if match else repository


def item_for(items: list, number: int, repo: str):
    for item in items:
        content = item.get("content") or {}
        if content.get("type") == "Issue" and content.get("number") == number and repo_of(content) == repo:
            return item
    return None


def blocker_list(issue: dict) -> list:
    """An issue's blockers as gh gives them, open and closed. gh's `blockedBy` may come as a list or as
    {"nodes": [...]}; absent, or in another shape, stops the run, since it would read as "no blockers"."""
    if "blockedBy" not in issue:  # absent would read as "no blockers" and let blocked work look ready
        raise GhError(f"issue {issue.get('number')!r} came back without blockedBy")
    value = issue["blockedBy"]
    if isinstance(value, dict):
        value = value.get("nodes")
    if not isinstance(value, list):
        raise GhError(f"issue {issue.get('number')!r} has blockedBy of an unexpected shape: {issue['blockedBy']!r}")
    return value


def is_local(blocker: dict, repo: str) -> bool:
    """Whether a blocker is an issue of this repository: by its URL, as gh gives it, else by its repository field.
    One that names neither counts as this repository's, as open_blockers counts it."""
    found = ISSUE_URL.search(blocker.get("url") or "")
    return (found.group(1) if found else repo_of(blocker)) in ("", repo)


def closed_blockers(issue: dict, repo: str) -> list:
    """(number, url, title) of the blockers of this repository that GitHub reports as closed. One of another
    repository is left out: its number means nothing here (plan 0059)."""
    return [(blocker.get("number"), blocker.get("url") or "", blocker.get("title") or "")
            for blocker in blocker_list(issue)
            if str(blocker.get("state", "")).upper() == "CLOSED" and is_local(blocker, repo)]


def open_blocker_nodes(issue: dict, open_numbers: set, repo: str) -> list:
    """The blockers still open, as gh gives them. A blocker with a state is open if that state is OPEN, closed if
    CLOSED, and any other state stops the run: an unknown state must not let blocked work look ready. One without a
    state is open if it is among this repository's open issues, and also when it cannot be placed (no number, or
    another repository): in doubt, nothing starts early."""
    blockers = []
    for blocker in blocker_list(issue):
        number = blocker.get("number")
        state = str(blocker.get("state", "")).upper()
        if state:
            if state == "OPEN":
                blockers.append(blocker)
            elif state != "CLOSED":
                raise GhError(f"blocker {number!r} has an unknown state {blocker.get('state')!r}")
            continue
        elsewhere = repo_of(blocker) not in ("", repo)
        if number is None or elsewhere or number in open_numbers:
            blockers.append(blocker)
    return blockers


def open_blockers(issue: dict, open_numbers: set, repo: str) -> list:
    """Numbers of the blockers still open (open_blocker_nodes). gh's `blockedBy` may come as a list or as
    {"nodes": [...]}."""
    return [blocker.get("number") for blocker in open_blocker_nodes(issue, open_numbers, repo)]


def missing_from_board(items: list, issues: list, repo: str) -> list:
    """Numbers of this repository's open issues that have no item on the board, lowest first."""
    return sorted(issue["number"] for issue in issues if item_for(items, issue["number"], repo) is None)


def block_of(issue: dict, pattern: str = jobs.DEFAULT_ID_PATTERN, login: str | None = None):
    """An issue's task-board block, as jobs.read_block gives it: (data, None), (None, None) or (None, reason).
    With `login`, only an issue whose text that account, the one every session acts as, opened or last edited can
    hold a block: on a public repository anyone can open an issue, and a stranger's block must neither show as a
    job nor hide work. "editor" is present only where it was asked for (Board.with_editors)."""
    if login is not None and login not in (((issue.get("author") or {}).get("login") or ""),
                                           issue.get("editor") or ""):
        return None, None
    return jobs.read_block(issue.get("body") or "", pattern)


def is_job(issue: dict, pattern: str = jobs.DEFAULT_ID_PATTERN, login: str | None = None) -> bool:
    data, _ = block_of(issue, pattern, login)
    return bool(data) and data["kind"] in jobs.JOB_KINDS


def labels_of(issue: dict) -> list:
    """The names of an issue's labels. Without the list, a job would read as unlabelled and be labelled again on
    every `sync`, so its absence stops the run."""
    labels = issue.get("labels")
    if not isinstance(labels, list) or not all(isinstance(label, dict) and isinstance(label.get("name"), str)
                                               for label in labels):
        raise GhError(f"issue {issue.get('number')!r} came back without its labels")
    return [label["name"] for label in labels]


def unsettled_jobs(items: list, issues: list, repo: str, pattern: str = jobs.DEFAULT_ID_PATTERN,
                   login: str | None = None) -> list:
    """(number, the board's item or None, whether it lacks the label) of each open job for the user that is not
    where a job belongs: in Needs you, labelled. The item is given where it must move: one in Triage (no Status
    counts) or Todo, where jobs were filed before plan 0039, or where a hand moved it. A job in any other Status
    is left there, and one with no item on the board, such as an archived one, is only labelled."""
    found = []
    for issue in sorted(issues, key=lambda entry: entry["number"]):
        if not is_job(issue, pattern, login):
            continue
        item = item_for(items, issue["number"], repo)
        move = item if item is not None and status_of(item) in (TRIAGE, TODO) else None
        unlabelled = JOB_LABEL not in labels_of(issue)
        if move is not None or unlabelled:
            found.append((issue["number"], move, unlabelled))
    return found


def malformed(issues: list, pattern: str = jobs.DEFAULT_ID_PATTERN, login: str | None = None) -> list:
    """(number, reason) of each open issue whose task-board block is malformed."""
    return [(issue["number"], error) for issue in issues for _, error in [block_of(issue, pattern, login)] if error]


def ready_candidates(items: list, issues: list, repo: str, pattern: str = jobs.DEFAULT_ID_PATTERN,
                     login: str | None = None) -> list:
    """Numbers of the board's items for open issues of this repository with Status Todo and no open blocker. A job
    for the user is never ready work, and neither is an issue whose block is malformed: it might be one."""
    open_issues = {issue["number"]: issue for issue in issues}
    numbers = []
    for item in items:
        content = item.get("content") or {}
        number = content.get("number")
        if content.get("type") != "Issue" or repo_of(content) != repo or number not in open_issues:
            continue
        data, error = block_of(open_issues[number], pattern, login)
        if error or (data and data["kind"] in jobs.JOB_KINDS):
            continue
        if status_of(item) == TODO and not open_blockers(open_issues[number], set(open_issues), repo):
            numbers.append(number)
    return numbers


def ready(items: list, issues: list, repo: str, priorities, priority_of: dict,
          pattern: str = jobs.DEFAULT_ID_PATTERN, login: str | None = None) -> list:
    """Ready work, ordered by Priority (most urgent first; an issue without one counts as the middle option), then
    oldest first. `priority_of` maps an issue number to its Priority, or "" for none. Each entry: number, title,
    priority, created."""
    open_issues = {issue["number"]: issue for issue in issues}
    rank = {priority: index for index, priority in enumerate(priorities)}
    default = priorities[len(priorities) // 2]
    result = []
    for number in ready_candidates(items, issues, repo, pattern, login):
        priority = priority_of.get(number) or default
        result.append({"number": number, "title": open_issues[number].get("title", ""), "priority": priority,
                       "created": open_issues[number].get("createdAt", "")})
    return sorted(result, key=lambda entry: (rank.get(entry["priority"], len(priorities)), entry["created"],
                                             entry["number"]))


def own_comments(comments: list, login: str) -> list:
    """The comments `login` wrote, oldest first. Order decides who holds a claim, so one of them without a
    timestamp stops the run rather than sorting first."""
    own = [comment for comment in comments if ((comment.get("author") or {}).get("login") or "") == login]
    for comment in own:
        if not isinstance(comment.get("createdAt"), str) or not comment["createdAt"]:
            raise GhError("a comment by this account came back without createdAt")
    return sorted(own, key=lambda comment: comment["createdAt"])


def first_word(text: str) -> str:
    """Up to the first ASCII space: git allows the others in a branch name."""
    return ((text.encode().split() or [b""])[0]).decode()


def claim_holder(comments: list, login: str):
    """The branch holding the claim: the earliest claim comment since the last release or done comment, or None.
    Only comments written by `login`, the account every session acts as, count. On a public repository anyone can
    comment, and a stranger's marker comment must not take, block or end a claim."""
    holder = None
    for comment in own_comments(comments, login):
        body = (comment.get("body") or "").lstrip()
        if body.startswith(RELEASE) or body.startswith(DONE_MARK):
            holder = None
        elif body.startswith(CLAIM) and holder is None:
            holder = first_word(body[len(CLAIM):])
    return holder


def last_marker(comments: list, login: str):
    """The latest of this account's marker comments, as (kind, branch), kind being claim, release or done; or
    None. Lets `done` recognise its own earlier, half-finished run."""
    last = None
    for comment in own_comments(comments, login):
        body = (comment.get("body") or "").lstrip()
        for kind, marker in (("claim", CLAIM), ("release", RELEASE), ("done", DONE_MARK)):
            if body.startswith(marker):
                last = (kind, first_word(body[len(marker):].replace(":", " ")))
    return last


def holds_up(job: int, issues: list, repo: str) -> list:
    """(number, url) of each open issue that job `job` holds up: those it blocks, through GitHub's dependency."""
    open_numbers = {issue["number"] for issue in issues}
    return [(issue["number"], issue.get("url", "")) for issue in issues
            if job in open_blockers(issue, open_numbers, repo)]


def page_parts(items: list, issues: list, repo: str, pattern: str = jobs.DEFAULT_ID_PATTERN,
               login: str | None = None):
    """(the open jobs, oldest first; the In Progress work), shaped as jobs.render_page takes them. An open issue
    whose block is malformed and that is not in progress is listed with the jobs, so it is seen, as malformed."""
    open_issues = {issue["number"]: issue for issue in issues}
    status = {item["content"]["number"]: status_of(item) for item in items
              if item["content"]["type"] == "Issue" and repo_of(item["content"]) == repo}
    job_numbers = {number for number, issue in open_issues.items() if is_job(issue, pattern, login)}
    found_jobs, work = [], []
    for number, issue in open_issues.items():
        data, error = block_of(issue, pattern, login)
        entry = {"number": number, "title": issue.get("title", ""), "url": issue.get("url", ""),
                 "data": data, "malformed": error}
        if number in job_numbers or (error and status.get(number) != IN_PROGRESS):
            entry.update(created=jobs.utc(issue["createdAt"]), holds_up=holds_up(number, issues, repo))
            found_jobs.append(entry)
        elif status.get(number) == IN_PROGRESS:
            blockers = open_blockers(issue, set(open_issues), repo)
            entry.update(data=data if data and data["kind"] == jobs.WORK else None,
                         waits_on_you=any(blocker in job_numbers for blocker in blockers))
            work.append(entry)
    return sorted(found_jobs, key=lambda e: (e["created"], e["number"])), sorted(work, key=lambda e: e["number"])


def events(issues: list, login: str) -> list:
    """(time, number, url, text) of this account's marked comments: answers, done, the coordinator's own calls and
    findings. Each text is cut to one line of the page; the page keeps those since the user last looked."""
    found = []
    for issue in issues:
        for comment in own_comments(issue.get("comments") or [], login):
            at = jobs.utc(comment["createdAt"])
            body = " ".join((comment.get("body") or "").split())
            for mark, word in EVENT_MARKS:
                if body.startswith(mark):
                    text = f"{word}: {body[len(mark):].strip()}"
                    cut = jobs.LINE_MAX - 20
                    found.append((at, issue["number"], issue.get("url", ""),
                                  text if len(text) <= cut else text[:cut - 1] + "…"))
    return found


def goal_of(issue: dict):
    """An issue's goal: the title of its GitHub milestone, or None for none (plan 0059 D2)."""
    milestone = issue.get("milestone")
    if not milestone:
        return None
    if not isinstance(milestone, dict) or not isinstance(milestone.get("title"), str):
        raise GhError(f"issue {issue.get('number')!r} has a milestone of an unexpected shape: {milestone!r}")
    return milestone["title"] or None


def goal_order(issues: list) -> list:
    """The goals' titles in their milestones' order, by number: the order they were made in."""
    seen = {}
    for issue in issues:
        if goal_of(issue):
            seen.setdefault(issue["milestone"]["title"], issue["milestone"].get("number") or 0)
    return sorted(seen, key=lambda title: (seen[title], title))


def period_start(now: datetime) -> datetime:
    """00:00 yesterday, local time: the start of the period the HTML page's Done and its log cover (plan 0059 D5)."""
    local = datetime.fromtimestamp(now.timestamp())  # naive local wall-clock time
    start = (local - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return start.astimezone()  # with the UTC offset of that day, which a change of summer time can make differ


def statuses(items: list, repo: str) -> dict:
    """Issue number -> Status of this repository's issues on the board."""
    return {item["content"]["number"]: status_of(item) for item in items
            if item["content"]["type"] == "Issue" and repo_of(item["content"]) == repo}


def work_issues(issues: list, pattern: str, login: str | None) -> dict:
    """The open issues that are work: neither a job nor an issue whose block is malformed, which the page lists
    with the jobs."""
    found = {}
    for issue in issues:
        data, error = block_of(issue, pattern, login)
        if not error and not (data and data["kind"] in jobs.JOB_KINDS):
            found[issue["number"]] = issue
    return found


def in_status(items: list, issues: list, repo: str, wanted: str, pattern: str = jobs.DEFAULT_ID_PATTERN,
              login: str | None = None) -> list:
    """Numbers of the open work issues in Status `wanted`, lowest first. An open issue missing from the board counts
    as Triage, where `sync` puts it."""
    status = statuses(items, repo)
    return sorted(number for number in work_issues(issues, pattern, login)
                  if status.get(number, TRIAGE) == wanted)


def triage_closed_blockers(items: list, issues: list, repo: str, pattern: str = jobs.DEFAULT_ID_PATTERN,
                           login: str | None = None) -> list:
    """Numbers of the closed blockers of the work in Triage, lowest first: the page asks which are jobs, to show
    work whose job was answered but that nobody queued (plan 0059 D7)."""
    open_issues = {issue["number"]: issue for issue in issues}
    return sorted({number for triaged in in_status(items, issues, repo, TRIAGE, pattern, login)
                   for number, _, _ in closed_blockers(open_issues[triaged], repo) if number is not None})


def html_parts(items: list, issues: list, closed: list, closed_jobs: dict, repo: str, priorities,
               priority_of: dict, slots, since: datetime, pattern: str = jobs.DEFAULT_ID_PATTERN,
               login: str | None = None) -> dict:
    """What the HTML page shows, as page_html.render takes it (plan 0059). Every open issue is in one place: a job
    or a malformed one under Needs you, work under Running, Waiting or the ideas.
    `issues`: the open issues; `closed`: issues closed since about `since`, with closedAt, stateReason and body;
    `closed_jobs`: those of the Triage work's closed blockers that are jobs closed by an answer, number -> (answer,
    closed at); `priority_of`: each Todo issue's Priority, or "" for none; `slots`: how many issues may run at once,
    or None. A blocker of another repository is shown by its own URL and title, and never taken for a local job."""
    found_jobs, work = page_parts(items, issues, repo, pattern, login)
    open_issues = {issue["number"]: issue for issue in issues}
    open_numbers = set(open_issues)
    job_numbers = {number for number, issue in open_issues.items() if is_job(issue, pattern, login)}

    def entry(number, **more):
        issue = open_issues[number]
        return dict(number=number, title=issue.get("title", ""), url=issue.get("url", ""), goal=goal_of(issue),
                    **more)

    def blockers(number):
        """(number, url, title, whether it is a job of this repository) of each open blocker of an open issue."""
        found = []
        for node in open_blocker_nodes(open_issues[number], open_numbers, repo):
            local = is_local(node, repo)
            here = open_issues.get(node.get("number"), {}) if local else {}
            found.append((node.get("number"), node.get("url") or here.get("url", ""),
                          node.get("title") or here.get("title", ""), local and node.get("number") in job_numbers))
        return found

    blocked_by = {number: blockers(number) for number in open_issues}
    local_blockers = {number: {node.get("number") for node in open_blocker_nodes(open_issues[number], open_numbers,
                                                                                   repo) if is_local(node, repo)}
                      for number in open_issues}
    for job in found_jobs:  # a malformed card, listed with the jobs, keeps what it holds up too
        job["holds_up"] = [(number, open_issues[number].get("url", ""), open_issues[number].get("title", ""))
                           for number in sorted(open_issues) if job["number"] in local_blockers[number]]
    running = [dict(found, goal=goal_of(open_issues[found["number"]]),
                    waits_on=[(n, u, t) for n, u, t, mine in blocked_by[found["number"]] if mine])
               for found in work]

    rank = {priority: index for index, priority in enumerate(priorities)}
    default = priorities[len(priorities) // 2]
    todo = sorted(in_status(items, issues, repo, TODO, pattern, login),
                  key=lambda number: (rank.get(priority_of.get(number) or default, len(priorities)),
                                      open_issues[number].get("createdAt", ""), number))
    free = "ready" if slots is None or len(running) < slots else "slot"
    waiting = [entry(number, order=index, waits=free)
               for index, number in enumerate([n for n in todo if not blocked_by[n]], 1)]
    for number in (n for n in todo if blocked_by[n]):
        yours = [(n, u, t) for n, u, t, mine in blocked_by[number] if mine]
        waiting.append(entry(number, waits="you", on=yours) if yours else
                       entry(number, waits="issue", on=[(n, u, t) for n, u, t, _ in blocked_by[number]]))

    ideas = []
    for number in in_status(items, issues, repo, TRIAGE, pattern, login):
        answered = [found for found in closed_blockers(open_issues[number], repo) if found[0] in closed_jobs]
        if answered and not any(mine for _, _, _, mine in blocked_by[number]):
            waiting.append(entry(number, waits="queue", on=answered,
                                 answers=[closed_jobs[found[0]] for found in answered]))
        else:
            ideas.append(entry(number))
    status = statuses(items, repo)
    placed = {found["number"] for found in found_jobs + running + waiting + ideas}
    waiting += [entry(number, waits="status", status=status[number])  # Needs you, Done or a board's own option
                for number in sorted(open_issues) if number not in placed]

    done = []
    for issue in closed:
        at = jobs.utc(issue["closedAt"]) if issue.get("closedAt") else None
        if at is None or at < since or str(issue.get("stateReason") or "").upper() != "COMPLETED" \
                or is_job(issue, pattern, login):
            continue
        done.append(dict(number=issue["number"], title=issue.get("title", ""), url=issue.get("url", ""),
                         goal=goal_of(issue), closed=at))
    done.sort(key=lambda found: (found["closed"], found["number"]), reverse=True)
    return {"jobs": found_jobs, "running": running, "waiting": waiting, "done": done, "ideas": ideas,
            "slots": slots, "goals": goal_order(list(issues) + list(closed))}


def answer_of(comments: list, login: str):
    """The answer that closed a job, from this account's latest answer comment, or None."""
    answer = None
    for comment in own_comments(comments, login):
        body = (comment.get("body") or "").strip()
        if body.startswith(ANSWER_MARK):
            words = body[len(ANSWER_MARK):].split()
            answer = words[0] if words else None
    return answer


def parse_option(text: str) -> dict:
    """An --option of `ask`: "A|text|cost"."""
    parts = text.split("|", 2)
    if len(parts) != 3:
        raise BoardError(f"--option takes \"KEY|text|cost\", not {text!r}")
    return {"key": parts[0].strip(), "text": parts[1].strip(), "cost": parts[2].strip()}


def stamp_at(path: Path) -> datetime | None:
    try:
        return jobs.utc(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def last_seen(state: Path | None, now: datetime) -> datetime:
    """When the user last looked: the latest of the stamps that the Stop hook writes, one file for each session so that two
    hooks at once cannot undo each other (`seen` is from before that), or a day before `now` without one."""
    paths = [state / "seen", *(state / SEEN).glob("*")] if state else []
    return max((at for at in map(stamp_at, paths) if at), default=now - timedelta(days=1))


def utf8_stdio() -> None:
    """Read and print UTF-8 whatever the machine's default is: on Windows it is the ANSI code page, and `-I` ignores
    PYTHONUTF8. Every script run as a program calls it first."""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors=stream.errors)


def write_atomically(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    with os.fdopen(handle, "w", encoding="utf-8") as out:
        out.write(text)
    os.replace(temporary, path)


def write_page(root: Path, state: Path, page: str, text: str) -> Path:
    """The generated copy first, then the page: the hooks restore the page from the copy, and with the copy written
    first, the page's own write never reads as a hand edit. The page's real path must stay inside the main
    checkout, so a symlinked folder cannot send the write elsewhere."""
    target = page_target(root, page)
    write_atomically(state / copy_name(page), text)
    write_atomically(target, text)
    return target


def is_html(page: str) -> bool:
    """A page named .html is drawn as HTML (plan 0059 D1); any other as Markdown, as before."""
    return Path(page).suffix.lower() == ".html"


def copy_name(page: str) -> str:
    """The name of the drawn copy in .git/task-board: one for each format, so that after a project switches its page
    from Markdown to HTML, neither the out-of-date mark nor the restore hook can put the old Markdown copy, whose
    text is not escaped for HTML, into the HTML page."""
    return "page.html" if is_html(page) else "page.md"


def page_target(root: Path, page: str) -> Path:
    """The page's real path, which must stay inside the main checkout and be of the format its name gives:
    OSError otherwise. Every write of the page, the helper's and the restore hook's, goes through here, so a symlink
    cannot send a Markdown copy into a file served as HTML, nor the other way."""
    target = (root / page).resolve()
    if not target.is_relative_to(root.resolve()):
        raise OSError(f"the page {page} resolves to {target}, outside {root}")
    if is_html(page) != is_html(target.name):
        raise OSError(f"the page {page} resolves to {target}, of the other format")
    return target


def main_checkout_config(config: Config, root) -> Config:
    """The page's settings, which can name a command (page_blocks), come from the main checkout's own
    .task-board.json, not from whatever branch a worker's worktree has checked out."""
    if root is None:
        return replace(config, page=None, page_blocks=())
    try:
        own = parse_config((root / CONFIG_FILE).read_text(encoding="utf-8"))
    except (OSError, BoardError):
        return replace(config, page=None, page_blocks=())
    return replace(config, page=own.page, page_blocks=own.page_blocks, id_pattern=own.id_pattern, slots=own.slots)


def checkout_paths(cwd: Path):
    """(the main checkout's root, its .git/task-board folder), from any worktree of it; (None, None) when git
    cannot say, such as in a bare repository."""
    try:
        common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=cwd,
                                capture_output=True, text=True, encoding="utf-8", timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None, None
    folder = Path(common.stdout.strip()) if common.returncode == 0 else None
    if folder is None or folder.name != ".git":
        return None, None
    return folder.parent, folder / STATE_DIR


def transcript_records(environ: dict, home: Path) -> list:
    """The records of this session's own transcript: Claude Code names its session in CLAUDE_CODE_SESSION_ID, the
    transcript's file name, under the projects folder of its configuration (CLAUDE_CONFIG_DIR, else ~/.claude)."""
    session = environ.get("CLAUDE_CODE_SESSION_ID", "")
    if not re.fullmatch(r"[\w-]+", session):
        raise Refused("this is not a Claude Code session (no CLAUDE_CODE_SESSION_ID), so the user's words cannot be"
                      " checked; answer from the session the user typed in")
    config = Path(environ.get("CLAUDE_CONFIG_DIR") or home / ".claude")
    found = glob.glob(str(config / "projects" / "*" / f"{session}.jsonl"))
    if len(found) != 1:
        raise Refused(f"found {len(found)} transcripts for this session under {config / 'projects'}, not one")
    records = []
    with open(found[0], encoding="utf-8", errors="replace") as transcript:
        for line in transcript:
            try:
                records.append(json.loads(line))
            except ValueError:
                continue
    return records


# ---- gh at the edge ---------------------------------------------------------------------------------------------

class Gh:
    def __init__(self, executable: str = "gh"):
        self.executable = executable

    def run(self, *args: str, input: str | None = None) -> str:
        try:
            result = subprocess.run([self.executable, *args], capture_output=True, text=True,
                                    encoding="utf-8", input=input)
        except OSError as error:
            raise GhError(f"could not run {self.executable}: {error}") from None
        if result.returncode != 0:
            raise GhError(f"gh {' '.join(args[:3])} … failed: {result.stderr.strip() or result.stdout.strip()}")
        return result.stdout


class Board:
    def __init__(self, config: Config, gh: Gh):
        self.config, self.gh = config, gh
        self._status_field = None
        self._priority_field = None
        self._login = None
        self.warnings = []  # printed to stderr after the step, whatever its outcome

    # -- reading --

    def graphql(self, query: str, *variables: str) -> str:
        """`gh api graphql` with `query` and `variables` given as `-f name=value`, or `-F` for an integer."""
        args = ["api", "graphql", "-f", f"query={query}"]
        for variable in variables:
            flag = "-F" if variable.startswith("number=") else "-f"
            args += [flag, variable]
        return self.gh.run(*args)

    def rest(self, path: str, *extra: str, input: str | None = None) -> str:
        """`gh api` against REST, naming the pinned version."""
        return self.gh.run("api", "-H", REST_HEADER, *extra, path, input=input)

    def board(self):
        """(the Status field, every item), reading all pages of BOARD_QUERY."""
        items, cursor, seen = [], None, set()
        while True:
            variables = [f"owner={self.config.owner}", f"number={self.config.project}"]
            if cursor:
                variables.append(f"after={cursor}")
            field, page, cursor = parse_board_page(self.graphql(BOARD_QUERY, *variables), self.config.project)
            self._status_field = field
            items += page
            if cursor is None:
                return field, items
            if cursor in seen:  # a page that does not advance would otherwise loop forever
                raise GhError(f"the board's item pages did not advance: cursor {cursor!r} came back twice")
            seen.add(cursor)

    def status_field(self) -> StatusField:
        if self._status_field is None:
            self.board()
        return self._status_field

    def items(self) -> list:
        """The board's items that are not archived: the ones every step but `sync` works with."""
        return [item for item in self.board()[1] if not item["archived"]]

    def on_users_board(self) -> bool:
        return self.status_field().owner_type == USER

    def priority_field(self) -> PriorityField:
        if self._priority_field is None:
            if self.on_users_board():
                self._priority_field = self.status_field().board_priority
            else:
                self._priority_field = parse_priority_field(self.rest(f"orgs/{self.config.owner}/issue-fields"))
        return self._priority_field

    def priority_of(self, number: int, items: list) -> str:
        """An issue's Priority, or "" for none: from the board's items on a user's board, from the issue itself
        on an organization's."""
        if self.on_users_board():
            found = item_for(items, number, self.config.repo)
            return found["priority"] if found else ""
        return priority_value(self.rest(f"repos/{self.config.repo}/issues/{number}/issue-field-values"),
                              self.priority_field())

    def open_issues(self) -> list:
        return json.loads(self.gh.run("issue", "list", "--repo", self.config.repo, "--state", "open", "--limit",
                                      LIMIT, "--json", "number,title,createdAt,blockedBy,body,url,author,labels,milestone"))

    def issue(self, number: int) -> dict:
        return json.loads(self.gh.run("issue", "view", str(number), "--repo", self.config.repo, "--json",
                                      "number,title,body,state,createdAt,url,author"))

    def updated_since(self, since: datetime) -> list:
        """Issues of any state updated on or after `since`'s day, with their comments: what Since reads."""
        day = since.astimezone(timezone.utc).strftime("%Y-%m-%d")
        return json.loads(self.gh.run("issue", "list", "--repo", self.config.repo, "--state", "all", "--limit",
                                      LIMIT, "--search", f"updated:>={day}", "--json", "number,url,comments"))

    def closed_since(self, since: datetime) -> list:
        """Issues closed on or after `since`'s day: what the HTML page's Done reads."""
        day = since.astimezone(timezone.utc).strftime("%Y-%m-%d")
        return json.loads(self.gh.run("issue", "list", "--repo", self.config.repo, "--state", "closed", "--limit",
                                      LIMIT, "--search", f"closed:>={day}", "--json",
                                      "number,title,url,closedAt,stateReason,milestone,body,author"))

    def answered_jobs(self, numbers: list) -> dict:
        """Of these closed issues, read one by one, the jobs for the user closed by an answer: number -> (the
        answer, when it closed)."""
        login, found = self.login(), {}
        for number in numbers:
            issue = json.loads(self.gh.run("issue", "view", str(number), "--repo", self.config.repo, "--json",
                                           "number,body,author,state,closedAt,comments"))
            answer = answer_of(issue.get("comments") or [], login)
            closed = str(issue.get("state", "")).upper() == "CLOSED" and issue.get("closedAt")
            if answer and closed and is_job(issue, self.config.id_pattern, login):  # not one closed by hand
                found[number] = (answer, jobs.utc(issue["closedAt"]))
        return found

    def login(self) -> str:
        """The account the token belongs to: every session's comments are written as it."""
        if self._login is None:
            self._login = self.rest("user", "--jq", ".login").strip()
            if not self._login:
                raise GhError("gh api user returned no login")
        return self._login

    def comments(self, number: int) -> list:
        return json.loads(self.gh.run("issue", "view", str(number), "--repo", self.config.repo, "--json",
                                      "comments"))["comments"]

    def item(self, number: int) -> dict:
        found = item_for(self.items(), number, self.config.repo)
        if found is None:
            raise Refused(f"issue #{number} is not on the board")
        return found

    def holder(self, number: int):
        return claim_holder(self.comments(number), self.login())

    def require_holder(self, number: int, branch: str) -> None:
        holder = self.holder(number)
        if holder != branch:
            who = "no one" if holder is None else repr(holder)
            raise Refused(f"issue #{number} is claimed by {who}, not {branch!r}; only the claiming branch may do this")

    # -- writing --

    def set_option(self, item_id: str, field_id: str, option_id: str, what: str) -> None:
        answered = mutation_id(self.graphql(SET_OPTION_MUTATION, f"project={self.status_field().project_id}",
                                            f"item={item_id}", f"field={field_id}", f"option={option_id}"),
                               "updateProjectV2ItemFieldValue", "projectV2Item", "id")
        if answered != item_id:
            raise GhError(f"setting {what} answered for item {answered!r}, not {item_id!r}")

    def set_status(self, item_id: str, status: str) -> None:
        field = self.status_field()
        self.set_option(item_id, field.status_id, field.status_options[status], STATUS_FIELD)

    def set_priority(self, number: int, name: str, item_id: str) -> None:
        priority = self.priority_field()
        if self.on_users_board():
            self.set_option(item_id, priority.field_id, priority.option_ids[name], PRIORITY_FIELD)
            return
        body = {"issue_field_values": [{"field_id": priority.field_id, "value": name}]}
        self.rest(f"repos/{self.config.repo}/issues/{number}/issue-field-values", "--method", "POST", "--input", "-",
                  input=json.dumps(body))

    def add_to_board(self, number: int) -> str:
        """Add issue `number` to the board, and return its item ID. GitHub documents adding an issue already on the
        board as returning the existing item, but answers ALREADY_ON_BOARD when auto-add is adding it at the same
        moment; then the item is read back from the board."""
        node = json.loads(self.rest(f"repos/{self.config.repo}/issues/{number}")).get("node_id")
        if not isinstance(node, str) or not node:
            raise GhError(f"issue #{number} came back without a node_id")
        try:
            return mutation_id(self.graphql(ADD_ITEM_MUTATION, f"project={self.status_field().project_id}",
                                            f"content={node}"), "addProjectV2ItemById", "item", "id")
        except GhError as error:
            if ALREADY_ON_BOARD not in str(error):
                raise
            found = item_for(self.items(), number, self.config.repo)
            if found is None:
                raise GhError(f"GitHub says issue #{number} is already on the board, but the board has no item"
                              f" for it: {error}") from None
            return found["id"]

    def refuse_while_item_added_is_on(self) -> None:
        """Every step that adds items to the board checks this first: with the workflow on, GitHub sets Todo on
        each item added, past the user's Triage gate."""
        enabled = enabled_workflows(self.graphql(WORKFLOWS_QUERY, f"owner={self.config.owner}",
                                                 f"number={self.config.project}"))
        if ITEM_ADDED_WORKFLOW in enabled:
            raise BoardError(f"the board's workflow {ITEM_ADDED_WORKFLOW!r} is on: it sets a Status on every item"
                             f" added, so nothing waits in {TRIAGE}. Turn it off in the board's Workflows menu")

    def canonical_repo(self) -> str:
        """The repository's current owner/name, which differs from `.task-board.json`'s after a rename."""
        return full_name(self.rest(f"repos/{self.config.repo}"))

    def comment(self, number: int, body: str) -> None:
        self.gh.run("issue", "comment", str(number), "--repo", self.config.repo, "--body", body)

    def ensure_job_label(self) -> None:
        """Create the repository's needs-you label where it is missing. `--force` makes a second session creating
        it at the same moment succeed too; a label already there is left as the user coloured it."""
        listed = json.loads(self.gh.run("label", "list", "--repo", self.config.repo, "--limit", LIMIT, "--json",
                                        "name"))
        if not any(label.get("name") == JOB_LABEL for label in listed):
            self.gh.run("label", "create", JOB_LABEL, "--repo", self.config.repo, "--color", JOB_LABEL_COLOR,
                        "--description", JOB_LABEL_TEXT, "--force")

    # -- the steps --
    # Each step changes things in an order whose failure leaves the safer state, and a rerun of the same step
    # finishes it. A gh failure after the first change says what was already done.

    def check(self) -> list:
        """Read-only: everything the other steps rely on, read once from the live board and API. Returns report
        lines; a shape the steps could not use raises, as it would there. A deprecated REST version only warns."""
        lines = []
        field, everything = self.board()
        items = [item for item in everything if not item["archived"]]
        lines.append(f"ok: board {self.config.owner} #{self.config.project}: {STATUS_FIELD} has"
                     f" {', '.join(field.status_options)}; {len(items)} item(s) and {len(everything) - len(items)}"
                     f" archived, every Status readable")
        priority = self.priority_field()
        where = "the board's own field" if self.on_users_board() else "the organization's issue field"
        lines.append(f"ok: {PRIORITY_FIELD} is {where}; its options, most urgent first:"
                     f" {' > '.join(priority.priorities)} (default {priority.default_priority()})")
        self.refuse_while_item_added_is_on()
        lines.append("ok: no workflow sets a Status on items as they are added")
        issues = self.open_issues()
        lines.append(f"ok: {len(issues)} open issue(s) in {self.config.repo}")
        for number, error in malformed(issues, self.config.id_pattern, self.login()):
            lines.append(f"warn: #{number}: {error}; fix it with the helper")
        for number, move, unlabelled in unsettled_jobs(items, issues, self.config.repo, self.config.id_pattern,
                                                        self.login()):
            what = [f"is in {status_of(move)}, not {NEEDS_YOU}"] if move else []
            lines.append(f"warn: job #{number} {' and '.join(what + [f'lacks the label {JOB_LABEL}'] * unlabelled)};"
                         f" `sync` settles it")
        on_board = [item["content"]["number"] for item in items
                    if item["content"]["type"] == "Issue" and repo_of(item["content"]) == self.config.repo]
        for number in on_board[:3]:
            self.priority_of(number, items)
        lines.append(f"ok: {PRIORITY_FIELD} read for {len(on_board[:3])} issue(s) on the board")
        lines.append(f"ok: acting as {self.login()}")
        versions = json.loads(self.rest("versions"))
        if REST_VERSION not in versions:
            raise GhError(f"GitHub no longer lists REST version {REST_VERSION} (it lists {', '.join(versions)})")
        response = self.rest(f"repos/{self.config.repo}", "-i")
        current = full_name(response_body(response))
        if current != self.config.repo:
            raise BoardError(f"{CONFIG_FILE} names {self.config.repo}, which GitHub now calls {current}: update"
                             f" its repo (and the owner, if that changed)")
        lines.append(f"ok: {CONFIG_FILE} names the repository by its current name")
        headers = parse_headers(response)
        if "deprecation" in headers or "sunset" in headers:
            lines.append(f"warn: GitHub marks REST version {REST_VERSION} deprecated (Deprecation:"
                         f" {headers.get('deprecation', '-')}; Sunset: {headers.get('sunset', '-')}); move REST_VERSION")
        else:
            lines.append(f"ok: REST version {REST_VERSION} supported, not marked deprecated")
        return lines

    def sync(self):
        """Put every open issue of this repository that is missing from the board on it, with no Status, so in
        Triage. This replaces GitHub's auto-add, which no API can turn on (plan 0033): an issue opened outside a
        session reaches the board the next time a session runs this. Then settle the open jobs for the user: each
        one found in Triage or Todo moves to Needs you, and each without the label gets it (plan 0039). That
        carries over the jobs filed before the column existed, and puts back one a hand moved. Returns (the
        numbers added, [(job number, what was done to it)])."""
        self.refuse_while_item_added_is_on()
        everything, issues = self.board()[1], self.open_issues()
        missing = missing_from_board(everything, issues, self.config.repo)  # archived count as there
        for number in missing:
            self.add_to_board(number)
        items = self.items() if missing else [item for item in everything if not item["archived"]]
        unsettled = unsettled_jobs(items, issues, self.config.repo, self.config.id_pattern, self.login())
        if any(unlabelled for _, _, unlabelled in unsettled):
            self.ensure_job_label()
        settled = []
        for number, move, unlabelled in unsettled:
            did = []
            if unlabelled:
                self.gh.run("issue", "edit", str(number), "--repo", self.config.repo, "--add-label", JOB_LABEL)
                did.append(f"labelled {JOB_LABEL}")
            if move is not None:
                self.set_status(move["id"], NEEDS_YOU)
                did.append(f"moved from {status_of(move)} to {NEEDS_YOU}")
            settled.append((number, " and ".join(did)))
        return missing, settled

    def ready(self) -> list:
        items, issues = self.items(), self.open_issues()
        priorities = self.priority_field().priorities
        pattern, login = self.config.id_pattern, self.login()
        for number, error in malformed(issues, pattern, login):
            self.warnings.append(f"#{number} is left out of ready work: {error}")
        candidates = ready_candidates(items, issues, self.config.repo, pattern, login)
        return ready(items, issues, self.config.repo, priorities,
                     {number: self.priority_of(number, items) for number in candidates}, pattern, login)

    def file(self, title: str, body: str, todo: bool, priority: str | None, blocked_by: str | None,
             goal: str | None = None, new_goal: bool = False) -> int:
        self.status_field()  # check the board, the workflows and the priority before creating anything on it
        self.refuse_while_item_added_is_on()
        chosen = self.priority_field().priority(priority) if todo else None
        if goal:
            self.ensure_goal(goal, new_goal)
        args = ["issue", "create", "--repo", self.config.repo, "--title", title, "--body", body]
        if blocked_by:
            args += ["--blocked-by", blocked_by]
        if goal:
            args += ["--milestone", goal]
        output = self.gh.run(*args).strip()
        match = ISSUE_URL.search(output)
        if match and match.group(1) != self.config.repo and match.group(1) == self.canonical_repo():
            # The repository was renamed: GitHub resolves the old name and files the issue under the new one.
            self.warnings.append(f"{CONFIG_FILE} names {self.config.repo}, which GitHub now calls {match.group(1)}:"
                                 f" update its repo")
            self.config = replace(self.config, repo=match.group(1))
        if not match or match.group(1) != self.config.repo:
            raise GhError(f"gh issue create gave no issue URL for {self.config.repo}; check the repository's issues"
                          f" for {title!r} before filing again. Output: {output[-200:]!r}")
        number = int(match.group(2))
        try:
            item_id = self.add_to_board(number)
            # Priority before Status: if setting Status fails, the item stays in Triage, the safe side.
            if todo:
                self.set_priority(number, chosen, item_id)
            self.set_status(item_id, TODO if todo else TRIAGE)
        except (GhError, KeyError, ValueError, TypeError) as error:
            raise GhError(f"issue #{number} was created, but placing it on the board failed ({error}); it counts as"
                          f" {TRIAGE}. Run `queue {number}` on the user's ask or standing permission, or set it on the board.") from None
        return number

    def ensure_goal(self, name: str, new: bool) -> None:
        """A goal is a milestone (plan 0059 D2). An open one is used; a name no milestone has is made only with
        `new`, so a misspelt goal does not start a second one; a closed one is refused."""
        try:
            jobs.check_line("the goal", name, self.config.id_pattern, GOAL_MAX)
        except jobs.Invalid as error:
            raise BoardError(str(error)) from None
        found = self.milestones()
        if found.get(name) == "open":
            return
        if name in found:
            raise Refused(f"the goal {name!r} is a closed milestone; reopen it on GitHub, or name another")
        if not new:
            names = ", ".join(sorted(title for title, state in found.items() if state == "open")) or "none yet"
            raise BoardError(f"no goal is called {name!r} (open goals: {names}); add --new to start it")
        self.rest(f"repos/{self.config.repo}/milestones", "--method", "POST", "-f", f"title={name}")

    def milestones(self) -> dict:
        """Every milestone of the repository, open and closed, title -> "open" or "closed", read page by page. An
        entry without a title or a known state stops the run: an incomplete list could let --new make a second
        milestone of a name already taken."""
        found, page = {}, 1
        while True:
            entries = json.loads(self.rest(f"repos/{self.config.repo}/milestones?state=all&per_page=100&page={page}"))
            if not isinstance(entries, list):
                raise GhError(f"the milestones came back in an unexpected shape: {str(entries)[:200]}")
            for entry in entries:
                title, state = (entry.get("title"), entry.get("state")) if isinstance(entry, dict) else (None, None)
                if not isinstance(title, str) or not title.strip() or state not in ("open", "closed"):
                    raise GhError(f"a milestone came back in an unexpected shape: {str(entry)[:200]}")
                if found.get(title, state) != state:
                    raise GhError(f"two milestones are called {title!r}, one open and one closed")
                found[title] = state
            if len(entries) < 100:
                return found
            if page >= MILESTONE_PAGES:
                raise GhError(f"more than {100 * MILESTONE_PAGES} milestones: not read to the end")
            page += 1

    def set_goal(self, number: int, name: str | None, new: bool) -> None:
        """Set an open issue's goal, or take it away with None."""
        if number not in {issue["number"] for issue in self.open_issues()}:
            raise Refused(f"issue #{number} is not open")
        if name is None:
            self.gh.run("issue", "edit", str(number), "--repo", self.config.repo, "--remove-milestone")
            return
        self.ensure_goal(name, new)
        self.gh.run("issue", "edit", str(number), "--repo", self.config.repo, "--milestone", name)

    def queue(self, number: int, priority: str | None) -> None:
        """Accept a Triage item into Todo. Triage is the user's gate, so a session runs this only when the user
        asks for that issue to be worked on or queued, or within a standing permission of theirs. Refuses a closed issue and one with a live claim, so a
        Status misread as blank cannot pull finished or claimed work back into the queue."""
        item = self.item(number)
        if status_of(item) != TRIAGE:
            raise Refused(f"issue #{number} is in {status_of(item)}, not {TRIAGE}")
        if number not in {issue["number"] for issue in self.open_issues()}:
            raise Refused(f"issue #{number} is closed")
        if self.holder(number) is not None:
            raise Refused(f"issue #{number} has a live claim by {self.holder(number)!r}")
        chosen = self.priority_field().priority(priority)
        # Priority before Status: if setting Status fails, the item stays in Triage, and a rerun finishes it.
        self.set_priority(number, chosen, item["id"])
        self.set_status(item["id"], TODO)

    def claim(self, number: int, branch: str, worktree: str | None) -> None:
        if number not in [entry["number"] for entry in self.ready()]:
            item = item_for(self.items(), number, self.config.repo)
            state = "not on the board" if item is None else f"in {status_of(item)}, or blocked, or closed"
            raise Refused(f"issue #{number} is not ready work ({state}); only Todo with no open blocker can be claimed")
        # The comment first: it is what decides a race. If setting the Status then fails, the item stays in Todo
        # with this branch's claim, and a rerun of claim with the same branch finds the claim its own and finishes.
        self.comment(number, f"{CLAIM} {branch}" + (f" in {worktree}" if worktree else ""))
        holder = self.holder(number)
        if holder != branch:
            raise Refused(f"issue #{number} was claimed first by {holder!r}; this session backs off")
        self.set_status(self.item(number)["id"], IN_PROGRESS)

    def release(self, number: int, branch: str, reason: str) -> None:
        item = self.item(number)
        if status_of(item) not in (IN_PROGRESS, TODO):
            raise Refused(f"issue #{number} is in {status_of(item)}, not {IN_PROGRESS}")
        self.require_holder(number, branch)
        # The Status first, then the comment that ends the claim. A rerun after a failed comment finds the item in
        # Todo, still claimed by this branch, and posts the comment.
        if status_of(item) == IN_PROGRESS:
            self.set_status(item["id"], TODO)
        self.comment(number, f"{RELEASE} {branch}: {reason}")

    def done(self, number: int, branch: str, evidence: str) -> None:
        item = self.item(number)
        if status_of(item) != IN_PROGRESS:
            raise Refused(f"issue #{number} is in {status_of(item)}, not {IN_PROGRESS}; claim it before closing it")
        closed = number not in {issue["number"] for issue in self.open_issues()}
        if closed and last_marker(self.comments(number), self.login()) == ("done", branch):
            # A rerun: this branch's earlier run closed the issue, and its done comment ended the claim, but
            # setting Done failed. Finish that.
            self.set_status(item["id"], DONE)
            return
        self.require_holder(number, branch)
        # Closing first: the board's "Item closed" workflow sets Done as well, so a failure setting Done leaves a
        # closed issue the workflow still files under Done.
        self.gh.run("issue", "close", str(number), "--repo", self.config.repo, "--comment",
                    f"{DONE_MARK} {branch}: {evidence}")
        self.set_status(item["id"], DONE)

    # -- jobs for the user, progress and the page (plan 0036) --

    def created_issue(self, output: str, title: str) -> int:
        match = ISSUE_URL.search(output.strip())
        if not match or match.group(1) != self.config.repo:
            raise GhError(f"gh issue create gave no issue URL for {self.config.repo}; check the repository's issues"
                          f" for {title!r} before filing again. Output: {output[-200:]!r}")
        return int(match.group(2))

    def ask(self, kind: str, title: str, options: list, recommend: str | None, summary: str | None,
            holds_up_numbers: list, note: str) -> int:
        """File a job for the user, straight into Needs you and labelled needs-you (plan 0039): it is the user's
        own work, so the Triage gate, which keeps sessions from starting unqueued work, does not apply (D6). Each
        issue it holds up is marked as blocked by it, so `ready` skips that work. Any session may file one; a
        worker files its own questions (D20)."""
        pattern = self.config.id_pattern
        if kind == "decide":
            if summary:
                raise BoardError("a decision takes --option and --recommend, not --summary")
            key, _, why = (recommend or "").partition("|")
            data = {"kind": kind, "options": [parse_option(o) for o in options],
                    "recommend": {"key": key.strip(), "why": why.strip()}}
        else:
            if options or recommend:
                raise BoardError(f"a {kind} job takes --summary, not --option or --recommend")
            data = {"kind": kind, "summary": summary}
        try:
            jobs.check_line("the title", title, pattern)
            jobs.validate(data, pattern)
        except jobs.Invalid as error:
            raise BoardError(str(error)) from None
        self.status_field()
        self.refuse_while_item_added_is_on()
        open_numbers = {issue["number"] for issue in self.open_issues()}
        closed = [n for n in holds_up_numbers if n not in open_numbers]
        if closed:
            raise Refused(f"--holds-up names {', '.join(f'#{n}' for n in closed)}, which is not an open issue")
        self.ensure_job_label()  # before the issue: gh refuses to create one with a label the repository lacks
        number = self.created_issue(self.gh.run("issue", "create", "--repo", self.config.repo, "--title", title,
                                                "--body", jobs.render_body(data, note), "--label", JOB_LABEL), title)
        try:
            self.set_status(self.add_to_board(number), NEEDS_YOU)
        except (GhError, KeyError, ValueError, TypeError) as error:
            raise GhError(f"job #{number} was created, but placing it on the board failed ({error}); run `sync`,"
                          f" which moves it to {NEEDS_YOU}, and do not file it again") from None
        for held in holds_up_numbers:
            try:
                self.gh.run("issue", "edit", str(held), "--repo", self.config.repo, "--add-blocked-by", str(number))
            except GhError as error:
                raise GhError(f"job #{number} was filed, but marking #{held} as blocked by it failed ({error}): run"
                              f" `gh issue edit {held} --add-blocked-by {number}`") from None
        return number

    def job(self, number: int):
        """(the issue, its job block); Refused for an issue that is not a job or whose block is malformed."""
        issue = self.issue(number)
        data, error = block_of(issue, self.config.id_pattern, self.login())
        if error:
            raise Refused(f"#{number}: {error}")
        if not data or data["kind"] not in jobs.JOB_KINDS:
            raise Refused(f"#{number} is not a job for the user")
        return issue, data

    def answer(self, number: int, quote: str, records: list) -> str:
        """Close job `number` with the user's own words (D8). Any session that holds them may (D21): the check of
        the words against this session's own transcript is the gate, not who filed the job. Returns the answer."""
        issue, data = self.job(number)
        if issue.get("state") != "OPEN":
            answered = answer_of(self.comments(number), self.login())
            if answered is None:
                raise Refused(f"job #{number} is closed, with no answer recorded")
            self.set_status(self.item(number)["id"], DONE)  # a rerun after setting Done failed
            return answered
        try:
            chosen, at = jobs.match_answer(quote, number, jobs.answers(data), jobs.human_messages(records),
                                           jobs.utc(issue["createdAt"]))
        except jobs.Invalid as error:
            raise Refused(str(error)) from None
        typed = at.astimezone().strftime("%Y-%m-%d %H:%M %Z")
        # Closing first, as `done` does: the board's "Item closed" workflow files a closed issue under Done anyway.
        self.gh.run("issue", "close", str(number), "--repo", self.config.repo, "--comment",
                    f"{ANSWER_MARK} {chosen} — the user's words, typed {typed}: {quote}")
        self.set_status(self.item(number)["id"], DONE)
        return chosen

    def job_state(self, number: int) -> dict:
        issue, data = self.job(number)
        answered = answer_of(self.comments(number), self.login()) if issue.get("state") != "OPEN" else None
        return {"number": number, "kind": data["kind"], "state": issue.get("state", "").lower(), "answer": answered}

    def progress(self, number: int, branch: str, values: dict) -> None:
        """Set a work issue's goal, step, now and next. Only the branch holding the claim may."""
        self.require_holder(number, branch)
        data = dict(values, kind=jobs.WORK)
        try:
            jobs.validate(data, self.config.id_pattern)
        except jobs.Invalid as error:
            raise BoardError(str(error)) from None
        body = jobs.replace_block(self.issue(number).get("body") or "", data)
        self.gh.run("issue", "edit", str(number), "--repo", self.config.repo, "--body-file", "-", input=body)

    def note(self, number: int, kind: str, text: str) -> None:
        """A coordinator's own call, or a finding, as a marked comment on the open issue it concerns. Any open
        issue: a note adds a line and changes nothing of the issue (the revised own-issues rule)."""
        try:
            jobs.check_line("the note", text, self.config.id_pattern)
        except jobs.Invalid as error:
            raise BoardError(str(error)) from None
        if number not in {issue["number"] for issue in self.open_issues()}:
            raise Refused(f"#{number} is not an open issue")
        self.comment(number, f"{NOTE_MARKS[kind]} {text}")

    def with_editors(self, issues: list, items: list) -> list:
        """The open issues, those in progress and opened by another account carrying who last edited their text:
        the helper's own `progress` write then still counts there."""
        login, owner, name = self.login(), *self.config.repo.split("/", 1)
        in_progress = {item["content"]["number"] for item in items if status_of(item) == IN_PROGRESS
                       and item["content"]["type"] == "Issue" and repo_of(item["content"]) == self.config.repo}
        enriched = []
        for issue in issues:
            if issue["number"] in in_progress and ((issue.get("author") or {}).get("login") or "") != login:
                found = graphql_data(self.graphql(EDITOR_QUERY, f"owner={owner}", f"name={name}",
                                                  f"number={issue['number']}"))
                editor = (((found.get("repository") or {}).get("issue") or {}).get("editor") or {}).get("login")
                issue = dict(issue, editor=editor or "")
            enriched.append(issue)
        return enriched

    def page_text(self, now: datetime, since: datetime, blocks: list) -> str:
        items = self.items()
        issues = self.with_editors(self.open_issues(), items)
        found_jobs, work = page_parts(items, issues, self.config.repo, self.config.id_pattern, self.login())
        happened = events(self.updated_since(since), self.login())
        more = f"https://github.com/{self.config.repo}/issues?q=sort%3Aupdated-desc"
        return jobs.render_page(now, found_jobs, work, happened, since, blocks, more)

    def html_page_text(self, now: datetime, blocks: list) -> str:
        """The HTML page (plan 0059): queue and job state from the board only."""
        items, login, pattern, repo = self.items(), self.login(), self.config.id_pattern, self.config.repo
        issues = self.with_editors(self.open_issues(), items)
        since = period_start(now)
        todo = in_status(items, issues, repo, TODO, pattern, login)
        priority_of = {number: self.priority_of(number, items) for number in todo}
        closed_jobs = self.answered_jobs(triage_closed_blockers(items, issues, repo, pattern, login))
        parts = html_parts(items, issues, self.closed_since(since), closed_jobs, repo,
                           self.priority_field().priorities, priority_of, self.config.slots, since, pattern, login)
        happened = events(self.updated_since(since), login)
        return page_html.render(now, parts, happened, since, blocks, f"{repo} board")


# ---- command line -----------------------------------------------------------------------------------------------

def parse_args(argv: list) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="board.py", description="Run a project's GitHub board by name.")
    steps = parser.add_subparsers(dest="step", required=True)
    steps.add_parser("check")
    steps.add_parser("sync")
    steps.add_parser("ready").add_argument("--json", action="store_true")
    file_ = steps.add_parser("file")
    where = file_.add_mutually_exclusive_group(required=True)
    where.add_argument("--triage", action="store_true")
    where.add_argument("--todo", action="store_true")
    file_.add_argument("--priority", help="one of the Priority options; default: the middle one")
    file_.add_argument("--title", required=True)
    file_.add_argument("--body", default="")
    file_.add_argument("--blocked-by")
    file_.add_argument("--goal", help="the goal it serves: a milestone's name")
    file_.add_argument("--new", action="store_true", help="start the goal if no milestone has its name")
    goal = steps.add_parser("goal")
    goal.add_argument("number", type=int)
    which = goal.add_mutually_exclusive_group(required=True)
    which.add_argument("--name", help="the goal: a milestone's name")
    which.add_argument("--none", action="store_true", help="take the issue's goal away")
    goal.add_argument("--new", action="store_true", help="start the goal if no milestone has its name")
    queue = steps.add_parser("queue")
    queue.add_argument("number", type=int)
    queue.add_argument("--priority", help="one of the Priority options; default: the middle one")
    claim = steps.add_parser("claim")
    claim.add_argument("number", type=int)
    claim.add_argument("--branch", required=True)
    claim.add_argument("--worktree")
    release = steps.add_parser("release")
    release.add_argument("number", type=int)
    release.add_argument("--branch", required=True)
    release.add_argument("--reason", required=True)
    done = steps.add_parser("done")
    done.add_argument("number", type=int)
    done.add_argument("--branch", required=True)
    done.add_argument("--evidence", required=True)
    ask = steps.add_parser("ask")
    ask.add_argument("--kind", required=True, choices=jobs.JOB_KINDS)
    ask.add_argument("--title", required=True)
    ask.add_argument("--option", action="append", default=[], help='a decision\'s option: "A|text|cost"')
    ask.add_argument("--recommend", help='a decision\'s recommendation: "A|why"')
    ask.add_argument("--summary", help="what an approve, capture or run job asks, in one line")
    ask.add_argument("--holds-up", default="", help="the issues it holds up, as 298,301")
    ask.add_argument("--note", default="", help="more for the issue's text; the page does not show it")
    answer = steps.add_parser("answer")
    answer.add_argument("number", type=int)
    answer.add_argument("--quote", required=True, help="the user's own words, as typed in this session")
    state = steps.add_parser("job-state")
    state.add_argument("number", type=int)
    state.add_argument("--json", action="store_true")
    steps.add_parser("holder").add_argument("number", type=int)
    progress = steps.add_parser("progress")
    progress.add_argument("number", type=int)
    progress.add_argument("--branch", required=True)
    for name in ("goal", "now", "next"):
        progress.add_argument(f"--{name}", required=True)
    # dest: --step would otherwise write args.step, the name of the step being run, and the step would be lost
    progress.add_argument("--step", type=int, required=True, dest="step_number")
    progress.add_argument("--of", type=int, required=True)
    note = steps.add_parser("note")
    note.add_argument("number", type=int)
    kind = note.add_mutually_exclusive_group(required=True)
    kind.add_argument("--decided", action="store_true", help="a call the coordinator made itself, with its reason")
    kind.add_argument("--finding", action="store_true")
    note.add_argument("--text", required=True)
    steps.add_parser("page")
    args = parser.parse_args(argv)
    if args.step == "file" and args.triage and args.priority:
        parser.error("--priority goes with --todo: the user sets Priority when accepting a Triage item")
    if args.step in ("file", "goal") and args.new and not (args.goal if args.step == "file" else args.name):
        parser.error("--new goes with a goal's name")
    return args


def numbers(text: str) -> list:
    try:
        return [int(part) for part in text.replace(" ", "").split(",") if part]
    except ValueError:
        raise BoardError(f"--holds-up takes issue numbers as 298,301, not {text!r}") from None


def run_blocks(root: Path, command: tuple) -> list:
    """The page lines a project's page_blocks command prints, run from the main checkout's root; a line saying it
    failed, if it does."""
    try:
        result = subprocess.run(list(command), cwd=root, capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=BLOCKS_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as error:
        return [f"_The project's page blocks could not run: {error}_"]
    if result.returncode != 0:
        return [f"_The project's page blocks failed (exit {result.returncode}):"
                f" {(result.stderr.strip() or result.stdout.strip())[:200]}_"]
    lines = result.stdout.rstrip("\n").split("\n") if result.stdout.strip() else []
    if len(lines) > BLOCKS_MAX_LINES:
        lines = lines[:BLOCKS_MAX_LINES] + [f"_… {len(lines) - BLOCKS_MAX_LINES} more lines cut_"]
    return lines




def draw(board: Board, root: Path, state: Path, now: datetime) -> Path:
    blocks = run_blocks(root, board.config.page_blocks) if board.config.page_blocks else []
    text = board.html_page_text(now, blocks) if is_html(board.config.page) else \
        board.page_text(now, last_seen(state, now), blocks)
    return write_page(root, state, board.config.page, text)


def redraw(board: Board, root, state, now: datetime) -> None:
    """After a step that wrote to the board: draw the page again. A failure leaves the last page, marked out of
    date, and warns; it never fails the step that already wrote."""
    if not board.config.page:
        return
    if root is None:
        board.warnings.append("the page was not drawn: git cannot name the main checkout here")
        return
    try:
        draw(board, root, state, now)
    except Exception as error:  # noqa: BLE001  (any failure here must leave the step's own result standing)
        board.warnings.append(f"the page is out of date: {error}")
        mark_page_stale(board, root, state, now)


def mark_page_stale(board: Board, root: Path, state: Path, now: datetime) -> None:
    """Keep the last page drawn, its first line saying since when it is out of date."""
    try:
        mark = page_html.mark_stale if is_html(board.config.page) else jobs.mark_stale
        write_page(root, state, board.config.page, mark((state / copy_name(board.config.page)).read_text(encoding="utf-8"), now,
                                                        "the board could not be read"))
    except OSError:
        pass


def restore_warnings(state, now: datetime) -> list:
    """Lines for `check`: how often the page hooks restored a hand-edited page in the last week."""
    try:
        lines = (state / "restores.log").read_text(encoding="utf-8").splitlines()
    except (OSError, TypeError):
        return []
    week = [line for line in lines if line.split("\t")[0] >= (now - timedelta(days=7)).isoformat()]
    if not week:
        return []
    return [f"warn: the page was edited by hand and restored {len(week)} time(s) this week (see"
            f" {state / 'restores.log'}): each is a sign of a missing helper command"]


WRITE_STEPS = ("sync", "file", "goal", "queue", "claim", "release", "done", "ask", "answer", "progress", "note")


def find_config(start: Path) -> Path:
    for folder in (start, *start.parents):
        if (folder / CONFIG_FILE).is_file():
            return folder / CONFIG_FILE
        if (folder / ".git").exists():
            break
    raise BoardError(f"no {CONFIG_FILE} at the repository root: this project does not keep its tasks on a board")


def main(argv: list, gh: Gh | None = None, cwd: Path | None = None, environ: dict | None = None,
         now: datetime | None = None, paths=None) -> int:
    board = None
    try:
        args = parse_args(argv)
        here = cwd or Path.cwd()
        board = Board(parse_config(find_config(here).read_text(encoding="utf-8")), gh or Gh())
        now = now or datetime.now(timezone.utc)
        root, state = paths if paths is not None else \
            (checkout_paths(here) if board.config.page else (None, None))
        if board.config.page:
            board.config = main_checkout_config(board.config, root)
        if args.step == "check":
            for line in board.check() + (restore_warnings(state, now) if state else []):
                print(line)
        elif args.step == "sync":
            added, settled = board.sync()
            for number in added:
                print(f"added #{number} to the board in {TRIAGE}")
            for number, did in settled:
                print(f"job #{number}: {did}")
            print(f"{len(added)} issue(s) added" + (f", {len(settled)} job(s) settled" if settled else ""))
        elif args.step == "ready":
            entries = board.ready()
            if args.json:
                print(json.dumps(entries, ensure_ascii=False))
            else:
                for entry in entries:
                    print(f"#{entry['number']}  {entry['priority']}  {entry['title']}")
                print(f"{len(entries)} ready")
        elif args.step == "file":
            number = board.file(args.title, args.body, args.todo, args.priority, args.blocked_by, args.goal, args.new)
            print(f"filed #{number} in {TODO if args.todo else TRIAGE}" + (f", goal {args.goal}" if args.goal else ""))
        elif args.step == "goal":
            board.set_goal(args.number, args.name, args.new)
            print(f"#{args.number}: goal {args.name}" if args.name else f"#{args.number}: no goal")
        elif args.step == "queue":
            board.queue(args.number, args.priority)
            print(f"queued #{args.number} in {TODO} as {args.priority or board.priority_field().default_priority()}")
        elif args.step == "claim":
            board.claim(args.number, args.branch, args.worktree)
            print(f"claimed #{args.number} for {args.branch}")
        elif args.step == "release":
            board.release(args.number, args.branch, args.reason)
            print(f"released #{args.number} to {TODO}")
        elif args.step == "done":
            board.done(args.number, args.branch, args.evidence)
            print(f"closed #{args.number} as {DONE}")
        elif args.step == "ask":
            number = board.ask(args.kind, args.title, args.option, args.recommend, args.summary,
                               numbers(args.holds_up), args.note)
            print(f"filed job #{number} in {NEEDS_YOU}")
        elif args.step == "answer":
            chosen = board.answer(args.number, args.quote, transcript_records(environ or os.environ, Path.home()))
            print(f"answered #{args.number}: {chosen}")
        elif args.step == "job-state":
            found = board.job_state(args.number)
            print(json.dumps(found) if args.json else
                  f"#{found['number']} {found['kind']}: {found['state']}"
                  + (f", answered {found['answer']}" if found["answer"] else ""))
        elif args.step == "holder":
            print(f"{board.config.repo}#{args.number} {board.holder(args.number) or ''}".rstrip(" "))
        elif args.step == "progress":
            board.progress(args.number, args.branch, {"goal": args.goal, "step": args.step_number, "of": args.of,
                                                      "now": args.now, "next": args.next})
            print(f"#{args.number}: step {args.step_number} of {args.of}")
        elif args.step == "note":
            board.note(args.number, "decided" if args.decided else "finding", args.text)
            print(f"noted on #{args.number}")
        else:
            if not board.config.page:
                raise BoardError(f"{CONFIG_FILE} names no page")
            if root is None:
                raise BoardError("git cannot name the main checkout here, so the page has nowhere to go")
            try:
                print(f"drew {draw(board, root, state, now)}")
            except (GhError, OSError, KeyError, ValueError, TypeError):
                mark_page_stale(board, root, state, now)
                raise
        if args.step in WRITE_STEPS:
            redraw(board, root, state, now)
        return 0
    except BoardError as error:
        print(f"board.py: {error}", file=sys.stderr)
        return 1
    except GhError as error:
        print(f"board.py: {error}", file=sys.stderr)
        return 2
    except Refused as error:
        print(f"board.py: refused: {error}", file=sys.stderr)
        return 3
    except (KeyError, ValueError, TypeError, IndexError, AttributeError) as error:
        # gh answered in a shape this script does not expect: report it as gh's failure, not a traceback.
        print(f"board.py: unexpected output from gh ({type(error).__name__}: {error})", file=sys.stderr)
        return 2
    finally:
        for warning in (board.warnings if board else []):
            print(f"board.py: warn: {warning}", file=sys.stderr)


if __name__ == "__main__":
    utf8_stdio()
    sys.exit(main(sys.argv[1:]))
