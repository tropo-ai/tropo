#!/usr/bin/env python3
"""Post-upgrade self-diagnostic, dev-spec f0152d36c336: the acceptance suite.

One class per automated criterion, named as the spec's verify commands name them:

    python3 -B vault/tools/tests/test_post_upgrade_diagnostic.py <Class> -v

STEP A, PHASE 1 (Talos T110, builder D1) shipped `RecoveryReadersProbe`: AC5's "adapter's own
test" for exercise C's read-only flag on tropo-compact-continue.py,
`--probe-recovery-readers --agent <owner> --json`. PHASE 2 adds the tool and its lib, and the
criterion classes for AC1, AC3, AC4, AC5 and AC6 (`PrimitivesAreShippedInstruments`,
`OneDeterministicVerdict`, `BoundaryOnEveryVerdict`, `BatteryExercisesAsWritten`,
`ChildEnvironmentScrubbed`), after the phase-2 section header below. AC2, AC7 and AC8 arrive in
later phases and are deliberately ABSENT here, not stubbed: an empty class that passes is a
criterion reporting green for work nobody did.

THE FIXTURE is a scratch Studio that does what the battery's exercise A does, for real:
test_list_first_build.ListStudio (a real, unmocked mint of `type: list`), plus the spec's
fixture actor file byte for byte (one unified entry with `agent:` and `party_uid:`) and the v2
event cutover marker (test_customer_event_bus.plant_v2_marker), so `add` records its event and
exits 0. The list is made by the real tropo-list.py running exercise A's eight commands as the
battery writes them. Never a hand-built list file: the dominant defect family here is a fixture
in the reader's own shape.

THE EXPECTED VALUES are the battery's own (f015528c8005, exercise C), never derived from the
adapter's output: found with the list's uid, open_count 1, one item probe-open on the list's
own record, basis_state unconfirmed, provenance recorded with an event and a change_id; absent
for the owner plus '-absent'; unreadable after one appended line 'not-json', the bytes restored
in a finally, as the diagnostic will do; and the print rule on the battery's synthetic
fixture, printed DRAINED_PRINT_CAP (read from the tool) and withheld exactly history 1 and
overflow 1.

Every child runs as the battery says: no GIT_*, TROPO_*, CLAUDE_ENV_FILE, PYTHONPATH or
PYTHONOPTIMIZE inherited; PYTHONOPTIMIZE=0, PYTHONDONTWRITEBYTECODE=1, TROPO_TELEMETRY_ROOT
under this suite's own scratch root (outside the fixture) and TROPO_ORIGIN=test.

The named controls for this class: tests/acceptance_control_post_upgrade_diagnostic.py.
"""
from __future__ import annotations

import ast
import atexit
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
for _p in (str(TOOLS), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from lib import tool_log  # noqa: E402  is_observational, read from its one declared home
from test_customer_event_bus import plant_v2_marker  # noqa: E402
from test_list_first_build import ListStudio  # noqa: E402

TOOL_NAME = "tropo-compact-continue.py"
FLAG = "--probe-recovery-readers"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _snapshot_imports() -> dict:
    """The import state a class must leave as it found it: sys.path, the `lib` package and
    every `lib.*` module (with the package's own attributes and search path). A test that runs
    a shipped tool IN PROCESS against a scratch Studio puts that Studio's vault/tools first on
    sys.path and binds `lib.*` to its copy; once the scratch Studio is deleted, the next test to
    `from lib import event_identity` gets a module whose sibling files are gone (f0157ea8fcf0)."""
    lib = sys.modules.get("lib")
    return {"path": list(sys.path),
            "modules": {k: v for k, v in sys.modules.items() if k == "lib" or k.startswith("lib.")},
            "lib_attrs": set(vars(lib)) if lib is not None else set(),
            "lib_path": list(getattr(lib, "__path__", [])) if lib is not None else []}


def _restore_imports(snap: dict) -> None:
    sys.path[:] = snap["path"]
    for name in [k for k in sys.modules if (k == "lib" or k.startswith("lib."))
                 and k not in snap["modules"]]:
        del sys.modules[name]
    sys.modules.update(snap["modules"])
    lib = snap["modules"].get("lib")
    if lib is not None:
        for attr in set(vars(lib)) - snap["lib_attrs"]:
            delattr(lib, attr)
        lib.__path__[:] = snap["lib_path"]


#: This tree's tool, in process: the reader's own dict to compare with, and DRAINED_PRINT_CAP.
CC = _load("post_upgrade_diagnostic_compact_continue", TOOLS / TOOL_NAME)

#: The spec's fixture actor (Implementation Contract, "Fixture actor"), byte for byte.
ACTOR = "upgrade-probe-actor"
ACTOR_REL = "vault/agents/0f0f0f0f0f0f.md"
ACTOR_TEXT = "---\nagent: upgrade-probe-actor\nparty_uid: 0f0f0f0f0f0f\n---\n"
#: A fresh, unregistered probe owner with no working list (battery, "Before starting" item 4).
OWNER = "upgrade-probe-20261007-d1"

#: What the probe may call, by the tool's own names: main, its own function, the root check,
#: and the two readers with the helpers they call. In the never-reached run every OTHER
#: function the tool defines, and every function of lib/lifecycle_target, raises.
PROBE_MAY_CALL = ("main", "probe_recovery_readers", "resolve_studio_root", "working_todo",
                  "with_handle_state", "bound_drained", "parse_stamp", "event_stamp",
                  "withheld_why")
#: The probe's own flags; every other flag main's parser defines must be refused beside it.
PROBE_OWN_FLAGS = (FLAG, "--agent", "--json", "--studio")

#: Runs the fixture's tool with paths patched, in a child, then exits with main's return.
#: mode "never-reached": every function outside PROBE_MAY_CALL raises PatchedPathReached, a
#: BaseException no `except Exception` on the way can swallow. mode "reader:<name>": that
#: one reader raises an ordinary RuntimeError, as a broken reader would.
DRIVER = r'''
import importlib.util, inspect, json, sys
tool, mode, allowed, argv = sys.argv[1], sys.argv[2], json.loads(sys.argv[3]), sys.argv[4:]
spec = importlib.util.spec_from_file_location("probe_under_patch", tool)
cc = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = cc
spec.loader.exec_module(cc)


class PatchedPathReached(BaseException):
    pass


def stopper(message, kind):
    def stop(*_args, **_kwargs):
        raise kind(message)
    return stop


if mode == "never-reached":
    patched = []
    for owner, prefix in ((cc, ""), (cc.targets, "targets.")):
        for name, obj in sorted(vars(owner).items()):
            if (inspect.isfunction(obj) and obj.__module__ == owner.__name__
                    and prefix + name not in allowed):
                setattr(owner, name, stopper("PATCHED PATH REACHED: " + prefix + name,
                                             PatchedPathReached))
                patched.append(prefix + name)
    print("PATCHED: " + ",".join(patched), file=sys.stderr)
else:
    name = mode.split(":", 1)[1]
    if not inspect.isfunction(getattr(cc, name, None)):
        print("PATCH TARGET MISSING: " + name, file=sys.stderr)
        sys.exit(97)
    setattr(cc, name, stopper("fixture: " + name + " raised", RuntimeError))
sys.exit(cc.main(argv))
'''


def child_env(telemetry) -> dict:
    """The battery's child environment. `telemetry` None leaves the tool-call log unredirected,
    as an operator running the flag by hand in their own Studio would."""
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("GIT_", "TROPO_"))
           and k not in ("CLAUDE_ENV_FILE", "PYTHONPATH", "PYTHONOPTIMIZE")}
    env.update(PYTHONOPTIMIZE="0", PYTHONDONTWRITEBYTECODE="1")
    if telemetry is not None:
        env.update(TROPO_TELEMETRY_ROOT=str(telemetry), TROPO_ORIGIN="test")
    return env


def inventory(root: Path, *, observational: bool = False) -> dict:
    """AC2's scope: the sha256 of every regular file under `root` outside .git/ and every
    node_modules/, and (unless `observational`) outside lib/tool_log.is_observational. A
    symlink is recorded by its link text and never followed."""
    out = {}
    for dirpath, dirnames, filenames in os.walk(root):
        here = Path(dirpath)
        kept = []
        for name in dirnames:
            rel = (here / name).relative_to(root).as_posix()
            if name == "node_modules" or rel == ".git":
                continue
            if (here / name).is_symlink():
                if observational or not tool_log.is_observational(rel):
                    out[rel] = "link:" + os.readlink(here / name)
                continue
            kept.append(name)
        dirnames[:] = kept
        for name in filenames:
            path = here / name
            rel = path.relative_to(root).as_posix()
            if not observational and tool_log.is_observational(rel):
                continue
            out[rel] = ("link:" + os.readlink(path) if path.is_symlink()
                        else hashlib.sha256(path.read_bytes()).hexdigest())
    return out


def changed(before: dict, after: dict) -> list:
    return sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))


def _main_flags() -> list:
    """(flag, kind, value args) for every flag main's parser defines that is not the probe's
    own, read from the tool's source: the complete set, never a list kept beside this test.
    kind is "switch" (store_true), "choice" (the first choice given) or "free" (any value)."""
    tree = ast.parse((TOOLS / TOOL_NAME).read_text(encoding="utf-8"))
    main = next(node for node in tree.body
                if isinstance(node, ast.FunctionDef) and node.name == "main")
    found = []
    for node in ast.walk(main):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "add_argument" and node.args
                and isinstance(node.args[0], ast.Constant)):
            continue
        flag = node.args[0].value
        if flag in PROBE_OWN_FLAGS:
            continue
        kwargs = {kw.arg: kw.value for kw in node.keywords}
        action = kwargs.get("action")
        if isinstance(action, ast.Constant) and action.value == "store_true":
            found.append((flag, "switch", ()))
        elif isinstance(kwargs.get("choices"), (ast.Tuple, ast.List)):
            found.append((flag, "choice", (kwargs["choices"].elts[0].value,)))
        else:
            found.append((flag, "free", ("X1",)))
    return found


def other_flags() -> list:
    """(flag, value args) for every other flag main's parser defines."""
    return [(flag, value) for flag, _kind, value in _main_flags()]


def valued_flags() -> list:
    """The other flags that take a free value: the ones a falsy value can be given to."""
    return [flag for flag, kind, _value in _main_flags() if kind == "free"]


class RecoveryReadersProbe(unittest.TestCase):
    """AC5, the adapter's own test: `--probe-recovery-readers` gives the battery's three C
    outcomes and bounded counts, prints the reader's own dict, reaches no fetch, drain or
    continuation, writes nothing but its tool_run lines, refuses what it must, and never turns
    a reader that raised into a success."""

    @classmethod
    def setUpClass(cls):
        # First, so it runs LAST of the class cleanups: after the scratch Studio is deleted, the
        # import state that in-process reader calls bound to it goes back as it was (f0157ea8fcf0).
        cls.addClassCleanup(_restore_imports, _snapshot_imports())
        cls.scratch = Path(tempfile.mkdtemp(prefix="post-upgrade-probe-")).resolve()
        cls.addClassCleanup(shutil.rmtree, cls.scratch, True)
        cls.telemetry = cls.scratch / "telemetry"
        cls.telemetry.mkdir()
        cls.fixture = ListStudio()
        cls.addClassCleanup(cls.fixture.close)
        cls.root = cls.fixture.root
        actor = cls.root / ACTOR_REL
        actor.parent.mkdir(parents=True, exist_ok=True)
        actor.write_text(ACTOR_TEXT, encoding="utf-8")
        (cls.root / "vault" / "events").mkdir(parents=True, exist_ok=True)
        plant_v2_marker(cls.root)
        cls.list_uid = cls._exercise_a()
        cls._runs = None

    # -- the children -------------------------------------------------------- #
    @classmethod
    def _tool(cls, name, *args, env=None) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-B", str(cls.root / "vault" / "tools" / name),
                               *args], cwd=str(cls.root), capture_output=True, text=True,
                              env=env if env is not None else child_env(cls.telemetry),
                              timeout=300)

    @classmethod
    def probe(cls, *args, env=None) -> subprocess.CompletedProcess:
        return cls._tool(TOOL_NAME, FLAG, *args, env=env)

    @classmethod
    def patched(cls, mode, *args) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-B", "-c", DRIVER,
                               str(cls.root / "vault" / "tools" / TOOL_NAME), mode,
                               json.dumps(PROBE_MAY_CALL), *args],
                              cwd=str(cls.root), capture_output=True, text=True,
                              env=child_env(cls.telemetry), timeout=300)

    @classmethod
    def _exercise_a(cls) -> str:
        """Exercise A's eight commands as the battery writes them; the uid is read from new's
        own '[DONE] list <uid>' line, never invented."""
        new = cls._tool("tropo-list.py", "new", "--title", "Upgrade machinery scratch list",
                        "--as", OWNER, "--author", ACTOR, "--kind", "working")
        first = (new.stdout.splitlines() or [""])[0]
        if new.returncode != 0 or not first.startswith("[DONE] list "):
            raise AssertionError(f"fixture: exercise A's new exited {new.returncode}:\n"
                                 f"{new.stdout}\n{new.stderr}")
        uid = first.split()[2]
        for argv in (
            ("add", uid, "--item-id", "probe-done", "--text", "Upgrade test row", "--as", ACTOR),
            ("done", uid, "probe-done", "--as", ACTOR, "--reason", "Upgrade exercise completed"),
            ("show", uid),
            ("drop", uid, "probe-done", "--as", ACTOR, "--reason", "End scratch row exercise"),
            ("show", uid),
            ("add", uid, "--item-id", "probe-open", "--record", uid, "--text",
             "Open recovery probe; this row references its scratch list", "--as", ACTOR),
            ("render", uid),
        ):
            done = cls._tool("tropo-list.py", *argv)
            if done.returncode != 0:
                raise AssertionError(f"fixture: exercise A's {argv[0]} exited "
                                     f"{done.returncode}:\n{done.stdout}\n{done.stderr}")
        return uid

    @classmethod
    def runs(cls) -> dict:
        """The three runs AC5 names, once: each between two inventories of the fixture's
        non-observational bytes, beside the reader's own dict for the same state, read in
        process. The unreadable run appends one line to the list file and restores its bytes
        in a finally, as the diagnostic will."""
        if cls._runs is None:
            data = cls.root / "vault" / "lists" / f"{cls.list_uid}.jsonl"
            saved = data.read_bytes()
            runs = {}

            def one(name, owner):
                before = inventory(cls.root)
                done = cls.probe("--agent", owner, "--json")
                after = inventory(cls.root)
                reader = json.loads(json.dumps(CC.working_todo(cls.root, owner)))
                runs[name] = {"proc": done, "before": before, "after": after, "reader": reader}

            one("found", OWNER)
            one("absent", OWNER + "-absent")
            try:
                data.write_bytes(saved + b"not-json\n")
                one("unreadable", OWNER)
            finally:
                data.write_bytes(saved)
            runs["restored"] = data.read_bytes() == saved
            cls._runs = runs
        return cls._runs

    # -- reading a run ------------------------------------------------------- #
    def document(self, proc, label) -> dict:
        """The run's stdout as exactly one JSON object, or an assertion failure naming it."""
        try:
            doc = json.loads(proc.stdout)
        except ValueError as exc:
            self.fail(f"{label}: stdout is not exactly one JSON object ({exc}); exit "
                      f"{proc.returncode}\nstdout: {proc.stdout[-1500:]!r}\n"
                      f"stderr: {proc.stderr[-1500:]}")
        self.assertIsInstance(doc, dict, f"{label}: stdout is JSON but not one object: {doc!r}")
        return doc

    def succeeded(self, proc, label) -> dict:
        doc = self.document(proc, label)
        self.assertEqual(proc.returncode, 0, f"{label}: the probe exited {proc.returncode}\n"
                                             f"{proc.stderr[-1500:]}")
        self.assertEqual((doc.get("status"), doc.get("raised")), ("read", {}),
                         f"{label}: both readers returned, so the status is read: {doc}")
        return doc

    # -- the battery's three outcomes ------------------------------------------ #
    def test_found_is_the_battery_expectation(self):
        doc = self.succeeded(self.runs()["found"]["proc"], "found")
        position = doc.get("working_position") or {}
        self.assertEqual(position.get("outcome"), "found", position)
        self.assertEqual(position.get("uid"), self.list_uid, position)
        self.assertEqual(position.get("open_count"), 1, position)
        items = position.get("items") or []
        self.assertEqual(len(items), 1, items)
        row = items[0]
        self.assertEqual(row.get("item_id"), "probe-open", row)
        self.assertEqual(row.get("item_record"), self.list_uid, row)
        self.assertEqual(row.get("basis_state"), "unconfirmed", row)
        provenance = row.get("provenance") or {}
        self.assertEqual(provenance.get("state"), "recorded", row)
        self.assertTrue(provenance.get("event") and provenance.get("change_id"), row)

    def test_absent_for_the_owner_plus_absent(self):
        doc = self.succeeded(self.runs()["absent"]["proc"], "absent")
        outcome = (doc.get("working_position") or {}).get("outcome")
        self.assertEqual(outcome, "absent", f"the owner plus '-absent' read as {outcome!r}")

    def test_unreadable_after_one_appended_line(self):
        runs = self.runs()
        doc = self.succeeded(runs["unreadable"]["proc"], "unreadable")
        outcome = (doc.get("working_position") or {}).get("outcome")
        self.assertEqual(outcome, "unreadable",
                         f"the list with one appended 'not-json' line read as {outcome!r}")
        self.assertTrue(runs["restored"], "the list file's bytes were not restored")

    def test_working_position_is_the_readers_own_dict(self):
        for name in ("found", "absent", "unreadable"):
            with self.subTest(run=name):
                run = self.runs()[name]
                doc = self.document(run["proc"], name)
                self.assertEqual(doc.get("working_position"), run["reader"],
                                 f"{name}: working_position is not working_todo's own dict, "
                                 f"unchanged")

    def test_bounded_counts_on_every_run(self):
        cap = CC.DRAINED_PRINT_CAP
        for name in ("found", "absent", "unreadable"):
            with self.subTest(run=name):
                doc = self.document(self.runs()[name]["proc"], name)
                self.assertEqual(doc.get("bound_drained"),
                                 {"printed": cap, "cap": cap,
                                  "withheld": {"history": 1, "overflow": 1}},
                                 f"{name}: the print rule on the battery's synthetic fixture")

    # -- read-only ------------------------------------------------------------- #
    def test_nothing_but_observational_bytes_change(self):
        for name in ("found", "absent", "unreadable"):
            with self.subTest(run=name):
                run = self.runs()[name]
                # Equal bytes are also what a run that read nothing leaves: it must have read.
                self.succeeded(run["proc"], name)
                self.assertEqual(changed(run["before"], run["after"]), [],
                                 f"{name}: the probe changed non-observational bytes")

    def test_its_only_writes_are_the_tool_run_lines(self):
        own = self.scratch / "telemetry-own"
        own.mkdir()
        done = self.probe("--agent", OWNER, "--json", env=child_env(own))
        self.succeeded(done, "redirected")
        rows = [line["row"] for line in tool_log.read_log(own / "tool-log")["lines"]]
        begins = [r for r in rows if r["k"] == "begin" and r.get("tool") == TOOL_NAME]
        self.assertEqual(len(begins), 1, f"one begin line for the probe's call: {rows}")
        ends = [(r["out"], r["exit"]) for r in rows if r["k"] == "end" and r["i"] == begins[0]["i"]]
        self.assertEqual(ends, [("succeeded", 0)], f"its end line: {rows}")
        # Unredirected, as an operator runs it by hand: the lines land in the Studio, and only
        # under Rule 16's declared paths.
        before = inventory(self.root, observational=True)
        done = self.probe("--agent", OWNER, "--json", env=child_env(None))
        after = inventory(self.root, observational=True)
        self.succeeded(done, "unredirected")
        moved = changed(before, after)
        self.assertTrue(moved, "an unredirected run wrote no tool_run line at all")
        self.assertEqual([p for p in moved if not tool_log.is_observational(p)], [],
                         f"an unredirected run wrote outside the observational paths: {moved}")

    def test_never_reaches_fetch_drain_or_continuation(self):
        # The patch bites: without the flag, the same driver reaches the continuation and stops.
        plain = self.patched("never-reached", "--agent", OWNER, "--json")
        self.assertNotEqual(plain.returncode, 0, plain.stdout + plain.stderr)
        self.assertIn("PATCHED PATH REACHED: continue_session", plain.stderr, plain.stderr[-1500:])
        patched = next((line for line in plain.stderr.splitlines() if line.startswith("PATCHED: ")),
                       "")
        for name in ("git_state", "run", "drain_events", "continue_session", "attest_reads",
                     "save_recovery_packet", "born_row", "targets.bind"):
            self.assertIn(name, patched.split(": ", 1)[-1].split(","), f"{name} was not patched")
        done = self.patched("never-reached", FLAG, "--agent", OWNER, "--json")
        reached = [line for line in done.stderr.splitlines() if "PATCHED PATH REACHED" in line]
        self.assertEqual(reached, [], "the probe reached a path it must never reach")
        doc = self.succeeded(done, "never-reached")
        found = self.document(self.runs()["found"]["proc"], "found")
        self.assertEqual(doc, found, "with every other path raising, the probe printed something "
                                     "other than its unpatched document")

    def test_without_json_it_is_the_same_read_and_nothing_else(self):
        """Talos T110's MD12: a guard that fires only beside --json lets the read-only flag fall
        into main's continuation. Without --json: the one JSON object, exit 0, nothing reached."""
        done = self.patched("never-reached", FLAG, "--agent", OWNER)
        reached = [line for line in done.stderr.splitlines() if "PATCHED PATH REACHED" in line]
        self.assertEqual(reached, [], "without --json the probe reached a path it must never reach")
        doc = self.succeeded(done, "without --json")
        found = self.document(self.runs()["found"]["proc"], "found")
        self.assertEqual(doc, found, "without --json the probe printed another document")

    # -- refusals and failures ------------------------------------------------- #
    def test_a_root_that_is_not_a_studio_is_refused(self):
        """Talos T110's MD9: --studio naming a folder with no vault/ is refused, exit 2, with
        resolve_studio_root's own reason, and nothing is read there."""
        bare = self.scratch / "not-a-studio"
        bare.mkdir(exist_ok=True)
        done = self.probe("--agent", OWNER, "--json", "--studio", str(bare))
        doc = self.document(done, "not a Studio")
        self.assertEqual(done.returncode, 2, f"a root with no vault/ was read: {doc}")
        self.assertEqual(doc.get("status"), "refused", doc)
        self.assertEqual(doc.get("reason"), f"not a Studio root (no vault/): {bare.resolve()}", doc)
        self.assertNotIn("working_position", doc, "a refusal ran the readers")

    def test_a_falsy_value_beside_it_is_still_refused(self):
        """Talos T110's MD11: beside the probe, a flag given an empty value is still given. Every
        free-value flag of main's parser, from its source, with ''."""
        flags = valued_flags()
        self.assertGreaterEqual(len(flags), 2, f"main's free-value flags, from its source: {flags}")
        for flag in flags:
            with self.subTest(flag=flag):
                done = self.probe("--agent", OWNER, "--json", flag, "")
                doc = self.document(done, f"{flag} ''")
                self.assertEqual(done.returncode, 2, f"{flag} '' ran beside the probe: {doc}")
                self.assertEqual(doc.get("status"), "refused", doc)
                self.assertIn(flag, doc.get("reason") or "", doc)
                self.assertNotIn("working_position", doc, "a refusal ran the readers")

    def test_a_missing_agent_is_refused(self):
        for args in ((), ("--agent", ""), ("--agent", "   ")):
            with self.subTest(args=args):
                done = self.probe(*args, "--json")
                doc = self.document(done, f"agent {args}")
                self.assertEqual(done.returncode, 2, f"accepted a probe with no --agent: {doc}")
                self.assertEqual(doc.get("status"), "refused", doc)
                self.assertIn("--agent", doc.get("reason") or "", doc)
                self.assertNotIn("working_position", doc, "a refusal ran the readers")

    def test_any_other_flag_beside_it_is_refused(self):
        flags = other_flags()
        self.assertGreaterEqual(len(flags), 6, f"main's other flags, from its source: {flags}")
        for flag, value in flags:
            with self.subTest(flag=flag):
                done = self.probe("--agent", OWNER, "--json", flag, *value)
                doc = self.document(done, flag)
                self.assertEqual(done.returncode, 2, f"{flag} ran beside the probe: {doc}")
                self.assertEqual(doc.get("status"), "refused", doc)
                self.assertIn(flag, doc.get("reason") or "", doc)
                self.assertNotIn("working_position", doc, "a refusal ran the readers")

    def test_a_reader_that_raises_is_never_a_success(self):
        for reader, key, other in (("working_todo", "working_position", "bound_drained"),
                                   ("bound_drained", "bound_drained", "working_position")):
            with self.subTest(reader=reader):
                done = self.patched(f"reader:{reader}", FLAG, "--agent", OWNER, "--json")
                doc = self.document(done, reader)
                self.assertEqual(done.returncode, 1,
                                 f"{reader} raised and the probe exited {done.returncode}: {doc}")
                self.assertEqual(doc.get("status"), "reader-raised", doc)
                self.assertEqual(sorted(doc.get("raised") or {}), [reader], doc)
                self.assertIn(f"RuntimeError: fixture: {reader} raised", doc["raised"][reader])
                self.assertIsNone(doc.get(key), doc)
                self.assertIsNotNone(doc.get(other), f"the other reader did not run: {doc}")


