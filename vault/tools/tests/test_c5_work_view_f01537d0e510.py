"""v1.102 C5 f01537d0e510 — first delivery: direction, coverage, history (AC1-AC3).

Dev-spec f01537d0e510 (metis-g148, locked; builder vela-v85). One class per
acceptance criterion of the FIRST delivery; filters, failure retention and the
refresh hook are the second delivery and are not tested here.

Every test runs in a STREAMS-MODE SURROGATE STUDIO (the fixture rules: GIT_*
scrubbed, cwd pinned, vault/tools on the path, a v2 cutover marker over
planted evidence — the shape test_customer_event_bus and the first slice's
suite use), never the real bus. Judgments, decisions, row changes and events
are written through their real doors (tropo-judgement.py, tropo-list.py,
tropo-emit-event.py), so the page is read against what the product writes.

The three tests the paired controls target are named exactly as the spec's
control commands name them:
    Direction.test_live_member_status       (control: cached-member-status)
    Coverage.test_member_without_position   (control: omit-unpositioned-member)
    History.test_addressed_message_excluded (control: addressed-is-about)

Run under both runners and read the count: 0 tests is empty, never OK.
    cd vault/tools && python3 -m unittest tests.test_c5_work_view_f01537d0e510 -v
    cd vault/tools && python3 -m pytest -q tests/test_c5_work_view_f01537d0e510.py
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import list_rows, work_view  # noqa: E402

try:
    from .test_customer_event_bus import _clean_env, emit, make_studio, plant_v2_marker
except ImportError:
    from test_customer_event_bus import _clean_env, emit, make_studio, plant_v2_marker

#: The tools this fixture's gestures and renders call, beyond the bus fixture's own.
C5_TOOLS = ("tropo-judgement.py", "tropo-list.py", "tropo-emit-event.py",
            "tropo-render-roadmap.py", "tropo-lineage.py", "tropo-sync.py")

INBOX = "1b0c0001"
ENTITY = "e0e00001"
PLAN = "9a0a0001"
TASK = "7a5c0001"
DEP = "dee90001"
CLOSED_MEMBER = "7a5c0002"
LIST = "11570001"

PLAN_BODY = """# Fixture release plan

## Thesis

One thesis sentence for the fixture.

## Streams

- stream one: direction lands first
- stream two: coverage and history join it
"""


def _front(uid: str, **fields) -> str:
    lines = [f"uid: '{uid}'"]
    for key, value in fields.items():
        if isinstance(value, list):
            lines.append(f"{key}:")
            lines.extend(f'  - "{item}"' for item in value)
        else:
            lines.append(f"{key}: {value}")
    return "---\n" + "\n".join(lines) + "\n---\n\nFixture record.\n"


class C5Studio:
    """A streams-mode surrogate with a three-member release plan and two active agents.

        PLAN (release-plan, dev_spec_uids in order: TASK, DEP, CLOSED_MEMBER)
        TASK   — covered by alice's open row r1
        DEP    — nobody's row points at it (the no-working-position member)
        CLOSED_MEMBER — status closed, but alice's open row r2 still points at it
    """

    def __init__(self, base: Path, name: str = "studio"):
        self.root = make_studio(base, name)
        for tool in C5_TOOLS:
            shutil.copy2(TOOLS / tool, self.root / "vault" / "tools" / tool)
        plant_v2_marker(self.root)
        files = self.root / "vault" / "files"
        self.write(ENTITY, type="entity", subtype="vault-entity", state="active",
                   inbox_project=f"'{INBOX}'")
        self.write(INBOX, type="project", title="Inbox", status="active", state="active")
        self.write(PLAN, type="release-plan", title="Fixture release plan",
                   status="locked", state="active", release_version="'1.102.0'",
                   dev_spec_uids=[TASK, DEP, CLOSED_MEMBER], created="'2026-09-28'")
        (files / f"{PLAN}.md").write_text(
            (files / f"{PLAN}.md").read_text(encoding="utf-8") + PLAN_BODY, encoding="utf-8")
        self.write(TASK, type="task", title="Direction fixture task", status="drafting",
                   state="active", owner="alice", member_of=[PLAN], created="'2026-09-28'")
        self.write(DEP, type="task", title="Uncovered fixture member", status="active",
                   state="active", owner="bob", member_of=[PLAN], created="'2026-09-28'")
        self.write(CLOSED_MEMBER, type="task", title="Closed with open follow-up",
                   status="closed", state="active", owner="alice", member_of=[PLAN],
                   created="'2026-09-28'")
        for slug in ("alice", "bob"):                     # two live agents by lineage
            lineage = self.root / "agents" / slug / "lineage.jsonl"
            lineage.parent.mkdir(parents=True, exist_ok=True)
            lineage.write_text(json.dumps({"t": "born", "gen": "G1",
                                           "at": "2026-09-28T00:00:00Z", "by": "fixture"}) + "\n",
                               encoding="utf-8")
        assert files.is_dir()

    # -- records ------------------------------------------------------------------
    def write(self, uid: str, **fields) -> Path:
        path = self.root / "vault" / "files" / f"{uid}.md"
        path.write_text(_front(uid, **fields), encoding="utf-8")
        return path

    def edit(self, uid: str, key: str, value: str) -> None:
        """Change one top-level scalar in a record's front matter, in place."""
        path = self.root / "vault" / "files" / f"{uid}.md"
        text = path.read_text(encoding="utf-8")
        head, sep, body = text[4:].partition("\n---\n")
        lines = head.splitlines()
        for i, line in enumerate(lines):
            if line.startswith(f"{key}:"):
                lines[i] = f"{key}: {value}"
                break
        else:
            lines.append(f"{key}: {value}")
        path.write_text("---\n" + "\n".join(lines) + "\n---\n" + body, encoding="utf-8")

    def working_list(self, uid: str = LIST, owner: str | None = "alice") -> Path:
        owner_line = f"owner: {owner}\n" if owner else ""
        (self.root / "vault" / "files" / f"{uid}.md").write_text(
            f"---\nuid: '{uid}'\ntype: list\ntitle: working to-do\n{owner_line}"
            f"list_kind: working\nlist_order: item_rank\ndata_path: vault/lists/{uid}.jsonl\n"
            f"state: active\n---\n\n## Purpose\nFixture working list.\n", encoding="utf-8")
        data = self.root / "vault" / "lists" / f"{uid}.jsonl"
        data.parent.mkdir(parents=True, exist_ok=True)
        data.write_text("", encoding="utf-8")
        return data

    def build_index(self) -> None:
        """A real full index, as a clone that ran `tropo-rebuild-index.py --apply` has."""
        for tool in ("tropo-generate-relations-header.py", "tropo-navblock-strip.py",
                     "tropo-generate-mint-registry.py", "tropo-rebuild-index.py"):
            shutil.copy2(TOOLS / tool, self.root / "vault" / "tools" / tool)
        templates = self.root / "vault" / "capsules" / "templates"
        templates.mkdir(parents=True, exist_ok=True)
        for name in ("task", "list"):
            shutil.copy2(TOOLS.parent / "capsules" / f"tropo-{name}.capsule.md",
                         self.root / "vault" / "capsules")
            shutil.copy2(TOOLS.parent / "capsules" / "templates" / f"{name}.template.md", templates)
        done = subprocess.run([sys.executable, "-B",
                               str(self.root / "vault" / "tools" / "tropo-rebuild-index.py"),
                               "--vault-path", str(self.root), "--apply", "--skip-rehydrate"],
                              cwd=self.root, capture_output=True, text=True,
                              env=_clean_env(), timeout=300)
        assert done.returncode == 0, done.stdout + done.stderr
        assert (self.root / "vault" / "00-index.sqlite").is_file(), "the surrogate index did not build"

    # -- the real doors -----------------------------------------------------------
    def tl(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-B",
                               str(self.root / "vault" / "tools" / "tropo-list.py"), *args],
                              cwd=self.root, capture_output=True, text=True,
                              env=_clean_env(), timeout=300)

    def judgement(self, gesture: str, work: str, *, as_agent: str = "alice") -> dict:
        args = [sys.executable, "-B", str(self.root / "vault" / "tools" / "tropo-judgement.py"),
                gesture, "--as", as_agent, "--work", work]
        args += (["--by", "mike", "--words", f"Ruled on {work}."] if gesture == "ruling"
                 else ["--call", f"call on {work}", "--reason", "fixture reason"])
        done = subprocess.run(args, cwd=self.root, capture_output=True, text=True,
                              env=_clean_env(), timeout=120)
        if done.returncode != 0:
            raise AssertionError(f"tropo-judgement {gesture} failed:\n{done.stdout}\n{done.stderr}")
        return json.loads(done.stdout.strip().splitlines()[-1])

    def emit(self, *args, **kwargs) -> subprocess.CompletedProcess:
        return emit(self.root, *args, **kwargs)

    # -- the page and the bus -----------------------------------------------------
    def render(self, *extra, as_agent: str = "alice") -> str:
        args = [sys.executable, "-B",
                str(self.root / "vault" / "tools" / "tropo-render-roadmap.py"),
                "--studio-root", str(self.root), "--definition", "work-view",
                "--as", as_agent, *extra]
        done = subprocess.run(args, cwd=self.root, capture_output=True, text=True,
                              env=_clean_env(), timeout=300)
        if done.returncode != 0:
            raise AssertionError(f"render failed:\n{done.stdout}\n{done.stderr}")
        page = self.root / "boards" / "local" / "work.html"
        return page.read_text(encoding="utf-8")

    def stream_events(self) -> list[dict]:
        """Every event on the surrogate's streams, oldest first by (time, uid)."""
        out = []
        streams = self.root / "vault" / "events" / "streams"
        for path in sorted(streams.glob("*.jsonl")) if streams.is_dir() else []:
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    out.append(json.loads(line))
        return sorted(out, key=lambda e: (str(e.get("time") or ""), str(e.get("event_uid") or "")))

    def rewrite_times(self, mapping: dict) -> None:
        """Fixture shaping: set stream events' `time` by event uid (never re-sent)."""
        streams = self.root / "vault" / "events" / "streams"
        for path in streams.glob("*.jsonl"):
            lines = []
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    event = json.loads(line)
                    if event.get("event_uid") in mapping:
                        event["time"] = mapping[event["event_uid"]]
                        line = json.dumps(event)
                lines.append(line)
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")


