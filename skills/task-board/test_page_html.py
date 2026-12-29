"""Tests for page_html.py, the attention page as HTML (plan 0059). Run: python3 -m unittest discover -s skills/task-board"""
from __future__ import annotations

import re
import unittest

import jobs
import page_html

NOW = jobs.utc("2026-11-02T03:00:00Z")
SINCE = jobs.utc("2026-11-01T00:00:00Z")
URL = "https://github.com/o/r/issues/{}"


def entry(number, title=None, goal=None, **more):
    return dict(number=number, title=title or f"issue {number}", url=URL.format(number), goal=goal, **more)


def parts(**given):
    found = {"jobs": [], "running": [], "waiting": [], "done": [], "ideas": [], "slots": None, "goals": []}
    found.update(given)
    return found


def decide_job(number=9, created="2026-11-01T00:00:00Z"):
    data = {"kind": "decide", "options": [{"key": "A", "text": "fix first", "cost": "half a day"},
                                          {"key": "B", "text": "predict now", "cost": "9 games"}],
            "recommend": {"key": "A", "why": "gaps are what logs are for"}}
    return {"number": number, "title": "fix two rules first?", "url": URL.format(number), "created": jobs.utc(created),
            "holds_up": [(3, URL.format(3), "Predict season 58: the decks")], "data": data, "malformed": None}


def render(found, events=(), blocks=()):
    return page_html.render(NOW, found, list(events), SINCE, list(blocks), "o/r board")


class ShortTitles(unittest.TestCase):
    def test_the_part_before_a_separator_when_it_is_long_enough(self):
        cases = {"The attention page as HTML: three lanes (done, running, waiting) by default": "The attention page as HTML",
                 "Fix: the hook": "Fix: the hook",  # the part before ": " would be under 12 characters
                 "Deck finder — redesign the page": "Deck finder — redesign the page",
                 "A preview simulator (new cards)": "A preview simulator",
                 "short": "short"}
        for title, short in cases.items():
            with self.subTest(title=title):
                self.assertEqual(page_html.short_title(title), short)

    def test_a_long_title_is_cut_at_a_word_with_an_ellipsis(self):
        short = page_html.short_title("Port the engine and the AI's search to Rust and keep both in step forever")
        self.assertEqual(short, "Port the engine and the AI's search to Rust…")
        self.assertLessEqual(len(short), page_html.SHORT_MAX)
        self.assertEqual(len(page_html.short_title("x" * 80)), page_html.SHORT_MAX)


