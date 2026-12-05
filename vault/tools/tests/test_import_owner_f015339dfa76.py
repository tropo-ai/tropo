#!/usr/bin/env python3
"""L4 (f015339dfa76): an imported record's owner is the principal or the executive that ran the import, never the tool and its version.

THE DEFECT. `vault/tools/tropo-import-walker.py` wrote `owner: import-walker-v1.0.6` into every sidecar, folder marker, vault entry, folder mirror and
index row it made, so every imported record was owned by a script and the Tasks and work views showed the principal's imports as nobody's. MindBridge's
agents rewrote the owner by hand on every sidecar and entry afterwards.

THE RULE (task What to Do 1; importer v2 AC3 builds on it, so there is ONE resolver and it lives in `lib/import_owner.py`):

    an explicit `--owner`  >  the executive the run names (`--executive`)  >  the Studio's principal  >  a named refusal;  never a tool and its version.

The Studio's principal is the SOLE active human principal, read the way `tropo-roadmap.py` reads it for an actor with no `--as` (zero or several is a
refusal that says how to cure it, never a guess). The owner string is a slug or a uid of at most 30 characters, because `process_file` in the indexer
truncates an owner to 30 and a longer value would differ between the entry and its index row.

WHAT STAYS THE TOOL'S NAME. `created_by` and `modified_by` are provenance: they really name the tool that wrote the bytes, and are not touched.

Each test fails to a different mutation (the controls: mutate_import_owner_f015339dfa76.py):

* the resolver tests die if the order is changed, the principal is read loosely, a tool name or a long value is accepted;
* the signature tests die if a writer gets a default owner back;
* the grep test dies if a tool-and-version owner is written anywhere in the walker;
* the end-to-end tests die if any one of the five surfaces (sidecar, entry, folder marker, folder mirror, index rows) falls back to the tool.

    cd vault/tools && python3 -m unittest tests.test_import_owner_f015339dfa76 -v
"""
from __future__ import annotations

import importlib.util
import inspect
import json
import re
import sys
import tempfile
import types
import unittest
from pathlib import Path

import yaml

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import index_surfaces  # noqa: E402


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, TOOLS / file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


WALKER = _load("tropo_import_walker_for_l4_owner", "tropo-import-walker.py")

HUMAN, AGENT_PRINCIPAL, SECOND_HUMAN = "3f58b5c5", "3f58b5c6", "3f58b5c7"


def import_owner():
    """lib/import_owner, or a failure that says it is not built (a red the test reports by assertion, not by ImportError)."""
    path = TOOLS / "lib" / "import_owner.py"
    if not path.is_file():
        raise AssertionError("there is no lib/import_owner.py: the one resolver of an imported record's owner is not built")
    from lib import import_owner as module
    return module


def principal(root: Path, uid: str, *, cls="human", status="active", state="active", name=None, superseded_by=None) -> None:
    files = root / "vault" / "files"
    files.mkdir(parents=True, exist_ok=True)
    extra = f"superseded_by: {superseded_by}\n" if superseded_by else ""
    (files / f"{uid}.md").write_text(
        f"---\nuid: '{uid}'\ntype: principal\nprincipal_class: {cls}\nname: {name or 'person-' + uid}\nstatus: {status}\nstate: {state}\n{extra}---\n\nA principal.\n",
        encoding="utf-8")


def resolved(case: unittest.TestCase, owner_module, root: Path, **kwargs):
    """resolve_owner for a case that EXPECTS an owner: a refusal is a failed assertion, not a stray exception."""
    try:
        return tuple(owner_module.resolve_owner(root, **kwargs))
    except (owner_module.OwnerRefused, owner_module.OwnerUnresolved) as refused:
        case.fail(f"resolve_owner({kwargs}) refused: {refused}")