class _C5(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="c5-work-view-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.studio = C5Studio(self.tmp)
        self.root = self.studio.root


# ---------------------------------------------------------------------------
# AC1 — direction: the selected release, its authored sections, live member
# status, and the explicit no-release-selected states.
# ---------------------------------------------------------------------------

class Direction(_C5):
    def test_unreadable_context_is_not_labelled_unauthored(self):
        from unittest.mock import patch
        selection = work_view.selected_release(self.root, PLAN, lambda uids: set(uids))
        with patch.object(work_view, 'direction_facts', return_value={'unreadable': True}):
            body = work_view.render_direction({}, self.root, self.root / 'boards/local', selection, None)
        self.assertIn('Authored overview unavailable', body)
        self.assertIn('<summary>Thesis · unavailable</summary>', body)
        self.assertIn('<summary>Streams · unavailable</summary>', body)
        self.assertNotIn('not authored', body)
        self.assertNotIn('carries no', body)

    def test_long_context_is_closed_and_authored_intent_is_visible_without_script(self):
        from html.parser import HTMLParser
        overview = 'Ship the shared work view from the same records agents read.'
        history = ('HISTORICAL-COORDINATION: old release discussion and checkpoint.\n' * 800)
        danger = '<script>alert("SOURCE-MARKUP")</script><img src=x onerror=alert(1)>'
        path = self.root / 'vault/files' / (PLAN + '.md')
        path.write_text(_front(PLAN, type='release-plan', title='Fixture release plan', status='locked',
                              state='active', dev_spec_uids=[TASK, DEP, CLOSED_MEMBER])
                        + '\n## Intent\n\n' + overview + '\n\n## Thesis\n\n' + history + danger
                        + '\n\n## Streams\n\nCurrent authored stream. ' + danger)
        page = self.studio.render('--release-plan', PLAN)
        direction = page[:page.index('</section>')]
        class DefaultText(HTMLParser):
            def __init__(self):
                super().__init__(); self.stack = []; self.visible = []; self.details = []; self.tags = []
            def handle_starttag(self, tag, attributes):
                attrs = dict(attributes); self.tags.append(tag)
                if tag == 'details': self.details.append(attrs)
                if tag not in ('meta', 'link', 'br', 'input', 'img', 'hr'):
                    self.stack.append((tag, attrs))
            def handle_endtag(self, tag):
                for i in range(len(self.stack) - 1, -1, -1):
                    if self.stack[i][0] == tag:
                        del self.stack[i:]; break
            def handle_data(self, data):
                if any(tag in ('script', 'style') for tag, _ in self.stack): return
                for i, (tag, attrs) in enumerate(self.stack):
                    if tag == 'details' and 'open' not in attrs and not any(t == 'summary' for t, _ in self.stack[i+1:]): return
                self.visible.append(data)
        parsed = DefaultText(); parsed.feed(direction)
        visible = ''.join(parsed.visible)
        self.assertIn(overview, visible, 'the authored Intent must be visible by default')
        self.assertNotIn('HISTORICAL-COORDINATION', visible, 'historical context must not dominate the default direction')
        self.assertEqual(len(parsed.details), 2)
        self.assertTrue(all('open' not in attrs for attrs in parsed.details))
        self.assertLess(len(visible), 2000)
        self.assertEqual(direction.count('HISTORICAL-COORDINATION'), 800, 'all authored history must remain available in native disclosures')
        self.assertIn('Current authored stream.', direction)
        self.assertIn('&lt;script&gt;alert', direction)
        self.assertNotIn('script', parsed.tags)
        self.assertNotIn('img', parsed.tags)
        self.assertIn('<summary>Thesis · full authored context</summary>', direction)
        self.assertIn('<summary>Streams · full authored context</summary>', direction)

    def test_authored_description_is_the_overview_and_absence_is_explicit(self):
        self.studio.edit(PLAN, 'description', '"A short <b>authored</b> description."')
        page = self.studio.render('--release-plan', PLAN)
        self.assertIn("<p class='direction-lede'>A short &lt;b&gt;authored&lt;/b&gt; description.</p>", page)
        self.studio.edit(PLAN, 'description', '""')
        page = self.studio.render('--release-plan', PLAN)
        self.assertIn('No authored description or Intent is available', page)

    def test_long_description_has_a_bounded_excerpt_and_full_native_context(self):
        description = 'Authored description words. ' * 100
        self.studio.edit(PLAN, 'description', json.dumps(description))
        page = self.studio.render('--release-plan', PLAN)
        excerpt = re.search(r"<p class='direction-lede'>(.*?)</p>", page, re.S).group(1)
        self.assertLessEqual(len(excerpt), 480)
        self.assertTrue(description.startswith(excerpt))
        self.assertIn('Description · opening excerpt', page)
        self.assertIn('<summary>Full authored description</summary>', page)
        self.assertIn(description.strip(), page)


    def setUp(self):
        super().setUp()
        self.studio.working_list()
        self.studio.build_index()

    def test_selected_release_names_plan_links_members_and_shows_authored_sections(self):
        page = self.studio.render("--release-plan", PLAN)
        self.assertIn("Fixture release plan", page)
        self.assertIn(PLAN, page)
        self.assertIn("One thesis sentence for the fixture.", page)
        self.assertIn("stream one: direction lands first", page)
        # each visible member is linked to its source, studio-relative
        self.assertIn(f"../../vault/files/{TASK}.md", page)
        self.assertIn(f"../../vault/files/{DEP}.md", page)
        self.assertIn(f"../../vault/files/{CLOSED_MEMBER}.md", page)
        # members render in the plan's declared order with their live status
        self.assertLess(page.index(TASK), page.index(DEP),
                        "declared member order was not kept")
        self.assertLess(page.index(DEP), page.index(CLOSED_MEMBER),
                        "declared member order was not kept")
        self.assertIn("drafting", page)     # TASK's live status, from source front matter
        closed_row = re.search(r"<tr[^>]*data-member='" + CLOSED_MEMBER + r"'[^>]*>(.*?)</tr>", page, re.S).group(1)
        self.assertIn('<td>closed</td>', closed_row)

    def test_live_member_status(self):
        """The control target (cached-member-status): a status changed in the SOURCE
        after the index was built appears on the page; a cached status and a live
        status otherwise look identical, so only the changed fact can tell them apart."""
        self.assertIn("drafting", self.studio.render("--release-plan", PLAN))
        self.studio.edit(TASK, "status", "in-review-fresh")     # NO index rebuild
        page = self.studio.render("--release-plan", PLAN)
        self.assertIn("in-review-fresh", page,
                      "the member's status was not read live from its source front matter")
        self.assertNotIn("drafting", page,
                         "a stale status (an index row, not the source) reached the page")

    def test_without_a_flag_no_plan_is_selected_by_guessing(self):
        page = self.studio.render()          # the fixture holds exactly one release-plan
        self.assertIn("No release selected", page)
        self.assertNotIn("Fixture release plan", page,
                         "a plan was selected by guessing: nothing asked for one")

    def test_missing_unreadable_and_invisible_plans_are_explicit_no_release_states(self):
        page = self.studio.render("--release-plan", "ffffffff0000")
        self.assertIn("No release selected:", page)
        self.assertIn("no governed entry", page)
        self.assertNotIn("Selected release:", page)
        (self.root / "vault" / "files" / "9a0a0002.md").write_text(
            "---\nuid: [torn\n---\n", encoding="utf-8")
        page = self.studio.render("--release-plan", "9a0a0002")
        self.assertIn("No release selected:", page)
        self.assertNotIn("Selected release:", page)
        # invisible to this viewer: the same explicit state, never an empty release
        selection = work_view.selected_release(self.root, PLAN, lambda uids: set())
        self.assertEqual(selection["state"], "invisible")
        body = work_view.render_direction({}, self.root, self.root / "boards" / "local",
                                          selection, None)
        self.assertIn("not visible to this viewer", body)
        self.assertNotIn("Fixture release plan", body)

    def test_the_next_view_stays_usable_without_a_selected_plan(self):
        self.studio.tl("add", LIST, "--as", "alice", "--record", TASK, "--text", "N1")
        page = self.studio.render()
        self.assertIn("No release selected", page)
        self.assertIn("N1", page, "the all-active-agents next view stopped rendering")

    def test_an_unresolvable_viewer_withholds_release_facts(self):
        selection = work_view.selected_release(self.root, PLAN, lambda uids: None)
        self.assertEqual(selection["state"], "unresolved")
        body = work_view.render_direction({}, self.root, self.root / "boards" / "local",
                                          selection, None)
        self.assertIn("withheld", body)
        self.assertNotIn("Fixture release plan", body)
        self.assertNotIn("One thesis sentence", body)

    def test_a_plan_without_authored_sections_says_so(self):
        self.studio.write("9a0a0003", type="release-plan", title="Bare plan",
                          status="locked", state="active", dev_spec_uids=[TASK])
        self.studio.build_index()          # a record the projection has not indexed is invisible
        page = self.studio.render("--release-plan", "9a0a0003")
        self.assertIn("carries no thesis section", page)
        self.assertIn("carries no streams section", page)

    def test_missing_and_unreadable_members_stay_distinct(self):
        (self.root / "vault" / "files" / f"{PLAN}.md").write_text(
            _front(PLAN, type="release-plan", title="Fixture release plan", status="locked",
                   state="active", dev_spec_uids=[TASK, "9999abcd", DEP]) + PLAN_BODY,
            encoding="utf-8")
        path = self.root / "vault" / "files" / f"{DEP}.md"
        path.write_text("---\nuid: [torn\n---\n", encoding="utf-8")
        page = self.studio.render("--release-plan", PLAN)
        # an indexed member whose file no longer parses reads unreadable, loudly
        self.assertIn("record unreadable", page)
        # a member the projection has never indexed is not shown at all: through
        # the CLI boundary, an unindexed uid is indistinguishable from an
        # invisible one, and the page never claims it resolved
        self.assertNotIn("9999abcd", page)
        facts = work_view.member_facts(self.root, [TASK, "9999abcd", DEP])
        self.assertEqual((facts[TASK]["_read"], facts["9999abcd"]["_read"],
                          facts[DEP]["_read"]), ("ok", "missing", "unreadable"))


# ---------------------------------------------------------------------------
# AC2 — coverage: the ONE position reader, explicit no-working-position rows,
# closed records with legitimate open follow-ups, and lists that cannot speak.
# ---------------------------------------------------------------------------

class Coverage(_C5):

    def setUp(self):
        super().setUp()
        self.studio.working_list()
        done = self.studio.tl("add", LIST, "--as", "alice", "--record", TASK, "--text", "cover task")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        done = self.studio.tl("add", LIST, "--as", "alice", "--record", CLOSED_MEMBER,
                              "--text", "verify the closed member")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.studio.build_index()

    def test_member_without_position(self):
        """The control target (omit-unpositioned-member): DEP has no open row on any
        active agent's list, and must appear as an explicit no-working-position row —
        never as unowned or incomplete, and never vanished."""
        page = self.studio.render("--release-plan", PLAN)
        self.assertIn("no working position", page)
        self.assertIn(DEP, page)
        self.assertNotIn("unowned", page)
        self.assertNotIn("incomplete", page)
        self.assertEqual(page.count("no working position"), 1,
                         "exactly the uncovered member carries the no-position row")

    def test_covered_members_show_their_rows_and_a_closed_record_keeps_its_follow_up(self):
        page = self.studio.render("--release-plan", PLAN)
        self.assertIn("r1", page)
        self.assertIn("record closed; row still open", page)
        self.assertIn("alice", page)
        # the closed member's coverage row shows its open follow-up, never the
        # no-working-position label: a closed record may retain a legitimate
        # unfinished follow-up (AC2's paired case)
        block_at = page.index("Release coverage")
        block = page[block_at:page.index("</table>", block_at)]
        rows = re.split(r'<tr(?:\s[^>]*)?>', block)[1:]
        closed_row = next(r for r in rows if CLOSED_MEMBER in r)
        self.assertIn("r2", closed_row)
        self.assertIn("record closed; row still open", closed_row)
        self.assertNotIn("no working position", closed_row)
        task_row = next(r for r in rows if TASK in r)
        self.assertIn("r1", task_row)

    def test_an_unreadable_visible_list_does_not_establish_that_no_position_exists(self):
        (self.root / "vault" / "lists" / f"{LIST}.jsonl").write_text("{torn\n", encoding="utf-8")
        page = self.studio.render("--release-plan", PLAN)
        self.assertIn("could not be confirmed", page)
        self.assertIn("does not establish that no position exists", page)

    def test_a_hidden_list_does_not_establish_absence_and_never_leaks(self):
        positions = {agent: list_rows.open_position(self.root, agent)
                     for agent in ("alice", "bob")}
        facts = work_view.coverage_facts(self.root, positions, [TASK, DEP, CLOSED_MEMBER],
                                         lambda uids: {uid for uid in uids} - {LIST})
        self.assertTrue(facts["unverified"], "a hidden list must not confirm coverage")
        by_member = {row["member"]: row for row in facts["rows"]}
        self.assertEqual(by_member[TASK]["state"], work_view.NO_POSITION)
        self.assertNotIn("r1", json.dumps(facts), "a hidden list's rows leaked into coverage")

    def test_an_invisible_member_appears_nowhere_in_coverage(self):
        positions = {agent: list_rows.open_position(self.root, agent)
                     for agent in ("alice", "bob")}
        facts = work_view.coverage_facts(self.root, positions, [TASK, DEP, CLOSED_MEMBER],
                                         lambda uids: {TASK, DEP, CLOSED_MEMBER, LIST} - {DEP})
        self.assertEqual([row["member"] for row in facts["rows"]],
                         [TASK, CLOSED_MEMBER], "an invisible member was counted or named")

    def test_coverage_comes_from_the_one_position_reader(self):
        """What's next and release coverage must agree because they share
        list_rows.open_position — the page shows the same rows in both places."""
        page = self.studio.render("--release-plan", PLAN)
        self.assertIn("cover task", page)            # the What's next table
        self.assertIn("Release coverage", page)      # the coverage block
        self.assertIn("verify the closed member", page)

    def test_row_decision_visible(self):
        """AC2: the shared provenance reader's folded decision (f0151830c105) is
        displayed with its call, reason and made_by under the same visibility
        boundary as the provenance carrying it — never dropped while its author
        and time stay visible."""
        done = self.studio.tl("set", LIST, "r1", "--as", "alice", "--field",
                              "item_status=waiting", "--decision", "defer until C6 lands",
                              "--reason", "waiting on the shared join")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        page = self.studio.render("--release-plan", PLAN)
        start = page.index("<h2>What&#x27;s next</h2>")
        page = page[start:page.index('</section>', start)]
        self.assertIn("decision", page)
        self.assertIn("defer until C6 lands", page, 'row decision must remain in the working position')
        self.assertIn("waiting on the shared join", page)
        # author and time stay visible beside the decision, and the change keeps
        # its event link (the provenance cell's own identity)
        decision_at = page.index("defer until C6 lands")
        cell = page[page.rindex("<td>", 0, decision_at):page.index("</td>", decision_at)]
        self.assertIn("alice at ", cell)
        self.assertIn("evt_", cell)
        self.assertIn("waiting", page)                     # the row's own words survive


# ---------------------------------------------------------------------------
# AC3 — history: work-linked activity, addressed-only exclusion, dedupe,
# ordering, the days window, and recording states that are not silence.
# ---------------------------------------------------------------------------

class History(_C5):

    def setUp(self):
        super().setUp()
        self.studio.working_list()
        done = self.studio.tl("add", LIST, "--as", "alice", "--record", TASK,
                              "--text", "history row")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.decision = self.studio.judgement("decision", DEP)
        self.ruling = self.studio.judgement("ruling", PLAN)
        # the addressed-only twin: same subject, no declared work reference
        done = self.studio.emit("alice", event_type="tropo.substrate.modified",
                                subject=DEP, data={"body": "addressed only marker"})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.studio.build_index()

    def three_uids(self):
        return [self.decision["event_uid"], self.ruling["event_uid"],
                self._row_event_uid()]

    def _row_event_uid(self):
        for event in self.studio.stream_events():
            if event.get("type") == "tropo.list.row_changed":
                return event["event_uid"]
        raise AssertionError("the row add wrote no row_changed event")

    def test_addressed_message_excluded(self):
        """The control target (addressed-is-about): a message merely ADDRESSED to a
        member uid is not work activity. The twin event with a declared work
        reference IS, so only the count tells them apart."""
        page = self.studio.render("--release-plan", PLAN)
        self.assertNotIn("addressed only marker", page)   # event bodies never render
        self.assertIn("3 event(s)", page,
                      "the addressed-only event leaked into work-linked activity")
        self.assertIn("call on dee90001", page)      # the decision's own words
        self.assertIn("Ruled on", page)              # the ruling's words
        for uid in self.three_uids():
            self.assertIn(uid, page)

    def test_nonempty_history_still_labels_incomplete_coverage(self):
        page = self.studio.render('--release-plan', PLAN, '--days', '3650')
        self.assertIn('3 event(s)', page)
        self.assertIn('Historical coverage is incomplete', page)

    def test_work_linked_events_carry_author_time_judgment_and_event_identity(self):
        page = self.studio.render("--release-plan", PLAN)
        self.assertIn("/agents/alice", page)
        self.assertEqual(page.count("<span class='closed'>judgment</span>"), 2)
        self.assertIn("tropo.list.row_changed", page)
        self.assertIn("history row", page)           # the row change's meaning (its next)

    def test_events_are_deduped_by_identity_and_ordered_by_time_then_identity(self):
        uids = self.three_uids()
        same = "2026-09-28T00:00:00Z"                # one shared second: identity orders
        self.studio.rewrite_times({uid: same for uid in uids})
        page = self.studio.render("--release-plan", PLAN, "--days", "3650")
        shown = re.findall(r"event <code>([^<]+)</code>", page)
        self.assertEqual(sorted(shown), sorted(uids))
        self.assertEqual(len(shown), len(set(shown)), "an event was duplicated")
        self.assertEqual(shown, sorted(uids), "order is not (time, event identity)")

    def test_the_days_window_keeps_recent_and_drops_older_activity(self):
        uids = self.three_uids()
        old, kept = uids[0], uids[1:]
        import datetime as dt
        past = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=40)
                ).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.studio.rewrite_times({old: past})
        page = self.studio.render("--release-plan", PLAN)
        self.assertNotIn(old, page)
        for uid in kept:
            self.assertIn(uid, page)
        page = self.studio.render("--release-plan", PLAN, "--days", "60")
        self.assertIn(old, page)

    def test_unreadable_recording_is_distinct_from_no_matching_activity(self):
        torn = self.root / "vault" / "events" / "streams" / "0000000000000bad.jsonl"
        torn.parent.mkdir(parents=True, exist_ok=True)
        torn.write_text('{"type": "tropo.ruling.recorded", torn\n', encoding="utf-8")
        page = self.studio.render("--release-plan", PLAN)
        self.assertIn("Event recording could not be read", page)
        self.assertNotIn("No matching work-linked activity", page)

    def test_no_matching_activity_and_incomplete_coverage_are_distinct_sentences(self):
        streams = self.root / "vault" / "events" / "streams"
        for path in streams.glob("*.jsonl"):
            path.write_text("", encoding="utf-8")    # only the legacy epoch row remains
        page = self.studio.render("--release-plan", PLAN)
        self.assertIn("No matching work-linked activity in the last 7 day(s)", page)
        self.assertNotIn("Event recording could not be read", page)
        page = self.studio.render("--release-plan", PLAN, "--days", "3650")
        self.assertIn("Historical coverage is incomplete", page,
                      "a window older than the bus can speak for must say so")

    def test_an_event_referencing_work_this_viewer_may_not_see_is_withheld(self):
        selection = work_view.selected_release(self.root, PLAN, lambda uids: set(uids))
        facts = work_view.history_facts(self.root, [PLAN, TASK, DEP, CLOSED_MEMBER], 7)
        self.assertEqual(facts["status"], "ok")
        self.assertTrue(facts["entries"])

        class HidesDEP:
            as_agent = "alice"

            def visible(self, uids):
                return {uid for uid in uids} - {DEP}

        body = work_view.render_recent_work({}, self.root, self.root / "boards" / "local",
                                            selection, HidesDEP(), 7)
        self.assertNotIn(self.decision["event_uid"], body,
                         "an event about hidden work reached the page")
        self.assertIn(self.ruling["event_uid"], body,
                      "an event about visible work (the plan) was dropped")


