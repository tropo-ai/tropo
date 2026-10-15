#!/usr/bin/env python3
"""f015d76b76e2: the work view reaches a human viewer (task items 2 to 4, and the trigger from item 1).

The contract is Argus A215's "Job 6" (`agents/argus/.tropo-capsule/workspace/a215/briefs-for-t115-2026-10-09.md`),
the ruling on the task record ("Ruling on items 2 to 4 (Argus A214)") and the two rulings after the measurement
(Argus A215, 10 October): (1) `ViewerContext` asks `principal_for` first, exactly as before, and only a label it
refuses goes to the one principal resolver, `.tropo/scripts/lib/_identity.py` `_resolve_principal_uid`, loaded by
file path; when both refuse, the page and the command's output say so, naming both readers. (2) The viewer's own
position joins the active agents' through the one position reader, `list_rows.open_position(studio_root, <the
viewer>)`, and the section does not stop short when no agent is active: her list, then the backlog. What a viewer
may see stays `lib/viewer_projection`'s alone; the banner is text built from the projection's own refusal
(`Result.error`), absent when nothing is refused; the tool entry's `trigger_description:` names the work view.

THE FIXTURE IS THE TOOLS' OWN OUTPUT, and it is the existing box fixture: `BoxStudio` from
`test_principal_resolver_f0158d43ffbd` (this Studio's tools, scripts and capsules; step 0b's
`tropo-rebuild-index.py --apply`; the real `tropo-mint-id.py --founder "Ada Lovelace"`). None of the three files
the builder brief named makes a founder: `test_ac7_closer_companions_runtime_cb194126` (the sandbox release
Studio), `test_studio_status_uninitialised_f01586c9cc99` (a status-tool box with no capsules) and
`test_ship_manifest` (a whole built box, no founder, a full-Studio index rebuild). `BoxStudio` is carried on by
the box's own gestures, each a real tool: the `.tropo-studio` skeleton and companion templates a built box carries
(the builder's `step_7_create_vault_skeleton`; never overwriting what `BoxStudio` wrote), a task asked of her
(`tropo-mint-id.py --type task`) and the real indexer, where a copy is kept (her task, no list, no agent); her
working list (`tropo-list.py new --kind working`), a row on it pointing at the task (`tropo-list.py add`) and the
indexer, where a second copy is kept (no active agent); then step 0b's second command
`tropo-genesis-companions.py --po` (Po, the one agent a box-made Studio has) and the indexer again. No index row is typed here. One case derives a principal answering to `po` from the
founder's minted text by named, counted edits (`BoxStudio.derive`, as the resolver's own suite does).

THE PAIRS. The founder by slug (and its upper case) and by uid; Po rendering byte for byte as the renderer on
main renders him (the page minus its render-clock lines, the exit code, stdout minus its `board:` path, and the
saved request's identity minus its absolute output path, its viewer and its sources), and keeping his party when a
principal record also answers to `po`; a label nobody has, refused naming both readers; her list and its open row
on her page beside Po's position, and her task in the backlog, with Po active and with no agent active. The
banner when the projection refuses (a federation lock with no installed authority, one of `from_repo_root`'s own
footprints) beside no banner when it refuses nothing. The release board, which renders through the same
`_render_document`, rendering as on main. "As on main" is the renderer's blob at the builder's base (origin/main
bb2e392c6, blob 6c8b51ce), read with `git cat-file`, never retyped; without the git object the pair is skipped.

HER LIST UNDER EVERY LABEL (Argus A215's addendum to ruling 2, on Metis's 1823). `open_position` keys a working
list by its wrapper's `owner` text, matched exactly (`list_rows._assert_working`), and `tropo-list.py new --as
<label>` writes that label as the owner; hers was made under her slug. So the viewer's position is asked for
under each label her own principal record carries (its slug and the uid the resolver returned), and the same
list uid with the same open row must be on her page whether she is named by slug, by slug in capitals or by uid.
A second variant makes a list under her uid with the real tool (in a copy, indexed again): both lists, each once,
under either form.

THE CONTROLS AND MUTANTS. `--list-controls` names them; `--control NAME` runs one; `--all-controls` runs every one
and prints the table. Each edits the TEXT of the renderer that a box copy carries (the real file is never written;
its sha256 is printed before and after): the named checks must pass on the unmutated text first, the anchor must
occur exactly once and the edit must change the text, and the named checks must then fail BY ASSERTION. Exit 1
CAUGHT, 0 MISSED, 2 could not aim or errored. c1 and c2 are the rulings' controls, c3 the narrowed catch around
principal_for's (Argus 3061: only its own ValueError refusal reaches the resolver), c4 an inactive agent
viewer's own list (Argus's gate of c2dd3528b); m1 to m22 the builder's
mutants; m23 to m25 are three Talos found MISSED on ee03cc152 (w1 a visibility bypass, w2 the absent line beside
an agent, w4 an unescaped banner), each with the case written for it. A probe that cannot run raises
RuntimeError, so a mutant that breaks a probe reads ERROR, never CAUGHT.

Run (one file, serially): env -u PYTHONPATH python3 -B vault/tools/tests/test_work_view_viewer_f015d76b76e2.py -v
Built by a builder for Talos T115 under Argus A215's Job 6 and rulings, 9 and 10 October 2026.
"""
from __future__ import annotations

import hashlib
import html
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

import yaml

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
STUDIO = TOOLS.parents[1]
RENDERER_REL = "vault/tools/tropo-render-roadmap.py"
RENDERER = STUDIO / RENDERER_REL
WORK_PAGE = "boards/local/work.html"
WORK_REQUEST = "boards/local/work-request.json"
BOARD_PAGE = "boards/roadmap.html"

#: "Renders as it does on main": the renderer at the builder's base, origin/main bb2e392c6.
BASE_COMMIT = "bb2e392c6c90a4fbd7ece6ca87744ffb9a183971"
BASE_BLOB = "6c8b51cee1e764db107ca8b68fbeb9aba5d682e5"

LIST_TITLE = "Founder working list"
TASK_TITLE = "Founder first task"
ROW_TEXT = "Founder next step"
UID_LIST_TITLE = "Founder list made under her uid"
UID_ROW_TEXT = "Founder step on the uid list"
PO_ROW_TEXT = "Po next step"
NOBODY = "nobody-f015d76b76e2"
#: The banner's line ends with the projection's own words after this marker (refusal_entries in the renderer).
OWN_WORDS = "in the projection's own words: "
BANNER_RE = re.compile(r"<p class='warn' data-viewer-refusal='projection' role='status'>(.*?)</p>", re.S)
UNAVAILABLE = "viewer visibility is unavailable"
BACKLOG = "Whole-Studio backlog"
NO_AGENT_NULL = "No active agent has a working list"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


#: The existing box fixture (its module-level loads are this Studio's governed_path and _identity, nothing else).
BOX = _load(TESTS / "test_principal_resolver_f0158d43ffbd.py", "f015d76b76e2_box_fixture")


def _env(base: Path) -> dict:
    env = {k: v for k, v in os.environ.items()
           if k != "PYTHONPATH" and not k.startswith(("GIT_", "TROPO_"))}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["TROPO_ORIGIN"] = "test"                           # tool_log: a test run writes its telemetry under
    env["TROPO_TELEMETRY_ROOT"] = str(base / "telemetry")  # the fixture's own scratch, never a Studio tree
    return env


def _run(base: Path, cwd: Path, *argv: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", *argv], cwd=str(cwd), env=_env(base), capture_output=True,
                          text=True, timeout=600, stdin=subprocess.DEVNULL)


def _require(ok: bool, what: str, proc: subprocess.CompletedProcess | None = None) -> None:
    if not ok:
        tail = "" if proc is None else f" (exit {proc.returncode}): {(proc.stderr + proc.stdout)[-1500:]}"
        raise AssertionError(f"the fixture could not {what}{tail}")


