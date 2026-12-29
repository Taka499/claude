"""The attention page as HTML (plan 0059 in the Taka499/claude repo), drawn where `.task-board.json` names a page
ending in `.html`. Pure functions only: board.py gathers the board's state into `parts` (board.html_parts) and this
file turns it into one self-contained page that reads in a pane about 560 px wide, light and dark.

- **Needs you,** on top: one card per open job, oldest first: the question, its options, what to type, what it
  holds up, how long it has waited.
- **Three lanes, the default view:** Done (closed as completed since 00:00 yesterday, grouped by goal), Running
  (n of the project's slots, where it sets them), Waiting in queue order, each saying what it waits for.
- **By goal, one click away:** each goal (a GitHub milestone) with what is running, next, waiting and done.
- **Closed lines below:** ideas in Triage, the log of the same period, and the project's own page blocks, which are
  not drawn from the board.
Every text from GitHub is escaped, and a link is made only from a URL of the safe shape. The chosen view is kept in
localStorage where the page may use it, else in window.name: MulmoTerminal's Preview runs the page in an opaque
origin, where localStorage throws.
Tests: python3 -m unittest discover -s skills/task-board
"""
from __future__ import annotations

import html
import re
from datetime import datetime

import jobs

SEPARATORS = (" — ", ": ", " (")
SHORT_MIN, SHORT_MAX = 12, 48
DONE_SHOWN = 3  # a goal's Done card lists this many titles; the rest open on a click
NO_GOAL = "No goal"
VIEWS = (("lanes", "Three lanes"), ("goals", "By goal"))  # the first is the default

STYLE = """
:root{color-scheme:light dark;--bg:#f6f7fa;--card:#fff;--ink:#1b2030;--dim:#5d667c;--line:#dce0ea;--you:#9a4a06;
--youbg:#fff3df;--run:#1d5fd1;--done:#1f7a45}
@media(prefers-color-scheme:dark){:root{--bg:#171a2b;--card:#20243a;--ink:#e8eaf3;--dim:#a3abc3;--line:#343a57;
--you:#fbbf5a;--youbg:#3a2e1c;--run:#7db1ff;--done:#6fd69a}}
*{box-sizing:border-box}
body{margin:0;padding:14px;background:var(--bg);color:var(--ink);font:15px/1.4 system-ui,sans-serif}
a{color:inherit}a:hover,a:focus-visible{color:var(--run)}
header{display:flex;flex-wrap:wrap;gap:8px 12px;align-items:center;justify-content:space-between;margin-bottom:6px}
#stamp{margin:0;font-size:13px;color:var(--dim)}#stamp.stale{color:var(--you);font-weight:600}
nav{display:flex;gap:6px}
button{font:inherit;font-size:14px;color:inherit;background:var(--card);border:1px solid var(--line);border-radius:8px;
padding:6px 12px;cursor:pointer}
button:hover,button:focus-visible{border-color:var(--run)}
nav button[aria-pressed=true]{background:var(--run);border-color:var(--run);color:var(--bg);font-weight:600}
h2{font-size:13px;margin:16px 0 6px;color:var(--dim);font-weight:600}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:8px 10px;margin-bottom:8px;
overflow-wrap:anywhere}
.you{background:var(--youbg);border-color:var(--you)}
.row{display:flex;gap:10px;align-items:baseline;justify-content:space-between}.row>b{flex:1}
.n{color:var(--dim);font-size:13px;white-space:nowrap}
small,.small{display:block;color:var(--dim);font-size:12.5px}
.opts{margin:4px 0;padding-left:18px}.opts li{margin:2px 0}
code{font:13px ui-monospace,monospace;background:var(--bg);border:1px solid var(--line);border-radius:4px;padding:0 4px}
.lanes{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px}
.lanes .card{font-size:14px}
.g{display:grid;grid-template-columns:62px 1fr;gap:2px 10px;margin-top:6px}
.g>span:nth-child(odd){font-size:13px;color:var(--dim)}
.r{color:var(--run)}.d{color:var(--done)}.y{color:var(--you);font-weight:600}
.empty{color:var(--dim);font-size:14px;margin:0 0 8px}
details{margin-top:10px}summary{cursor:pointer;color:var(--dim)}
details ul{margin:6px 0;padding-left:18px}details li{margin:2px 0}
pre{white-space:pre-wrap;overflow-wrap:anywhere;font:13px/1.4 ui-monospace,monospace}
[hidden]{display:none!important}
"""