# =============================================================================
# Step A, phase 2: the tool, its lib and the six primitives (AC1, AC3, AC4, AC5, AC6).
#
# ONE BASE STUDIO per module, built from this tree's own files (the top-level tools and lib/,
# vault/capsules, vault/schema, requirements.txt, .tropo without this Studio's identity) and
# given its identity by the REAL genesis (tropo-rebuild-index.py --apply). Every run copies it
# to a variant and seeds that variant with one named defect in a real instrument, as a real
# hand would leave it; the list and its events are always made by the real writers.
#
# SUBSTRATE. On a Studio assembled this way the real validator is RED (missing root docs,
# templates and boot sources a full Studio carries) and costs ~42 s, almost all of it
# check_release_event_writers parsing every .py. So the variants whose subject is not
# SUBSTRATE run the REAL tropo-test.py over the real tropo-validate.py seeded at its __main__
# guard to print one known Summary (see VALIDATOR_KNOWN_SUMMARY), after the precedent
# test_box_self_test_three_outcomes.py set; one run keeps the validator unseeded and reads its
# real RED. The timeout run seeds a hanging PREFLIGHT (see SLEEPER).
#
# Every run goes through the fixture's OWN copy of the tool, without -B and without
# PYTHONDONTWRITEBYTECODE, so the bytecode pin is exercised on every run; the fixture's whole
# tree is hashed before and after each.
# =============================================================================

DIAGNOSTIC = "tropo-post-upgrade-diagnostic.py"
TREE = TOOLS.parents[1]
#: The spec's own lists (AC1 and AC3), the oracle the lib is compared with.
SPEC_IDS = ["A", "B", "C", "PREFLIGHT", "SUBSTRATE", "IMPORTS"]
SPEC_REASONS = {"actor-unresolved", "probe-owner-occupied", "copy-refused", "timeout",
                "not-initialized", "instrument-absent"}
SPEC_EXIT = {"PASS": 0, "FAIL": 1, "UNAVAILABLE": 3}
#: What AC3 lets differ between two runs on one Studio: timestamps, durations, the scratch
#: path, the minted list uid, event ids, and the raw outputs that embed them.
SPEC_VOLATILE = {"started_at", "finished_at", "seconds", "scratch_root", "list_uid",
                 "matched_event", "stdout", "stderr", "stdout_sha256", "stderr_sha256"}
#: The flags the spec's command names (Implementation Contract, Command). No other.
SPEC_FLAGS = {"--as", "--receipt", "--studio", "--json"}

#: The seed that gives SUBSTRATE a known answer: the REAL tropo-validate.py, whose run as a
#: script prints one known Summary (YELLOW: 0 failed, 3 warnings) under the REAL tropo-test.py,
#: the precedent tests/test_box_self_test_three_outcomes.py set. Only the __main__ guard is
#: seeded: the module itself stays real, because lib/normalized_body_hash.py IMPORTS it for
#: body_sha256 on tropo-list's mint path (a whole stand-in file exited at import and turned
#: exercise A's `new` into a silent exit 0; measured while building this suite).
VALIDATOR_GUARD = "if __name__ == '__main__':\n    try:\n        from lib import tool_run"
VALIDATOR_KNOWN_SUMMARY = ("if __name__ == '__main__':\n"
                           "    print('Summary: 12 passed, 0 failed, 3 warnings')\n"
                           "    sys.exit(0)\n"
                           "    try:\n        from lib import tool_run")

ENV_PRINTER = '''#!/usr/bin/env python3
"""Test fixture: stands in for the import scanner and prints what a child sees: its
environment, its cwd, its own path, every symlink under its cwd, and every entry under its
cwd named .git or node_modules. A JSON object."""
import json, os
links, excluded = {}, []
for dirpath, dirnames, filenames in os.walk("."):
    for name in dirnames + filenames:
        path = os.path.join(dirpath, name)
        if os.path.islink(path):
            links[os.path.relpath(path, ".")] = os.readlink(path)
        if name in (".git", "node_modules"):
            excluded.append(os.path.relpath(path, "."))
print(json.dumps({"environ": dict(os.environ), "cwd": os.getcwd(),
                  "file": os.path.abspath(__file__), "links": links,
                  "excluded_present": sorted(excluded), "anomaly_detected": False}))
'''

#: The import scanner's and preflight's __main__ guards: a seed goes inside, never over the file.
SCAN_GUARD = "if __name__ == '__main__':\n    try:\n        from lib import tool_run"


def _scan_answers(text: str, code: int):
    """Seed: the import scanner, run as a script, prints `text` and exits `code`."""
    return lambda root: _replace_once(
        root / "vault/tools/tropo-scan-import-state.py", SCAN_GUARD,
        "if __name__ == '__main__':\n    print(%r)\n    __import__('sys').exit(%d)\n"
        "    try:\n        from lib import tool_run" % (text, code))


def _preflight_exits(code: int):
    """Seed: tropo-preflight, run as a script, exits `code` at once."""
    return lambda root: _replace_once(
        root / "vault/tools/tropo-preflight.py",
        'if __name__ == "__main__":\n    try:\n        try:\n            from lib import tool_run',
        'if __name__ == "__main__":\n    __import__("sys").exit(%d)\n'
        '    try:\n        try:\n            from lib import tool_run' % code)

#: AC3's "primitive that sleeps past a lowered timeout", seeded as PREFLIGHT: run as a script it
#: hangs, and a child it started holds the same stdout, so only a kill of the whole process
#: group ends the read. (The real tropo-test captures its validator's output itself, so a
#: timed-out SUBSTRATE cannot tell a group kill from a pid kill; measured: that mutant
#: survived.) Seeded INSIDE the __main__ guard only: tropo-validate.py and
#: tropo-rebuild-index.py IMPORT tropo-preflight.py at their entry, and a whole-file sleeper
#: made every one of those imports sleep (measured: the class took 261 s instead of 30).
PREFLIGHT_GUARD = 'if __name__ == "__main__":\n    try:\n        try:\n            from lib import tool_run'
PREFLIGHT_HANGS = ('if __name__ == "__main__":\n'
                   '    __import__("subprocess").Popen([sys.executable, "-c", '
                   '"import time; time.sleep(60)", __import__("os").getcwd()])\n'
                   '    __import__("time").sleep(60)\n'
                   '    try:\n        try:\n            from lib import tool_run')

_STATE = {"scratch": None, "base": None, "runs": {}}


def _scratch() -> Path:
    if _STATE["scratch"] is None:
        _STATE["scratch"] = Path(tempfile.mkdtemp(prefix="post-upgrade-diagnostic-tests-")).resolve()
        atexit.register(shutil.rmtree, str(_STATE["scratch"]), True)
    return _STATE["scratch"]


def _pud():
    """The lib under test, imported when a test needs it, so a tree without it fails by
    assertion rather than erroring at import."""
    try:
        return importlib.import_module("lib.post_upgrade_diagnostic")
    except ImportError as exc:
        raise AssertionError(f"lib/post_upgrade_diagnostic.py is not importable: {exc}")


def _tool_module():
    path = TOOLS / DIAGNOSTIC
    if not path.is_file():
        raise AssertionError(f"{DIAGNOSTIC} is not in this tree")
    return _load("post_upgrade_diagnostic_tool_under_test", path)