#: Asked inside a box, by its own lib: what the viewer projection answers for (principal, uids).
PROJECTION_PROBE = textwrap.dedent("""
    import json, sys
    from pathlib import Path
    root = Path(sys.argv[1])
    sys.path.insert(0, str(root / "vault" / "tools"))
    from lib import viewer_projection as vp
    result = vp.ViewerProjection.from_repo_root(root).filter_visible_uids(sys.argv[3:], vp.Viewer(principal_uid=sys.argv[2]))
    print(json.dumps({"ok": result.ok, "value": list(result.value) if result.ok else None,
                      "error": None if result.ok else str(result.error)}))
""")

#: Asked inside a box: what the agent-to-party reader and the one principal resolver say for each label.
LABEL_PROBE = textwrap.dedent("""
    import importlib.util, json, sys
    from pathlib import Path
    root = Path(sys.argv[1])
    sys.path.insert(0, str(root / "vault" / "tools"))
    from lib import orient_boot_current
    spec = importlib.util.spec_from_file_location("_probe_identity", root / ".tropo/scripts/lib/_identity.py")
    identity = importlib.util.module_from_spec(spec); spec.loader.exec_module(identity)
    out = {}
    for label in sys.argv[2:]:
        try:
            agent = orient_boot_current.principal_for(root, label)
        except Exception as error:
            agent = "refused: %s: %s" % (type(error).__name__, error)
        out[label] = {"principal_for": agent, "resolver": identity._resolve_principal_uid(label, root)}
    print(json.dumps(out))
""")


#: Run inside a box copy: render_whats_next with a resolved viewer whose own labels find no list (the
#: projection's answer stubbed to admit everything asked), once with one agent's position standing and once with
#: none (Talos's w2: the line that says she has no list must appear only where nothing else stands).
WHATS_NEXT_PROBE = textwrap.dedent("""
    import importlib.util, json, sys
    from pathlib import Path
    root, viewer_label, viewer_uid = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    spec = importlib.util.spec_from_file_location("_whats_next_probe", root / "vault/tools/tropo-render-roadmap.py")
    tool = importlib.util.module_from_spec(spec); spec.loader.exec_module(tool)
    from lib import list_rows
    section = next(s for s in tool.WORK_VIEW_DEFINITION["sections"] if tool.role_of(s) == tool.ROLE_WHATS_NEXT)

    class ResolvedViewer(tool.ViewerContext):
        def __init__(self):
            self.as_agent, self.why_unresolved, self._viewer = viewer_label, None, object()
            self.own_labels, self.refusals = [viewer_label, viewer_uid], []
            self.contributors, self.failed_sources = set(), False
        def visible(self, uids):
            return set(uids)

    def position(studio_root, label, cap=None):
        if label == "stub-agent":
            return {"outcome": "found", "uid": "c0ffee000001", "rows": [], "open_count": 0, "cap": None, "omitted": 0}
        return {"outcome": "absent", "uid": None, "rows": [], "open_count": 0, "cap": None, "omitted": 0}

    list_rows.open_position = position
    out = {}
    for case, agents in (("an-agent-stands", ["stub-agent"]), ("nothing-stands", [])):
        tool.active_agents = lambda studio_root, agents=agents: list(agents)
        out[case] = tool.render_whats_next(section, root, root / "boards" / "local", ResolvedViewer())
    print(json.dumps(out))
""")

#: Run inside a box copy: the banner and the output lines for a refusal carrying markup (Talos's w4), once as a
#: projection refusal for a resolved viewer and once as an unresolved viewer's why.
ESCAPE_PROBE = textwrap.dedent("""
    import importlib.util, json, sys
    from pathlib import Path
    root, refusal = Path(sys.argv[1]), sys.argv[2]
    spec = importlib.util.spec_from_file_location("_escape_probe", root / "vault/tools/tropo-render-roadmap.py")
    tool = importlib.util.module_from_spec(spec); spec.loader.exec_module(tool)

    class Viewer(tool.ViewerContext):
        def __init__(self, resolved, why, refusals):
            self.as_agent, self.why_unresolved, self._viewer = "po", why, (object() if resolved else None)
            self.own_labels, self.refusals, self.contributors, self.failed_sources = [], list(refusals), set(), False

    projection, viewer = Viewer(True, None, [refusal]), Viewer(False, refusal, [])
    print(json.dumps({"projection_banner": tool.refusal_banner(projection), "projection_lines": tool.refusal_lines(projection),
                      "viewer_banner": tool.refusal_banner(viewer), "viewer_lines": tool.refusal_lines(viewer)}))
""")
MARKUP = '<b>x</b> "quoted" & more'

#: Run inside a box copy: ViewerContext for the founder's slug with principal_for stubbed to raise each error, and
#: a spy on ViewerContext._principal_resolver (Argus 3061, Metis 1835: only principal_for's own ValueError refusal
#: may reach the resolver; any other failure of the agent reader fails closed and says why).
AGENT_READER_PROBE = textwrap.dedent('''
    import importlib.util, json, sys
    from pathlib import Path
    root, label = Path(sys.argv[1]), sys.argv[2]
    spec = importlib.util.spec_from_file_location("_agent_reader_probe", root / "vault/tools/tropo-render-roadmap.py")
    tool = importlib.util.module_from_spec(spec); spec.loader.exec_module(tool)
    from lib import orient_boot_current
    calls = []
    real = tool.ViewerContext._principal_resolver
    def spy():
        calls.append(1)
        return real()
    tool.ViewerContext._principal_resolver = staticmethod(spy)
    errors = {"OSError": OSError("activation unreadable (stub)"),
              "RuntimeError": RuntimeError("agent reader broke (stub)"),
              "UnicodeDecodeError": UnicodeDecodeError("utf-8", b"\\xff", 0, 1, "invalid start byte (stub)"),
              "ValueError": ValueError("agent principal unavailable; repair the existing agent identity")}
    out = {}
    for name, error in errors.items():
        def broken(studio_root, agent, error=error):
            raise error
        orient_boot_current.principal_for = broken
        del calls[:]
        viewer = tool.ViewerContext(root, label)
        out[name] = {"resolver_calls": len(calls), "principal": getattr(viewer._viewer, "principal_uid", None),
                     "why": viewer.why_unresolved, "lines": tool.refusal_lines(viewer),
                     "banner": tool.refusal_banner(viewer)}
    print(json.dumps(out))
''')
UNEXPECTED = ("OSError", "RuntimeError", "UnicodeDecodeError")


def _probe(fx, root: Path, script: str, *args: str) -> dict:
    """A probe that cannot run is an ERROR for a control, never an assertion: it raises RuntimeError."""
    proc = _run(fx.base, root, "-c", script, str(root), *args)
    if proc.returncode != 0:
        raise RuntimeError(f"the probe did not run (exit {proc.returncode}): {(proc.stderr + proc.stdout)[-1200:]}")
    return json.loads(proc.stdout)