class TheOrderOfThePrecedence(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        principal(self.root, HUMAN)
        self.owner = import_owner()

    def test_an_explicit_owner_beats_the_executive_and_the_principal(self):
        self.assertEqual(("alice", "owner"), resolved(self, self.owner, self.root, owner="alice", executive="bob"))

    def test_the_executive_beats_the_principal(self):
        self.assertEqual(("bob", "executive"), resolved(self, self.owner, self.root, executive="bob"))

    def test_with_neither_the_owner_is_the_sole_active_human_principal(self):
        self.assertEqual((HUMAN, "principal"), resolved(self, self.owner, self.root))

    def test_an_empty_executive_is_no_executive(self):
        self.assertEqual((HUMAN, "principal"), resolved(self, self.owner, self.root, owner="", executive=""))


class ThePrincipalIsTheSoleActiveHuman(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        self.owner = import_owner()

    def refused(self, *needles):
        with self.assertRaises(self.owner.OwnerUnresolved) as raised:
            self.owner.resolve_owner(self.root)
        for needle in needles:
            self.assertIn(needle, str(raised.exception))

    def test_no_principal_is_a_refusal_that_names_the_cure(self):
        self.refused("no active human principal", "--owner", "--executive")

    def test_two_active_humans_are_a_refusal_that_names_them(self):
        principal(self.root, HUMAN)
        principal(self.root, SECOND_HUMAN)
        self.refused("several active human principals", HUMAN, SECOND_HUMAN)

    def test_an_agent_principal_is_not_the_studios_principal(self):
        principal(self.root, AGENT_PRINCIPAL, cls="agent-executive")
        self.refused("--owner")

    def test_an_inactive_or_superseded_human_does_not_count(self):
        principal(self.root, HUMAN, status="retired")
        principal(self.root, SECOND_HUMAN, superseded_by=HUMAN)
        self.refused("--owner")

    def test_one_human_beside_agent_principals_is_the_principal(self):
        principal(self.root, HUMAN)
        principal(self.root, AGENT_PRINCIPAL, cls="agent-executive")
        self.assertEqual(HUMAN, resolved(self, self.owner, self.root)[0])

    def test_it_agrees_with_the_roadmap_tools_reading_of_the_sole_human(self):
        """One fact, two readers: `tropo-roadmap.py` resolves the actor with no --as the same way. They must name the same uid, and both refuse for zero and for two."""
        roadmap = _load("tropo_roadmap_for_l4_owner", "tropo-roadmap.py")
        principal(self.root, HUMAN)
        principal(self.root, AGENT_PRINCIPAL, cls="agent-executive")
        self.assertEqual(roadmap.resolve_actor(self.root, None)[0], self.owner.resolve_owner(self.root)[0])
        principal(self.root, SECOND_HUMAN)
        with self.assertRaises(Exception):
            roadmap.resolve_actor(self.root, None)
        with self.assertRaises(self.owner.OwnerUnresolved):
            self.owner.resolve_owner(self.root)


class AToolIsNeverAnOwner(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        principal(self.root, HUMAN)
        self.owner = import_owner()

    def test_the_walkers_own_name_and_version_are_refused_as_owner_and_as_executive(self):
        for value in ("import-walker-v1.0.6", "import-walker", f"{WALKER.TOOL_NAME}-v{WALKER.TOOL_VERSION}", "tropo-import-batch", "tropo-import-batch-v2"):
            for label, kwargs in (("owner", {"owner": value}), ("executive", {"executive": value})):
                with self.subTest(value=value, as_=label), self.assertRaises(self.owner.OwnerRefused):
                    self.owner.resolve_owner(self.root, **kwargs)

    def test_a_name_that_only_starts_like_a_tool_is_not_a_tool(self):
        self.assertEqual("import-walkers", resolved(self, self.owner, self.root, owner="import-walkers")[0])

    def test_the_owner_is_a_slug_or_a_uid_of_at_most_thirty_characters(self):
        for good in ("alice", "a" * 30, "talos-t113", HUMAN, "f015339dfa76"):
            with self.subTest(good=good):
                self.assertEqual(good, resolved(self, self.owner, self.root, owner=good)[0])
        for bad in ("a" * 31, "Alice", "two words", "alice!", "-alice", "a/b"):
            with self.subTest(bad=bad), self.assertRaises(self.owner.OwnerRefused):
                self.owner.resolve_owner(self.root, owner=bad)


class NoWriterHasADefaultOwner(unittest.TestCase):
    WRITERS = ("write_sidecar", "write_folder_marker", "render_folder_mirror", "write_folder_mirror",
               "append_projection_index_row", "append_folder_mirror_index_row", "render_vault_projection")

    def test_every_writer_takes_an_owner_and_none_has_a_default(self):
        for name in self.WRITERS:
            with self.subTest(writer=name):
                parameter = inspect.signature(getattr(WALKER, name)).parameters.get("owner")
                self.assertIsNotNone(parameter, f"{name} takes no owner")
                self.assertIs(parameter.default, inspect.Parameter.empty, f"{name} gives owner a default ({parameter.default!r})")

    def test_the_walker_writes_a_tool_and_version_owner_nowhere(self):
        """The task's grep: the tool-and-version string survives only as provenance (`created_by`, `modified_by`)."""
        source = (TOOLS / "tropo-import-walker.py").read_text(encoding="utf-8")
        found = [f"{n}: {line.strip()}" for n, line in enumerate(source.splitlines(), 1)
                 if "TOOL_VERSION" in line and re.search(r"\bowner\b", line) and not re.search(r"\b(created_by|modified_by)\b", line)]
        self.assertEqual([], found, "a tool-and-version owner is still written:\n" + "\n".join(found))

    def test_the_pair_renderer_writes_a_tool_default_owner_nowhere(self):
        """Importer v2 (f0150d693472) moved the sidecar and entry templates out of the walker into `lib/import_pair.py`, where the walker-only grep above
        cannot see them. The renderer writes the owner its dict says (`meta['owner']`); a line that names the owner AND the tool that wrote the record
        (`created_by`, `modified_by`, `TOOL_NAME`, `TOOL_VERSION`) is the 'default the owner to the tool' regression at its new site."""
        source = (TOOLS / "lib" / "import_pair.py").read_text(encoding="utf-8")
        found = [f"{n}: {line.strip()}" for n, line in enumerate(source.splitlines(), 1)
                 if re.search(r"\bowner\b", line) and re.search(r"\b(created_by|modified_by|TOOL_NAME|TOOL_VERSION)\b", line)]
        self.assertEqual([], found, "the pair renderer writes the tool as the owner:\n" + "\n".join(found))


def _seed(studio: Path) -> None:
    vault = studio / "vault"
    vault.mkdir(parents=True, exist_ok=True)
    for name, row in ((index_surfaces.CURRENT_INDEX_NAME, {"uid": "91c8000000f1", "state": "active"}),
                      (index_surfaces.ARCHIVE_INDEX_NAME, {"uid": "91c8000000f2", "state": "archived", "status": "done"})):
        (vault / name).write_text(json.dumps(row) + "\n")
    index_surfaces.route_record(studio, {"uid": "91c8000000ff", "state": "active"})


def _front(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    return yaml.safe_load(text[4:text.find("\n---", 4)])


class AnImportWritesThatOwnerOnEverySurface(unittest.TestCase):
    """The real CLI path in this process (`cmd_create_sidecar`, the path `cmd_ingest` and the folder tool reuse)."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        (self.root / ".tropo-studio").mkdir()
        _seed(self.root)
        principal(self.root, HUMAN)
        self.folder = self.root / "04-external-work" / "x"
        self.folder.mkdir(parents=True)
        (self.folder / "note.md").write_text("hello\n")

    def raw_import(self, **flags) -> None:
        """The import itself, refusals and all (for the cases that expect one)."""
        args = dict(source=str(self.folder / "note.md"), run_uid=None, executive=None, owner=None, mount_uid=None, mount_root=None)
        args.update(flags)
        WALKER.cmd_create_sidecar(types.SimpleNamespace(**args), self.root)

    def run_import(self, **flags) -> dict:
        args = dict(source=str(self.folder / "note.md"), run_uid=None, executive=None, owner=None, mount_uid=None, mount_root=None)
        args.update(flags)
        try:
            WALKER.cmd_create_sidecar(types.SimpleNamespace(**args), self.root)
        except SystemExit as refused:
            self.fail(f"the import was refused where an owner was expected: {refused}")
        current = self.root / "vault" / index_surfaces.CURRENT_INDEX_NAME
        rows = [r for r in index_surfaces.iter_jsonl(current) if r.get("uid")]
        projection = next(r for r in rows if r.get("type") == "external-artifact")
        mirror = next(r for r in rows if r.get("mirror_of"))
        return {"sidecar": _front(self.folder / ".tropo-studio" / "note.md.tropo.md")["owner"],
                "entry": _front(self.root / "vault" / "files" / f"{projection['uid']}.md")["owner"],
                "marker": _front(self.folder / ".tropo-studio" / ".tropo-folder.md")["owner"],
                "mirror": _front(self.root / "vault" / "files" / f"{mirror['uid']}.md")["owner"],
                "projection row": projection["owner"], "folder row": mirror["owner"]}

    def assertEverywhere(self, expected, surfaces):
        for surface, value in surfaces.items():
            with self.subTest(surface=surface):
                self.assertEqual(expected, str(value), f"the {surface} says owner {value!r}")
                self.assertNotIn("import-walker", str(value))

    def test_with_an_executive_every_surface_names_the_executive(self):
        self.assertEverywhere("talos", self.run_import(executive="talos"))

    def test_with_an_explicit_owner_every_surface_names_it(self):
        self.assertEverywhere("alice", self.run_import(owner="alice", executive="talos"))

    def test_with_neither_every_surface_names_the_principal(self):
        self.assertEverywhere(HUMAN, self.run_import())

    def test_reconcile_apply_is_a_second_creator_and_obeys_the_same_rule(self):
        event = {"action": "create_sidecar", "path": "04-external-work/x/note.md"}
        ok, err = WALKER._apply_event(self.root, event, "run", "talos")
        self.assertTrue(ok, err)
        self.assertEqual("talos", _front(self.root / "vault" / "files" / f"{event['target_uid']}.md")["owner"])
        self.assertEqual("talos", _front(self.folder / ".tropo-studio" / "note.md.tropo.md")["owner"])

    def quietly(self, call, *args):
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return call(*args)

    def test_reconcile_with_no_executive_names_the_principal_not_its_run_label(self):
        """`reconcile --apply` runs under the label 'cli-standalone' when no --executive is given: a label for the journal, not an owner."""
        args = types.SimpleNamespace(apply=True, write_journal=False, run_uid=None, executive=None, owner=None,
                                     scope='full-studio')
        self.quietly(WALKER.cmd_reconcile, args, self.root)
        self.assertEqual(HUMAN, str(_front(self.folder / ".tropo-studio" / "note.md.tropo.md")["owner"]))

    def test_apply_of_a_create_event_names_the_principal_not_its_run_label(self):
        event = json.dumps({"action": "create_sidecar", "path": "04-external-work/x/note.md"})
        args = types.SimpleNamespace(event=event, run_uid=None, executive=None, owner=None)
        self.quietly(WALKER.cmd_apply, args, self.root)
        self.assertEqual(HUMAN, str(_front(self.folder / ".tropo-studio" / "note.md.tropo.md")["owner"]))

    def test_ingest_names_one_owner_for_the_whole_sweep(self):
        (self.folder / "second.md").write_text("again\n")
        args = types.SimpleNamespace(root="04-external-work", dry_run=False, json=True, run_uid=None, executive="talos", owner=None,
                                     mount_uid=None, mount_root=None)
        self.quietly(WALKER.cmd_ingest, args, self.root)
        for name in ("note.md", "second.md"):
            with self.subTest(file=name):
                self.assertEqual("talos", str(_front(self.folder / ".tropo-studio" / f"{name}.tropo.md")["owner"]))

    def test_ingest_with_no_principal_and_no_executive_refuses_before_any_file(self):
        (self.root / "vault" / "files" / f"{HUMAN}.md").unlink()
        args = types.SimpleNamespace(root="04-external-work", dry_run=False, json=True, run_uid=None, executive=None, owner=None,
                                     mount_uid=None, mount_root=None)
        with self.assertRaises(SystemExit) as raised:
            self.quietly(WALKER.cmd_ingest, args, self.root)
        self.assertIn("--owner", str(raised.exception))
        self.assertFalse((self.folder / ".tropo-studio").exists())

    def test_an_ingest_dry_run_writes_nothing_and_needs_no_owner(self):
        (self.root / "vault" / "files" / f"{HUMAN}.md").unlink()
        args = types.SimpleNamespace(root="04-external-work", dry_run=True, json=True, run_uid=None, executive=None, owner=None,
                                     mount_uid=None, mount_root=None)
        self.quietly(WALKER.cmd_ingest, args, self.root)
        self.assertFalse((self.folder / ".tropo-studio").exists())

    def test_a_studio_with_no_principal_and_no_executive_refuses_and_writes_nothing(self):
        (self.root / "vault" / "files" / f"{HUMAN}.md").unlink()
        with self.assertRaises(SystemExit) as raised:
            self.raw_import()
        self.assertIn("--owner", str(raised.exception))
        self.assertFalse((self.folder / ".tropo-studio").exists(), "a refused import still wrote a sidecar folder")

    def test_a_tool_name_as_executive_refuses_and_writes_nothing(self):
        with self.assertRaises(SystemExit) as raised:
            self.raw_import(executive="import-walker-v1.0.6")
        self.assertIn("tool", str(raised.exception))
        self.assertFalse((self.folder / ".tropo-studio").exists())


#: Slugs and uids a YAML 1.1 reader (PyYAML, the Studio's) reads as something other than a string: booleans, null, integers (decimal, octal, hex, binary)
#: and a date. Each passes the resolver's shape rule, so each can reach a writer. (Metis G152 1570: `false`, `null` and `00123456` came back as False,
#: None and 42798 from the sidecar, the entry, the folder marker and the folder mirror, while both index rows kept the string.)
RETYPED_BY_YAML = ("true", "false", "yes", "no", "on", "off", "null", "0", "7", "123", "010", "0755", "00123456", "12345678",
                   "1234567890123456789012345678", "0x1f", "0b101", "2026-10-09")
#: Look-alikes PyYAML keeps as strings: they must stay BARE (the bytes of an ordinary owner do not change).
STAYS_A_STRING = ("alice", "y", "n", "nan", "1e3", "0o17", "12345678a", "talos-t113", "a1b2c3d4")


class AnOwnerKeepsItsStringOnEverySurface(unittest.TestCase):
    """The owner a person names is a STRING on every surface: a YAML reader gets back exactly the text the resolver returned."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        (self.root / ".tropo-studio").mkdir()
        _seed(self.root)
        principal(self.root, HUMAN)
        self.count = 0

    def import_with(self, owner: str) -> dict:
        """One import of its own folder with `--owner`; the six surfaces as a YAML reader and the index return them, and the sidecar's raw text."""
        self.count += 1
        folder = self.root / "04-external-work" / f"x{self.count}"
        folder.mkdir(parents=True)
        (folder / "note.md").write_text("hello\n")
        args = types.SimpleNamespace(source=str(folder / "note.md"), run_uid=None, executive="talos", owner=owner, mount_uid=None, mount_root=None)
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            WALKER.cmd_create_sidecar(args, self.root)
        sidecar_path = folder / ".tropo-studio" / "note.md.tropo.md"
        marker_path = folder / ".tropo-studio" / ".tropo-folder.md"
        sidecar, marker = _front(sidecar_path), _front(marker_path)
        rows = {r["uid"]: r for r in index_surfaces.iter_jsonl(self.root / "vault" / index_surfaces.CURRENT_INDEX_NAME) if r.get("uid")}
        return {"sidecar": sidecar["owner"], "entry": _front(self.root / "vault" / "files" / f"{sidecar['uid']}.md")["owner"],
                "marker": marker["owner"], "mirror": _front(self.root / "vault" / "files" / f"{marker['uid']}.md")["owner"],
                "projection row": rows[sidecar["uid"]]["owner"], "folder row": rows[marker["uid"]]["owner"],
                "_sidecar_text": sidecar_path.read_text(encoding="utf-8")}

    def test_every_owner_the_resolver_accepts_comes_back_the_same_string_from_every_surface(self):
        self.assertEqual([], [c for c in RETYPED_BY_YAML + STAYS_A_STRING if not import_owner().shape_ok(c)], "a candidate is not an owner the resolver accepts")
        for owner in RETYPED_BY_YAML + STAYS_A_STRING:
            surfaces = self.import_with(owner)
            for surface in ("sidecar", "entry", "marker", "mirror", "projection row", "folder row"):
                with self.subTest(owner=owner, surface=surface):
                    value = surfaces[surface]
                    self.assertIs(type(value), str, f"the {surface} gives owner {value!r} ({type(value).__name__}) for the owner {owner!r}")
                    self.assertEqual(owner, value, f"the {surface} says owner {value!r}, not {owner!r}")

    def test_an_ordinary_owner_stays_bare_so_its_bytes_do_not_move(self):
        for owner in STAYS_A_STRING:
            with self.subTest(owner=owner):
                self.assertIn(f"\nowner: {owner}\n", self.import_with(owner)["_sidecar_text"], "an owner a YAML reader keeps as a string was quoted")

    def test_no_template_writes_the_owner_bare(self):
        """Every `owner: {...}` line in the walker's templates AND in the pair renderer's (importer v2 moved the sidecar and entry templates into
        `lib/import_pair.py`) goes through the one scalar helper, so a later writer cannot bring the defect back."""
        bare = []
        for relative, helper in (("tropo-import-walker.py", "_owner_scalar("), ("lib/import_pair.py", "_bare_or_quoted(")):
            source = (TOOLS / relative).read_text(encoding="utf-8")
            bare += [f"{relative}:{n}: {line.strip()}" for n, line in enumerate(source.splitlines(), 1)
                     if re.match(r"^owner: \{", line) and helper not in line]
        self.assertEqual([], bare, "a template writes the owner without the scalar helper:\n" + "\n".join(bare))

    def test_the_unavailable_projection_keeps_the_string_in_owner_created_by_and_modified_by(self):
        """The tombstone written while a mounted source cannot be read defaults created_by and modified_by to the OWNER, so they carry the same text."""
        for owner in RETYPED_BY_YAML:
            text = WALKER.render_unavailable_projection({"uid": "aaaa00000001", "owner": owner, "title": "t", "source_filename": "t.md"}, "aaaa00000002", "unavailable")
            front = yaml.safe_load(text[4:text.find("\n---", 4)])
            for field in ("owner", "created_by", "modified_by"):
                with self.subTest(owner=owner, field=field):
                    self.assertIs(type(front[field]), str, f"{field} is {front[field]!r} ({type(front[field]).__name__}) for the owner {owner!r}")
                    self.assertEqual(owner, front[field])


if __name__ == "__main__":
    unittest.main()