def _replace_once(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        raise AssertionError(f"fixture seed: {old!r} occurs {text.count(old)} times in {path.name}")
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def _tree(root: Path) -> dict:
    """Every file under root by sha256 (a symlink by its link text, never followed)."""
    out = {}
    for dirpath, dirnames, filenames in os.walk(root):
        here = Path(dirpath)
        for name in dirnames + filenames:
            path = here / name
            rel = path.relative_to(root).as_posix()
            if path.is_symlink():
                out[rel] = "link:" + os.readlink(path)
            elif path.is_file():
                try:
                    out[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
                except OSError as exc:
                    out[rel] = f"unreadable:{type(exc).__name__}"
    return out


def _assemble(root: Path) -> None:
    """A box-shaped tree from this tree's files: the top-level tools and lib/, the capsules, the
    schema, requirements.txt and .tropo without this Studio's identity, cutover marker, cache or
    flags, and the empty folders a box ships. No index, no identity, no actor: what a release box
    carries, in the parts the diagnostic reads. The base Studio is this plus genesis and the
    actor; ReleaseGateRunsIt's fixture boxes are this alone."""
    (root / "vault" / "tools").mkdir(parents=True)
    for path in TOOLS.glob("*.py"):
        shutil.copy2(path, root / "vault" / "tools" / path.name)
    skip = shutil.ignore_patterns("__pycache__")
    shutil.copytree(TOOLS / "lib", root / "vault" / "tools" / "lib", ignore=skip)
    shutil.copytree(TREE / "vault" / "capsules", root / "vault" / "capsules", ignore=skip)
    shutil.copytree(TREE / "vault" / "schema", root / "vault" / "schema", ignore=skip)
    shutil.copy2(TREE / "requirements.txt", root / "requirements.txt")
    shutil.copytree(TREE / ".tropo", root / ".tropo", ignore=shutil.ignore_patterns(
        "studio-identity.md", "event-streams-v2.enabled", "cache", "flags", "__pycache__"))
    for rel in ("vault/files", "vault/agents", "vault/events", "vault/lists"):
        (root / rel).mkdir(parents=True, exist_ok=True)


def _base() -> Path:
    """The base fixture Studio: this tree's files, identity by the real genesis, the spec's
    fixture actor planted after it."""
    if _STATE["base"] is None:
        root = _scratch() / "base" / "studio"
        _assemble(root)
        genesis = subprocess.run(
            [sys.executable, "-B", str(root / "vault" / "tools" / "tropo-rebuild-index.py"),
             "--apply", "--vault-path", str(root)], cwd=str(root), capture_output=True, text=True,
            env=child_env(_scratch() / "telemetry"), timeout=600)
        if genesis.returncode != 0 or not (root / ".tropo" / "studio-identity.md").is_file():
            raise AssertionError(f"fixture: genesis exited {genesis.returncode}\n"
                                 f"{genesis.stdout[-1500:]}\n{genesis.stderr[-1500:]}")
        actor = root / ACTOR_REL
        actor.write_text(ACTOR_TEXT, encoding="utf-8")
        _STATE["base"] = root
    return _STATE["base"]


def _standin(root: Path) -> None:
    _replace_once(root / "vault" / "tools" / "tropo-validate.py", VALIDATOR_GUARD,
                  VALIDATOR_KNOWN_SUMMARY)


def _seed_owner_occupied(root: Path) -> None:
    owner = _pud().PROBE_OWNER
    made = subprocess.run([sys.executable, "-B", str(root / "vault/tools/tropo-list.py"), "new",
                           "--title", "Someone's working to-do", "--as", owner, "--kind", "working"],
                          cwd=str(root), capture_output=True, text=True,
                          env=child_env(_scratch() / "telemetry"), timeout=300)
    if made.returncode != 0:
        raise AssertionError(f"fixture: the occupying list was not made:\n{made.stderr[-800:]}")


def _seed_owner_unreadable(root: Path) -> None:
    """The probe owner has a working list whose data file holds one line that is not JSON: the
    list is RIGHT THERE and cannot be read. `working_list` answers `unreadable` for it, never
    `absent` (f0156ff72bc9), and a diagnostic that read it as free would make a second working
    list beside the one holding someone's work (A213's DI2)."""
    _seed_owner_occupied(root)
    data = sorted((root / "vault" / "lists").glob("*.jsonl"))
    if len(data) != 1:
        raise AssertionError(f"fixture: expected the one list the seed made, found {[p.name for p in data]}")
    data[0].write_text("not-json\n", encoding="utf-8")


def _standin_tropo_test(code: int):
    """A tropo-test that answers `{"status": "error"}` and exits `code`: an answer with no
    verdict in it, which is what the shipped tropo-test gives for its exits 4, 5 and 7 (A213's DI3)."""
    def seed(root: Path) -> None:
        (root / "vault" / "tools" / "tropo-test.py").write_text(
            f"import sys\nprint('{{\"status\": \"error\"}}')\nsys.exit({code})\n", encoding="utf-8")
    return seed


def _seed_env(root: Path) -> None:
    (root / "vault" / "tools" / "tropo-scan-import-state.py").write_text(ENV_PRINTER, encoding="utf-8")
    outside = _scratch() / "outside-the-studio.md"
    outside.write_text("outside\n", encoding="utf-8")
    os.symlink(str(outside), str(root / "vault" / "files" / "outward-link.md"))
    os.symlink("missing-inside.md", str(root / "vault" / "files" / "dangling-inward.md"))
    # AC6: every node_modules and every .git stays out of the copy (Talos T110's MP6). Nested
    # only for .git: a .git at the root would make the fixture a broken repository.
    for rel in ("node_modules/left-pad/index.js", "vault/files/vendored/node_modules/dep/index.js",
                "vault/files/vendored/.git/HEAD"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("fixture\n", encoding="utf-8")


def _seed_other_work(root: Path) -> None:
    """A second working list with a row on its own record, made by the real tropo-list.py, and a
    query instrument that answers about that record instead of the one it is asked about:
    every event it returns has a data.work, none the probe list's (Talos T110's MP2)."""
    env = child_env(_scratch() / "telemetry")

    def tl(*args):
        done = subprocess.run([sys.executable, "-B", str(root / "vault/tools/tropo-list.py"), *args],
                              cwd=str(root), capture_output=True, text=True, env=env, timeout=300)
        if done.returncode != 0:
            raise AssertionError(f"fixture: tropo-list {args[0]} exited {done.returncode}:\n"
                                 f"{done.stdout[-600:]}\n{done.stderr[-600:]}")
        return done
    other = tl("new", "--title", "Another working list", "--as", "another-owner",
               "--kind", "working").stdout.splitlines()[0].split()[2]
    tl("add", other, "--item-id", "about-other", "--record", other, "--text",
       "a row about another record", "--as", ACTOR)
    _replace_once(root / "vault/tools/tropo-query-events.py",
                  "visible = work_activity.about_any(visible, [work])",
                  f'visible = work_activity.about_any(visible, ["{other}"])')


def _seed_second_actor(root: Path) -> None:
    (root / "vault" / "agents" / "0e0e0e0e0e0e.md").write_text(
        "---\nagent: second-probe-actor\nparty_uid: 0e0e0e0e0e0e\n---\n", encoding="utf-8")


def _seed_null_party_entry(root: Path) -> None:
    """A unified entry shaped like the box's Po entry (spec, Current State: party_uid null)."""
    (root / "vault" / "agents" / "566770f7.md").write_text(
        "---\nuid: 566770f7\nagent: tropo\nparty_uid: null\n---\n", encoding="utf-8")


def _seed_unreadable_file(root: Path) -> None:
    path = root / "vault" / "files" / "unreadable-by-anyone.md"
    path.write_text("no one may read this\n", encoding="utf-8")
    os.chmod(path, 0)


#: name -> seeds, each a defect a real hand could leave in a real instrument or Studio.
VARIANTS = {
    "pass": [_standin],
    "real-validator": [],
    "sleeper": [_standin, lambda r: _replace_once(
        r / "vault/tools/tropo-preflight.py", PREFLIGHT_GUARD, PREFLIGHT_HANGS)],
    "a-fails": [_standin, lambda r: _replace_once(
        r / "vault/tools/tropo-list.py", '"done": action_done,', '"done": lambda args: 1,')],
    "emit-absent": [_standin, lambda r: (r / "vault/tools/tropo-emit-event.py").rename(
        r / "vault/tools/tropo-emit-event.py.removed")],
    # No party_uid on the actor, and no index: SUBSTRATE then reads the real validator's own
    # NOT INITIALIZED answer, fast, while A, B and C cannot run.
    "actor-unresolved": [lambda r: (r / ACTOR_REL).write_text(
        "---\nagent: upgrade-probe-actor\nparty_uid: null\n---\n", encoding="utf-8"),
        lambda r: [p.unlink() for p in sorted((r / "vault").glob("00-*index*"))]],
    "two-actors": [_standin, _seed_second_actor],
    "null-party-entry": [_standin, _seed_null_party_entry],
    "unreadable-found": [_standin, lambda r: _replace_once(
        r / "vault/tools/tropo-compact-continue.py", '    document["raised"] = raised\n',
        '    if (document["working_position"] or {}).get("uid"):\n'
        '        document["working_position"]["outcome"] = "found"\n'
        '    document["raised"] = raised\n')],
    "bound-short": [_standin, lambda r: _replace_once(
        r / "vault/tools/tropo-compact-continue.py",
        "for i in range(DRAINED_PRINT_CAP + 1)]", "for i in range(DRAINED_PRINT_CAP)]")],
    "no-adapter-flag": [_standin, lambda r: _replace_once(
        r / "vault/tools/tropo-compact-continue.py",
        '        "--probe-recovery-readers",\n        action="store_true",',
        '        "--zz-renamed-probe",\n        action="store_true",')],
    "seeded-empty": [_standin, lambda r: _replace_once(
        r / "vault/tools/tropo-query-events.py",
        "visible = work_activity.about_any(visible, [work])", "visible = []")],
    "owner-occupied": [_standin, _seed_owner_occupied],
    "owner-unreadable": [_standin, _seed_owner_unreadable],
    # A213's DI3 (Metis 617): the SUBSTRATE row "exit 4, 5 or 7 (named) -> UNAVAILABLE".
    "substrate-exit-4": [_standin, _standin_tropo_test(4)],
    "substrate-exit-5": [_standin, _standin_tropo_test(5)],
    "substrate-exit-7": [_standin, _standin_tropo_test(7)],
    "env": [_standin, _seed_env],
    "copy-refused": [_standin, _seed_unreadable_file],
    # Talos T110's phase-2 survivors MP2, MP9 and MP10.
    "other-work": [_standin, _seed_other_work],
    "imports-exit-1": [_standin, _scan_answers('{"anomaly_detected": false}', 1), _preflight_exits(4)],
    "imports-not-json": [_standin, _scan_answers("not json", 0), _preflight_exits(1)],
}

#: Extra environment for the diagnostic's own process in the env run (AC6's parent).
POLLUTED = {"GIT_DIR": "/nonexistent-git-dir", "TROPO_BOOT_READ_SESSION_ID": "fixture-session-0001",
            "CLAUDE_ENV_FILE": "/nonexistent-claude-env", "PYTHONPATH": "/nonexistent-pythonpath",
            "PYTHONOPTIMIZE": "1"}


def _variant(name: str) -> Path:
    root = _scratch() / "variants" / name / "studio"
    if not root.exists():
        shutil.copytree(_base(), root, symlinks=True)
        for seed in VARIANTS[name]:
            seed(root)
    return root


def _tool_env(extra=None) -> dict:
    """The diagnostic's own environment: no GIT_*/TROPO_*, its tool-call log redirected out of
    the fixture, and NO bytecode suppression: the tool's own pin must hold without it."""
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("GIT_", "TROPO_"))
           and k not in ("CLAUDE_ENV_FILE", "PYTHONPATH", "PYTHONDONTWRITEBYTECODE", "PYTHONOPTIMIZE")}
    env.update(TROPO_TELEMETRY_ROOT=str(_scratch() / "tool-telemetry"), TROPO_ORIGIN="test")
    env.update(extra or {})
    return env


def diagnose(run: str, variant=None, *, actor=True, json_out=False, env_extra=None,
             timeouts=None) -> dict:
    """One diagnostic run on a variant, cached by run name. Through the fixture's own tool as a
    child (no -B), or, with `timeouts`, through the tree's tool main() in this process."""
    if run in _STATE["runs"]:
        return _STATE["runs"][run]
    studio = _variant(variant or run)
    receipt_path = _scratch() / "receipts" / f"{run}.json"
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    args = (["--as", ACTOR] if actor else []) + (["--json"] if json_out else
                                                 ["--receipt", str(receipt_path)])
    before = _tree(studio)
    if timeouts is None:
        tool = studio / "vault" / "tools" / DIAGNOSTIC
        # `-X pycache_prefix=` clears any interpreter-wide cache prefix, as a python.org or
        # Homebrew Python has none: Apple's Command Line Tools Python sets one
        # (the com.apple.python folder in the user's Library/Caches), and under it no interpreter ever writes
        # __pycache__ beside the source, so the bytecode pin could not be seen (measured: the
        # bytecode-pin-dropped control was MISSED until this flag).
        proc = subprocess.run([sys.executable, "-X", "pycache_prefix=", str(tool), *args],
                              cwd=str(studio),
                              capture_output=True, text=True, env=_tool_env(env_extra),
                              timeout=1800)
        code, out, err = proc.returncode, proc.stdout, proc.stderr
    else:
        module = _tool_module()
        buf_out, buf_err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(buf_out), contextlib.redirect_stderr(buf_err):
            code = module.main(["--studio", str(studio), *args], timeouts=timeouts)
        out, err = buf_out.getvalue(), buf_err.getvalue()
    after = _tree(studio)
    receipt = None
    if json_out:
        try:
            receipt = json.loads(out)
        except ValueError:
            receipt = None
    elif receipt_path.is_file():
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    result = {"exit": code, "stdout": out, "stderr": err, "receipt": receipt,
              "before": before, "after": after, "studio": studio}
    _STATE["runs"][run] = result
    return result


def _strip(value, keys):
    if isinstance(value, dict):
        return {k: _strip(v, keys) for k, v in value.items() if k not in keys}
    if isinstance(value, list):
        return [_strip(v, keys) for v in value]
    return value


def _key_paths(value, prefix="") -> set:
    out = set()
    if isinstance(value, dict):
        for k, v in value.items():
            out.add(prefix + "/" + k)
            out |= _key_paths(v, prefix + "/" + k)
    elif isinstance(value, list):
        for i, v in enumerate(value):
            out |= _key_paths(v, f"{prefix}[{i}]")
    return out


class _DiagnosticCase(unittest.TestCase):
    maxDiff = None

    def receipt(self, run: str, variant=None, **kwargs) -> dict:
        result = diagnose(run, variant, **kwargs)
        receipt = result["receipt"]
        if not isinstance(receipt, dict):
            self.fail(f"{run}: no receipt (exit {result['exit']})\nstdout: "
                      f"{result['stdout'][-1500:]}\nstderr: {result['stderr'][-1500:]}")
        self.assertEqual(result["exit"], receipt.get("exit"),
                         f"{run}: the process exit and the receipt's exit disagree")
        self.assertEqual(receipt.get("exit"), SPEC_EXIT.get(receipt.get("verdict")),
                         f"{run}: verdict {receipt.get('verdict')} carries exit {receipt.get('exit')}")
        return receipt

    def primitive(self, receipt: dict, pid: str) -> dict:
        found = [p for p in receipt.get("primitives") or [] if p.get("id") == pid]
        self.assertEqual(len(found), 1, f"primitive {pid} in {[p.get('id') for p in receipt.get('primitives') or []]}")
        return found[0]

    def vector(self, receipt: dict) -> list:
        return [(p.get("id"), p.get("verdict"), p.get("reason")) for p in receipt.get("primitives") or []]


# -----------------------------------------------------------------------------
# AC1: an orchestrator, never a new check.
# -----------------------------------------------------------------------------

class PrimitivesAreShippedInstruments(_DiagnosticCase):

    def test_the_registry_is_the_six_ids_in_order(self):
        pud = _pud()
        self.assertEqual([p["id"] for p in pud.REGISTRY], SPEC_IDS)
        receipt = self.receipt("pass")
        self.assertEqual([p["id"] for p in receipt["primitives"]], SPEC_IDS,
                         "the receipt does not show the six primitives run, in order")
        self.assertEqual(receipt["registry"], SPEC_IDS)

    def test_every_argv_names_a_registry_script_that_ships(self):
        pud = _pud()
        sys.path.insert(0, str(TOOLS))
        from lib import ship_verdict
        resolver = ship_verdict.build_resolver(str(TREE))
        scripts = {p["id"]: p["script"] for p in pud.REGISTRY}
        setup_scripts = {s["id"]: s["script"] for s in pud.SETUP}
        receipt = self.receipt("pass")
        counts = {p["id"]: len(p["runs"]) for p in receipt["primitives"]}
        self.assertEqual(counts, {"A": 8, "B": 1, "C": 3, "PREFLIGHT": 1, "SUBSTRATE": 1,
                                  "IMPORTS": 1}, "each primitive's subprocess runs")
        named = []
        for p in receipt["primitives"]:
            for record in p["runs"]:
                named.append((p["id"], record["argv"], scripts[p["id"]]))
        for key, owner in (("actor", "ACTOR"), ("probe_owner", "PROBE_OWNER")):
            named.append((owner, receipt["setup"][key]["check"]["argv"], setup_scripts[owner]))
        for pid, argv, script in named:
            with self.subTest(primitive=pid, argv=argv[2:4]):
                self.assertEqual(argv[1:3], ["-B", f"vault/tools/{script}"],
                                 f"{pid} ran something other than its registry script")
                decision = resolver.resolve(f"vault/tools/{script}")
                self.assertEqual(decision.verdict, ship_verdict.SHIP_AS_IS,
                                 f"vault/tools/{script} does not resolve SHIP-AS-IS")
        self.assertNotIn("--update-cursor", self.primitive(receipt, "B")["runs"][0]["argv"])

    def test_each_verdict_is_the_instruments_own_answer(self):
        """Read back from the raw output the receipt kept, never from the diagnostic's words."""
        receipt = self.receipt("pass")
        uid = receipt["list_uid"]
        a, b, c = (self.primitive(receipt, x) for x in ("A", "B", "C"))
        self.assertEqual([r["exit"] for r in a["runs"]], [0] * 8)
        self.assertTrue(a["runs"][0]["stdout"].startswith(f"[DONE] list {uid}"), a["runs"][0]["stdout"][:200])
        events = json.loads(b["runs"][0]["stdout"])
        self.assertTrue(any((e.get("data") or {}).get("work") == uid for e in events), events)
        docs = {r["label"]: json.loads(r["stdout"]) for r in c["runs"]}
        self.assertEqual({k: d["working_position"]["outcome"] for k, d in docs.items()},
                         {"found": "found", "absent": "absent", "unreadable": "unreadable"})
        pre, sub, imp = (self.primitive(receipt, x) for x in ("PREFLIGHT", "SUBSTRATE", "IMPORTS"))
        self.assertEqual(pre["runs"][0]["exit"], 0)
        self.assertEqual(json.loads(sub["runs"][0]["stdout"])["verdict"], "yellow")
        self.assertEqual(sub["verdict"], "PASS")
        self.assertIsInstance(json.loads(imp["runs"][0]["stdout"]), dict)

    def test_substrate_reads_the_real_validator(self):
        """The real tropo-validate.py on the fixture: tropo-test answers RED, so SUBSTRATE is
        FAIL carrying tropo-test's own counts."""
        receipt = self.receipt("real-validator")
        sub = self.primitive(receipt, "SUBSTRATE")
        doc = json.loads(sub["runs"][0]["stdout"])
        self.assertEqual(doc["verdict"], "red", "fixture premise: the real validator says RED here")
        self.assertEqual(sub["verdict"], "FAIL", sub)
        self.assertIn(f"{doc['validator_failed']} failed", sub["detail"])
        self.assertEqual(receipt["verdict"], "FAIL")

    def test_imports_and_preflight_are_read_from_their_exit_and_json(self):
        """Talos T110's MP9 and MP10: the spec's table, IMPORTS FAIL on a nonzero exit or
        unparseable JSON, PREFLIGHT FAIL on exit 1 (and, by the accepted mapping, any other
        nonzero)."""
        for run, imp_exit, imp_json, pre_exit in (("imports-exit-1", 1, True, 4),
                                                   ("imports-not-json", 0, False, 1)):
            with self.subTest(run=run):
                receipt = self.receipt(run)
                imp, pre = self.primitive(receipt, "IMPORTS"), self.primitive(receipt, "PREFLIGHT")
                stdout = imp["runs"][0]["stdout"]
                self.assertEqual((imp["runs"][0]["exit"], stdout.strip().startswith("{")),
                                 (imp_exit, imp_json), "fixture premise: the seeded scan's answer")
                self.assertEqual(imp["verdict"], "FAIL",
                                 f"IMPORTS read {imp['verdict']} on exit {imp['runs'][0]['exit']}")
                self.assertEqual(pre["runs"][0]["exit"], pre_exit, "fixture premise: preflight's exit")
                self.assertEqual(pre["verdict"], "FAIL",
                                 f"PREFLIGHT read {pre['verdict']} on exit {pre['runs'][0]['exit']}")


# -----------------------------------------------------------------------------
# AC3: one deterministic verdict.
# -----------------------------------------------------------------------------

class OneDeterministicVerdict(_DiagnosticCase):

    def test_the_fold(self):
        fold = _pud().fold
        for verdicts, expected in ((["PASS"] * 6, "PASS"),
                                   (["FAIL", "PASS", "PASS", "PASS", "PASS", "PASS"], "FAIL"),
                                   (["PASS", "UNAVAILABLE", "FAIL", "PASS", "PASS", "PASS"], "FAIL"),
                                   (["UNAVAILABLE", "PASS", "PASS", "PASS", "PASS", "PASS"], "UNAVAILABLE"),
                                   (["PASS", "PASS", "PASS", "PASS", "PASS", "UNAVAILABLE"], "UNAVAILABLE")):
            with self.subTest(verdicts=verdicts):
                self.assertEqual(fold(verdicts), expected)

    def test_two_runs_on_one_studio_agree(self):
        one = self.receipt("pass")
        two = self.receipt("pass#2", "pass")
        self.assertEqual((one["verdict"], two["verdict"]), ("PASS", "PASS"))
        self.assertEqual(self.vector(one), self.vector(two))
        self.assertEqual(_key_paths(one), _key_paths(two), "the two receipts carry different keys")
        self.assertTrue(set(one["volatile"]) <= SPEC_VOLATILE,
                        f"declared volatile beyond AC3's list: {set(one['volatile']) - SPEC_VOLATILE}")

        def comparable(receipt):
            text = json.dumps(_strip(receipt, set(receipt["volatile"])), sort_keys=True)
            for value, mask in ((receipt["list_uid"], "<LIST>"), (receipt["scratch_root"], "<SCRATCH>")):
                text = text.replace(value, mask)
            return json.loads(text)
        self.assertEqual(comparable(one), comparable(two),
                         "two runs differ outside the declared volatile fields")

    def test_a_fails_with_substrate_passing(self):
        receipt = self.receipt("a-fails")
        self.assertEqual(self.primitive(receipt, "A")["verdict"], "FAIL")
        self.assertEqual(self.primitive(receipt, "SUBSTRATE")["verdict"], "PASS")
        self.assertEqual(receipt["verdict"], "FAIL", f"A failed and the run read {receipt['verdict']}")

    def test_an_unresolved_actor_reads_unavailable(self):
        receipt = self.receipt("actor-unresolved")
        self.assertEqual(receipt["verdict"], "UNAVAILABLE", self.vector(receipt))
        for pid in ("A", "B", "C"):
            self.assertEqual(self.primitive(receipt, pid)["reason"], "actor-unresolved")

    def test_a_copy_with_no_index_reads_substrate_not_initialized(self):
        """The same variant carries no index: tropo-test --no-auto-init answers NOT INITIALIZED,
        and the diagnostic never builds one in the copy."""
        sub = self.primitive(self.receipt("actor-unresolved"), "SUBSTRATE")
        self.assertEqual(json.loads(sub["runs"][0]["stdout"]).get("status"), "not-initialized",
                         "fixture premise: tropo-test says NOT INITIALIZED here")
        self.assertEqual((sub["verdict"], sub["reason"]), ("UNAVAILABLE", "not-initialized"))

    def test_a_refusal_exits_2_and_runs_nothing(self):
        if not (TOOLS / DIAGNOSTIC).is_file():
            self.fail(f"{DIAGNOSTIC} is not in this tree")
        studio = _variant("pass")
        bare = _scratch() / "not-a-studio"
        bare.mkdir(exist_ok=True)
        inside = studio / "inside-receipt.json"
        for label, args, why in (
                ("receipt inside", ["--studio", str(studio), "--receipt", str(inside)],
                 "is inside the Studio being diagnosed"),
                ("not a Studio", ["--studio", str(bare)], "not a Tropo Studio"),
                ("blank --as", ["--studio", str(studio), "--as", " "], "--as is blank")):
            with self.subTest(refusal=label):
                done = subprocess.run([sys.executable, str(TOOLS / DIAGNOSTIC), *args],
                                      capture_output=True, text=True, env=_tool_env(), timeout=300)
                self.assertEqual(done.returncode, 2, f"{label}: exit {done.returncode}\n{done.stdout[-500:]}")
                self.assertIn(why, done.stderr)
                self.assertNotIn("POST-UPGRADE DIAGNOSTIC:", done.stdout, f"{label}: it ran")
                self.assertFalse(inside.exists(), "a receipt was written inside the Studio")

    def test_a_scratch_folder_inside_the_studio_is_refused(self):
        """Phase 3's refusal: TMPDIR inside the Studio would make the copy a write in it, and a
        copy of itself. A tiny Studio of two empty folders, so that a missing refusal cannot
        copy much before it is caught."""
        if not (TOOLS / DIAGNOSTIC).is_file():
            self.fail(f"{DIAGNOSTIC} is not in this tree")
        tiny = _scratch() / "tiny-studio"
        for rel in ("vault", ".tropo", "scratch-inside"):
            (tiny / rel).mkdir(parents=True, exist_ok=True)
        done = subprocess.run([sys.executable, str(TOOLS / DIAGNOSTIC), "--studio", str(tiny)],
                              capture_output=True, text=True,
                              env=_tool_env({"TMPDIR": str(tiny / "scratch-inside")}), timeout=300)
        self.assertEqual(done.returncode, 2, f"a scratch folder inside the Studio: exit {done.returncode}")
        self.assertIn("(TMPDIR) is inside the Studio being diagnosed", done.stderr)
        self.assertEqual(list((tiny / "scratch-inside").iterdir()), [], "a scratch root was made inside")

    def test_a_primitive_past_its_timeout_is_killed_and_unavailable(self):
        receipt = self.receipt("sleeper", timeouts={"PREFLIGHT": 3})
        pre = self.primitive(receipt, "PREFLIGHT")
        self.assertEqual((pre["verdict"], pre["reason"]), ("UNAVAILABLE", "timeout"), pre["detail"])
        self.assertTrue(pre["runs"][0]["timed_out"])
        self.assertLess(pre["runs"][0]["seconds"], 20,
                        "the timed-out run was waited for, not killed with its process group")
        ps = subprocess.run(["ps", "-axo", "command"], capture_output=True, text=True)
        left = [ln for ln in ps.stdout.splitlines() if receipt["scratch_root"] in ln]
        self.assertEqual(left, [], "a child of the killed primitive is still running")
        self.assertEqual(receipt["verdict"], "UNAVAILABLE")

    def test_a_copy_that_cannot_be_made_runs_nothing(self):
        if os.geteuid() == 0:
            self.fail("fixture premise: run as a user, not root (root reads a mode-0 file)")
        result = diagnose("copy-refused", json_out=True)
        receipt = self.receipt("copy-refused", json_out=True)
        self.assertEqual(self.vector(receipt), [(pid, "UNAVAILABLE", "copy-refused") for pid in SPEC_IDS])
        self.assertTrue(all(p["runs"] == [] for p in receipt["primitives"]), "a primitive ran")
        self.assertEqual(receipt["copy"]["status"], "refused")
        self.assertTrue(any("unreadable-by-anyone.md" in e for e in receipt["copy"]["errors"]),
                        receipt["copy"])
        self.assertTrue(receipt["scratch_removed"])
        self.assertEqual(result["exit"], 3)

    def test_every_reason_is_a_fixed_code(self):
        self.assertEqual(set(_pud().REASONS), SPEC_REASONS)
        for run, variant in (("pass", None), ("a-fails", None), ("actor-unresolved", None)):
            receipt = self.receipt(run, variant)
            for p in receipt["primitives"]:
                with self.subTest(run=run, primitive=p["id"]):
                    self.assertTrue(p["reason"] is None or p["reason"] in SPEC_REASONS, p)

    def test_no_flag_supplies_or_overrides_a_verdict(self):
        if not (TOOLS / DIAGNOSTIC).is_file():
            self.fail(f"{DIAGNOSTIC} is not in this tree")
        tree = ast.parse((TOOLS / DIAGNOSTIC).read_text(encoding="utf-8"))
        main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main")
        flags = {n.args[0].value for n in ast.walk(main)
                 if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                 and n.func.attr == "add_argument" and n.args and isinstance(n.args[0], ast.Constant)}
        self.assertEqual(flags, SPEC_FLAGS)


# -----------------------------------------------------------------------------
# AC4: every verdict prints its boundary.
# -----------------------------------------------------------------------------

class BoundaryOnEveryVerdict(_DiagnosticCase):

    def test_pass_fail_and_unavailable_all_print_the_one_constant(self):
        boundary = _pud().BOUNDARY
        self.assertTrue(boundary.startswith("This proves the installed machinery ran on a copy "
                                            "of this Studio."), boundary)
        for run, expected in (("pass", "PASS"), ("a-fails", "FAIL"), ("actor-unresolved", "UNAVAILABLE")):
            with self.subTest(verdict=expected):
                receipt = self.receipt(run)
                self.assertEqual(receipt["verdict"], expected)
                self.assertEqual(receipt["boundary"], boundary)
                lines = diagnose(run)["stdout"].splitlines()
                self.assertIn(f"BOUNDARY: {boundary}", lines,
                              f"{expected}: stdout does not carry the boundary")

    def test_a_live_studio_fail_prints_the_boundary_and_names_the_path(self):
        """Six primitives PASS and the live inventory FAILs: still the boundary, and the path."""
        result = diagnose_midrun("git-index")
        receipt = self.receipt("git-index")
        self.assertEqual((receipt["verdict"], [p["verdict"] for p in receipt["primitives"]]),
                         ("FAIL", ["PASS"] * 6), self.vector(receipt))
        lines = result["stdout"].splitlines()
        self.assertIn(f"BOUNDARY: {_pud().BOUNDARY}", lines, "a live-Studio FAIL lost the boundary")
        self.assertTrue(any(line.startswith("  LIVE STUDIO FAIL") and "vault/00-index.jsonl" in line
                            for line in lines), f"no LIVE STUDIO line names the path:\n{result['stdout']}")

    def test_json_stdout_is_the_receipt_and_carries_it(self):
        result = diagnose("copy-refused", json_out=True)
        receipt = self.receipt("copy-refused", json_out=True)
        self.assertEqual(json.loads(result["stdout"]), receipt, "with --json stdout is the receipt")
        self.assertEqual(receipt["boundary"], _pud().BOUNDARY)


# -----------------------------------------------------------------------------
# AC5: exercises A, B and C as the battery writes them.
# -----------------------------------------------------------------------------

class BatteryExercisesAsWritten(_DiagnosticCase):

    def test_a_b_and_c_pass_on_the_seeded_studio(self):
        receipt = self.receipt("pass")
        self.assertEqual([self.primitive(receipt, x)["verdict"] for x in ("A", "B", "C")],
                         ["PASS"] * 3, self.vector(receipt))
        self.assertEqual(receipt["setup"]["probe_owner"]["state"], "free")
        self.assertTrue(receipt["setup"]["actor"]["resolved"])

    def test_the_live_studio_is_untouched(self):
        result = diagnose("pass")
        self.receipt("pass")
        moved = sorted(p for p in set(result["before"]) | set(result["after"])
                       if result["before"].get(p) != result["after"].get(p))
        self.assertEqual(moved, [], "the diagnostic wrote in the Studio it judged")

    def test_a_list_tool_exiting_1_is_a_fail(self):
        receipt = self.receipt("a-fails")
        a = self.primitive(receipt, "A")
        self.assertEqual(a["verdict"], "FAIL")
        self.assertEqual(a["runs"][-1]["exit"], 1)
        self.assertIn("`done` exited 1", a["detail"])
        self.assertEqual([self.primitive(receipt, x)["verdict"] for x in ("B", "C")],
                         ["UNAVAILABLE"] * 2, "B and C after A failed")

    def test_an_unrecorded_event_is_a_fail(self):
        receipt = self.receipt("emit-absent")
        a = self.primitive(receipt, "A")
        self.assertEqual((a["verdict"], a["runs"][-1]["exit"]), ("FAIL", 3), a["detail"])

    def test_an_actor_without_party_uid_is_unavailable_never_fail(self):
        receipt = self.receipt("actor-unresolved")
        self.assertEqual([(x, self.primitive(receipt, x)["verdict"], self.primitive(receipt, x)["reason"])
                          for x in ("A", "B", "C")],
                         [(x, "UNAVAILABLE", "actor-unresolved") for x in ("A", "B", "C")])
        self.assertNotEqual(receipt["setup"]["actor"]["check"]["exit"], 0)

    def test_an_adapter_whose_unreadable_case_reads_found_is_a_fail(self):
        c = self.primitive(self.receipt("unreadable-found"), "C")
        self.assertEqual(c["verdict"], "FAIL")
        self.assertIn("unreadable: outcome 'found'", c["detail"])

    def test_wrong_bounded_counts_are_a_fail(self):
        c = self.primitive(self.receipt("bound-short"), "C")
        self.assertEqual(c["verdict"], "FAIL")
        self.assertIn("expected history 1 and overflow 1", c["detail"])

    def test_a_copy_without_the_adapter_flag_is_instrument_absent(self):
        c = self.primitive(self.receipt("no-adapter-flag"), "C")
        self.assertEqual((c["verdict"], c["reason"]), ("UNAVAILABLE", "instrument-absent"), c["detail"])

    def test_events_about_another_record_are_a_fail(self):
        """Talos T110's MP2: an array whose every event names a work uid, none the list's."""
        receipt = self.receipt("other-work")
        b = self.primitive(receipt, "B")
        events = json.loads(b["runs"][0]["stdout"])
        works = {(e.get("data") or {}).get("work") for e in events}
        self.assertTrue(events and None not in works and receipt["list_uid"] not in works,
                        f"fixture premise: events about another record only: {works}")
        self.assertEqual(b["verdict"], "FAIL", f"B read {b['verdict']}: {b['detail']}")
        self.assertIn("none whose data.work is the list's uid", b["detail"])

    def test_an_empty_answer_on_the_seeded_run_is_a_fail(self):
        b = self.primitive(self.receipt("seeded-empty"), "B")
        self.assertEqual(json.loads(b["runs"][0]["stdout"]), [], "fixture premise: the query is empty")
        self.assertEqual(b["verdict"], "FAIL", b["detail"])

    def test_an_occupied_probe_owner_is_unavailable(self):
        receipt = self.receipt("owner-occupied")
        self.assertEqual(receipt["setup"]["probe_owner"]["state"], "occupied")
        a = self.primitive(receipt, "A")
        self.assertEqual((a["verdict"], a["reason"]), ("UNAVAILABLE", "probe-owner-occupied"))
        self.assertEqual(a["runs"], [], "A ran beside an occupied probe owner")


# -----------------------------------------------------------------------------
# AC6: the copy and the child environment are as the battery requires.
# -----------------------------------------------------------------------------

class ChildEnvironmentScrubbed(_DiagnosticCase):

    def env_view(self) -> tuple:
        receipt = self.receipt("env", env_extra=POLLUTED)
        imp = self.primitive(receipt, "IMPORTS")
        self.assertTrue(imp["runs"], f"the printing primitive never ran: {self.vector(receipt)}")
        return receipt, json.loads(imp["runs"][0]["stdout"])

    def test_a_child_inherits_nothing_and_gets_the_batterys_settings(self):
        receipt, seen = self.env_view()
        environ = seen["environ"]
        for name in ("GIT_DIR", "TROPO_BOOT_READ_SESSION_ID", "CLAUDE_ENV_FILE", "PYTHONPATH"):
            self.assertNotIn(name, environ, f"{name} reached a child")
        self.assertEqual([k for k in environ if k.startswith("GIT_")], [])
        self.assertEqual(sorted(k for k in environ if k.startswith("TROPO_")),
                         ["TROPO_ORIGIN", "TROPO_TELEMETRY_ROOT"])
        self.assertEqual((environ.get("PYTHONOPTIMIZE"), environ.get("PYTHONDONTWRITEBYTECODE"),
                          environ.get("TROPO_ORIGIN")), ("0", "1", "test"))
        self.assertTrue(environ["TROPO_TELEMETRY_ROOT"].startswith(receipt["scratch_root"]),
                        environ["TROPO_TELEMETRY_ROOT"])

    def test_a_child_runs_in_the_copy_with_the_copys_tools(self):
        receipt, seen = self.env_view()
        copy = os.path.realpath(os.path.join(receipt["scratch_root"], "studio"))
        self.assertEqual(os.path.realpath(seen["cwd"]), copy)
        self.assertTrue(os.path.realpath(seen["file"]).startswith(copy + os.sep), seen["file"])

    def test_an_outward_link_is_omitted_and_named_and_a_dangling_inward_one_is_copied(self):
        receipt, seen = self.env_view()
        omitted = {o["path"]: o["link"] for o in receipt["copy"]["omissions"]}
        self.assertEqual(omitted, {"vault/files/outward-link.md":
                                   str(_scratch() / "outside-the-studio.md")})
        self.assertNotIn("vault/files/outward-link.md", seen["links"])
        self.assertEqual(seen["links"].get("vault/files/dangling-inward.md"), "missing-inside.md")

    def test_no_git_or_node_modules_reaches_the_copy(self):
        """Talos T110's MP6: the live Studio has node_modules at its root and nested, and a
        nested .git; the copy holds none of them."""
        receipt, seen = self.env_view()
        live = _variant("env")
        for rel in ("node_modules", "vault/files/vendored/node_modules", "vault/files/vendored/.git"):
            self.assertTrue((live / rel).is_dir(), f"fixture premise: {rel} in the live Studio")
        self.assertEqual(seen["excluded_present"], [],
                         "the copy holds a .git or node_modules the live Studio has")

    def test_the_only_unified_entry_is_the_default_actor(self):
        receipt = self.receipt("pass-default-actor", "pass", actor=False)
        self.assertEqual((receipt["setup"]["actor"]["name"], receipt["setup"]["actor"]["resolved"]),
                         (ACTOR, True))
        self.assertEqual(self.primitive(receipt, "A")["verdict"], "PASS")

    def test_an_entry_whose_party_uid_is_null_is_not_a_candidate(self):
        """The box's own Po entry carries `party_uid: null`; beside the one actor that carries a
        party uid, the default actor is still that one."""
        receipt = self.receipt("null-party-entry", actor=False)
        self.assertEqual((receipt["setup"]["actor"]["name"], receipt["setup"]["actor"]["resolved"]),
                         (ACTOR, True))

    def test_two_unified_entries_and_no_as_name_as(self):
        receipt = self.receipt("two-actors", actor=False)
        for pid in ("A", "B"):
            self.assertEqual(self.primitive(receipt, pid)["reason"], "actor-unresolved")
        self.assertIn("--as", self.primitive(receipt, "A")["detail"])

    def test_the_diagnostics_own_process_writes_no_bytecode(self):
        """Every run here starts the tool WITHOUT -B or PYTHONDONTWRITEBYTECODE and with no
        interpreter cache prefix (`-X pycache_prefix=`), so an unpinned import would cache
        beside the Studio's own lib/."""
        for run, variant in (("pass", None), ("a-fails", None)):
            with self.subTest(run=run):
                result = diagnose(run, variant)
                self.receipt(run, variant)
                cached = sorted(p for p in result["after"]
                                if p not in result["before"] and ("__pycache__" in p or p.endswith(".pyc")))
                self.assertEqual(cached, [], f"the diagnostic cached bytecode in the Studio: {cached[:5]}")


# =============================================================================
# Step A, phase 3: AC2, the live Studio untouched.
#
# A GIT STUDIO IN STREAMS MODE, built once per module from the base Studio with the real
# writers: a sibling actor's unified entry; a legacy epoch by a real emit; three evidence
# records minted by the real tropo-mint-id.py; git init and commit; the v2 cutover marker by
# lib/event_identity.mint_cutover_marker over that commit (what tropo-mint-id.py --kind studio
# --cutover-evidence calls); one sibling emit after the cutover, so the sibling's stream exists
# and the machine's writer id with it. Measured first: in this Studio a real emit writes only
# its own stream file (plus the writer id on the very first emit, an observational path).
#
# MID-RUN, AT A PINNED POINT. The import scanner is seeded inside its __main__ guard to write a
# `ready` flag and wait for a `done` flag (no sleep in the test: a flag the primitive waits on).
# Between the two, a REAL second process acts on the live Studio: a sibling's emit, the
# diagnostic's own actor's emit, a one-byte change to the index, a rewrite of a stream.
# =============================================================================

SIBLING = "sibling-actor"
SIBLING_PARTY = "0d0d0d0d0d0d"
ACTOR_PARTY = "0f0f0f0f0f0f"
#: The live files the git base plants for the receipt's read-only fields (Implementation
#: Contract, Receipt): read and hashed by the diagnostic, never interpreted.
IMAGE_MANIFEST = '{"fixture": "image manifest"}\n'
HISTORY_ROWS = ('{"row": 1, "from": "1.101.0", "to": "1.102.0"}\n'
                '{"row": 2, "from": "1.102.0", "to": "1.103.0"}\n')
#: Phase 4 (Talos T110's inventory survivors and the folder links). The two folder links the
#: git base plants: inward to a folder inside the Studio that is out of scope, outward to a
#: folder outside it (under this suite's scratch).
FOLDER_LINKS = {"inward": "fixture-links/inward", "outward": "fixture-links/outward"}
INWARD_LINK_TEXT = "../node_modules/left-pad"
OUTSIDE_FOLDER = "outside-folder"
#: The `git-edges` run: files planted in its variant before the run, then acted on mid-run by
#: one real second process: one removed (MV8), one appended to though it is the index (MV10),
#: one non-.jsonl under the streams folder that grows (MV9), one made unreadable (MV11); and
#: both folder links retargeted (recorded by link text).
EDGE_REMOVED = "fixture-notes/removed-mid-run.md"
EDGE_UNREADABLE = "fixture-notes/unreadable-mid-run.md"
EDGE_STREAMS_OTHER = "vault/events/streams/NOTES.txt"
EDGE_INDEX = "vault/00-index.jsonl"
EDGE_RETARGET = {"inward": "../node_modules", "outward": "outside-folder-2"}


def _run_tool(root: Path, name: str, *args) -> subprocess.CompletedProcess:
    done = subprocess.run([sys.executable, "-B", str(root / "vault" / "tools" / name), *args],
                          cwd=str(root), capture_output=True, text=True,
                          env=child_env(_scratch() / "telemetry"), timeout=300)
    if done.returncode != 0:
        raise AssertionError(f"fixture: {name} {args[:2]} exited {done.returncode}:\n"
                             f"{done.stdout[-600:]}\n{done.stderr[-800:]}")
    return done


def _emit_as(root: Path, slug: str, body: str) -> None:
    """A real emit by `slug` in the live Studio, through the shipped emit door."""
    _run_tool(root, "tropo-emit-event.py", "--type", "tropo.broadcast.crew", "--source",
              f"/agents/{slug}", "--as", slug, "--lifecycle", "ephemeral", "--data",
              json.dumps({"body": body}))


def _git(root: Path, *args) -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    done = subprocess.run(["git", "-C", str(root), "-c", "user.name=fixture", "-c",
                           "user.email=fixture@example.test", *args],
                          capture_output=True, text=True, env=env, timeout=120)
    if done.returncode != 0:
        raise AssertionError(f"fixture: git {args[0]} exited {done.returncode}: {done.stderr}")


def _git_base() -> Path:
    if _STATE.get("git_base") is None:
        root = _scratch() / "git-base" / "studio"
        # A call that failed part way left this directory half made; without this the next test
        # printed FileExistsError and hid the one real failure behind fourteen copies of it.
        shutil.rmtree(root, ignore_errors=True)
        shutil.copytree(_base(), root, symlinks=True)
        (root / "vault" / "agents" / f"{SIBLING_PARTY}.md").write_text(
            f"---\nagent: {SIBLING}\nparty_uid: {SIBLING_PARTY}\n---\n", encoding="utf-8")
        _emit_as(root, ACTOR, "the legacy epoch")
        evidence = [_run_tool(root, "tropo-mint-id.py", "--type", "note", "--author", ACTOR)
                    .stdout.strip().splitlines()[-1].strip() for _ in range(3)]
        (root / "tropo-image-manifest.json").write_text(IMAGE_MANIFEST, encoding="utf-8")
        (root / "vault" / "updates").mkdir(parents=True, exist_ok=True)
        (root / "vault" / "updates" / "update-history.jsonl").write_text(HISTORY_ROWS, encoding="utf-8")
        _git(root, "init", "-q", "-b", "main")
        _git(root, "add", "-A")
        _git(root, "commit", "-q", "-m", "fixture studio")
        from lib import event_identity
        event_identity.mint_cutover_marker(root, evidence_uids=evidence, enabled_by="fixture")
        (root / "vault" / "events" / "streams").mkdir(parents=True, exist_ok=True)
        _git(root, "add", "-A")
        _git(root, "commit", "-q", "-m", "streams cutover")
        _emit_as(root, SIBLING, "the sibling's first event")
        # Things the inventory leaves out, each changed mid-run in the INFO run.
        for rel in ("node_modules/left-pad/index.js", "vault/files/vendored/node_modules/dep/index.js",
                    ".tropo-studio/tool-log/fixture-machine/fixture.jsonl"):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text("before\n", encoding="utf-8")
        outside = _scratch() / "outside-the-git-studio.md"
        outside.write_text("before\n", encoding="utf-8")
        os.symlink(str(outside), str(root / "vault" / "files" / "outward-link.md"))
        # Two folder links (Talos T110 phase 4): one to a folder inside the Studio that is out
        # of scope (node_modules), one to a folder outside it. Each is recorded by its link
        # text and never followed: the INFO run adds a file inside each target.
        outside_dir = _scratch() / OUTSIDE_FOLDER
        outside_dir.mkdir(exist_ok=True)
        (outside_dir / "before.md").write_text("before\n", encoding="utf-8")
        (root / "fixture-links").mkdir()
        os.symlink(INWARD_LINK_TEXT, str(root / FOLDER_LINKS["inward"]))
        os.symlink(str(outside_dir), str(root / FOLDER_LINKS["outward"]))
        _STATE["git_base"] = root
    return _STATE["git_base"]


def _stream_of(root: Path, party: str) -> str:
    from lib import event_identity
    writer = event_identity.derive_writer_instance_uid(root, party)
    return event_identity.stream_path(root, writer).relative_to(root).as_posix()


def _pause_imports(name: str):
    """Seed: the import scanner, run as a script, writes `ready` and waits for `done` before
    scanning. The flags live outside the Studio, under this suite's scratch."""
    flags = _scratch() / "flags" / name
    flags.mkdir(parents=True, exist_ok=True)
    ready, done = str(flags / "ready"), str(flags / "done")
    return lambda root: _replace_once(
        root / "vault/tools/tropo-scan-import-state.py", SCAN_GUARD,
        "if __name__ == '__main__':\n"
        "    import os as _os, time as _time\n"
        f"    open({ready!r}, 'w').close()\n"
        "    _deadline = _time.time() + 300\n"
        f"    while not _os.path.exists({done!r}) and _time.time() < _deadline:\n"
        "        _time.sleep(0.05)\n"
        "    try:\n        from lib import tool_run")


def _git_variant(name: str) -> Path:
    root = _scratch() / "variants" / name / "studio"
    if not root.exists():
        shutil.copytree(_git_base(), root, symlinks=True)
        _standin(root)
        _pause_imports(name)(root)
        if name in PREPARE:
            PREPARE[name](root)
    return root


def _midrun_info(root: Path) -> None:
    _emit_as(root, SIBLING, "a sibling's event, mid-run")
    for rel in ("node_modules/left-pad/index.js", "vault/files/vendored/node_modules/dep/index.js"):
        (root / rel).write_text("changed mid-run\n", encoding="utf-8")
    (root / ".git" / "fixture-mid-run").write_text("changed mid-run\n", encoding="utf-8")
    with (root / ".tropo-studio/tool-log/fixture-machine/fixture.jsonl").open("a") as handle:
        handle.write("an observational line, mid-run\n")
    (_scratch() / "outside-the-git-studio.md").write_text("changed mid-run\n", encoding="utf-8")
    # A file added inside each folder link's target: never a difference of the Studio.
    (root / "node_modules" / "left-pad" / "added-mid-run.js").write_text("added\n", encoding="utf-8")
    (_scratch() / OUTSIDE_FOLDER / "added-mid-run.md").write_text("added\n", encoding="utf-8")


def _prepare_edges(root: Path) -> None:
    """Before the `git-edges` run: the files its second process acts on exist in the live
    Studio (so the first pass holds them), and the outward retarget's new target exists."""
    for rel in (EDGE_REMOVED, EDGE_UNREADABLE, EDGE_STREAMS_OTHER):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("before\n", encoding="utf-8")
    (_scratch() / EDGE_RETARGET["outward"]).mkdir(exist_ok=True)


#: The `git-edges` second process: one real process makes all five changes.
EDGES_SCRIPT = (
    "import os, sys\n"
    "root, removed, index, other, unreadable = sys.argv[1:6]\n"
    "p = lambda rel: os.path.join(root, rel)\n"
    "os.remove(p(removed))\n"
    "with open(p(index), 'ab') as h: h.write(b'{\"appended\": \"mid-run\"}\\n')\n"
    "with open(p(other), 'ab') as h: h.write(b'grown mid-run\\n')\n"
    "os.chmod(p(unreadable), 0)\n"
    "for link, text in zip(sys.argv[6::2], sys.argv[7::2]):\n"
    "    os.remove(p(link)); os.symlink(text, p(link))\n")


def _midrun_edges(root: Path) -> None:
    subprocess.run([sys.executable, "-c", EDGES_SCRIPT, str(root), EDGE_REMOVED, EDGE_INDEX,
                    EDGE_STREAMS_OTHER, EDGE_UNREADABLE,
                    FOLDER_LINKS["inward"], EDGE_RETARGET["inward"],
                    FOLDER_LINKS["outward"], str(_scratch() / EDGE_RETARGET["outward"])],
                   check=True, timeout=60)


def _midrun_rewrite(root: Path) -> None:
    """A rewrite, not an append: one early byte changed and a line added, so the file grows."""
    stream = root / _stream_of(root, SIBLING_PARTY)
    subprocess.run([sys.executable, "-c",
                    "import sys; p = sys.argv[1]; d = open(p, 'rb').read(); "
                    "open(p, 'wb').write(b'X' + d[1:] + b'{\"rewritten\": true}\\n')", str(stream)],
                   check=True, timeout=60)


def _midrun_index_byte(root: Path) -> None:
    subprocess.run([sys.executable, "-c",
                    "import sys; p = sys.argv[1]; d = bytearray(open(p, 'rb').read()); "
                    "d[0] = (d[0] + 1) % 256; open(p, 'wb').write(bytes(d))",
                    str(root / "vault" / "00-index.jsonl")], check=True, timeout=60)


#: run -> (actor, the second process's act at the pinned point).
MIDRUN = {
    "git-info": (ACTOR, _midrun_info),
    "git-own": (ACTOR, lambda root: _emit_as(root, ACTOR, "the diagnostic's own actor, mid-run")),
    "git-noactor": ("nobody-registered-here", lambda root: _emit_as(root, SIBLING, "mid-run")),
    "git-index": (ACTOR, _midrun_index_byte),
    "git-rewrite": (ACTOR, _midrun_rewrite),
    "git-edges": (ACTOR, _midrun_edges),
}
#: run -> what its variant needs before the run starts.
PREPARE = {"git-edges": _prepare_edges}


def diagnose_midrun(run: str) -> dict:
    """The fixture's own tool as a child (as diagnose() runs it), paused at IMPORTS while a real
    second process acts on the live Studio, then let go. Cached by run name."""
    if run in _STATE["runs"]:
        return _STATE["runs"][run]
    actor, act = MIDRUN[run]
    studio = _git_variant(run)
    flags = _scratch() / "flags" / run
    receipt_path = _scratch() / "receipts" / f"{run}.json"
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    before = _tree(studio)
    proc = subprocess.Popen([sys.executable, "-X", "pycache_prefix=",
                             str(studio / "vault" / "tools" / DIAGNOSTIC), "--as", actor,
                             "--receipt", str(receipt_path)],
                            cwd=str(studio), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, env=_tool_env())
    paused = False
    try:
        deadline = time.time() + 600
        while time.time() < deadline and proc.poll() is None:
            if (flags / "ready").exists():
                paused = True
                break
            time.sleep(0.05)
        if paused:
            act(studio)
    finally:
        (flags / "done").write_text("go\n", encoding="utf-8")
    out, err = proc.communicate(timeout=900)
    receipt = json.loads(receipt_path.read_text(encoding="utf-8")) if receipt_path.is_file() else None
    result = {"exit": proc.returncode, "stdout": out, "stderr": err, "receipt": receipt,
              "before": before, "after": _tree(studio), "studio": studio, "paused": paused}
    _STATE["runs"][run] = result
    return result


class LiveStudioUntouched(_DiagnosticCase):
    """AC2: the live Studio receives only Rule-16 observational writes."""

    def midrun(self, run: str) -> tuple:
        result = diagnose_midrun(run)
        self.assertTrue(result["paused"], f"{run}: the run never reached the pinned point:\n"
                                          f"{result['stderr'][-1500:]}")
        receipt = self.receipt(run)
        return result, receipt, receipt.get("inventory") or {}

    def test_a_clean_run_leaves_the_inventory_equal_and_ran_six_primitives(self):
        """Equal digests are also what a run that executed nothing gives: six must have run."""
        receipt = self.receipt("pass")
        inv = receipt.get("inventory") or {}
        self.assertEqual(inv.get("verdict"), "PASS", inv.get("detail"))
        self.assertEqual(inv.get("changed"), [])
        self.assertTrue(inv.get("before_sha256") and inv.get("before_sha256") == inv.get("after_sha256"), inv)
        self.assertEqual([(p["id"], bool(p["runs"])) for p in receipt["primitives"]],
                         [(pid, True) for pid in SPEC_IDS], "six primitives did not all run")
        self.assertEqual(receipt["verdict"], "PASS")

    def test_the_inventory_is_the_specs_scope(self):
        result, receipt, inv = self.midrun("git-info")
        scope = getattr(_pud(), "INVENTORY_SCOPE", None)
        self.assertIsNotNone(scope, "the lib declares no INVENTORY_SCOPE")
        self.assertEqual(inv.get("scope"), scope)
        self.assertEqual(inv.get("excluded_observational_paths"), list(tool_log.OBSERVATIONAL_PATHS),
                         "the observational exclusion is not lib/tool_log's own")
        self.assertEqual(inv.get("excluded_names"), [".git", "node_modules"])
        in_scope = [rel for rel in result["before"]
                    if not ({".git", "node_modules"} & set(rel.split("/")))
                    and not tool_log.is_observational(rel)]
        self.assertEqual(inv.get("file_count_before"), len(in_scope),
                         f"file_count_before {inv.get('file_count_before')} != the spec's scope "
                         f"{len(in_scope)}")
        # Every mid-run change is out of scope or to a stream that already existed.
        self.assertEqual(inv.get("file_count_after"), len(in_scope),
                         f"file_count_after {inv.get('file_count_after')} != the spec's scope "
                         f"{len(in_scope)}")

    def test_a_siblings_append_is_info_and_the_verdict_stands(self):
        result, receipt, inv = self.midrun("git-info")
        studio = result["studio"]
        sibling, own = _stream_of(studio, SIBLING_PARTY), _stream_of(studio, ACTOR_PARTY)
        self.assertEqual(receipt["verdict"], "PASS",
                         f"{self.vector(receipt)}; LIVE {inv.get('verdict')}: {inv.get('detail')}")
        self.assertEqual(inv.get("verdict"), "PASS", inv.get("detail"))
        self.assertEqual([e["path"] for e in inv.get("changed") or []], [sibling],
                         "only the sibling's stream may differ: node_modules, .git, the tool-call "
                         "log and a symlink's target changed too and are out of scope")
        self.assertEqual([a["path"] for a in inv.get("info_stream_appends") or []], [sibling])
        self.assertEqual((inv.get("own_stream"), inv.get("actor_party_uid")), (own, ACTOR_PARTY))
        self.assertTrue(any(sibling in line for line in receipt["info"]), receipt["info"])

    def test_an_append_to_the_diagnostics_own_stream_is_fail(self):
        result, receipt, inv = self.midrun("git-own")
        own = _stream_of(result["studio"], ACTOR_PARTY)
        self.assertEqual(inv.get("verdict"), "FAIL", f"the own stream's append read {inv.get('verdict')}")
        self.assertIn(own, inv.get("detail") or "")
        self.assertEqual(inv.get("info_stream_appends"), [])
        self.assertEqual(receipt["verdict"], "FAIL")
        self.assertIn("LIVE STUDIO FAIL", result["stdout"])

    def test_with_no_resolved_actor_a_stream_append_is_unavailable_never_info(self):
        result, receipt, inv = self.midrun("git-noactor")
        self.assertEqual((inv.get("verdict"), inv.get("reason")), ("UNAVAILABLE", "actor-unresolved"),
                         f"with no resolved actor the append read {inv.get('verdict')}")
        self.assertEqual(inv.get("info_stream_appends"), [])
        self.assertNotEqual(receipt["verdict"], "PASS")

    def test_a_byte_change_to_an_index_file_is_fail_naming_it(self):
        result, receipt, inv = self.midrun("git-index")
        self.assertEqual(inv.get("verdict"), "FAIL", f"a byte change to the index read {inv.get('verdict')}")
        self.assertIn("vault/00-index.jsonl", inv.get("detail") or "")
        self.assertEqual(receipt["verdict"], "FAIL")

    def test_a_rewritten_stream_is_fail_not_info(self):
        result, receipt, inv = self.midrun("git-rewrite")
        sibling = _stream_of(result["studio"], SIBLING_PARTY)
        self.assertEqual(inv.get("verdict"), "FAIL", f"the rewritten stream read {inv.get('verdict')}")
        self.assertIn(sibling, inv.get("detail") or "")
        self.assertEqual(inv.get("info_stream_appends"), [])

    def test_the_scratch_root_is_gone_after_every_outcome(self):
        runs = [("pass", self.receipt("pass"))] + [(run, self.midrun(run)[1]) for run in MIDRUN]
        self.assertEqual({r["verdict"] for _, r in runs}, {"PASS", "FAIL", "UNAVAILABLE"},
                         "fixture premise: every outcome is among these runs")
        for run, receipt in runs:
            with self.subTest(run=run):
                scratch = Path(receipt["scratch_root"])
                self.addCleanup(shutil.rmtree, str(scratch), True)
                self.assertFalse(scratch.exists(), f"{run}: the scratch root is still there")
                self.assertTrue(receipt.get("scratch_removed"))

    def test_every_phase_is_timed(self):
        receipt = self.receipt("pass")
        phases = receipt.get("phases") or []
        self.assertEqual([p.get("phase") for p in phases],
                         ["inventory-before", "copy", "setup"] + SPEC_IDS + ["inventory-after", "cleanup"])
        self.assertTrue(all(isinstance(p.get("seconds"), (int, float)) and p["seconds"] >= 0
                            for p in phases), phases)
        missing = [p["id"] for p in receipt["primitives"] if not isinstance(p.get("seconds"), (int, float))]
        self.assertEqual(missing, [], f"no duration on {missing}")

    def test_the_receipt_carries_the_contracts_fields(self):
        result, receipt, inv = self.midrun("git-info")
        studio = result["studio"]
        sha = lambda path: hashlib.sha256(Path(path).read_bytes()).hexdigest()  # noqa: E731
        self.assertEqual(receipt["tool"]["sha256"], sha(studio / "vault" / "tools" / DIAGNOSTIC))
        version = receipt["studio_version"]
        self.assertEqual(version["version_md"], (studio / ".tropo/version.md").read_text().strip()[:200])
        self.assertEqual(version["image_manifest_sha256"], sha(studio / "tropo-image-manifest.json"))
        self.assertEqual(version["last_update_history_row"], json.loads(HISTORY_ROWS.splitlines()[-1]))
        for script, digest in receipt["instruments"].items():
            self.assertEqual(digest, sha(studio / "vault" / "tools" / script), script)
        for p in receipt["primitives"]:
            for run in p["runs"]:
                self.assertEqual((run["stdout_sha256"], run["stderr_sha256"]),
                                 (hashlib.sha256(run["stdout"].encode()).hexdigest(),
                                  hashlib.sha256(run["stderr"].encode()).hexdigest()))
                self.assertIn("exit", run)
            self.assertIn(p["reason"], SPEC_REASONS | {None})
        self.assertIn("vault/files/outward-link.md", [o["path"] for o in receipt["copy"]["omissions"]])
        self.assertEqual(receipt["boundary"], _pud().BOUNDARY)
        self.assertTrue({"seconds", "scratch_root", "list_uid"} <= set(receipt["volatile"]))
        self.assertEqual((inv.get("before_sha256") is None, inv.get("after_sha256") is None), (False, False))
        self.assertNotEqual(inv.get("before_sha256"), inv.get("after_sha256"),
                            "the sibling's append changed the live Studio; the digests must differ")

    # -- Phase 4: Talos T110's four inventory survivors, and the folder links ---------------- #
    def edge(self, rel: str) -> tuple:
        """The `git-edges` run's receipt, its inventory, and the changed entry for `rel`."""
        result, receipt, inv = self.midrun("git-edges")
        entry = next((e for e in inv.get("changed") or [] if e["path"] == rel), None)
        return receipt, inv, entry or {}

    def test_a_file_removed_mid_run_is_fail_naming_it(self):
        """MV8: a removed live file is a difference."""
        receipt, inv, entry = self.edge(EDGE_REMOVED)
        self.assertEqual((entry.get("change"), entry.get("verdict")), ("removed", "FAIL"),
                         f"{EDGE_REMOVED} read {entry.get('verdict')}: {inv.get('detail')}")
        self.assertIn(EDGE_REMOVED, inv.get("detail") or "")
        self.assertEqual(receipt["verdict"], "FAIL")

    def test_an_append_to_the_index_is_fail_not_info(self):
        """MV10: only a stream under vault/events/streams/ can be an append; the index grown by
        an append (its before bytes a prefix of its after bytes) is a FAIL naming it."""
        receipt, inv, entry = self.edge(EDGE_INDEX)
        self.assertEqual(entry.get("verdict"), "FAIL",
                         f"an append to {EDGE_INDEX} read {entry.get('verdict')}")
        self.assertIn(EDGE_INDEX, inv.get("detail") or "")
        self.assertNotIn(EDGE_INDEX, [a["path"] for a in inv.get("info_stream_appends") or []])

    def test_a_non_jsonl_file_growing_under_the_streams_folder_is_fail(self):
        """MV9: a stream is a .jsonl; any other file under the streams folder that grows is a
        FAIL naming it."""
        receipt, inv, entry = self.edge(EDGE_STREAMS_OTHER)
        self.assertEqual(entry.get("verdict"), "FAIL",
                         f"{EDGE_STREAMS_OTHER} grew and read {entry.get('verdict')}")
        self.assertIn(EDGE_STREAMS_OTHER, inv.get("detail") or "")
        self.assertEqual(inv.get("info_stream_appends"), [])

    def test_a_file_made_unreadable_mid_run_is_fail_naming_it(self):
        """MV11: the inventory names an unreadable file, never skips it."""
        receipt, inv, entry = self.edge(EDGE_UNREADABLE)
        self.assertEqual((entry.get("change"), entry.get("after")),
                         ("changed", {"unreadable": "PermissionError"}),
                         f"{EDGE_UNREADABLE} after the chmod: {entry.get('change')} {entry.get('after')}")
        self.assertEqual(entry.get("verdict"), "FAIL")
        self.assertIn(EDGE_UNREADABLE, inv.get("detail") or "")

    def test_a_folder_link_is_recorded_by_its_link_text(self):
        """Both folder links, inward and outward, are entries of their own: retargeting each
        mid-run is a FAIL naming it, read from the link text before and after."""
        receipt, inv, _ = self.edge(EDGE_REMOVED)
        expected = {
            FOLDER_LINKS["inward"]: ({"link": INWARD_LINK_TEXT}, {"link": EDGE_RETARGET["inward"]}),
            FOLDER_LINKS["outward"]: ({"link": str(_scratch() / OUTSIDE_FOLDER)},
                                      {"link": str(_scratch() / EDGE_RETARGET["outward"])}),
        }
        changed = {e["path"]: e for e in inv.get("changed") or []}
        for link, (before, after) in expected.items():
            with self.subTest(link=link):
                got = changed.get(link) or {}
                self.assertEqual((got.get("before"), got.get("after"), got.get("verdict")),
                                 (before, after, "FAIL"),
                                 f"{link} retargeted read {got.get('verdict')}: {inv.get('detail')}")
        under = sorted(p for p in changed if p.startswith("fixture-links/") and p not in expected)
        self.assertEqual(under, [], f"a folder link was followed: {under}")

    def test_a_file_added_inside_a_folder_links_target_is_no_difference(self):
        """Never followed: the INFO run adds a file inside each link's target (one in an
        out-of-scope folder of the Studio, one outside it); neither is a difference."""
        result, receipt, inv = self.midrun("git-info")
        through = sorted(e["path"] for e in inv.get("changed") or []
                         if e["path"].startswith("fixture-links/"))
        self.assertEqual(through, [], f"through a folder link: {through}; live {inv.get('verdict')}")
        self.assertEqual(inv.get("verdict"), "PASS", inv.get("detail"))


# =============================================================================
# AC7 (Step B): Step 9 calls it. The update walk's Step 9 (166c07db, footer v1.3) names the one
# command, which runs exercises A, B and C; the battery stays the fallback. Its readers name the
# same command: the battery's one sentence, Po's two Step 9 summaries, the supervised upgrade's
# step (the supervisor reads the receipt) and the post-upgrade acceptance runbook.
# =============================================================================

WALK = "vault/playbooks/166c07db.md"
BATTERY = "vault/files/post-upgrade-machinery-acceptance-three-isolated-exercises-f015528c8005.md"
CONCIERGE = ".tropo/concierge/activate.md"
SUPERVISED = "vault/playbooks/supervised-studio-upgrade-f015d66283d0.md"
ACCEPTANCE_RUNBOOK = "vault/playbooks/f01507606528.md"
#: The one command, and Step 9's invocation of it (Implementation Contract, Step 9 as amended).
COMMAND = "python3 vault/tools/tropo-post-upgrade-diagnostic.py"
STEP9_INVOCATION = COMMAND + ' --as <slug> --receipt "$STAGING/diagnostic-receipt.json"'
_FLAG = re.compile(r"(?<![\w-])--[a-z][\w-]*")


def _doc(rel: str) -> str:
    return (TREE / rel).read_text(encoding="utf-8")


def _flat(text: str) -> str:
    return " ".join(text.split())


def _step9(walk: str) -> str:
    """Step 9 of the walk: from its heading to the next heading or rule."""
    start = walk.index("\n## Step 9")
    ends = [i for i in (walk.find("\n## ", start + 1), walk.find("\n---\n", start + 1)) if i != -1]
    return walk[start:min(ends) if ends else len(walk)]


def _diagnostic_flags(text: str) -> list:
    """Every --flag on a line of `text` that runs the diagnostic."""
    return [flag for line in text.splitlines() if DIAGNOSTIC in line
            for flag in _FLAG.findall(line)]


class UpgradeWalkCallsIt(unittest.TestCase):
    """AC7: Step 9 of the update walk calls the diagnostic; the fallback is the battery."""

    @classmethod
    def setUpClass(cls):
        cls.walk = _doc(WALK)
        shown = subprocess.run([sys.executable, "-B", str(TOOLS / DIAGNOSTIC), "--help"],
                               capture_output=True, text=True, env=_tool_env(), timeout=120)
        cls.help_exit, cls.help = shown.returncode, shown.stdout

    def test_the_walk_has_exactly_one_step_9(self):
        headings = re.findall(r"(?m)^## Step 9", self.walk)
        self.assertEqual(len(headings), 1, f"headings beginning '## Step 9': {len(headings)}")

    def test_step_9_runs_the_command_with_as_and_receipt(self):
        blocks = re.findall(r"(?ms)^```bash\n(.*?)^```", _step9(self.walk))
        runs = [line.strip() for block in blocks for line in block.splitlines() if DIAGNOSTIC in line]
        self.assertEqual(runs, [STEP9_INVOCATION], f"Step 9's command lines: {runs}")

    def test_every_flag_step_9_prints_is_accepted_by_the_tools_help(self):
        self.assertEqual(self.help_exit, 0, self.help)
        offered = set(_FLAG.findall(self.help))
        printed = _diagnostic_flags(_step9(self.walk))
        self.assertTrue(printed, "Step 9 prints no flag of the diagnostic")
        missing = sorted(set(printed) - offered)
        self.assertEqual(missing, [], f"Step 9 prints flags the tool's --help lacks: {missing}")

    def test_step_9_keeps_the_rule_the_fallback_and_the_second_party(self):
        step = _flat(_step9(self.walk))
        for phrase in (
                "the studio's installed, release-verified self-diagnostic",   # the rule it names
                "It runs the three exercises of the",                         # A, B and C
                "f015528c8005",                                               # the battery
                "Report its verdict as printed, PASS, FAIL or UNAVAILABLE",
                "Use its receipt once: a second party checks it and countersigns.",
                "Do not also run the manual exercises for ceremony.",
                "If the command is absent (your studio's tools predate it), or it reports an "
                "exercise UNAVAILABLE, run that exercise by hand from the runbook",
                "This step adds to Step 8; it replaces nothing."):
            with self.subTest(phrase=phrase[:40]):
                self.assertIn(phrase, step)

    def test_the_footer_reads_v1_3(self):
        footer = self.walk[self.walk.rindex("\n---\n"):]
        self.assertRegex(footer, r"(?m)^\*v1\.3 \(", "the walk's footer carries no v1.3 line")
        version = re.search(r"(?m)^version: '?([0-9.]+)'?$", self.walk)
        self.assertEqual(version and version.group(1), "1.3", "the walk's frontmatter version")

    def test_the_battery_names_the_command_in_one_sentence_and_stays_the_fallback(self):
        lines = [line for line in _doc(BATTERY).splitlines() if COMMAND in line]
        self.assertEqual(len(lines), 1, f"lines of the battery naming the command: {len(lines)}")
        for phrase in ("A, B and C", "fallback"):
            self.assertIn(phrase, lines[0])

    def test_pos_two_step_9_summaries_name_the_command(self):
        text = _doc(CONCIERGE)
        row = [line for line in text.splitlines()
               if line.startswith("| `.tropo/playbooks/update-walk-box-flow.playbook.md`")]
        approve = [line for line in text.splitlines() if line.startswith("1. **Read the walk playbook**")]
        self.assertEqual((len(row), len(approve)), (1, 1), "Po's two Step 9 summaries")
        for label, line in (("the update-walk row", row[0]), ("when the user approves", approve[0])):
            with self.subTest(summary=label):
                self.assertIn("Step 9", line)
                self.assertIn(COMMAND.split()[-1], line, f"{label} does not name the command")

    def test_the_supervised_upgrade_runs_step_9_and_the_supervisor_reads_the_receipt(self):
        text = _doc(SUPERVISED)
        start = text.index("\n## Steps\n")
        section = text[start:text.index("\n## ", start + 1)]
        steps = re.split(r"(?m)^(?=\d+\. )", section)[1:]
        numbers = [int(s.split(".", 1)[0]) for s in steps]
        self.assertEqual(numbers, list(range(1, len(steps) + 1)), "the steps are numbered 1 to N")
        nine = [i for i, s in enumerate(steps) if "166c07db Step 9" in _flat(s)]
        self.assertEqual(len(nine), 1, f"steps naming 166c07db Step 9: {len(nine)}")
        body = _flat(steps[nine[0]])
        for phrase in (COMMAND, "--receipt", "second party", "receipt", "supervisor"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, body)
        rebuild = [i for i, s in enumerate(steps) if _flat(s).split("**")[1].startswith("Rebuild")]
        self.assertEqual(len(rebuild), 1)
        self.assertLess(rebuild[0], nine[0], "Step 9 runs after the rebuild")

    def test_the_acceptance_runbook_says_the_tool_runs_c(self):
        text = _flat(_doc(ACCEPTANCE_RUNBOOK))
        self.assertIn(COMMAND.split()[-1], text)
        for stale in ("C as not covered", "always manual in v1", "There is no shipped CLI for these readers"):
            with self.subTest(stale=stale):
                self.assertNotIn(stale, text)
        self.assertIn("A, B and C", text)

    # -- Phase 5 (Talos T110's G8 and MD11) --------------------------------------------- #
    def test_the_acceptance_runbook_says_it_where_it_used_to_say_otherwise(self):
        """G8, by location: each place the old claim stood ("A and B" automated, C manual) now
        says the tool runs A, B and C, read section by section, not anywhere in the file."""
        text = _doc(ACCEPTANCE_RUNBOOK)
        places = {
            "the intro": ("# Post-upgrade acceptance runbook", "## Run order",
                          ("A, B and C",), ("A and B",)),
            "the path-selection bullet": ("- **Diagnostic shipped**", "- **Diagnostic absent",
                                          ("A, B and C", STEP9_INVOCATION), ("A and B",)),
            "the exercise-C section": ("**3. Exercise C", "**4. Retain",
                                       ("--probe-recovery-readers", "the fallback only"), ("always manual",)),
            "the composition note": ("## Composition notes", "## Known relationship",
                                     ("A, B and C",), ("A-and-B",)),
        }
        for place, (start, end, wanted, stale) in places.items():
            self.assertIn(start, text, f"{place}: its heading is gone")
            at = text.index(start)
            section = _flat(text[at:text.index(end, at + len(start))])
            for phrase in wanted:
                with self.subTest(place=place, wanted=phrase[:30]):
                    self.assertIn(phrase, section, f"{place} no longer says {phrase!r}")
            for phrase in stale:
                with self.subTest(place=place, stale=phrase):
                    self.assertNotIn(phrase, section, f"{place} says {phrase!r} again")

    def test_every_flag_the_five_documents_print_is_accepted_by_the_tools_help(self):
        """MD11: every command of the diagnostic the five edited documents print (inline code
        spans and code-block lines naming the tool), not only the walk's Step 9."""
        self.assertEqual(self.help_exit, 0, self.help)
        offered = set(_FLAG.findall(self.help))
        for rel in (WALK, BATTERY, CONCIERGE, SUPERVISED, ACCEPTANCE_RUNBOOK):
            text = _doc(rel)
            spans = [span for span in re.findall(r"`([^`\n]+)`", text) if DIAGNOSTIC in span]
            spans += [line for block in re.findall(r"(?ms)^```[a-z]*\n(.*?)^```", text)
                      for line in block.splitlines() if DIAGNOSTIC in line]
            with self.subTest(document=rel):
                self.assertTrue(spans, f"{rel} prints no command of the diagnostic")
                printed = {flag for span in spans for flag in _FLAG.findall(span)}
                missing = sorted(printed - offered)
                self.assertEqual(missing, [],
                                 f"{Path(rel).name} prints flags the tool's --help lacks: {missing}")


# =============================================================================
# AC8 (Step B): the release build proves it in the candidate box. The candidate gate
# build-box-post-upgrade-diagnostic (tropo-release-preflight.py), verifier
# build_guards.post_upgrade_diagnostic_on_initialized_copy: copy the extracted box to a fresh
# mkdtemp, genesis on the copy, the contract's fixture actor into the copy only, the copy's own
# diagnostic with --as upgrade-probe-actor. PASS passes, FAIL refuses, UNAVAILABLE could not run;
# the box is byte-identical afterwards; the evidence carries the verdict line.
#
# FIXTURE BOXES ONLY (Talos runs the real box build). A fixture box is _assemble() alone: this
# tree's tools, capsules, schema and kernel with no index, no identity and no actor, as a box
# ships them, then one seed. The gate is reached through the release preflight's own registry.
# =============================================================================

GATE_ID = "build-box-post-upgrade-diagnostic"


def _remove_diagnostic(root: Path) -> None:
    (root / "vault" / "tools" / DIAGNOSTIC).unlink()


#: The update walk a real box ships (the gate reads it to learn whether THIS release promises the diagnostic: A213's AC10 diagnosis of
#: a4be25094 and Metis 677). Every fixture box gets this tree's walk, which names the command; the seeds below take it away or age it.
WALK_REL = Path("vault") / "playbooks" / "166c07db.md"
NAMED = "tropo-post-upgrade-diagnostic"


def _plant_walk(root: Path) -> None:
    target = root / WALK_REL
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(TREE / WALK_REL, target)
    assert NAMED in target.read_text(encoding="utf-8"), "premise: this tree's update walk names the diagnostic"


def _walk_of_a_release_that_predates_the_diagnostic(root: Path) -> None:
    """The same walk with every line that names the command taken out: what v1.98.0 ships."""
    walk = root / WALK_REL
    kept = [line for line in walk.read_text(encoding="utf-8").splitlines() if NAMED not in line]
    walk.write_text("\n".join(kept) + "\n", encoding="utf-8")
    assert NAMED not in walk.read_text(encoding="utf-8") and walk.read_text(encoding="utf-8").strip(), "the aged walk is empty or still names it"


def _remove_walk(root: Path) -> None:
    (root / WALK_REL).unlink()


def _walk_is_a_folder(root: Path) -> None:
    (root / WALK_REL).unlink()
    (root / WALK_REL).mkdir()


def _walk_is_empty(root: Path) -> None:
    (root / WALK_REL).write_text("", encoding="utf-8")


#: name -> seeds on the box itself (each a defect the build could ship).
BOXES = {
    "box-pass": [_standin],
    "box-fail": VARIANTS["a-fails"],
    "box-unavailable": VARIANTS["no-adapter-flag"],
    "box-no-tool": [_standin, _remove_diagnostic],
}


#: Phase 5 (Talos T110's gate survivors). A STAND-IN diagnostic: a script put in the box in
#: place of the real tool, doing exactly one thing the real tool never does, so the gate's reading
#: of it can be pinned. Its plan is fixed per box; the original box's path and a pid file reach it
#: through environment variables gate_run sets, because the stand-in runs in the gate's copy.
STANDIN_DIAGNOSTIC = '''#!/usr/bin/env python3
"""A stand-in for tropo-post-upgrade-diagnostic.py (test_post_upgrade_diagnostic, ReleaseGateRunsIt)."""
import json, os, sys, time
args = sys.argv[1:]
receipt = args[args.index("--receipt") + 1] if "--receipt" in args else None
plan = @PLAN@
if plan.get("sleep"):
    with open(os.environ["PUD_GATE_PIDFILE"], "w") as handle:
        handle.write(str(os.getpid()))
    time.sleep(plan["sleep"])
change = plan.get("change_box")
if change:
    box = os.environ["PUD_GATE_ORIGINAL_BOX"]
    if change == "add":
        with open(os.path.join(box, "added-by-a-second-writer.md"), "w") as handle:
            handle.write("added while the gate ran\\n")
    else:
        path = os.path.join(box, "requirements.txt")
        data = bytearray(open(path, "rb").read())
        data[0] ^= 1
        with open(path, "wb") as handle:
            handle.write(bytes(data))
if receipt and plan.get("receipt", True):
    with open(receipt, "w") as handle:
        json.dump({"verdict": plan["verdict"], "exit": plan["exit"], "primitives": [],
                   "inventory": {"verdict": "PASS"}, "studio": os.getcwd(),
                   "scratch_root": os.getcwd() + "-stand-in", "setup": {"actor": {}}}, handle)
if plan.get("line", True):
    print("POST-UPGRADE DIAGNOSTIC: %s (exit %d)" % (plan["verdict"], plan["exit"]))
sys.exit(plan["exit"])
'''


def _stand_in(plan: dict):
    return lambda root: (root / "vault" / "tools" / DIAGNOSTIC).write_text(
        STANDIN_DIAGNOSTIC.replace("@PLAN@", repr(plan)), encoding="utf-8")


#: G1: a (receipt verdict, exit) pair outside the gate's map. G2: a PASS with no verdict line.
#: G3: the box changed during the run by a second writer. G5: a timeout; no receipt.
STANDINS = {
    "standin-pass-exit-1": {"verdict": "PASS", "exit": 1},
    "standin-fail-exit-0": {"verdict": "FAIL", "exit": 0},
    "standin-unavailable-exit-0": {"verdict": "UNAVAILABLE", "exit": 0},
    "standin-unknown-word": {"verdict": "MAYBE", "exit": 0},
    "standin-no-line": {"verdict": "PASS", "exit": 0, "line": False},
    "standin-adds-to-box": {"verdict": "PASS", "exit": 0, "change_box": "add"},
    "standin-bytes-in-box": {"verdict": "PASS", "exit": 0, "change_box": "bytes"},
    "standin-sleeps": {"verdict": "PASS", "exit": 0, "sleep": 120},
    "standin-no-receipt": {"verdict": "PASS", "exit": 0, "receipt": False},
}
#: G5: the gate's diagnostic timeout, lowered on the module the preflight loaded for this run only.
GATE_TIMEOUTS = {"standin-sleeps": 5}
OUTSIDE_BOX_FOLDER = "outside-the-box"


def _ship_fixture_actor(root: Path) -> None:
    (root / ACTOR_REL).parent.mkdir(parents=True, exist_ok=True)
    (root / ACTOR_REL).write_text(ACTOR_TEXT, encoding="utf-8")


def _stub_rebuilder(root: Path) -> None:
    """G7: genesis that exits 0 and leaves no studio identity."""
    (root / "vault" / "tools" / "tropo-rebuild-index.py").write_text(
        "import sys\nsys.exit(0)\n", encoding="utf-8")


def _box_links(root: Path) -> None:
    """G6: a symlink cycle (a link to its own parent folder) and a link to a folder outside the
    box holding a file no one may read: copying through either would fail the copy."""
    outside = _scratch() / OUTSIDE_BOX_FOLDER
    outside.mkdir(exist_ok=True)
    sealed = outside / "no-one-may-read.md"
    if not sealed.exists():
        sealed.write_text("outside the box\n", encoding="utf-8")
        os.chmod(sealed, 0)
    (root / "fixture-links").mkdir(exist_ok=True)
    os.symlink(".", str(root / "fixture-links" / "loop"))
    os.symlink(str(outside), str(root / "fixture-links" / "outside"))


#: Boxes for the gate's edges (phase 5), kept apart from BOXES because several of them are
#: meant to change, or to ship, what BOXES' byte-identity test forbids.
EDGE_BOXES = dict(
    {name: [_stand_in(plan)] for name, plan in STANDINS.items()},
    **{"box-ships-actor": [_standin, _ship_fixture_actor],
       "box-no-rebuilder": [_standin, lambda r: (r / "vault/tools/tropo-rebuild-index.py").unlink()],
       "box-stub-rebuilder": [_standin, _stub_rebuilder],
       "box-links": [_standin, _box_links]})

#: The walk-keyed applicability boxes (the diagnostic's AC10 cure). None of them is in BOXES: those run the diagnostic.
EDGE_BOXES.update({
    # a release that predates the diagnostic: no tool, and a walk that never named it (v1.98.0)
    "box-old-walk-no-tool": [_remove_diagnostic, _walk_of_a_release_that_predates_the_diagnostic],
    # an old walk does not excuse a box that ships the tool: it is run as any box's is
    "box-old-walk-with-tool": [_standin, _walk_of_a_release_that_predates_the_diagnostic],
    # the premise cannot be read: missing, a folder, empty
    "box-no-walk-no-tool": [_remove_diagnostic, _remove_walk],
    "box-walk-is-a-folder-no-tool": [_remove_diagnostic, _walk_is_a_folder],
    "box-empty-walk-no-tool": [_remove_diagnostic, _walk_is_empty],
})

#: Phase 5b (Talos T110's ruling on the gate's timeout): a primitive that HANGS. Exercise A's
#: tool, seeded only inside its __main__ guard, starts a sleeper whose command line carries a
#: marker, writes both pids to the file PUD_GATE_PIDFILE names, and sleeps; A is the first
#: primitive, so the hang is reached within seconds of the diagnostic's start.
HUNG_MARKER = "pud-hung-primitive-sleeper"
LIST_GUARD = 'if __name__ == "__main__":\n    try:\n        from lib import tool_run'
LIST_HANGS = ('if __name__ == "__main__":\n'
              '    import os as _o, subprocess as _sp, time as _t\n'
              '    _child = _sp.Popen([sys.executable, "-c", "import time; time.sleep(600)", '
              f'"{HUNG_MARKER}"])\n'
              '    with open(_o.environ["PUD_GATE_PIDFILE"], "w") as _h:\n'
              '        _h.write("%d %d\\n" % (_o.getpid(), _child.pid))\n'
              '    _t.sleep(600)\n'
              '    try:\n        from lib import tool_run')


def _hang_list(root: Path) -> None:
    _replace_once(root / "vault" / "tools" / "tropo-list.py", LIST_GUARD, LIST_HANGS)


EDGE_BOXES["box-hung-primitive"] = [_standin, _hang_list]
VARIANTS["a-hangs"] = [_hang_list]
#: Long enough for genesis-free start, the copy and setup to reach A under load; the diagnostic
#: answers SIGTERM in about a second, well inside the gate's grace (which the test never waits).
GATE_TIMEOUTS["box-hung-primitive"] = 45
#: Phase 5c (Talos T110's ruling 1): A FAILs (its `done` exits 1), then PREFLIGHT hangs the same
#: way, so the gate stops a run that had already read a FAIL.
PREFLIGHT_HANGS_MARKED = ('if __name__ == "__main__":\n'
                          '    import os as _o, subprocess as _sp, time as _t\n'
                          '    _child = _sp.Popen([sys.executable, "-c", "import time; time.sleep(600)", '
                          f'"{HUNG_MARKER}"])\n'
                          '    with open(_o.environ["PUD_GATE_PIDFILE"], "w") as _h:\n'
                          '        _h.write("%d %d\\n" % (_o.getpid(), _child.pid))\n'
                          '    _t.sleep(600)\n'
                          '    try:\n        try:\n            from lib import tool_run')
EDGE_BOXES["box-fail-then-hang"] = [*VARIANTS["a-fails"], lambda r: _replace_once(
    r / "vault/tools/tropo-preflight.py", PREFLIGHT_GUARD, PREFLIGHT_HANGS_MARKED)]
GATE_TIMEOUTS["box-fail-then-hang"] = 45


def _box(name: str) -> Path:
    root = _scratch() / "boxes" / name / "box"
    if not root.exists():
        _assemble(root)
        _plant_walk(root)
        for seed in (BOXES.get(name) or EDGE_BOXES[name]):
            seed(root)
    return root


def _verdict_line(verdict: str, code: int) -> str:
    """The diagnostic's first printed line (render). Built, not written out: the controls driver
    refuses a phrase that is text of this file, and the live-line-dropped control's phrase is
    one such line."""
    return "POST-UPGRADE DIAGNOSTIC: {} (exit {})".format(verdict, code)


def _preflight():
    if _STATE.get("preflight") is None:
        _STATE["preflight"] = _load("post_upgrade_diagnostic_release_preflight",
                                    TOOLS / "tropo-release-preflight.py")
    return _STATE["preflight"]


def gate_run(name: str) -> dict:
    """The candidate gate's verifier on a fixture box, through the preflight's own registry;
    the box's whole tree hashed before and after. Cached by box name."""
    runs = _STATE.setdefault("gate_runs", {})
    if name not in runs:
        box = _box(name)
        before = _tree(box)
        gates = {g.gate_id: g for g in _preflight().build_registry().gates_for_phase("candidate")}
        if GATE_ID not in gates:
            raise AssertionError(f"the candidate phase registers no {GATE_ID}")
        guards = _preflight().build_guards
        pidfile = _scratch() / "gate-pids" / name
        pidfile.parent.mkdir(parents=True, exist_ok=True)
        saved_env = {k: os.environ.get(k) for k in ("PUD_GATE_ORIGINAL_BOX", "PUD_GATE_PIDFILE")}
        saved_timeout = getattr(guards, "POST_UPGRADE_DIAGNOSTIC_TIMEOUT", None)
        os.environ.update(PUD_GATE_ORIGINAL_BOX=str(box), PUD_GATE_PIDFILE=str(pidfile))
        if name in GATE_TIMEOUTS:
            guards.POST_UPGRADE_DIAGNOSTIC_TIMEOUT = GATE_TIMEOUTS[name]
        try:
            started = time.monotonic()
            outcome = gates[GATE_ID].verifier({"extracted_tree": str(box)})
            seconds = time.monotonic() - started
        finally:
            if saved_timeout is not None:
                guards.POST_UPGRADE_DIAGNOSTIC_TIMEOUT = saved_timeout
            for key, value in saved_env.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
        runs[name] = {"box": box, "outcome": outcome, "before": before, "after": _tree(box),
                      "pidfile": pidfile, "seconds": seconds}
    return runs[name]


class ReleaseGateRunsIt(unittest.TestCase):
    """AC8: the candidate gate runs the box's own diagnostic on an initialized copy."""

    def outcome(self, name: str):
        return gate_run(name)["outcome"]

    def test_the_candidate_phase_registers_the_gate(self):
        registry = _preflight().build_registry()
        ids = [g.gate_id for g in registry.gates_for_phase("candidate")]
        self.assertIn(GATE_ID, ids, "the candidate phase does not register the gate")
        gate = registry.get(GATE_ID)
        self.assertEqual(gate.required_inputs, ("extracted_tree",))
        self.assertEqual(gate.refusal_class, "box-post-upgrade-diagnostic-fail")
        listed = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-release-preflight.py"),
                                 "--requirements", "--vault", str(TREE)], capture_output=True,
                                text=True, env=_tool_env(), timeout=300)
        self.assertEqual(listed.returncode, 0, listed.stderr[-800:])
        section = listed.stdout[listed.stdout.index("── phase candidate"):]
        section = section[:section.index("── phase", 5)] if "── phase" in section[5:] else section
        self.assertIn(f"[REGISTERED] {GATE_ID}", section, "--requirements does not list the gate")

    def test_a_box_whose_diagnostic_passes_passes_with_its_verdict_line(self):
        outcome = self.outcome("box-pass")
        self.assertEqual(outcome.verdict, "pass", outcome.detail)
        evidence = outcome.evidence
        self.assertEqual(evidence.get("verdict_line"), _verdict_line("PASS", 0),
                         "the gate's evidence does not carry the diagnostic's verdict line")
        self.assertEqual([v[:2] for v in evidence.get("vector") or []],
                         [[pid, "PASS"] for pid in SPEC_IDS], "six primitives ran and passed")
        self.assertIn(evidence.get("verdict_line") or "<none>", outcome.detail)

    def test_the_fixture_actor_is_the_contracts_and_resolves(self):
        guards = _preflight().build_guards
        self.assertEqual(tuple(getattr(guards, k, None) for k in (
            "POST_UPGRADE_FIXTURE_ACTOR_REL", "POST_UPGRADE_FIXTURE_ACTOR_TEXT",
            "POST_UPGRADE_FIXTURE_ACTOR")), (ACTOR_REL, ACTOR_TEXT, ACTOR),
            "build_guards' fixture actor is not the Implementation Contract's")
        actor = self.outcome("box-pass").evidence.get("actor") or {}
        self.assertEqual((actor.get("name"), actor.get("source"), actor.get("resolved")),
                         (ACTOR, "--as", True), actor)

    def test_it_is_a_copy_of_a_copy_and_the_box_is_byte_identical(self):
        for name in BOXES:
            with self.subTest(box=name):
                run = gate_run(name)
                box, evidence = run["box"], run["outcome"].evidence
                self.assertEqual(run["before"], run["after"], f"{name}: the gate changed the box")
                self.assertFalse((box / ".tropo" / "studio-identity.md").exists(), "identity in the box")
                self.assertFalse((box / ACTOR_REL).exists(), "the fixture actor reached the box")
                if name == "box-no-tool":
                    continue
                self.assertEqual(evidence.get("box_sha256_before"), evidence.get("box_sha256_after"))
                copies = evidence.get("copy_of_a_copy") or {}
                studio, scratch = copies.get("studio") or "", copies.get("scratch_root") or ""
                self.assertIn("tropo-box-post-upgrade-diagnostic-", studio,
                              f"{name}: the diagnostic did not run in the gate's copy: {studio!r}")
                self.assertNotEqual(Path(studio).resolve(), box.resolve())
                self.assertTrue(scratch and scratch != studio, "the diagnostic copied the copy again")
                self.assertFalse(Path(studio).exists() or Path(scratch).exists(),
                                 "a copy outlived the gate")

    def test_a_box_whose_diagnostic_fails_is_refused_naming_the_primitive(self):
        outcome = self.outcome("box-fail")
        self.assertEqual(outcome.verdict, "refused", f"a FAIL diagnostic read {outcome.verdict}")
        self.assertIn("A FAIL", outcome.detail)
        self.assertEqual(outcome.evidence.get("verdict_line"), _verdict_line("FAIL", 1))

    def test_a_box_whose_diagnostic_is_unavailable_could_not_run(self):
        outcome = self.outcome("box-unavailable")
        self.assertEqual(outcome.verdict, "operational-error",
                         f"an UNAVAILABLE diagnostic read {outcome.verdict} at the gate")
        self.assertFalse(outcome.ok, "could-not-run must block, never pass")
        self.assertTrue(outcome.detail.startswith("could-not-run: "), outcome.detail)
        self.assertIn("C UNAVAILABLE [instrument-absent]", outcome.detail)
        self.assertEqual(outcome.evidence.get("verdict_line"), _verdict_line("UNAVAILABLE", 3))

    def test_a_box_without_the_diagnostic_is_refused(self):
        """The current-box failure: the box's own walk (this tree's) names the command and the box lacks it."""
        outcome = self.outcome("box-no-tool")
        self.assertEqual(outcome.verdict, "refused", outcome.detail)
        self.assertIn("tropo-post-upgrade-diagnostic.py not found in the built box", outcome.detail)
        self.assertIs(outcome.evidence.get("walk_names_diagnostic"), True,
                      "the refusal does not say it read a walk that names the command")

    def test_a_box_whose_walk_does_not_name_the_diagnostic_and_lacks_it_is_not_applicable(self):
        """v1.98.0: its walk predates the diagnostic. The gate read the premise and it is false, so it reports not applicable with the
        reason, as a pass the build phase does not stop on. It never refuses on a premise it has not read."""
        run = gate_run("box-old-walk-no-tool")
        outcome = run["outcome"]
        self.assertEqual(outcome.verdict, "pass", f"a box whose own walk does not name the diagnostic read {outcome.verdict}: {outcome.detail}")
        self.assertTrue(outcome.ok)
        self.assertTrue(outcome.detail.startswith("not applicable: "), outcome.detail)
        self.assertIn("does not name tropo-post-upgrade-diagnostic.py", outcome.detail)
        self.assertIn("predates the diagnostic", outcome.detail)
        evidence = outcome.evidence
        self.assertIs(evidence.get("applicable"), False)
        self.assertIs(evidence.get("walk_names_diagnostic"), False)
        self.assertTrue(evidence.get("not_applicable_reason"))
        self.assertIsNone(evidence.get("verdict_line"), "nothing ran, so there is no diagnostic verdict line to carry")
        self.assertEqual(run["before"], run["after"], "the gate changed the box")

    def test_a_box_whose_walk_cannot_be_read_could_not_run_and_is_never_not_applicable(self):
        """Metis 677: a missing, unreadable or empty walk is UNAVAILABLE (could-not-run, which blocks), because the gate has not read
        what it would waive."""
        for name in ("box-no-walk-no-tool", "box-walk-is-a-folder-no-tool", "box-empty-walk-no-tool"):
            with self.subTest(box=name):
                outcome = self.outcome(name)
                self.assertEqual(outcome.verdict, "operational-error",
                                 f"{name}: a walk the gate could not read read {outcome.verdict}: {outcome.detail}")
                self.assertFalse(outcome.ok, "could-not-run must block, never pass")
                self.assertTrue(outcome.detail.startswith("could-not-run: "), outcome.detail)
                self.assertIn("cannot tell whether this release promises the diagnostic", outcome.detail)
                self.assertIsNone(outcome.evidence.get("walk_names_diagnostic"))
                self.assertNotIn("applicable", outcome.evidence)

    def test_an_old_walk_does_not_excuse_a_box_that_ships_the_diagnostic(self):
        """The walk decides what a MISSING tool means; it does not switch the proof off for a box that has the tool."""
        outcome = self.outcome("box-old-walk-with-tool")
        self.assertEqual(outcome.verdict, "pass", outcome.detail)
        self.assertEqual(outcome.evidence.get("verdict_line"), _verdict_line("PASS", 0),
                         "a box that ships the diagnostic was not run because its walk is old")
        self.assertNotIn("not applicable", outcome.detail)

    def test_the_verifier_follows_the_self_test_and_leaves_its_slice_alone(self):
        """test_box_self_test_three_outcomes slices build_guards' source between
        box_self_test_problems and box_self_test_on_initialized_copy."""
        source = (TOOLS / "lib" / "build_guards.py").read_text(encoding="utf-8")
        self.assertIn("def post_upgrade_diagnostic_on_initialized_copy", source,
                      "build_guards has no post_upgrade_diagnostic_on_initialized_copy")
        slice_end = source.index("def box_self_test_on_initialized_copy")
        new_at = source.index("def post_upgrade_diagnostic_on_initialized_copy")
        self.assertLess(slice_end, new_at, "the new verifier must come after the self-test's")
        self.assertEqual(source.count("def box_self_test_on_initialized_copy"), 1)
        self.assertNotIn("post_upgrade", source[source.index("def box_self_test_problems"):new_at]
                         .split("#: dev-spec f0152d36c336 AC8")[0])

    # -- Phase 5: Talos T110's gate survivors (stand-in diagnostics and edge boxes) ---------- #
    def test_a_receipt_and_exit_that_disagree_could_not_run(self):
        """G1 (MG4, MG5): only (PASS, 0), (FAIL, 1) and (UNAVAILABLE, 3) are read; any other pair,
        an unknown verdict word included, could not run, never passes."""
        for name in ("standin-pass-exit-1", "standin-fail-exit-0", "standin-unavailable-exit-0",
                     "standin-unknown-word"):
            plan = STANDINS[name]
            with self.subTest(standin=name):
                outcome = self.outcome(name)
                self.assertEqual(outcome.verdict, "operational-error",
                                 f"receipt {plan['verdict']} with exit {plan['exit']} read {outcome.verdict}")
                self.assertFalse(outcome.ok)
                self.assertTrue(outcome.detail.startswith("could-not-run: "), outcome.detail)

    def test_a_pass_without_its_verdict_line_could_not_run(self):
        """G2 (MG6): a PASS receipt and exit 0 with no verdict line printed."""
        outcome = self.outcome("standin-no-line")
        self.assertEqual(outcome.verdict, "operational-error",
                         f"a PASS with no verdict line read {outcome.verdict}")
        self.assertIn("printed no verdict line", outcome.detail)

    def test_a_box_changed_during_the_run_is_refused_naming_both_digests(self):
        """G3 (MG7, MG8): a second writer (the stand-in, a real process) changes the ORIGINAL box
        while the gate runs: a file added; one file's bytes changed at the same name and size."""
        for name, how in (("standin-adds-to-box", "added"), ("standin-bytes-in-box", "bytes")):
            with self.subTest(change=how):
                run = gate_run(name)
                outcome = run["outcome"]
                self.assertNotEqual(run["before"], run["after"], f"fixture premise: no {how} change")
                self.assertEqual(outcome.verdict, "refused", f"box changed ({how}) read {outcome.verdict}")
                before = outcome.evidence.get("box_sha256_before") or ""
                after = outcome.evidence.get("box_sha256_after") or ""
                self.assertNotEqual(before, after, "the evidence's digests do not differ")
                self.assertIn(f"sha256 {before[:12]} -> {after[:12]}", outcome.detail)

    def test_a_box_that_ships_the_fixture_actor_is_refused(self):
        """G4a (MG13): the gate's copy would overwrite a shipped fixture actor with the same bytes
        and pass; the guard refuses the box before any run."""
        outcome = self.outcome("box-ships-actor")
        self.assertEqual(outcome.verdict, "refused",
                         f"a box shipping the fixture actor read {outcome.verdict}")
        self.assertIn("already carries", outcome.detail)

    def test_the_early_refusals_are_labelled_refused(self):
        """G4b (MG14): called directly, as AC9 will read it (the registry reads only problems)."""
        guards = _preflight().build_guards
        for name, cause in (("box-no-tool", "not found in the built box"),
                            ("box-no-rebuilder", "tropo-rebuild-index.py not found"),
                            ("box-ships-actor", "already carries")):
            with self.subTest(box=name):
                outcome, problems, _ = guards.post_upgrade_diagnostic_on_initialized_copy(_box(name))
                self.assertEqual(outcome, "refused", f"{name}: outcome {outcome}")
                self.assertTrue(any(cause in p for p in problems), problems)

    def test_a_diagnostic_past_its_timeout_could_not_run_and_leaves_no_process(self):
        """G5a (MG15): the timeout lowered to 5 s on the loaded module for this run; the stand-in
        sleeps 120 s after writing its pid."""
        run = gate_run("standin-sleeps")
        outcome = run["outcome"]
        self.assertEqual(outcome.verdict, "operational-error",
                         f"a diagnostic past its timeout read {outcome.verdict}")
        self.assertIn("TimeoutExpired", outcome.detail)
        pid = int(run["pidfile"].read_text(encoding="utf-8"))
        try:
            os.kill(pid, 0)
            alive = True
        except ProcessLookupError:
            alive = False
        self.assertFalse(alive, f"the stand-in (pid {pid}) outlived the gate")
        self.assertLess(run["seconds"], 90, "the gate waited for the stand-in instead of killing it")

    def test_a_diagnostic_that_writes_no_receipt_could_not_run(self):
        """G5b (MG16)."""
        outcome = self.outcome("standin-no-receipt")
        self.assertEqual(outcome.verdict, "operational-error", f"no receipt read {outcome.verdict}")
        self.assertIn("no readable receipt", outcome.detail)

    def test_a_box_with_a_symlink_cycle_and_an_outward_folder_link_passes_untouched(self):
        """G6 (MG17): links are copied as links: the cycle is not walked, and the outside folder,
        which holds a file no one may read, is not copied. The box is byte-identical by link
        text; the outside folder is unchanged."""
        _box("box-links")
        outside_before = _tree(_scratch() / OUTSIDE_BOX_FOLDER)
        run = gate_run("box-links")
        outcome = run["outcome"]
        self.assertEqual(outcome.verdict, "pass",
                         f"the box with folder links read {outcome.verdict}: {outcome.detail[:300]}")
        self.assertEqual(run["before"], run["after"], "the gate changed the box")
        self.assertEqual(run["after"].get("fixture-links/loop"), "link:.")
        self.assertEqual(_tree(_scratch() / OUTSIDE_BOX_FOLDER), outside_before)

    def test_genesis_that_leaves_no_identity_is_refused(self):
        """G7 (MG12): a rebuilder that exits 0 and mints no studio identity is refused by the
        gate's own identity check, not left to the diagnostic."""
        outcome = self.outcome("box-stub-rebuilder")
        self.assertIn("studio identity absent", outcome.detail,
                      f"genesis without identity read {outcome.verdict}: {outcome.detail[:200]}")
        self.assertEqual(outcome.verdict, "refused")