SCRIPT = """
(function(){
var KEY='task-board-view',NAME='task-board-view:',views=%s;
function saved(){try{var v=localStorage.getItem(KEY);if(v)return v}catch(e){}
return window.name.indexOf(NAME)===0?window.name.slice(NAME.length):null}
function keep(v){try{localStorage.setItem(KEY,v);return}catch(e){}window.name=NAME+v}
function show(v){if(views.indexOf(v)<0)v=views[0];views.forEach(function(k){
document.getElementById('view-'+k).hidden=k!==v;
document.querySelector('nav [data-view="'+k+'"]').setAttribute('aria-pressed',String(k===v))})}
document.querySelectorAll('nav [data-view]').forEach(function(b){b.addEventListener('click',function(){
keep(b.dataset.view);show(b.dataset.view)})});
var hash=location.hash.slice(1);show(views.indexOf(hash)>=0?hash:saved());
var stamp=document.getElementById('stamp'),at=Date.parse(stamp.dataset.at),age=stamp.querySelector('.age');
function tick(){var m=Math.floor((Date.now()-at)/60000);
age.textContent=m<1?'':m<60?', '+m+' min ago':m<2880?', '+Math.floor(m/60)+' h ago':', '+Math.floor(m/1440)+' days ago'}
if(!isNaN(at)){tick();setInterval(tick,30000)}
})();
"""

LINKABLE = re.compile(r"https://[^\s|()<>\\\"']+")  # https only, and nothing that could end the attribute
STAMP = re.compile(r'<p id="stamp"([^>]*)>(.*?)</p>', re.S)


def esc(text) -> str:
    return html.escape(" ".join(str(text).split()), quote=True)


def short_title(title: str) -> str:
    """A card's title, cut from the issue's own: the part before the first " — ", ": " or " (" that leaves at
    least SHORT_MIN characters, then at most SHORT_MAX, cut at a word with "…"."""
    flat = " ".join(str(title).split())
    cuts = sorted(index for sep in SEPARATORS for index in [flat.find(sep)] if index >= SHORT_MIN)
    if cuts:
        flat = flat[:cuts[0]]
    if len(flat) <= SHORT_MAX:
        return flat
    head = flat[:SHORT_MAX - 1]
    space = head.rfind(" ")
    return (head[:space] if space >= SHORT_MIN else head).rstrip(" ,;:—-") + "…"


def number_link(number: int, url: str, title: str = "") -> str:
    """#N, linked to the issue where its URL has the safe shape, with the whole title as its tooltip. The link opens
    a new tab, so the page stays where it is (issue #115). In MulmoTerminal's Files pane the Preview's frame has no
    allow-popups, so there a plain click is blocked, rather than the page being replaced by GitHub's refusal to be
    framed, and Cmd+click opens the new tab."""
    tip = f' title="{esc(title)}"' if title else ""
    if LINKABLE.fullmatch(url or ""):
        return f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer"{tip}>#{number}</a>'
    return f"<span{tip}>#{number}</span>"


def titled(entry: dict) -> str:
    """An issue as "short title #N", the number linked."""
    return f'{esc(short_title(entry["title"]))} {number_link(entry["number"], entry["url"], entry["title"])}'


def refs(entries) -> str:
    """Issues named by number, each linked with its title as tooltip, as "#474, #459"."""
    return ", ".join(number_link(number, url, title) for number, url, title in entries)


# ---- Needs you ------------------------------------------------------------------------------------------------------

def job_card(job: dict, now: datetime) -> str:
    number, data = job["number"], job["data"]
    head = f'<div class="row"><b>{esc(job["title"])}</b><span class="n">{number_link(number, job["url"])}' \
           f' · {esc(data["kind"] if data else "job")}</span></div>'
    held = named(job["holds_up"]) or "nothing"
    foot = f'<small>Holds up: {held} · waiting {esc(jobs.waited(job["created"], now))}</small>'
    if data is None:
        return f'<div class="card you">{head}<small>Malformed: {esc(job["malformed"])}. Fix it with the helper.' \
               f'</small>{foot}</div>'
    body = ""
    if data["kind"] == "decide":
        advised = data["recommend"]["key"]
        items = "".join(f'<li><b>{esc(o["key"])}</b> {esc(o["text"])}'
                        f'{" <b>(advised)</b>" if o["key"] == advised else ""}<small>Cost: {esc(o["cost"])}</small></li>'
                        for o in data["options"])
        body = f'<ul class="opts">{items}</ul><small>Advised {esc(advised)}: {esc(data["recommend"]["why"])}</small>'
    else:
        body = f'<small>{esc(data["summary"])}</small>'
    typed = " or ".join(f"<code>#{number} {esc(choice)}</code>" for choice in jobs.answers(data))
    return f'<div class="card you">{head}{body}<p class="small">Type {typed}</p>{foot}</div>'