class FounderStudio:
    """The single-founder Studio, built once by the real tools (see the module docstring)."""

    def __init__(self, base: Path):
        self.base = base
        self.box = box = BOX.BoxStudio(base, "founder", readable=True)
        self.root = root = box.root
        self.founder_uid, self.founder_slug = box.uid, BOX.FOUNDER_SLUG
        skeleton = STUDIO / "vault" / "templates" / ".tropo-studio-skeleton"
        for source in sorted(skeleton.rglob("*")):
            target = root / ".tropo-studio" / source.relative_to(skeleton)
            if source.is_file() and not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
        shutil.copytree(STUDIO / "vault" / "templates" / "companions", root / "vault" / "templates" / "companions")
        task = _run(base, root, "vault/tools/tropo-mint-id.py", "--type", "task", "--author", self.founder_slug,
                    "--title", TASK_TITLE, "--requested-of", self.founder_uid, "--requested-by", self.founder_uid)
        found = re.search(r"^([0-9a-f]{12})$", task.stdout, re.M)
        _require(task.returncode == 0 and found is not None, "mint a task asked of the founder", task)
        self.task_uid = found.group(1)
        self._index("index the Studio with her task")
        # The founder Studio with her task and no list and no agent: the one place the page says she has none.
        self.bare_root = base / "no-agent-no-list"
        shutil.copytree(root, self.bare_root, symlinks=True)
        made = _run(base, root, "vault/tools/tropo-list.py", "new", "--title", LIST_TITLE, "--as",
                    self.founder_slug, "--kind", "working")
        found = re.search(r"\[DONE\] list ([0-9a-f]+)", made.stdout)
        _require(made.returncode == 0 and found is not None, "make the founder's working list", made)
        self.list_uid = found.group(1)
        # Exit 3 is the tool's own answer for a human actor today: the row is written and its event is not
        # recorded, because the event writer resolves only agents (a neighbouring defect, reported with this build).
        row = _run(base, root, "vault/tools/tropo-list.py", "add", self.list_uid, "--as", self.founder_slug,
                   "--record", self.task_uid, "--text", ROW_TEXT)
        _require(row.returncode in (0, 3) and f"[DONE] added r1 to {self.list_uid}" in row.stdout + row.stderr,
                 "add a row to the founder's working list", row)
        self._index("index the Studio with the real indexer")
        # The founder Studio before Po: what a box-made Studio is between the founder and step 0b's --po.
        self.no_agent_root = base / "no-agent"
        shutil.copytree(root, self.no_agent_root, symlinks=True)
        po = _run(base, root, "vault/tools/tropo-genesis-companions.py", "--studio", ".", "--po")
        _require(po.returncode == 0, "mint Po with step 0b's `tropo-genesis-companions.py --po`", po)
        self.po_party = str(json.loads(po.stdout)["companions"]["po"]["party_uid"])
        self._index("index the Studio again after Po's genesis")
        self._copies = 0

    def _index(self, what: str) -> None:
        index = _run(self.base, self.root, "vault/tools/tropo-rebuild-index.py", "--apply", "--skip-rehydrate",
                     "--vault-path", ".")
        _require(index.returncode == 0, what, index)

    def copy(self, tmp: Path, tool_text: str | None = None, *, source: Path | None = None) -> Path:
        """A fresh copy of the Studio (Po's, or `source`) for one render; `tool_text` replaces its renderer."""
        self._copies += 1
        root = tmp / f"studio-{self._copies}"
        shutil.copytree(source or self.root, root, symlinks=True)
        if tool_text is not None:
            (root / RENDERER_REL).write_text(tool_text, encoding="utf-8")
        return root

    def ask_projection(self, root: Path, principal: str, *uids: str) -> dict:
        proc = _run(self.base, root, "-c", PROJECTION_PROBE, str(root), principal, *uids)
        _require(proc.returncode == 0, "ask the viewer projection", proc)
        return json.loads(proc.stdout)

    def ask_labels(self, root: Path, *labels: str) -> dict:
        proc = _run(self.base, root, "-c", LABEL_PROBE, str(root), *labels)
        _require(proc.returncode == 0, "ask principal_for and the resolver", proc)
        return json.loads(proc.stdout)


class Render:
    """One run of the renderer in a Studio copy, and what it left."""

    def __init__(self, fx: FounderStudio, root: Path, *args: str):
        self.root = root
        self.proc = _run(fx.base, root, RENDERER_REL, "--studio-root", str(root), *args)
        self.out = self.proc.stdout + self.proc.stderr
        page = root / (WORK_PAGE if "work-view" in args else BOARD_PAGE)
        self.page = page.read_text(encoding="utf-8") if page.is_file() else ""
        request = root / WORK_REQUEST
        self.request = json.loads(request.read_text(encoding="utf-8")) if request.is_file() else None

    def principal(self):
        return ((self.request or {}).get("identity") or {}).get("principal")

    def without_clock(self) -> str:
        """The page minus its render-clock lines (the footer and the freshness aside), as strip_render_clock."""
        return "\n".join(line for line in self.page.splitlines() if "data-render-clock" not in line)

    def stdout_lines(self) -> list:
        """stdout without the `board: <path>` line, which names this copy's own folder."""
        return [line for line in self.proc.stdout.splitlines() if not line.startswith("board: ")]

    def request_facts(self) -> dict:
        request = dict(self.request or {})
        identity = dict(request.get("identity") or {})
        identity.pop("output", None)                     # an absolute path into this copy
        return {"identity": identity, "as_agent": request.get("as_agent"), "sources": request.get("sources"),
                "unconfigured": request.get("unconfigured")}