# =============================================================================
# Phase 5b: a hung primitive is stopped with the run. The gate starts the diagnostic in its own
# session and, on timeout, sends its group SIGTERM, then SIGKILL after a grace; the diagnostic,
# on SIGTERM or SIGINT, kills the primitive it is running (which has a session of its own),
# removes its scratch copy and writes a receipt that says it was interrupted (UNAVAILABLE).
# The REAL diagnostic, with exercise A's tool hanging (LIST_HANGS).
# =============================================================================

def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _marked() -> list:
    """The pids whose command line carries the hung sleeper's marker."""
    found = subprocess.run(["pgrep", "-f", HUNG_MARKER], capture_output=True, text=True)
    return sorted(int(p) for p in found.stdout.split())


def _scratch_roots() -> set:
    """The diagnostic's and the gate's scratch folders under the temp root."""
    return {p.name for p in Path(tempfile.gettempdir()).iterdir()
            if p.name.startswith(("tropo-post-upgrade-diagnostic-", "tropo-box-post-upgrade-diagnostic-"))}


class GateStopsAHungDiagnostic(unittest.TestCase):
    """A hung primitive is stopped with the run, and nothing of it survives."""

    def setUp(self):
        self.roots_before = _scratch_roots()
        self.pids = []
        self.addCleanup(self._reap)

    def _reap(self):
        """Whatever the result, kill what the hung primitive left, and its scratch."""
        for pid in set(self.pids + _marked()):
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        for name in _scratch_roots() - self.roots_before:
            shutil.rmtree(Path(tempfile.gettempdir()) / name, ignore_errors=True)

    def _survivors(self, pidfile: Path) -> list:
        self.assertTrue(pidfile.is_file(), "fixture premise: the hung primitive never started")
        self.pids = [int(p) for p in pidfile.read_text(encoding="utf-8").split()]
        deadline = time.monotonic() + 10           # a killed orphan is reaped by launchd, not us
        while time.monotonic() < deadline and ([p for p in self.pids if _alive(p)] or _marked()):
            time.sleep(0.2)
        return sorted(set([p for p in self.pids if _alive(p)] + _marked()))

    def test_a_gate_timeout_stops_the_hung_primitive_and_leaves_no_scratch(self):
        run = gate_run("box-hung-primitive")
        outcome = run["outcome"]
        survivors = self._survivors(run["pidfile"])
        self.assertEqual(survivors, [],
                         f"processes of the hung primitive outlived the gate: {survivors}")
        left = sorted(_scratch_roots() - self.roots_before)
        self.assertEqual(left, [], f"scratch folders the run left under the temp root: {left}")
        self.assertEqual(outcome.verdict, "operational-error",
                         f"a timed-out diagnostic read {outcome.verdict} at the gate")
        self.assertIn("TimeoutExpired", outcome.detail)
        self.assertEqual(outcome.evidence.get("interrupted"), {"signal": "SIGTERM", "during": "A"},
                         "the diagnostic's own receipt does not say it was interrupted")
        guards = _preflight().build_guards
        self.assertLess(run["seconds"], GATE_TIMEOUTS["box-hung-primitive"]
                        + guards.POST_UPGRADE_DIAGNOSTIC_GRACE + 60)

    def test_the_diagnostic_on_sigint_kills_its_primitive_and_says_so(self):
        """Without the gate: an operator's SIGINT to the tool itself."""
        studio = _variant("a-hangs")
        pidfile = _scratch() / "gate-pids" / "a-hangs-sigint"
        pidfile.parent.mkdir(parents=True, exist_ok=True)
        if pidfile.exists():
            pidfile.unlink()
        receipt_path = _scratch() / "receipts" / "a-hangs-sigint.json"
        receipt_path.parent.mkdir(parents=True, exist_ok=True)
        proc = subprocess.Popen([sys.executable, "-X", "pycache_prefix=",
                                 str(studio / "vault" / "tools" / DIAGNOSTIC), "--as", ACTOR,
                                 "--receipt", str(receipt_path)], cwd=str(studio),
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                env=_tool_env({"PUD_GATE_PIDFILE": str(pidfile)}),
                                start_new_session=True)
        self.addCleanup(lambda: proc.poll() is None and os.killpg(proc.pid, signal.SIGKILL))
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline and proc.poll() is None and not pidfile.is_file():
            time.sleep(0.2)
        time.sleep(0.5)                            # the pid line is written before the sleep
        proc.send_signal(signal.SIGINT)
        out, err = proc.communicate(timeout=120)
        survivors = self._survivors(pidfile)
        self.assertEqual(survivors, [],
                         f"processes of the hung primitive outlived the diagnostic: {survivors}")
        self.assertEqual(proc.returncode, 3, f"the interrupted diagnostic exited {proc.returncode}"
                                             f"\n{out[-800:]}\n{err[-800:]}")
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        self.assertEqual((receipt["verdict"], receipt.get("interrupted")),
                         ("UNAVAILABLE", {"signal": "SIGINT", "during": "A"}))
        a = next(p for p in receipt["primitives"] if p["id"] == "A")
        self.assertIn("interrupted by SIGINT while it ran", a["detail"])
        self.assertEqual([p["id"] for p in receipt["primitives"]], SPEC_IDS)
        self.assertTrue(receipt["scratch_removed"])
        self.assertFalse(Path(receipt["scratch_root"]).exists())
        self.assertIn("INTERRUPTED: SIGINT during A", out)

    def test_a_fail_read_before_the_stop_is_named_in_the_gates_detail(self):
        """Ruling 1: an interrupted run reads could-not-run even after a FAIL, and says so."""
        run = gate_run("box-fail-then-hang")
        self._survivors(run["pidfile"])          # the premise (PREFLIGHT hung), and the clean-up
        self.assertIn("A FAIL", run["outcome"].detail,
                      f"the stopped run read {run['outcome'].verdict}: {run['outcome'].detail[:300]}")

    def test_a_stopped_diagnostic_gets_180_seconds_before_sigkill(self):
        """Ruling 2: the grace is long enough to remove an Argo-sized scratch copy."""
        self.assertEqual(getattr(_preflight().build_guards, "POST_UPGRADE_DIAGNOSTIC_GRACE", None), 180)