def needs_you(found: list, now: datetime) -> list:
    lines = [f"<h2>Needs you · {len(found)}</h2>"]
    if len(found) > jobs.JOBS_WARNING:
        lines.append(f'<p class="small y">{len(found)} jobs are open, more than {jobs.JOBS_WARNING}: the coordinator'
                     f' may be passing on calls it could make.</p>')
    lines += [job_card(job, now) for job in found] or ['<p class="empty">Nothing waits on you.</p>']
    return lines


# ---- what each item waits for ---------------------------------------------------------------------------------------

def named(entries) -> str:
    """Issues as "short title #N", for what a job holds up and what an item waits after."""
    return ", ".join(f"{esc(short_title(title))} {number_link(n, url, title)}" for n, url, title in entries)


def answered(entry: dict, now: datetime) -> str:
    """"#361 answered A 12-21": each closed job that an item in Triage waited on, with its answer and when."""
    words = []
    for (number, url, title), (answer, at) in zip(entry["on"], entry.get("answers") or []):
        said = f" {esc(answer)}" if answer else ""
        words.append(f"{number_link(number, url, title)} answered{said}{f' {esc(jobs.clock(at, now))}' if at else ''}")
    return ", ".join(words)


def waits_text(entry: dict, now: datetime) -> tuple:
    """(what an item waits for, in words with links; whether it waits on the user)."""
    kind, on = entry["waits"], entry.get("on") or []
    if kind == "you":
        return f"you: {refs(on)}", True
    if kind == "issue":
        return f"after {named(on)}", False
    if kind == "queue":
        return f"{answered(entry, now)}, not queued", True
    if kind == "status":  # open work in a column it does not belong in
        return f"open, but in {esc(entry['status'])} on the board", entry["status"] == "Needs you"
    return ("a free slot" if kind == "slot" else "ready"), False


def running_text(entry: dict) -> tuple:
    """(the line under a running item; whether it waits on the user)."""
    if entry.get("waits_on"):
        return f"waits for you: {refs(entry['waits_on'])}", True
    data = entry.get("data")
    if data:
        return f"step {data['step']} of {data['of']}: {esc(data['now'])}", False
    return esc(entry.get("malformed") or "no progress written yet"), False


# ---- the views ------------------------------------------------------------------------------------------------------

def goals_in_order(parts: dict) -> list:
    """The goals that have anything to show, in the milestones' order, then the issues without one."""
    used = {entry.get("goal") for lane in ("running", "waiting", "done") for entry in parts[lane]}
    ordered = [goal for goal in parts.get("goals", []) if goal in used]
    ordered += sorted(goal for goal in used if goal and goal not in ordered)
    return ordered + ([None] if None in used else [])


def done_card(goal, entries: list) -> str:
    """A goal's work done in the period: a count, the first titles, the rest behind a click."""
    shown = " · ".join(titled(entry) for entry in entries[:DONE_SHOWN])
    rest = entries[DONE_SHOWN:]
    more = f'<details><summary>{len(rest)} more</summary><ul>' \
           + "".join(f"<li>{titled(entry)}</li>" for entry in rest) + "</ul></details>" if rest else ""
    return f'<div class="card">{esc(goal or NO_GOAL)} · {len(entries)}<small>{shown}</small>{more}</div>'


def lanes_view(parts: dict, now: datetime) -> list:
    done, running, waiting, slots = parts["done"], parts["running"], parts["waiting"], parts.get("slots")
    lines = ['<section id="view-lanes" class="lanes" aria-label="Three lanes">', "<div>",
             f"<h2>Done since yesterday · {len(done)}</h2>"]
    for goal in goals_in_order(dict(parts, running=[], waiting=[])):
        lines.append(done_card(goal, [entry for entry in done if entry.get("goal") == goal]))
    if not done:
        lines.append('<p class="empty">Nothing closed since yesterday.</p>')
    lines += ["</div>", "<div>", f"<h2>Running · {len(running)}{f' of {slots}' if slots else ''}</h2>"]
    for entry in running:
        text, yours = running_text(entry)
        lines.append(f'<div class="card{" you" if yours else ""}">{titled(entry)}<small>{text}</small></div>')
    if not running:
        lines.append('<p class="empty">Nothing running.</p>')
    lines += ["</div>", "<div>", f"<h2>Waiting, in order · {len(waiting)}</h2>"]
    for entry in waiting:
        text, yours = waits_text(entry, now)
        order = f'{entry["order"]} · ' if entry.get("order") else ""
        lines.append(f'<div class="card{" you" if yours else ""}">{order}{titled(entry)}<small>{text}</small></div>')
    if not waiting:
        lines.append('<p class="empty">Nothing queued.</p>')
    return lines + ["</div>", "</section>"]