class SecondDelivery(_C5):
    def renderer(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('_c5_round237', TOOLS / 'tropo-render-roadmap.py')
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        return module

    def setUp(self):
        super().setUp()
        self.studio.working_list()
        result = self.studio.tl('add', LIST, '--as', 'alice', '--record', TASK, '--text', 'Build the direction')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.studio.build_index()

    def cli(self, *args):
        return subprocess.run([sys.executable, '-B', str(self.root / 'vault/tools/tropo-render-roadmap.py'),
                               '--studio-root', str(self.root), *args], cwd=self.root,
                              env=_clean_env(), capture_output=True, text=True, timeout=120)

    def page(self):
        return (self.root / 'boards/local/work.html').read_text()


class Interaction(SecondDelivery):
    def test_member_filter_names_only_selected_release_members(self):
        self.studio.judgement('ruling', PLAN)
        page = self.studio.render('--release-plan', PLAN)
        values = set(' '.join(re.findall(r"data-member='([^']*)'", page)).split())
        self.assertEqual(values, {TASK, DEP, CLOSED_MEMBER})
        self.assertNotIn(LIST, values)
        self.assertNotIn(PLAN, values)

    def test_combined_filters_change_visible_rows(self):
        from html.parser import HTMLParser
        class Rows(HTMLParser):
            def __init__(self):
                super().__init__(); self.rows = []
            def handle_starttag(self, tag, attrs):
                data = dict(attrs)
                if 'data-work-row' in data:
                    self.rows.append({k: data.get('data-' + k, '') for k in ('agent', 'state', 'member')})
        page = self.studio.render('--release-plan', PLAN)
        parser = Rows(); parser.feed(page)
        script = re.search(r'<script>(.*?)</script>', page, re.S).group(1)
        node = shutil.which('node')
        self.assertIsNotNone(node, 'JavaScript runtime unavailable: interaction is unmeasured')
        program = script + '\nconst rows=' + json.dumps(parser.rows) + ';\n' + '''
const select = filters => rows.filter(row => matchesWorkRow(row, filters));
console.log(JSON.stringify([select({}).length, select({agent:'alice',state:'drafting',member:'7a5c0001'}).length,
select({agent:'bob',state:'drafting',member:'7a5c0001'}).length]));
'''
        result = subprocess.run([node, '-e', program], capture_output=True, text=True, env=_clean_env())
        self.assertEqual(result.returncode, 0, result.stderr)
        all_count, selected, impossible = json.loads(result.stdout)
        self.assertGreater(all_count, selected)
        self.assertEqual(selected, 1, 'combined filters must select the live member row')
        self.assertEqual(impossible, 0, 'combined filters must hide nonmatching rows')
        self.assertIn('<details>', page)
        self.assertNotIn("<link rel='stylesheet'", page)


class ViewerScope(SecondDelivery):
    def test_hidden_list_never_leaks_through_visible_work_history(self):
        from unittest.mock import patch
        renderer = self.renderer()
        original = renderer.ViewerContext.visible
        def visible(viewer, uids):
            result = original(viewer, uids)
            return None if result is None else result - {LIST}
        with patch.object(renderer.ViewerContext, 'visible', visible):
            renderer.render(self.root, definition_name='work-view', as_agent='alice', release_plan=PLAN)
        page = self.page()
        self.assertIn('Direction fixture task', page)
        self.assertIn('working list not visible', page)
        self.assertNotIn('Build the direction', page, 'hidden-list row words must not enter visible-work history')
        self.assertNotIn(LIST, page, 'hidden-list identity must not enter the complete document')

    def test_hidden_definition_prose_never_enters_page(self):
        import importlib.util
        from unittest.mock import patch
        spec = importlib.util.spec_from_file_location('_c5_definition', TOOLS / 'tropo-render-roadmap.py')
        renderer = importlib.util.module_from_spec(spec); spec.loader.exec_module(renderer)
        definition = self.root / 'vault/files/def00001.md'
        definition.write_text('---\nuid: def00001\ntype: board-definition\nname: work-view\ntitle: HIDDEN-DEFINITION\nsections:\n  - title: HIDDEN-SECTION\n    query: unknown\n---\n')
        self.studio.build_index()
        original = renderer.ViewerContext.visible
        def visible(viewer, uids):
            result = original(viewer, uids)
            return None if result is None else result - {'def00001'}
        with patch.object(renderer.ViewerContext, 'visible', visible):
            renderer.render(self.root, definition_name='work-view', as_agent='alice', release_plan=PLAN)
        self.assertNotIn('HIDDEN-', self.page())
        self.assertNotIn('def00001', self.page())

    def test_hidden_event_facts_absent_everywhere(self):
        import importlib.util
        from unittest.mock import patch
        self.studio.judgement('decision', DEP)
        spec = importlib.util.spec_from_file_location('_c5_scope', TOOLS / 'tropo-render-roadmap.py')
        renderer = importlib.util.module_from_spec(spec); spec.loader.exec_module(renderer)
        original = renderer.ViewerContext.visible
        def visible(viewer, uids):
            result = original(viewer, uids)
            return None if result is None else result - {DEP}
        with patch.object(renderer.ViewerContext, 'visible', visible):
            renderer.render(self.root, definition_name='work-view', as_agent='alice', release_plan=PLAN)
        body = self.page()
        self.assertNotIn('call on ' + DEP, body, 'hidden event facts must be absent everywhere')
        self.assertNotIn(DEP, body)

    def test_hidden_plan_does_not_read_or_disclose_errors(self):
        from unittest.mock import patch
        with patch.object(work_view, 'plan_frontmatter', side_effect=AssertionError('HIDDEN-ERROR')):
            selection = work_view.selected_release(self.root, PLAN, lambda uids: set())
        self.assertEqual(selection, {'state': 'invisible'})


class FailureRetention(SecondDelivery):
    def test_newer_viewer_page_survives_older_render_publication(self):
        from unittest.mock import patch
        self.studio.render('--release-plan', PLAN)
        renderer = self.renderer()
        original = renderer._render_document
        visibility = renderer.ViewerContext.visible
        def visible(viewer, uids):
            result = visibility(viewer, uids)
            return result - {TASK} if viewer.as_agent == 'bob' and result is not None else result
        def interleaved(*args, **kwargs):
            with patch.object(renderer, '_render_document', original):
                renderer.render(self.root, definition_name='work-view', as_agent='bob', release_plan=PLAN)
            self.assertNotIn('Direction fixture task', self.page())
            return original(*args, **kwargs)
        with patch.object(renderer.ViewerContext, 'visible', visible), patch.object(renderer, '_render_document', interleaved):
            with self.assertRaises(work_view.SupersededRefresh):
                renderer.render(self.root, definition_name='work-view', as_agent='alice', release_plan=PLAN)
        self.assertNotIn('Direction fixture task', self.page(), 'old render must never restore another viewers hidden work')
        self.assertEqual(json.loads((self.root / 'boards/local/work-request.json').read_text())['as_agent'], 'bob')

    def test_publication_lock_covers_comparison_page_and_metadata(self):
        from unittest.mock import patch
        import threading, hashlib
        self.studio.render('--release-plan', PLAN)
        renderer = self.renderer()
        original_build = renderer._render_document
        original_write = work_view.atomic_text
        page_written, release, second_built = threading.Event(), threading.Event(), threading.Event()
        errors = []
        def build(*args, **kwargs):
            body = original_build(*args, **kwargs)
            if threading.current_thread().name == 'second':
                second_built.set()
            return body + '<!-- ' + threading.current_thread().name + ' -->'
        def write(path, body):
            original_write(path, body)
            if path.name == 'work.html' and threading.current_thread().name == 'first':
                page_written.set()
                if not release.wait(10):
                    raise RuntimeError('publication barrier timed out')
        def run(viewer):
            try:
                renderer.render(self.root, definition_name='work-view', as_agent=viewer, release_plan=PLAN)
            except Exception as error:
                errors.append(error)
        with patch.object(renderer, '_render_document', build), patch.object(work_view, 'atomic_text', write):
            first = threading.Thread(target=run, args=('alice',), name='first')
            second = threading.Thread(target=run, args=('bob',), name='second')
            first.start()
            try:
                self.assertTrue(page_written.wait(10))
                second.start()
                self.assertTrue(second_built.wait(10))
                self.assertTrue(second.is_alive(), 'second publisher must wait for the complete first transaction')
            finally:
                release.set()
                first.join(15)
                if second.ident is not None:
                    second.join(15)
        self.assertFalse(first.is_alive() or second.is_alive())
        self.assertTrue(all(isinstance(error, work_view.SupersededRefresh) for error in errors), errors)
        saved = json.loads((self.root / 'boards/local/work-request.json').read_text())
        self.assertEqual(saved['digest'], hashlib.sha256(self.page().encode()).hexdigest(), 'page and metadata must come from one serialized publication')

    def test_new_hidden_selection_keeps_next_view_without_prose(self):
        from unittest.mock import patch
        hidden_plan = '9a0a0003'
        self.studio.write(hidden_plan, type='release-plan', title='HIDDEN-PLAN-PROSE', dev_spec_uids=[TASK])
        self.studio.build_index()
        self.studio.render('--release-plan', PLAN)
        renderer = self.renderer()
        original = renderer.ViewerContext.visible
        def visible(viewer, uids):
            result = original(viewer, uids)
            return None if result is None else result - {hidden_plan}
        with patch.object(renderer.ViewerContext, 'visible', visible):
            renderer.render(self.root, definition_name='work-view', as_agent='alice', release_plan=hidden_plan)
        self.assertIn('No release selected', self.page())
        self.assertIn('Build the direction', self.page())
        self.assertNotIn('HIDDEN-PLAN-PROSE', self.page())

    def test_new_missing_selection_keeps_next_view_and_replays_its_own_context(self):
        self.studio.render('--release-plan', PLAN)
        result = self.cli('--definition', 'work-view', '--as', 'alice', '--release-plan', 'ffffffff0000')
        self.assertEqual(result.returncode, 0, 'new request must not inherit the old request failure gate: ' + result.stderr)
        self.assertIn('No release selected', self.page())
        self.assertIn('Build the direction', self.page())
        saved = json.loads((self.root / 'boards/local/work-request.json').read_text())
        self.assertEqual(saved['identity']['release'], 'ffffffff0000')
        self.assertEqual(self.cli('--refresh-work-view').returncode, 0)
        self.assertIn('No release selected', self.page())

    def test_new_unresolved_viewer_is_honestly_unconfigured(self):
        self.studio.render('--release-plan', PLAN)
        result = self.cli('--definition', 'work-view', '--as', 'unknown-viewer', '--release-plan', PLAN)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('viewer visibility is unavailable', self.page())
        before = self.page()
        refresh = self.cli('--refresh-work-view')
        self.assertEqual(refresh.returncode, 0, refresh.stderr)
        self.assertIn('no view configured', refresh.stdout)
        self.assertNotIn('board: None', refresh.stdout)
        self.assertEqual(before, self.page())

    def test_locked_index_failure_labels_and_withholds_page(self):
        import sqlite3
        self.studio.render('--release-plan', PLAN)
        with sqlite3.connect(self.root / 'vault/00-index.sqlite') as connection:
            connection.execute('BEGIN EXCLUSIVE')
            result = self.cli('--refresh-work-view')
            connection.rollback()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Refresh failed', self.page())
        self.assertNotIn('One thesis sentence', self.page())

    def test_definition_load_failure_retains_matching_page_with_one_banner(self):
        from unittest.mock import patch
        self.studio.render('--release-plan', PLAN)
        renderer = self.renderer()
        with patch.object(renderer, 'load_definition', side_effect=RuntimeError('definition read failed')):
            for _ in range(2):
                with self.assertRaisesRegex(RuntimeError, 'definition read failed'):
                    renderer.render(self.root, definition_name='work-view', as_agent='alice', release_plan=PLAN)
        self.assertEqual(self.page().count("id='work-refresh-failure'"), 1)
        self.assertIn('One thesis sentence', self.page())

    def test_unreadable_member_retains_matching_content_and_age(self):
        import importlib.util
        from unittest.mock import patch
        before = self.studio.render('--release-plan', PLAN)
        spec = importlib.util.spec_from_file_location('_c5_member_failure', TOOLS / 'tropo-render-roadmap.py')
        renderer = importlib.util.module_from_spec(spec); spec.loader.exec_module(renderer)
        original = work_view.list_rows._Records.front
        # DEP has no working row: this specifically exercises member direction,
        # not the already protected list/event/source paths.
        def broken(records, uid):
            return {'_read': 'unreadable'} if uid == DEP else original(records, uid)
        with patch.object(work_view.list_rows._Records, 'front', broken):
            with self.assertRaises(ValueError, msg='member read failure must fail refresh'):
                renderer.render(self.root, definition_name='work-view', as_agent='alice', release_plan=PLAN)
        after = self.page()
        self.assertIn('Stale last successful', after)
        self.assertIn('Uncovered fixture member', after)
        self.assertEqual(re.findall('Rendered-at: ([^<]+)', before), re.findall('Rendered-at: ([^<]+)', after))

    def test_missing_days_in_saved_request_withholds_prior_body(self):
        self.studio.render('--release-plan', PLAN)
        path = self.root / 'boards/local/work-request.json'
        saved = json.loads(path.read_text()); del saved['identity']['days']
        path.write_text(json.dumps(saved))
        result = self.cli('--refresh-work-view')
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('One thesis sentence', self.page())
        self.assertIn('prior content withheld', self.page())

    def break_plan(self):
        (self.root / 'vault/events/streams/broken.jsonl').write_text('{torn event\n')

    def test_failed_refresh_keeps_old_age(self):
        before = self.studio.render('--release-plan', PLAN)
        self.break_plan()
        result = self.cli('--refresh-work-view')
        self.assertNotEqual(result.returncode, 0)
        after = self.page()
        self.assertIn('Refresh failed', after)
        self.assertIn('Stale last successful', after)
        self.assertIn('One thesis sentence', after)
        self.assertEqual(re.findall('Rendered-at: ([^<]+)', before), re.findall('Rendered-at: ([^<]+)', after), 'failed refresh must keep old age')

    def test_failed_other_viewer_never_reuses_body(self):
        from unittest.mock import patch
        self.studio.render('--release-plan', PLAN)
        renderer = self.renderer()
        with patch.object(renderer, 'load_definition', side_effect=RuntimeError('definition read failed')):
            with self.assertRaises(RuntimeError):
                renderer.render(self.root, definition_name='work-view', as_agent='bob', release_plan=PLAN)
        self.assertNotIn('One thesis sentence', self.page(), 'failed other viewer must never reuse body')

    def test_digest_mismatch_withholds_body(self):
        self.studio.render('--release-plan', PLAN)
        path = self.root / 'boards/local/work.html'
        path.write_text(path.read_text() + 'UNBOUND-SENTINEL')
        self.break_plan()
        self.cli('--refresh-work-view')
        self.assertNotIn('UNBOUND-SENTINEL', self.page())

    def test_changed_period_cannot_retain_same_principals_other_request(self):
        self.studio.render('--release-plan', PLAN)
        self.break_plan()
        result = self.cli('--definition', 'work-view', '--as', 'alice', '--release-plan', PLAN, '--days', '8')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Event recording could not be read', self.page())
        self.assertNotIn('Stale last successful', self.page())
        self.assertIn('Build the direction', self.page())

    def test_corrupt_context_withholds_prior_content(self):
        self.studio.render('--release-plan', PLAN)
        (self.root / 'boards/local/work-request.json').write_text('{torn')
        result = self.cli('--refresh-work-view')
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('One thesis sentence', self.page())

    def test_valid_json_with_invalid_request_withholds_prior_content(self):
        self.studio.render('--release-plan', PLAN)
        (self.root / 'boards/local/work-request.json').write_text('{"identity":{"schema":999}}')
        result = self.cli('--refresh-work-view')
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('One thesis sentence', self.page())

    def test_revoked_contributor_withholds_prior_content(self):
        import importlib.util
        from unittest.mock import patch
        self.studio.render('--release-plan', PLAN)
        self.break_plan()
        spec = importlib.util.spec_from_file_location('_c5_retention', TOOLS / 'tropo-render-roadmap.py')
        renderer = importlib.util.module_from_spec(spec); spec.loader.exec_module(renderer)
        original = renderer.ViewerContext.visible
        def visible(viewer, uids):
            result = original(viewer, uids)
            return None if result is None else result - {TASK}
        with patch.object(renderer.ViewerContext, 'visible', visible):
            with self.assertRaises(ValueError):
                renderer.render(self.root, definition_name='work-view', as_agent='alice', release_plan=PLAN)
        self.assertNotIn('One thesis sentence', self.page())


class Compatibility(SecondDelivery):
    def test_c5_loads_event_union_once_per_render(self):
        from unittest.mock import patch
        renderer = self.renderer()
        with patch.object(work_view, 'load_events', wraps=work_view.load_events) as load:
            renderer.render(self.root, definition_name='work-view', as_agent='alice', release_plan=PLAN)
        self.assertEqual(load.call_count, 1, 'C5 must reuse its loaded event union across all sections')

    def test_release_board_render_remains_identical_around_work_render(self):
        first = self.cli('--definition', 'release-board')
        self.assertEqual(first.returncode, 0, first.stderr)
        path = self.root / 'boards/roadmap.html'
        renderer = self.renderer()
        before = renderer.strip_render_clock(path.read_text())
        self.studio.render('--release-plan', PLAN)
        second = self.cli('--definition', 'release-board')
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(before, renderer.strip_render_clock(path.read_text()))
        self.assertIn('Horizon', before)

    def test_portable_refresh_with_corrupt_context_never_follows_boundary_symlink(self):
        external = self.tmp / 'outside'; external.mkdir()
        local = self.root / 'boards/local'; local.parent.mkdir(exist_ok=True)
        local.symlink_to(external, target_is_directory=True)
        (external / 'work-request.json').write_text('{torn')
        page = external / 'work.html'; page.write_text('EXTERNAL-PAGE')
        result = self.cli('--refresh-work-view')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(page.read_text(), 'EXTERNAL-PAGE')

    def test_managed_symlink_escape_is_refused(self):
        external = self.tmp / 'outside'; external.mkdir()
        local = self.root / 'boards/local'; local.parent.mkdir(exist_ok=True)
        local.symlink_to(external, target_is_directory=True)
        result = self.cli('--definition', 'work-view', '--as', 'alice', '--release-plan', PLAN)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((external / 'work.html').exists())

    def test_work_view_does_not_write_roadmap(self):
        path = self.root / 'boards/roadmap.html'
        path.parent.mkdir(exist_ok=True)
        path.write_text('TRACKED ROADMAP BENCHMARK')
        before = {str(p.relative_to(self.root)): p.read_bytes() for p in (self.root / 'vault/files').glob('*.md')}
        self.studio.render('--release-plan', PLAN)
        after = {str(p.relative_to(self.root)): p.read_bytes() for p in (self.root / 'vault/files').glob('*.md')}
        self.assertEqual(before, after)
        self.assertEqual(path.read_text(), 'TRACKED ROADMAP BENCHMARK', 'work view must never write tracked roadmap')

    def test_hook_does_not_replay_export(self):
        export = self.root / 'export.html'
        result = self.cli('--definition', 'work-view', '--as', 'alice', '--release-plan', PLAN, '--out', str(export))
        self.assertEqual(result.returncode, 0, result.stderr)
        before = export.read_bytes()
        self.assertFalse((self.root / 'boards/local/work-request.json').exists())
        self.studio.render('--release-plan', PLAN)
        context = self.root / 'boards/local/work-request.json'
        saved = json.loads(context.read_text())
        saved['identity']['output'] = str(export)
        context.write_text(json.dumps(saved))
        self.studio.edit(TASK, 'status', 'CHANGED-AFTER-EXPORT')
        result = self.cli('--refresh-work-view', '--fetch-succeeded')
        self.assertEqual(export.read_bytes(), before, 'refresh must never replay export')
        self.assertNotEqual(result.returncode, 0)

    def test_repeat_render_is_deterministic_except_clock(self):
        first = self.studio.render('--release-plan', PLAN)
        second = self.studio.render('--release-plan', PLAN)
        strip = lambda page: '\n'.join(line for line in page.splitlines() if 'data-render-clock' not in line)
        self.assertEqual(strip(first), strip(second))


class RefreshChain(SecondDelivery):
    def test_old_worker_outcome_cannot_annotate_another_request(self):
        self.studio.render('--release-plan', PLAN)
        path = self.root / 'boards/local/work-request.json'
        old_request = work_view.request_digest(json.loads(path.read_text()))
        self.studio.render('--release-plan', PLAN, as_agent='bob')
        before = self.page()
        work_view.note_refresh_outcome(self.root, {'request': old_request, 'state': 'failed', 'elapsed_seconds': 1})
        self.assertEqual(self.page(), before)

    def await_refresh(self, output):
        import time, os, signal
        match = re.search(r'refresh scheduled \(pid (\d+)\)', output)
        if match is None:
            return  # the removed-caller control fails on the unchanged page
        pid = int(match.group(1))
        status_path = self.root / 'boards/local/work-refresh-status.json'
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            status = work_view.read_json(status_path)
            if status.get('pid') == pid and status.get('state') != 'running':
                # Outcome is written before the worker releases its lock. Join
                # the lock before fixture cleanup can remove worker-owned files.
                import fcntl
                with (self.root / 'boards/local/work-refresh.lock').open('a') as lock:
                    fcntl.flock(lock, fcntl.LOCK_EX)
                time.sleep(.1)
                return
            time.sleep(.05)
        status = work_view.read_json(status_path)
        if status.get('pid') == pid and status.get('state') == 'running':
            os.kill(pid, signal.SIGTERM)
            time.sleep(.1)
        self.fail('detached fixture refresh did not reach a terminal outcome')

    def test_lock_is_single_refresh_and_stale_file_does_not_mute_work(self):
        import fcntl
        from unittest.mock import Mock
        local = self.root / 'boards/local'; local.mkdir(parents=True)
        path = local / 'work-refresh.lock'
        with path.open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            callback = Mock()
            work_view.background_refresh(self.root, callback)
            callback.assert_not_called()
        path.write_text('old worker pid, no surviving OS lock')
        callback = Mock(return_value=local / 'work.html')
        work_view.background_refresh(self.root, callback)
        callback.assert_called_once()
        self.assertEqual(work_view.read_json(local / 'work-refresh-status.json')['state'], 'completed')

    def git(self, cwd, *args):
        result = subprocess.run(['git', *args], cwd=cwd, env=_clean_env(), capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_fetch_updates_rendered_fact(self):
        self.fetch_round()

    def test_diverged_checkout_is_labelled_without_rendering_remote_facts(self):
        self.fetch_round(diverged=True)

    def test_tropo_sync_alone_updates_the_rendered_fact_without_the_hook(self):
        """f015e595b56b: no hook in the loop. The portable tool does the whole
        sequence (fetch, fast-forward, the bus, the registered refresh), so a
        Codex or ZCode session refreshes the work view too."""
        self.fetch_round(via='tool')

    def test_tropo_sync_labels_a_diverged_checkout_without_rendering_remote_facts(self):
        self.fetch_round(diverged=True, via='tool')

    def test_control_without_the_refresh_call_the_rendered_fact_stays_stale(self):
        """MUTATION (verdict flips): the registered after-integrate list is emptied.
        The positive test above asserts the fresh fact is on the page; here the page
        keeps the OLD fact, so that assertion would fail."""
        self.fetch_round(via='tool', mutation='ts.AFTER_INTEGRATE = ()')

    def fetch_round(self, diverged=False, via='hook', mutation=None):
        hook = self.root / '.claude/hooks/ff-pull-origin.sh'
        hook.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(TOOLS.parents[1] / '.claude/hooks/ff-pull-origin.sh', hook)
        self.git(self.root, 'init', '-q')
        self.git(self.root, 'config', 'user.email', 'fixture@example.invalid')
        self.git(self.root, 'config', 'user.name', 'C5 Fixture')
        self.git(self.root, 'checkout', '-B', 'main')
        self.git(self.root, 'add', '.')
        self.git(self.root, 'commit', '-qm', 'fixture baseline')
        remote = self.tmp / 'remote.git'
        self.git(self.tmp, 'clone', '--bare', str(self.root), str(remote))
        clone = self.tmp / 'reader'
        self.git(self.tmp, 'clone', str(remote), str(clone))
        self.git(self.root, 'remote', 'add', 'origin', str(remote))
        original = self.root
        self.root = clone
        result = self.cli('--definition', 'work-view', '--as', 'alice', '--release-plan', PLAN)
        self.assertEqual(result.returncode, 0, result.stderr)
        before = self.page()
        if diverged:
            self.git(clone, 'config', 'user.email', 'fixture@example.invalid')
            self.git(clone, 'config', 'user.name', 'C5 Fixture')
            (clone / 'local-note.txt').write_text('local divergence')
            self.git(clone, 'add', 'local-note.txt')
            self.git(clone, 'commit', '-qm', 'local divergence')
        self.studio.edit(TASK, 'status', 'fresh-through-hook')
        self.git(original, 'add', 'vault/files/' + TASK + '.md')
        self.git(original, 'commit', '-qm', 'source update')
        self.git(original, 'push', 'origin', 'main')
        env = _clean_env()
        if via == 'tool':
            tool = clone / 'vault/tools/tropo-sync.py'
            if mutation is None:
                argv = [sys.executable, str(tool), '--root', str(clone)]
            else:
                argv = [sys.executable, '-c', (
                    "import importlib.util, sys\n"
                    "spec = importlib.util.spec_from_file_location('ts', %r)\n"
                    "ts = importlib.util.module_from_spec(spec); sys.modules['ts'] = ts; spec.loader.exec_module(ts)\n"
                    "%s\n"
                    "sys.exit(ts.main(%r))\n") % (str(tool), mutation, ['--root', str(clone)])]
            result = subprocess.run(argv, cwd=clone, env=env, capture_output=True, text=True, timeout=120)
            # the tool exits 1 when it reports anything other than "current": that IS the diverged case
            self.assertEqual(result.returncode, 1 if diverged else 0, result.stdout + result.stderr)
        else:
            env['CLAUDE_PROJECT_DIR'] = str(clone)
            result = subprocess.run(['sh', str(clone / '.claude/hooks/ff-pull-origin.sh')], cwd=clone,
                                    env=env, capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stderr)
        if mutation is not None:
            self.assertNotIn('fresh-through-hook', self.page(),
                             'the mutation must leave the old fact on the page')
            return
        self.await_refresh(result.stdout)
        if diverged:
            self.assertIn('NOT fast-forwarded', result.stdout)
            self.assertNotIn('fresh-through-hook', self.page())
            self.assertIn('Fetch succeeded but local checkout was not integrated', self.page())
            self.assertEqual(re.findall('Rendered-at: ([^<]+)', before), re.findall('Rendered-at: ([^<]+)', self.page()))
            return
        self.assertIn('fresh-through-hook', self.page(), 'real hook must refresh fetched integrated source fact')
        self.assertLess(result.stdout.index('bus:'), result.stdout.index('refresh scheduled'))
        self.assertIn('Automatic refresh completed', self.page())
        self.assertIn('Claude SessionStart', self.page())
        self.assertNotIn('Last successful fetch: unavailable', self.page())


if __name__ == "__main__":
    unittest.main()