# =============================================================================
# Phase 6: three holes A213's mutation pass found at 0e4e22bcb (gate-diagnostic-0e4e22bcb.md).
# The code was right on all three paths and nothing tested them: each mutation survived the whole
# file. One class per hole so that its named control (acceptance_control_post_upgrade_diagnostic.py)
# runs exactly it. Each test asserts its PREMISE first: a control only bites if the rest of the
# run would have read PASS, or occupied, or a verdict, without the mechanism under test.
# =============================================================================

class InterruptedDuringTheSecondInventory(_DiagnosticCase):
    """DI1. Existing interruption tests stop the run during exercise A. A stop AFTER all six
    primitives finished, during the second inventory, leaves six PASS and no inventory verdict;
    only `if receipt.get("interrupted")` keeps that from folding into PASS and exit 0."""

    def test_a_stop_during_the_second_inventory_reads_unavailable_and_removes_the_scratch(self):
        pud = _pud()
        real, calls = pud.take_inventory, []

        def stopped_on_the_second_pass(studio):
            calls.append(studio)
            if len(calls) == 2:
                os.kill(os.getpid(), signal.SIGINT)    # pud.diagnose's own handler takes it
            return real(studio)

        with mock.patch.object(pud, "take_inventory", stopped_on_the_second_pass):
            receipt = self.receipt("di1-interrupted-during-inventory-after", "pass",
                                   json_out=True, timeouts={})
        self.assertEqual(len(calls), 2, "the patched take_inventory was not called twice: the stop "
                                        "never reached the second inventory")
        self.assertEqual(self.vector(receipt)[:], [(pid, "PASS", None) for pid in SPEC_IDS],
                         "premise: all six primitives must have finished and passed, so that only "
                         "the interrupted override stands between this run and PASS")
        self.assertEqual(receipt.get("interrupted"), {"signal": "SIGINT", "during": "inventory-after"})
        self.assertEqual((receipt["verdict"], receipt["exit"]), ("UNAVAILABLE", 3),
                         f"an interrupted run read {receipt['verdict']} (exit {receipt['exit']}): "
                         f"a stop during the second inventory is no verdict on the Studio")
        self.assertTrue(receipt["scratch_removed"])
        self.assertFalse(Path(receipt["scratch_root"]).exists(), "the scratch copy was left behind")
        self.assertIn("INTERRUPTED: SIGINT during inventory-after", pud.render(receipt))