def _base_renderer() -> str:
    """The renderer at the builder's base, from git's object store; a skip that says why without it."""
    proc = subprocess.run(["git", "-C", str(STUDIO), "cat-file", "-p", BASE_BLOB], capture_output=True,
                          env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")})
    if proc.returncode != 0:
        raise unittest.SkipTest(f"the base renderer (blob {BASE_BLOB} at {BASE_COMMIT[:9]}) is not in this "
                                f"checkout's object store, so 'as on main' cannot be compared here")
    return proc.stdout.decode("utf-8")


def _heading(label: str) -> str:
    """A position's heading as render_whats_next writes it."""
    return f"<h3 class='grouph'>{html.escape(label)} "


# ---------------------------------------------------------------------------------------------------------------
# The checks. Each takes the fixture, a scratch folder and, for the controls, the renderer text a copy carries.
# ---------------------------------------------------------------------------------------------------------------

def check_step0_the_projection_admits_the_founders_own_list_and_task(fx, tmp, tool_text=None):
    """Step 0, pinned: the projection admits the founder's own list and task, with the founder as viewer."""
    root = fx.copy(tmp, tool_text)
    answer = fx.ask_projection(root, fx.founder_uid, fx.list_uid, fx.task_uid)
    assert answer == {"ok": True, "value": sorted([fx.list_uid, fx.task_uid]), "error": None}, answer


def _check_founder_page(fx, tmp, tool_text, label, source=None):
    run = Render(fx, fx.copy(tmp, tool_text, source=source), "--definition", "work-view", "--as", label)
    assert run.proc.returncode == 0, f"--as {label}: exit {run.proc.returncode}: {run.out[-900:]}"
    assert run.principal() == fx.founder_uid, (
        f"--as {label} was not rendered for the founder {fx.founder_uid}: saved request {run.request}")
    assert UNAVAILABLE not in run.page, f"--as {label}: the page withholds everything (viewer unresolved)"
    assert "data-viewer-refusal" not in run.page, f"--as {label}: a refusal banner on a resolved founder's page"
    return run


def _backlog(run) -> str:
    parts = run.page.split(BACKLOG, 1)
    assert len(parts) == 2, "the page carries no backlog drill-down"
    return parts[1]


def check_the_founder_by_slug_renders_her_page(fx, tmp, tool_text=None):
    for label in (fx.founder_slug, fx.founder_slug.upper()):
        _check_founder_page(fx, tmp, tool_text, label)


def check_the_founder_by_uid_renders_her_page(fx, tmp, tool_text=None):
    _check_founder_page(fx, tmp, tool_text, fx.founder_uid)


def check_her_list_and_task_are_on_her_page(fx, tmp, tool_text=None):
    """Ruling 2 (1): her own position joins Po's; her task is in the backlog."""
    run = _check_founder_page(fx, tmp, tool_text, fx.founder_slug)
    assert _heading(fx.founder_slug) in run.page and fx.list_uid in run.page, (
        f"her working list {fx.list_uid} is not on her page")
    assert ROW_TEXT in run.page, "her list's open row is not on her page"
    assert _heading("po") in run.page, "Po's position left the page when hers joined"
    assert _heading(fx.founder_uid) not in run.page, (
        "her list was found and an empty position under her uid was shown beside it")
    assert TASK_TITLE in _backlog(run), f"the task asked of her ({fx.task_uid}) is not in the backlog"


def _her_block(run, fx) -> str:
    """Her position as the page shows it: from its heading to the end of its rows table."""
    page = run.page
    assert _heading(fx.founder_slug) in page, "her position is not on the page"
    start = page.index(_heading(fx.founder_slug))
    return page[start:page.index("</table>", start) + len("</table>")]


def check_her_list_is_the_same_by_slug_by_capitals_and_by_uid(fx, tmp, tool_text=None):
    """The addendum: one fixture list, the same list uid and the same open row under every label."""
    blocks = {}
    for label in (fx.founder_slug, fx.founder_slug.upper(), fx.founder_uid):
        run = _check_founder_page(fx, tmp, tool_text, label)
        block = _her_block(run, fx)
        assert fx.list_uid in block and ROW_TEXT in block, f"--as {label}: her list or its open row is missing"
        assert TASK_TITLE in _backlog(run), f"--as {label}: the task asked of her is not in the backlog"
        assert run.page.count(f"list <code>{fx.list_uid}</code>") == 1, f"--as {label}: her list is shown twice"
        blocks[label] = block
    assert len(set(blocks.values())) == 1, f"her list reads differently by label: {sorted(blocks)}"


def check_a_list_under_each_of_her_labels_is_shown_once_both_ways(fx, tmp, tool_text=None):
    """The addendum's second variant: a second working list made under her uid (`tropo-list.py new --as <uid>`),
    beside the one owned by her slug; under either --as form both are on her page, each exactly once."""
    root = fx.copy(tmp, tool_text)
    made = _run(fx.base, root, "vault/tools/tropo-list.py", "new", "--title", UID_LIST_TITLE, "--as",
                fx.founder_uid, "--kind", "working")
    found = re.search(r"\[DONE\] list ([0-9a-f]+)", made.stdout)
    _require(made.returncode == 0 and found is not None, "make a working list owned by her uid", made)
    uid_list = found.group(1)
    row = _run(fx.base, root, "vault/tools/tropo-list.py", "add", uid_list, "--as", fx.founder_uid,
               "--text", UID_ROW_TEXT)
    _require(row.returncode in (0, 3) and f"[DONE] added r1 to {uid_list}" in row.stdout + row.stderr,
             "add a row to the list owned by her uid", row)
    index = _run(fx.base, root, "vault/tools/tropo-rebuild-index.py", "--apply", "--skip-rehydrate",
                 "--vault-path", ".")
    _require(index.returncode == 0, "index the second list", index)
    for label in (fx.founder_slug, fx.founder_uid):
        run = _check_founder_page(fx, tmp, None, label, source=root)
        for list_uid, text in ((fx.list_uid, ROW_TEXT), (uid_list, UID_ROW_TEXT)):
            shown = run.page.count(f"list <code>{list_uid}</code>")
            assert shown == 1, f"--as {label}: list {list_uid} is shown {shown} time(s), not once"
            assert text in run.page, f"--as {label}: the open row of list {list_uid} is not on her page"
        assert TASK_TITLE in _backlog(run), f"--as {label}: the task asked of her is not in the backlog"


def check_her_task_by_uid_is_in_the_backlog(fx, tmp, tool_text=None):
    run = _check_founder_page(fx, tmp, tool_text, fx.founder_uid)
    assert TASK_TITLE in _backlog(run), f"by uid, the task asked of her ({fx.task_uid}) is not in the backlog"


def check_with_no_agent_active_her_list_then_the_backlog(fx, tmp, tool_text=None):
    """Ruling 2 (2): the section does not stop short when no agent is active and a viewer is resolved."""
    run = _check_founder_page(fx, tmp, tool_text, fx.founder_slug, source=fx.no_agent_root)
    assert NO_AGENT_NULL not in run.page, "the section stopped short: no agent is active"
    assert _heading("po") not in run.page, "the no-agent Studio has Po in it: the fixture is not what it says"
    assert fx.list_uid in run.page and ROW_TEXT in run.page, "her list is not on her page with no agent active"
    backlog = _backlog(run)
    assert TASK_TITLE in backlog, "her task is not in the backlog with no agent active"
    assert run.page.index(ROW_TEXT) < run.page.index(BACKLOG), "her list does not come before the backlog"


def check_with_no_agent_and_no_list_she_is_told_then_the_backlog(fx, tmp, tool_text=None):
    """Ruling 2 (2) where no position stands at all: one line says she has no working list, then the backlog."""
    run = _check_founder_page(fx, tmp, tool_text, fx.founder_slug, source=fx.bare_root)
    assert NO_AGENT_NULL not in run.page, "the section stopped short: no agent is active and she has no list"
    heading = _heading(fx.founder_slug) + "<span class='dim'>— no working list</span>"
    assert heading in run.page, "the page does not say she has no working list"
    assert TASK_TITLE in _backlog(run), "her task is not in the backlog with no agent and no list"
    assert run.page.index(heading) < run.page.index(BACKLOG), "the backlog comes before her position"


def check_a_list_the_projection_does_not_admit_stays_off_her_page(fx, tmp, tool_text=None):
    """Talos's w1: the page shows her own records only as far as the projection admits them (no "own records"
    exception). A nested vault-node manifest above vault/files puts every record there outside the resident view
    by the projection's own rule (`_resident_source`): it ANSWERS (ok, none of these), it does not refuse."""
    root = fx.copy(tmp, tool_text)
    manifest = root / "vault" / ".tropo" / "vault-manifest.md"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text("", encoding="utf-8")
    answer = fx.ask_projection(root, fx.founder_uid, fx.list_uid, fx.task_uid)
    assert answer == {"ok": True, "value": [], "error": None}, f"the projection did not answer 'none of these': {answer}"
    run = _check_founder_page(fx, tmp, None, fx.founder_slug, source=root)
    hidden = _heading(fx.founder_slug) + "<span class='dim'>— working list not visible to this viewer</span>"
    assert hidden in run.page, "her list's position does not read 'not visible to this viewer'"
    assert fx.list_uid not in run.page and ROW_TEXT not in run.page, "a list the projection did not admit is shown"
    assert TASK_TITLE not in run.page, "a task the projection did not admit is listed"


def check_her_absent_line_only_where_nothing_else_stands(fx, tmp, tool_text=None):
    """Talos's w2, on render_whats_next directly: no list of hers and an agent's position standing, no line for
    her (an inactive agent viewer's page as on main); no position standing at all, the line, then the backlog."""
    root = fx.copy(tmp, tool_text)
    bodies = _probe(fx, root, WHATS_NEXT_PROBE, fx.founder_slug, fx.founder_uid)
    beside, alone = bodies["an-agent-stands"], bodies["nothing-stands"]
    assert _heading("stub-agent") in beside, "the stub agent's position is not on the section"
    assert _heading(fx.founder_slug) not in beside and _heading(fx.founder_uid) not in beside, (
        "a 'no working list' line for her beside an agent's position")
    line = _heading(fx.founder_slug) + "<span class='dim'>— no working list</span>"
    assert line in alone, "with no position standing, nothing says she has no working list"
    assert NO_AGENT_NULL not in alone and BACKLOG in alone and TASK_TITLE in alone, (
        "with no position standing, the section did not go on to the backlog")


def check_the_banner_escapes_markup_and_the_output_carries_it_raw(fx, tmp, tool_text=None):
    """Talos's w4: the banner is text; a refusal carrying markup is escaped on the page, raw once in the output."""
    said = _probe(fx, fx.copy(tmp, tool_text), ESCAPE_PROBE, MARKUP)
    for kind in ("projection", "viewer"):
        banner, lines = said[f"{kind}_banner"], said[f"{kind}_lines"]
        assert len(lines) == 1 and lines[0].count(MARKUP) == 1, f"{kind}: the output line is not the raw text once: {lines}"
        assert f"data-viewer-refusal='{kind}'" in banner, f"{kind}: no banner: {banner!r}"
        assert banner.count(html.escape(MARKUP)) == 1 and "<b>x</b>" not in banner, (
            f"{kind}: the banner does not carry the refusal escaped, once: {banner!r}")


def check_an_agent_reader_failure_fails_closed_and_only_its_refusal_reaches_the_resolver(fx, tmp, tool_text=None):
    """The pair: principal_for failing (OSError, RuntimeError, a ValueError subclass) never reaches the resolver,
    the viewer is unresolved and the output and page name the error; its own ValueError refusal still does."""
    said = _probe(fx, fx.copy(tmp, tool_text), AGENT_READER_PROBE, fx.founder_slug)
    for name in UNEXPECTED:
        case = said[name]
        assert case["resolver_calls"] == 0, f"{name} in the agent reader reached the principal resolver: {case}"
        assert case["principal"] is None, f"{name} in the agent reader still resolved a viewer: {case}"
        assert str(case["why"]).startswith(f"visibility unresolved for {fx.founder_slug}: {name}: "), case["why"]
        assert "_resolve_principal_uid" not in str(case["why"]), f"{name}: the why blames the resolver: {case['why']}"
        assert len(case["lines"]) == 1 and name in case["lines"][0], f"{name}: the output does not say why: {case}"
        assert "data-viewer-refusal='viewer'" in case["banner"] and name in case["banner"], (
            f"{name}: the page does not say why: {case['banner']!r}")
    refused = said["ValueError"]
    assert refused["resolver_calls"] == 1 and refused["principal"] == fx.founder_uid, (
        f"principal_for's own refusal no longer goes on to the resolver: {refused}")
    assert refused["lines"] == [] and refused["banner"] == "", f"a resolved founder got a banner: {refused}"


def _lineage_line(**fields) -> str:
    """One row in the product's lineage shape (agents/<slug>/lineage.jsonl, as agents/talos's own), sorted keys."""
    return json.dumps(fields, sort_keys=True) + "\n"


def check_an_inactive_agent_viewer_sees_his_own_list_once_beside_an_active_agent(fx, tmp, tool_text=None):
    """Argus's gate of c2dd3528b: the page change it tripped on, pinned where it belongs. Po owns a working list
    (the real list tool), his generation is retired (one `retired` line closing his genesis birth, as Argo's
    own Po lineage reads), and cal is active (one `born` line), so a position stands. --as po still resolves
    through principal_for, as today; his own list joins the page once, beside cal's position."""
    root = fx.copy(tmp, tool_text)
    made = _run(fx.base, root, "vault/tools/tropo-list.py", "new", "--title", "Po working list", "--as", "po",
                "--kind", "working")
    found = re.search(r"\[DONE\] list ([0-9a-f]+)", made.stdout)
    _require(made.returncode == 0 and found is not None, "make Po's working list", made)
    po_list = found.group(1)
    row = _run(fx.base, root, "vault/tools/tropo-list.py", "add", po_list, "--as", "po", "--text", PO_ROW_TEXT)
    _require(row.returncode in (0, 3) and f"[DONE] added r1 to {po_list}" in row.stdout + row.stderr,
             "add a row to Po's working list", row)
    index = _run(fx.base, root, "vault/tools/tropo-rebuild-index.py", "--apply", "--skip-rehydrate",
                 "--vault-path", ".")
    _require(index.returncode == 0, "index Po's list", index)
    po_lineage = root / "agents" / "po" / "lineage.jsonl"
    births = [json.loads(line) for line in po_lineage.read_text(encoding="utf-8").splitlines()
              if line.strip() and json.loads(line).get("t") == "born"]
    _require(len(births) == 1, f"find Po's one genesis birth in {po_lineage}")
    with po_lineage.open("a", encoding="utf-8") as stream:
        stream.write(_lineage_line(at="2026-10-10T00:00:00Z", gen=births[0]["gen"], t="retired"))
    cal = root / "agents" / "cal" / "lineage.jsonl"
    cal.parent.mkdir(parents=True, exist_ok=True)
    cal.write_text(_lineage_line(at="2026-10-10T00:00:00Z", by="fixture", gen="A1", model="fixture", t="born"),
                   encoding="utf-8")
    run = Render(fx, fx.copy(tmp, None, source=root), "--definition", "work-view", "--as", "po")
    assert run.proc.returncode == 0, run.out[-900:]
    assert run.principal() == fx.po_party, f"--as po no longer resolves to Po's party: {run.request}"
    assert _heading("cal") in run.page, "the active agent's position does not stand on the page"
    shown = run.page.count(f"list <code>{po_list}</code>")
    assert shown == 1, f"Po's own working list {po_list} is shown {shown} time(s), not once"
    assert PO_ROW_TEXT in run.page and _heading("po") in run.page, "Po's own list and its open row are not on his page"


def check_a_label_nobody_has_is_refused_naming_both_readers(fx, tmp, tool_text=None):
    run = Render(fx, fx.copy(tmp, tool_text), "--definition", "work-view", "--as", NOBODY)
    assert run.proc.returncode == 0, f"exit {run.proc.returncode}: {run.out[-900:]}"   # as C5: honestly unconfigured
    assert run.request == {"unconfigured": True}, run.request
    assert UNAVAILABLE in run.page, "an unresolved viewer was shown record facts"
    for where, text in (("the command's output", run.out), ("the page", html.unescape(run.page))):
        for words in (NOBODY, "principal_for", "_resolve_principal_uid", "returned None"):
            assert words in text, (f"{where} does not say why {NOBODY!r} is refused naming both readers "
                                   f"(missing {words!r}): {text[-900:]}")


def check_po_renders_as_on_main(fx, tmp, tool_text=None):
    base = Render(fx, fx.copy(tmp, _base_renderer()), "--definition", "work-view", "--as", "po")
    here = Render(fx, fx.copy(tmp, tool_text), "--definition", "work-view", "--as", "po")
    assert base.principal() == fx.po_party, f"on main, --as po did not resolve to Po's party: {base.request}"
    assert here.proc.returncode == base.proc.returncode, (here.proc.returncode, base.proc.returncode, here.out[-600:])
    assert here.request_facts() == base.request_facts(), (here.request_facts(), base.request_facts())
    assert here.stdout_lines() == base.stdout_lines(), (here.stdout_lines(), base.stdout_lines())
    assert here.without_clock() == base.without_clock(), "--as po renders a different page than on main"


def check_po_keeps_his_party_when_a_principal_answers_to_po(fx, tmp, tool_text=None):
    """Ruling 1's order: a principal record answering to `po` never takes the label the agent answers to."""
    root = fx.copy(tmp, tool_text)
    shadow, _path = fx.box.derive(root / "vault" / "files", local="0000d76b", title="Po Shadow", slug="po")
    said = fx.ask_labels(root, "po")["po"]
    assert said == {"principal_for": fx.po_party, "resolver": shadow}, f"the shadow record did not take: {said}"
    run = Render(fx, root, "--definition", "work-view", "--as", "po")
    assert run.proc.returncode == 0, run.out[-900:]
    assert run.principal() == fx.po_party, (
        f"--as po was rendered for {run.principal()}, not Po's party {fx.po_party}: the principal record "
        f"answering to 'po' ({shadow}) took the agent's label")


def check_the_release_board_renders_as_on_main(fx, tmp, tool_text=None):
    base = Render(fx, fx.copy(tmp, _base_renderer()), "--definition", "release-board")
    here = Render(fx, fx.copy(tmp, tool_text), "--definition", "release-board")
    assert base.proc.returncode == 0 and base.page, f"main's release board did not render: {base.out[-600:]}"
    assert here.proc.returncode == base.proc.returncode, (here.proc.returncode, base.proc.returncode, here.out[-600:])
    assert here.stdout_lines() == base.stdout_lines(), (here.stdout_lines(), base.stdout_lines())
    assert here.without_clock() == base.without_clock(), "the release board moved"


def check_no_banner_when_the_projection_refuses_nothing(fx, tmp, tool_text=None):
    root = fx.copy(tmp, tool_text)
    run = Render(fx, root, "--definition", "work-view", "--as", "po")
    assert run.proc.returncode == 0, run.out[-900:]
    assert run.principal() == fx.po_party, f"Po's page was not rendered for Po: {run.request}"
    assert fx.ask_projection(root, fx.po_party, fx.task_uid)["ok"] is True, "the projection refused here"
    assert "data-viewer-refusal" not in run.page, "a banner on a page whose projection refused nothing"
    assert not [line for line in run.stdout_lines() if line.startswith("work-view: ")], run.stdout_lines()


def check_the_banner_carries_the_projections_own_refusal(fx, tmp, tool_text=None):
    root = fx.copy(tmp, tool_text)
    lock = root / ".tropo-studio" / "compose.lock"     # a federation footprint with no installed authority
    lock.write_text("", encoding="utf-8")
    answer = fx.ask_projection(root, fx.po_party, fx.task_uid)
    assert answer["ok"] is False and answer["error"], f"the projection did not refuse: {answer}"
    refusal = answer["error"]
    run = Render(fx, root, "--definition", "work-view", "--as", "po")
    assert run.proc.returncode == 0, run.out[-900:]
    banners = [html.unescape(text) for text in BANNER_RE.findall(run.page)]
    assert len(banners) == 1, f"one refusal, one banner line; the page has {len(banners)}: {banners}"
    assert OWN_WORDS in banners[0] and banners[0].split(OWN_WORDS, 1)[1] == refusal, (
        f"the page's banner is not the projection's refusal verbatim:\n  banner  {banners[0]!r}\n  refusal {refusal!r}")
    said = [line for line in run.proc.stdout.splitlines() if line.startswith("work-view: ")]
    assert len(said) == 1 and OWN_WORDS in said[0] and said[0].split(OWN_WORDS, 1)[1] == refusal, (
        f"the command's output does not carry the projection's refusal verbatim, once: {said} / {refusal!r}")


def check_the_trigger_names_the_work_view(fx, tmp, tool_text=None):
    text = tool_text if tool_text is not None else RENDERER.read_text(encoding="utf-8")
    doc = text.split('"""', 2)[1]                     # the tool entry: YAML between the docstring's two --- lines
    start = doc.index("---\n") + len("---\n")
    trigger = str(yaml.safe_load(doc[start:doc.index("\n---\n", start)]).get("trigger_description") or "")
    assert "work view" in trigger and "--definition work-view" in trigger, (
        f"the tool entry's trigger_description does not name the work view and its flag: {trigger!r}")


# ---------------------------------------------------------------------------------------------------------------
# unittest classes
# ---------------------------------------------------------------------------------------------------------------

FIXTURE: list = []
BASES: list = []


def setUpModule():
    base = Path(tempfile.mkdtemp(prefix="f015d76b76e2-")).resolve()
    BASES.append(base)
    try:
        FIXTURE.append(FounderStudio(base))
    except BaseException:
        shutil.rmtree(base, ignore_errors=True)        # tearDownModule does not run after a failed setUpModule
        raise


def tearDownModule():
    for base in BASES:
        shutil.rmtree(base, ignore_errors=True)


class _Case(unittest.TestCase):
    def check(self, function):
        tmp = Path(tempfile.mkdtemp(prefix="case-", dir=BASES[0])).resolve()
        self.addCleanup(shutil.rmtree, tmp, True)
        function(FIXTURE[0], tmp)


class AgentAndFounderLabels(_Case):
    """What each label resolves to, through the agent-to-party reader and through the one principal resolver:
    Po answers to the first and not the second, the founder the reverse (the measurement behind ruling 1)."""

    def test_po_is_an_agent_the_resolver_does_not_know_and_the_founder_the_reverse(self):
        fx = FIXTURE[0]
        said = fx.ask_labels(fx.root, "po", fx.founder_slug, fx.founder_uid, NOBODY)
        self.assertEqual(said["po"], {"principal_for": fx.po_party, "resolver": None})
        for label in (fx.founder_slug, fx.founder_uid):
            self.assertTrue(str(said[label]["principal_for"]).startswith("refused: ValueError"), said[label])
            self.assertEqual(said[label]["resolver"], fx.founder_uid)
        self.assertTrue(str(said[NOBODY]["principal_for"]).startswith("refused: ValueError"), said[NOBODY])
        self.assertIsNone(said[NOBODY]["resolver"])

    def test_step0_the_projection_admits_the_founders_own_list_and_task(self):
        self.check(check_step0_the_projection_admits_the_founders_own_list_and_task)


class HumanViewer(_Case):
    """Ruling 1: principal_for first, the resolver for what it refuses, both named when both refuse."""

    def test_the_founder_by_slug_renders_her_page(self):
        self.check(check_the_founder_by_slug_renders_her_page)

    def test_the_founder_by_uid_renders_her_page(self):
        self.check(check_the_founder_by_uid_renders_her_page)

    def test_an_agent_label_renders_as_on_main(self):
        self.check(check_po_renders_as_on_main)

    def test_an_agent_keeps_his_party_when_a_principal_answers_to_his_label(self):
        self.check(check_po_keeps_his_party_when_a_principal_answers_to_po)

    def test_a_label_nobody_has_is_refused_naming_both_readers(self):
        self.check(check_a_label_nobody_has_is_refused_naming_both_readers)

    def test_an_agent_reader_failure_fails_closed_and_only_its_refusal_reaches_the_resolver(self):
        self.check(check_an_agent_reader_failure_fails_closed_and_only_its_refusal_reaches_the_resolver)


class HerOwnWork(_Case):
    """Ruling 2: her position beside the agents', through the one position reader; then the backlog."""

    def test_her_list_and_its_row_are_on_her_page_and_her_task_in_the_backlog(self):
        self.check(check_her_list_and_task_are_on_her_page)

    def test_with_no_agent_active_her_list_then_the_backlog(self):
        self.check(check_with_no_agent_active_her_list_then_the_backlog)

    def test_with_no_agent_and_no_list_she_is_told_then_the_backlog(self):
        self.check(check_with_no_agent_and_no_list_she_is_told_then_the_backlog)

    def test_a_list_the_projection_does_not_admit_stays_off_her_page(self):
        self.check(check_a_list_the_projection_does_not_admit_stays_off_her_page)

    def test_her_absent_line_only_where_nothing_else_stands(self):
        self.check(check_her_absent_line_only_where_nothing_else_stands)

    def test_an_inactive_agent_viewer_sees_his_own_list_once_beside_an_active_agent(self):
        self.check(check_an_inactive_agent_viewer_sees_his_own_list_once_beside_an_active_agent)

    def test_her_task_by_uid_is_in_the_backlog(self):
        self.check(check_her_task_by_uid_is_in_the_backlog)

    def test_her_list_is_the_same_by_slug_by_capitals_and_by_uid(self):
        self.check(check_her_list_is_the_same_by_slug_by_capitals_and_by_uid)

    def test_a_list_under_each_of_her_labels_is_shown_once_both_ways(self):
        self.check(check_a_list_under_each_of_her_labels_is_shown_once_both_ways)


class Banner(_Case):
    """Item 3: the projection's refusal, verbatim, on the page and in the output; nothing when nothing refused."""

    def test_the_banner_carries_the_projections_own_refusal(self):
        self.check(check_the_banner_carries_the_projections_own_refusal)

    def test_no_banner_when_the_projection_refuses_nothing(self):
        self.check(check_no_banner_when_the_projection_refuses_nothing)

    def test_the_banner_escapes_markup_and_the_output_carries_it_raw(self):
        self.check(check_the_banner_escapes_markup_and_the_output_carries_it_raw)


class ReleaseBoardDoesNotMove(_Case):
    """The release board renders through the same `_render_document`; it renders as on main."""

    def test_the_release_board_renders_as_on_main(self):
        self.check(check_the_release_board_renders_as_on_main)


class Trigger(_Case):
    """Item 1's trigger: the tool entry's own trigger_description (the catalog is generated from it)."""

    def test_the_trigger_names_the_work_view_and_its_flag(self):
        self.check(check_the_trigger_names_the_work_view)


# ---------------------------------------------------------------------------------------------------------------
# The controls and mutants (see the module docstring). Each: (kind, the checks that must fail, [(anchor, edit)],
# why).
# ---------------------------------------------------------------------------------------------------------------

#: The words the trigger gains (the tool entry's trigger_description), up to where main's trigger resumes.
TRIGGER_HEAD = ("Reach for this to render our work view (--definition work-view --as <viewer>, written to "
                "boards/local/work.html): what is next on each active agent's working list, and with "
                "--release-plan <uid> that release's direction and recent work")
RESOLVER_CALL = "        resolved = resolver._resolve_principal_uid(label, Path(studio_root))\n"
AGENT_FIRST = "        try:\n            return orient_boot_current.principal_for(studio_root, label), [label]\n"
OWN_POSITION = "        positions.update(found or ({} if positions else dict(asked[:1])))\n"
RECORD_LABELS = ("        return str(resolved), ([str(record[\"slug\"])] if record.get(\"slug\") else []) + "
                 "[str(resolved)]\n")
AGENT_POSITIONS = "    positions = {agent: list_rows.open_position(studio_root, agent) for agent in agents}\n"

MUTATIONS = {
    "c1-resolver-fallback-removed": ("control", (
        check_the_founder_by_slug_renders_her_page, check_the_founder_by_uid_renders_her_page), [(
        RESOLVER_CALL, "        resolved = None  # CONTROL: the resolver fallback removed\n")],
        "ruling 1's control: a label principal_for refuses never reaches _resolve_principal_uid"),
    "c2-viewer-position-removed": ("control", (check_her_list_and_task_are_on_her_page,), [(
        OWN_POSITION, "        pass  # CONTROL: the viewer's position removed\n")],
        "ruling 2's control: the viewer's own position does not join the positions"),
    "c3-agent-reader-errors-reach-the-resolver": ("control", (
        check_an_agent_reader_failure_fails_closed_and_only_its_refusal_reaches_the_resolver,), [
        ("        except ValueError as agent_refusal:\n",
         "        except Exception as agent_refusal:  # CONTROL: every agent-reader error goes on to the resolver\n"),
        ("            if type(agent_refusal) is not ValueError:\n                raise\n", "")],
        "Argus 3061's control: the catch around principal_for widened back to Exception"),
    "c4-inactive-agent-viewer-position-removed": ("control", (
        check_an_inactive_agent_viewer_sees_his_own_list_once_beside_an_active_agent,), [(
        OWN_POSITION, "        pass  # CONTROL: the viewer's position removed\n")],
        "Argus's gate of c2dd3528b: an inactive agent viewer's own position no longer joins the page"),
    "m1-banner-hand-written": ("mutant", (check_the_banner_carries_the_projections_own_refusal,), [(
        "viewer to see more, in the projection's own words: {refusal}\"",
        "viewer to see more, in the projection's own words: a group authority must be installed\"")],
        "the banner says a hand-written cause instead of the projection's Result.error"),
    "m2-banner-when-nothing-refused": ("mutant", (check_no_banner_when_the_projection_refuses_nothing,), [(
        "for refusal in getattr(viewer, \"refusals\", None) or []]",
        "for refusal in (getattr(viewer, \"refusals\", None) or [\"nothing was refused\"])]")],
        "a banner is shown on a page whose projection refused nothing"),
    "m3-banner-truncated": ("mutant", (check_the_banner_carries_the_projections_own_refusal,), [(
        "                self.refusals.append(str(result.error))\n",
        "                self.refusals.append(str(result.error)[:60])\n")],
        "the refusal is cut short, as why_unresolved cuts it at 240"),
    "m4-banner-on-the-page-only": ("mutant", (check_the_banner_carries_the_projections_own_refusal,), [(
        "        print(f\"work-view: {line}\")\n", "        pass  # MUTANT\n")],
        "the banner reaches the page and not the command's output"),
    "m5-banner-in-the-output-only": ("mutant", (check_the_banner_carries_the_projections_own_refusal,), [(
        "    if banner:\n        page.insert(banner_at, banner)\n",
        "    if False:  # MUTANT\n        page.insert(banner_at, banner)\n")],
        "the banner reaches the command's output and not the page"),
    "m6-banner-repeated": ("mutant", (check_the_banner_carries_the_projections_own_refusal,), [(
        "            if str(result.error) not in self.refusals:\n                self.refusals.append(str(result.error))\n",
        "            self.refusals.append(str(result.error))\n")],
        "every visible() call adds the same refusal again: one refusal, many banner lines"),
    "m7-release-board-moves": ("mutant", (check_the_release_board_renders_as_on_main, check_po_renders_as_on_main), [(
        "    if banner:\n        page.insert(banner_at, banner)\n",
        "    page.insert(banner_at, banner)\n")],
        "the (empty) banner is inserted on every page, the release board's included"),
    "m8-banner-from-why-unresolved": ("mutant", (check_the_banner_carries_the_projections_own_refusal,), [(
        "                self.refusals.append(str(result.error))\n",
        "                self.refusals.append(self.why_unresolved)\n")],
        "the banner is built from the renderer's own prefixed, truncated summary, not Result.error"),
    "m9-trigger-without-the-flag": ("mutant", (check_the_trigger_names_the_work_view,), [(
        "our work view (--definition work-view --as <viewer>,", "our work view (--as <viewer>,")],
        "the trigger names the work view but not --definition work-view"),
    "m10-trigger-reverted": ("mutant", (check_the_trigger_names_the_work_view,), [(
        TRIGGER_HEAD + "; and to re-render", "Reach for this to re-render")],
        "the trigger is the one on main"),
    "m11-resolver-first": ("mutant", (check_po_keeps_his_party_when_a_principal_answers_to_po,), [(
        AGENT_FIRST,
        "        try:\n            found = ViewerContext._principal_resolver()._resolve_principal_uid(label, Path(studio_root))\n"
        "            if found:\n                return found, [found]\n"
        "            return orient_boot_current.principal_for(studio_root, label), [label]\n")],
        "the agent path moved: the resolver is asked first and principal_for only after it"),
    "m12-uid-skips-the-resolver": ("mutant", (check_the_founder_by_uid_renders_her_page,), [(
        RESOLVER_CALL,
        "        resolved = None if all(c in \"0123456789abcdef\" for c in label) else "
        "resolver._resolve_principal_uid(label, Path(studio_root))\n")],
        "the slug reaches the resolver and the uid does not"),
    "m13-viewer-built-from-the-label": ("mutant", (check_the_founder_by_slug_renders_her_page,), [(
        "            self._viewer = vp.Viewer(principal_uid=principal)\n",
        "            self._viewer = vp.Viewer(principal_uid=as_agent)  # MUTANT\n")],
        "the label is resolved, and the projection is still asked with the label, not the principal"),
    "m14-viewer-position-replaces-the-agents": ("mutant", (check_her_list_and_task_are_on_her_page,), [(
        AGENT_POSITIONS, "    positions = {}  # MUTANT\n")],
        "the viewer's position replaces the active agents' instead of joining them"),
    "m15-stops-short-without-an-agent": ("mutant", (check_with_no_agent_active_her_list_then_the_backlog,), [(
        "    if not positions:\n", "    if not agents:  # MUTANT\n")],
        "the section still returns its null result when no agent is active, the viewer's list with it"),
    "m16-why-names-one-reader": ("mutant", (check_a_label_nobody_has_is_refused_naming_both_readers,), [(
        "f\"neither reader resolves {label!r}: orient_boot_current.principal_for refused it ({first}), \"",
        "f\"{label!r} is not resolved: \"")],
        "the both-refused text names the resolver alone"),
    "m17-why-not-shown": ("mutant", (check_a_label_nobody_has_is_refused_naming_both_readers,), [(
        "        entries.append((\"viewer\", f\"the viewer was not resolved: {why}\"))\n", "        pass  # MUTANT\n")],
        "why_unresolved stays unshown, as on main"),
    "m18-why-shown-for-a-resolved-viewer": ("mutant", (check_the_banner_carries_the_projections_own_refusal,), [(
        "    if why and getattr(viewer, \"_viewer\", None) is None:\n", "    if why:  # MUTANT\n")],
        "the viewer line is shown for a resolved viewer too, doubling a projection refusal"),
    "m19-slug-not-asked": ("mutant", (check_her_list_and_task_are_on_her_page,), [(
        RECORD_LABELS, "        return str(resolved), [str(resolved)]\n")],
        "her position is asked under the resolver's uid alone, not her record's slug"),
    "m20-typed-label-only": ("mutant", (check_her_list_is_the_same_by_slug_by_capitals_and_by_uid,
                                        check_a_list_under_each_of_her_labels_is_shown_once_both_ways), [(
        RECORD_LABELS, "        return str(resolved), [label]\n")],
        "her position is asked under the label as typed: the slug finds her list, the uid and capitals do not"),
    "m21-every-label-shown": ("mutant", (check_her_list_and_task_are_on_her_page,), [(
        OWN_POSITION, "        positions.update(dict(asked))\n")],
        "every label asked is shown, an empty position under her uid beside her found list"),
    "m22-no-line-when-nothing-stands": ("mutant", (check_with_no_agent_and_no_list_she_is_told_then_the_backlog,), [(
        OWN_POSITION, "        positions.update(found)\n")],
        "with no agent and no list of hers, nothing stands and the section stops short before the backlog"),
    "m23-w1-visibility-bypass": ("mutant", (check_a_list_the_projection_does_not_admit_stays_off_her_page,), [(
        "        return set(result.value)\n", "        return set(uids)  # MUTANT\n")],
        "Talos's w1: visible() hands back every uid asked, an 'own records' exception beside the projection"),
    "m24-w2-absent-line-beside-an-agent": ("mutant", (check_her_absent_line_only_where_nothing_else_stands,), [(
        OWN_POSITION, "        positions.update(found or dict(asked[:1]))\n")],
        "Talos's w2: her 'no working list' line is added beside the agents' positions too (the narrowing undone)"),
    "m25-w4-banner-unescaped": ("mutant", (check_the_banner_escapes_markup_and_the_output_carries_it_raw,), [(
        "role='status'>{html.escape(line)}</p>\"", "role='status'>{line}</p>\"")],
        "Talos's w4: the banner writes the refusal into the page as markup, not text"),
}


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _attempt(fx, base, check, tool_text) -> str:
    tmp = Path(tempfile.mkdtemp(prefix="control-", dir=base)).resolve()
    try:
        check(fx, tmp, tool_text)
        return "passed"
    except AssertionError as error:
        first = str(error).splitlines()[0][:240] if str(error) else ""
        return f"assertion: {first}"
    except unittest.SkipTest as skip:
        return f"skipped: {skip}"
    except Exception as error:  # noqa: BLE001 - a control that errors has not caught anything
        return f"error: {type(error).__name__}: {error}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def run_mutation(name: str, fx: FounderStudio) -> int:
    kind, checks, edits, why = MUTATIONS[name]
    print(f"{kind} {name}: {why}")
    real_before = _sha256(RENDERER.read_bytes())
    print(f"  real {RENDERER_REL}: sha256 {real_before}")
    try:
        original = RENDERER.read_text(encoding="utf-8")
        for check in checks:
            verdict = _attempt(fx, fx.base, check, original)
            print(f"  baseline {check.__name__}: {verdict}")
            if verdict != "passed":
                print(f"  CONTROL REFUSED: {check.__name__} is not green on the unmutated text")
                return 2
        mutated = original
        for anchor, edit in edits:
            hits = mutated.count(anchor)
            print(f"  anchor found {hits} time(s): {anchor[:90]!r}")
            if hits != 1:
                print(f"  CONTROL DID NOT APPLY: {name}")
                return 2
            mutated = mutated.replace(anchor, edit)
        if mutated == original:
            print(f"  CONTROL DID NOT APPLY: {name}: the edit changed nothing")
            return 2
        print(f"  mutation took: the copy's sha256 {_sha256(mutated.encode('utf-8'))}")
        verdicts = {check.__name__: _attempt(fx, fx.base, check, mutated) for check in checks}
        for check_name, verdict in verdicts.items():
            print(f"  mutated {check_name}: {verdict}")
        if any(v.startswith(("error", "skipped")) for v in verdicts.values()):
            print(f"ERROR {name}: a named check errored or skipped instead of failing by assertion")
            return 2
        missed = [n for n, v in verdicts.items() if v == "passed"]
        if missed:
            print(f"MISSED {name}: {missed} stayed green")
            return 0
        print(f"CAUGHT {name}: every named check red by assertion")
        return 1
    finally:
        after = _sha256(RENDERER.read_bytes())
        print(f"  real {RENDERER_REL}: sha256 {after} {'unchanged' if after == real_before else 'CHANGED'}")


def control_main(argv: list) -> int | None:
    if "--list-controls" in argv:
        for name, (kind, checks, _edits, why) in MUTATIONS.items():
            print(f"{name} ({kind}; {', '.join(c.__name__ for c in checks)}): {why}")
        return 0
    wanted = None
    if "--all-controls" in argv:
        wanted = list(MUTATIONS)
    elif "--control" in argv:
        index = argv.index("--control")
        if index + 1 >= len(argv) or argv[index + 1] not in MUTATIONS:
            print(f"CONTROL REFUSED: name one of {sorted(MUTATIONS)}")
            return 2
        wanted = [argv[index + 1]]
    if wanted is None:
        return None
    base = Path(tempfile.mkdtemp(prefix="f015d76b76e2-controls-")).resolve()
    try:
        fx = FounderStudio(base)
        verdicts = {}
        for name in wanted:
            verdicts[name] = run_mutation(name, fx)
            print()
    finally:
        shutil.rmtree(base, ignore_errors=True)
    words = {1: "CAUGHT", 0: "MISSED", 2: "COULD NOT AIM / ERROR"}
    print("summary:")
    for name, code in verdicts.items():
        print(f"  {words[code]:<22} {MUTATIONS[name][0]:<8} {name}")
    print(f"caught {sum(1 for c in verdicts.values() if c == 1)} of {len(verdicts)}")
    if len(wanted) == 1:
        return verdicts[wanted[0]]
    return 1 if all(code == 1 for code in verdicts.values()) else 0


if __name__ == "__main__":
    _code = control_main(sys.argv)
    if _code is not None:
        sys.exit(_code)
    unittest.main()