class Rendering(unittest.TestCase):
    def test_three_lanes_show_by_default_and_by_goal_is_hidden_until_chosen(self):
        page = render(parts(running=[entry(8, goal="Speed", data=None, malformed=None, waits_on=[])]))
        self.assertIn('<section id="view-lanes" class="lanes"', page)
        self.assertIn('<section id="view-goals" aria-label="By goal" hidden>', page)
        self.assertIn('data-view="lanes" aria-pressed="true"', page)
        self.assertIn("<b>Speed</b>", page)

    def test_a_job_card_has_its_question_options_what_to_type_and_what_it_holds_up(self):
        page = render(parts(jobs=[decide_job()]))
        self.assertIn("<b>fix two rules first?</b>", page)
        self.assertIn("<b>A</b> fix first <b>(advised)</b>", page)
        self.assertIn("Type <code>#9 A</code> or <code>#9 B</code>", page)
        self.assertIn(f'Holds up: Predict season 58 <a href="{URL.format(3)}"', page)
        self.assertIn("waiting 27 h", page)

    def test_more_than_seven_jobs_warns(self):
        many = [decide_job(n) for n in range(1, 9)]
        self.assertIn("8 jobs are open, more than 7", render(parts(jobs=many)))
        self.assertNotIn("jobs are open", render(parts(jobs=many[:7])))

    def test_a_malformed_job_says_so(self):
        broken = dict(decide_job(), data=None, malformed="the block is not JSON")
        self.assertIn("Malformed: the block is not JSON", render(parts(jobs=[broken])))

    def test_what_each_waiting_item_waits_for(self):
        when = jobs.utc("2026-10-20T00:00:00Z")
        waiting = [entry(1, order=1, waits="slot"), entry(2, order=2, waits="ready"),
                   entry(3, waits="you", on=[(9, URL.format(9), "a job")]),
                   entry(4, waits="issue", on=[(1, URL.format(1), "issue 1")]),
                   entry(5, waits="queue", on=[(6, URL.format(6), "the job")], answers=[("A", when)])]
        page = render(parts(waiting=waiting, slots=2))
        text = re.sub(r"<[^>]+>", "", page)
        self.assertIn("1 · issue 1 #1a free slot", text)
        self.assertIn("2 · issue 2 #2ready", text)
        self.assertIn("issue 3 #3you: #9", text)
        self.assertIn("issue 4 #4after issue 1 #1", text)
        self.assertIn("#6 answered A 10-20", text)
        self.assertEqual(page.count('<div class="card you">'), 2, "you, and answered-not-queued, are marked")

    def test_running_shows_slots_progress_and_a_wait_for_you(self):
        progress = {"kind": "work", "goal": "g", "step": 2, "of": 4, "now": "fixing", "next": "x"}
        running = [entry(7, data=progress, malformed=None, waits_on=[]),
                   entry(8, data=None, malformed=None, waits_on=[(9, URL.format(9), "a job")])]
        page = render(parts(running=running, slots=4))
        self.assertIn("Running · 2 of 4", page)
        self.assertIn("step 2 of 4: fixing", page)
        self.assertIn("waits for you:", page)
        self.assertIn("Running · 2</h2>", render(parts(running=running)))

    def test_done_is_grouped_by_goal_in_the_milestones_order_with_no_goal_last(self):
        done = [entry(n, goal=goal) for n, goal in ((1, None), (2, "Later"), (3, "First"), (4, "First"), (5, "First"),
                                                    (6, "First"))]
        page = render(parts(done=done, goals=["First", "Later"]))
        text = re.sub(r"<[^>]+>", "", page)
        self.assertLess(text.index("First · 4"), text.index("Later · 1"))
        self.assertLess(text.index("Later · 1"), text.index("No goal · 1"))
        self.assertIn("1 more", text, "past three titles, the rest open on a click")

    def test_ideas_the_log_and_the_projects_blocks_are_closed_lines(self):
        events = [(jobs.utc("2026-11-01T05:00:00Z"), 3, URL.format(3), "done: merged"),
                  (jobs.utc("2026-10-31T05:00:00Z"), 4, URL.format(4), "done: too old")]
        page = render(parts(ideas=[entry(2)]), events, ["Report (7 h old)"])
        self.assertIn("<summary>Ideas, not started · 1</summary>", page)
        self.assertIn("<summary>Log since yesterday · 1</summary>", page)
        self.assertNotIn("too old", page)
        self.assertIn("<summary>From the project, not from the board</summary><pre>Report (7 h old)</pre>", page)
        self.assertNotIn("From the project", render(parts()))

    def test_text_from_github_is_escaped_and_only_a_safe_url_is_linked(self):
        page = render(parts(ideas=[dict(entry(2, title='<script>alert(1)</script> "x"'),
                                        url="javascript:alert(1)")]))
        self.assertNotIn("<script>alert", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertNotIn('href="javascript', page)
        self.assertEqual(page.count("<script>"), 1, "the page's own script only")

    def test_only_an_https_url_is_linked(self):
        page = render(parts(ideas=[dict(entry(2), url="http://example.org/2"), entry(3)]))
        self.assertNotIn('href="http://', page)
        self.assertIn(f'href="{URL.format(3)}"', page)

    def test_every_link_opens_a_new_tab(self):
        page = render(parts(jobs=[decide_job()], ideas=[entry(2)],
                            waiting=[entry(4, waits="issue", on=[(1, URL.format(1), "issue 1")])]))
        links = re.findall(r"<a [^>]*>", page)
        self.assertGreater(len(links), 3)
        for found in links:
            with self.subTest(link=found):
                self.assertIn('target="_blank" rel="noopener noreferrer"', found)

    def test_open_work_in_another_column_says_where_it_is(self):
        page = render(parts(waiting=[entry(1, waits="status", status="Needs you"),
                                     entry(2, waits="status", status="Done")]))
        text = re.sub(r"<[^>]+>", "", page)
        self.assertIn("open, but in Needs you on the board", text)
        self.assertIn("open, but in Done on the board", text)
        self.assertEqual(page.count('<div class="card you">'), 1, "the one in Needs you is yours")

    def test_empty_lanes_say_so(self):
        page = render(parts())
        for said in ("Nothing waits on you.", "Nothing closed since yesterday.", "Nothing running.", "Nothing queued."):
            self.assertIn(said, page)


class OutOfDate(unittest.TestCase):
    def test_the_stamp_says_since_when_and_why_and_keeps_its_time(self):
        page = render(parts())
        stale = page_html.mark_stale(page, jobs.utc("2026-11-02T04:00:00Z"), "the board could not be read")
        stamp = re.search(r'<p id="stamp"[^>]*>.*?</p>', stale).group(0)
        self.assertIn('class="stale"', stamp)
        self.assertIn(f'data-at="{NOW.isoformat()}"', stamp)
        self.assertIn(f"Out of date since {jobs.clock(NOW)}: the board could not be read", stamp)
        again = page_html.mark_stale(stale, jobs.utc("2026-11-02T05:00:00Z"), "again")
        self.assertIn(f"Out of date since {jobs.clock(NOW)}: again", again)
        self.assertEqual(again.count('class="stale"'), 1)


if __name__ == "__main__":
    unittest.main()