class UnreadableProbeOwnerCountsAsOccupied(_DiagnosticCase):
    """DI2. A probe-owner list that is there and cannot be read is OCCUPIED, as a readable one
    is: reading it as free would have exercise A make a second working list for the owner beside
    the one holding someone's work (`working_list` keeps `unreadable` apart from `absent`)."""

    def test_an_unreadable_probe_owner_list_is_occupied_and_a_does_not_run(self):
        studio = _variant("owner-unreadable")
        outcome = importlib.import_module("lib.list_rows").working_list(studio, _pud().PROBE_OWNER)
        self.assertEqual(outcome["outcome"], "unreadable",
                         f"premise: the seeded list must read UNREADABLE, not {outcome['outcome']}")
        receipt = self.receipt("di2-owner-unreadable", "owner-unreadable")
        state = receipt["setup"]["probe_owner"]["state"]
        self.assertEqual(state, "occupied",
                         f"an unreadable probe-owner list read as {state}, not occupied")
        a = self.primitive(receipt, "A")
        self.assertEqual((a["verdict"], a["reason"]), ("UNAVAILABLE", "probe-owner-occupied"),
                         f"A read ({a['verdict']}, {a['reason']}) beside an unreadable probe-owner list")
        self.assertEqual(a["runs"], [], "A ran beside an unreadable probe-owner list")