def goal_card(goal, parts: dict, now: datetime) -> str:
    mine = {lane: [entry for entry in parts[lane] if entry.get("goal") == goal] for lane in ("running", "waiting",
                                                                                              "done")}
    rows = []
    if mine["running"]:
        cells = []
        for entry in mine["running"]:
            text, yours = running_text(entry)
            cells.append(f'{titled(entry)}{f" <span class=y>({text})</span>" if yours else ""}')
        rows.append(("Running", "r", " · ".join(cells)))
    waiting = mine["waiting"]
    if waiting:
        text, yours = waits_text(waiting[0], now)
        rows.append(("Next", "y" if yours else "", f"{titled(waiting[0])}, {text}"))
    if waiting[1:]:
        cells = []
        for entry in waiting[1:]:
            text, yours = waits_text(entry, now)
            cells.append(f'{titled(entry)}{" <span class=y>(" + text + ")</span>" if yours else ""}')
        rows.append(("Waiting", "", " · ".join(cells)))
    if mine["done"]:
        listed = "".join(f"<li>{titled(entry)}</li>" for entry in mine["done"])
        rows.append(("Done", "d", f'<details><summary>{len(mine["done"])} since yesterday</summary><ul>{listed}'
                                  f'</ul></details>'))
    cells = "".join(f'<span>{label}</span><span{f" class={css}" if css else ""}>{value}</span>'
                    for label, css, value in rows)
    return f'<div class="card"><div class="row"><b>{esc(goal or NO_GOAL)}</b></div><div class="g">{cells}</div></div>'


def goals_view(parts: dict, now: datetime) -> list:
    goals = goals_in_order(parts)
    lines = ['<section id="view-goals" aria-label="By goal" hidden>', "<h2>Goals</h2>"]
    lines += [goal_card(goal, parts, now) for goal in goals] or ['<p class="empty">Nothing running, waiting or done.</p>']
    return lines + ["</section>"]


def closed_lines(parts: dict, events: list, since: datetime, now: datetime, blocks: list) -> list:
    ideas = parts["ideas"]
    lines = [f"<details><summary>Ideas, not started · {len(ideas)}</summary><ul>"
             + "".join(f"<li>{titled(entry)}</li>" for entry in ideas) + "</ul></details>"]
    recent = sorted((e for e in events if e[0] >= since), key=lambda e: e[0], reverse=True)
    lines.append(f"<details><summary>Log since yesterday · {len(recent)}</summary><ul>"
                 + "".join(f"<li>{esc(jobs.clock(at, now))} {number_link(number, url)} {esc(text)}</li>"
                           for at, number, url, text in recent) + "</ul></details>")
    if blocks:
        lines.append("<details><summary>From the project, not from the board</summary><pre>"
                     + html.escape("\n".join(blocks)) + "</pre></details>")
    return lines


def render(now: datetime, parts: dict, events: list, since: datetime, blocks: list, title: str) -> str:
    """The page. `parts`: board.html_parts's dict; `events`: (time, number, url, text) of the marked comments;
    `since`: the start of the period Done and the log cover; `blocks`: the project's page_blocks lines."""
    buttons = "".join(f'<button type="button" data-view="{key}" aria-pressed="{str(index == 0).lower()}">{label}'
                      f'</button>' for index, (key, label) in enumerate(VIEWS))
    body = [f'<header><p id="stamp" data-at="{now.isoformat()}">Updated {jobs.clock(now)}<span class="age"></span>'
            f'</p><nav aria-label="View">{buttons}</nav></header>',
            *needs_you(parts["jobs"], now), *lanes_view(parts, now), *goals_view(parts, now),
            *closed_lines(parts, events, since, now, blocks)]
    views = "[" + ",".join(f"'{key}'" for key, _ in VIEWS) + "]"
    return ("<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            f"<title>{esc(title)}</title><style>{STYLE}</style></head><body>\n"
            + "\n".join(body) + f"\n<script>{SCRIPT % views}</script>\n</body></html>\n")


def mark_stale(page: str, now: datetime, reason: str) -> str:
    """A page whose redraw failed: its stamp says since when it is out of date, and why; its age keeps counting
    from the last good draw."""
    found = STAMP.search(page)
    if not found:
        return page
    time = re.search(r"(?:Updated|Out of date since) (\d\d:\d\d)", found.group(2))
    attributes = found.group(1).replace(' class="stale"', "")
    stamp = f'<p id="stamp" class="stale"{attributes}>Out of date since {time.group(1) if time else "?"}:' \
            f' {esc(reason)} at {jobs.clock(now)}<span class="age"></span></p>'
    return page[:found.start()] + stamp + page[found.end():]