class SubstrateWithoutAVerdictIsUnavailable(_DiagnosticCase):
    """DI3. The spec's SUBSTRATE row: tropo-test exits 4, 5 or 7 with no verdict in its JSON are
    UNAVAILABLE and the exit is named. If that branch returned PASS, a crashed tropo-test would
    read as a green Studio (Metis 617)."""

    def test_an_error_answer_with_no_verdict_is_unavailable_and_names_the_exit(self):
        for code in (4, 5, 7):
            with self.subTest(exit=code):
                receipt = self.receipt(f"di3-substrate-exit-{code}", f"substrate-exit-{code}")
                others = [(p["id"], p["verdict"]) for p in receipt["primitives"] if p["id"] != "SUBSTRATE"]
                self.assertEqual(others, [(pid, "PASS") for pid in SPEC_IDS if pid != "SUBSTRATE"],
                                 "premise: the other five primitives must pass, so that SUBSTRATE "
                                 "alone decides the overall verdict")
                substrate = self.primitive(receipt, "SUBSTRATE")
                self.assertEqual(json.loads(substrate["runs"][0]["stdout"]), {"status": "error"},
                                 "premise: the stand-in's answer carries no verdict")
                self.assertEqual(substrate["runs"][0]["exit"], code)
                self.assertEqual(substrate["verdict"], "UNAVAILABLE",
                                 f"SUBSTRATE read {substrate['verdict']} for tropo-test exit {code}")
                self.assertIn(f"tropo-test exit {code}", substrate["detail"])
                self.assertNotEqual(receipt["verdict"], "PASS",
                                    f"the run read {receipt['verdict']} with SUBSTRATE unavailable")


if __name__ == "__main__":
    unittest.main()
