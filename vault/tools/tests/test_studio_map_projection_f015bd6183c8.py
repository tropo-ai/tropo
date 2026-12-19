"""f015bd6183c8 — the studio-map render projects committed sources only.

The defect (Metis G129, 2026-09-09): boards/po/studio-map.html is committed, but
its subsystem, count and capsule sections were read from vault/00-index.jsonl, a
per-machine gitignored product. Two clones of one tree rendered different bytes,
the render test dirtied the committed file on every machine, and a stale index
put "1 tools" on the board under a fingerprint that called it fresh.

The cure (Argus A179's ruling, agents/argus/.tropo-capsule/workspace/a179/
lifecycle-fix/t72-unblock-response.md §"Studio Map"): ONE deterministic in-memory
projection of the governed source files, read through tropo-rebuild-index.py's
own collectors and parsers, handed to the render AND the fingerprint. No index
is read or written by the default render, no git is consulted, --overlay stays
labelled live state outside the fingerprint.

Every test here runs against a small synthetic studio written by `make_fixture`
(no copy of this studio), so each expectation is written down in this file and
never read back from the code under test. Each test names, in its docstring, the
code removal that turns it red; those mutations were run once when the file was
written (see the task's close).

Standalone: python3 -B vault/tools/tests/test_studio_map_projection_f015bd6183c8.py
"""
from __future__ import annotations

import ast
import contextlib
import importlib.util as _ilu
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "vault" / "tools"
TOOL = TOOLS / "tropo-render-studio-map.py"
INDEXER = TOOLS / "tropo-rebuild-index.py"


def _load(name: str, path: Path):
    spec = _ilu.spec_from_file_location(name, path)
    module = _ilu.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


render_map = _load("f015bd6183c8_render_studio_map", TOOL)

OUTPUT_REL = Path("boards") / "po" / "studio-map.html"
INDEX_REL = Path("vault") / "00-index.jsonl"
MAP_REL = Path("docs") / "tropo-studio-map.md"
RESOURCES_REL = Path("vault") / "templates" / "root-docs" / "studio-map-resources.md"

ROOT_UID = "aae9a37b"  # the tropo-subsystems root every hub declares membership in
HUB_A, HUB_B, NOT_A_HUB = "a0a0a0a1", "a0a0a0a2", "a0a0a0a3"

#: One file per contributing source shape. The comment on each names the
#: indexer path it exercises.
FILES = {
    # markdown frontmatter, vault/files/ (Source 1, process_file)
    "vault/files/a0a0a0a1.md": (
        "---\nuid: a0a0a0a1\ntype: project\ntitle: \"Hub Alpha\"\nmember_of:\n- aae9a37b\n"
        "subsystem_home: agents/   # the folder this subsystem calls home\n---\n\n# Hub Alpha\n"
    ),
    "vault/files/a0a0a0a2.md": (
        "---\nuid: a0a0a0a2\ntype: project\ntitle: \"Hub Beta\"\nmember_of:\n- aae9a37b\n---\n\n# Hub Beta\n"
    ),
    "vault/files/a0a0a0a3.md": (
        "---\nuid: a0a0a0a3\ntype: project\ntitle: \"Not a hub\"\nmember_of:\n- b0b0b0b0\n---\n\n# Other\n"
    ),
    # a tool's Python docstring (collect_vault_tools_records -> process_tool_file)
    "vault/tools/tropo-fixture-py.py": (
        '#!/usr/bin/env python3\n"""\n---\nuid: c0c0c0c1\ntitle: fixture python tool\ntype: tool\n'
        'status: active\nsubsystem_hub:\n- a0a0a0a1\n---\n"""\nprint("fixture")\n'
    ),
    # a tool's JSON tropo_metadata (collect_vault_tools_records -> split_json_tropo_metadata)
    "vault/tools/tropo-fixture-json.json": json.dumps(
        {
            "name": "fixture-json",
            "tropo_metadata": {
                "uid": "c0c0c0c2",
                "title": "fixture json tool",
                "type": "tool",
                "status": "active",
                "subsystem_hub": ["a0a0a0a2"],
            },
        },
        indent=2,
    ) + "\n",
    # a tool's markdown frontmatter (collect_vault_tools_records, .md branch)
    "vault/tools/tropo-fixture-md.md": (
        "---\nuid: c0c0c0c3\ntitle: fixture markdown tool\ntype: tool\nsubsystem_hub: [a0a0a0a1]\n---\n\n# md tool\n"
    ),
    # a capsule's markdown frontmatter (collect_capsule_records)
    "vault/capsules/tropo-fixture.capsule.md": (
        "---\nuid: c0c0c0c4\ntype: capsule-definition\ntitle: \"fixture — Capsule Definition\"\n"
        "version: '1.2'\ndescription: 'Governs the fixture records.'\nsubsystem_hub:\n- a0a0a0a1\n---\n\n# capsule\n"
    ),
    "vault/playbooks/c0c0c0c5.md": (
        "---\nuid: c0c0c0c5\ntype: playbook\ntitle: fixture playbook\nsubsystem_hub:\n- a0a0a0a2\n---\n\n# pb\n"
    ),
    "vault/skills/tropo-fixture-skill.md": (
        "---\nuid: c0c0c0c6\ntype: how-to\ntitle: fixture skill\nsubsystem_hub:\n- a0a0a0a2\n---\n\n# skill\n"
    ),
    # no declared type: the actions collector's own rule turns 'tool' into 'action'
    "vault/actions/tropo-fixture-action.md": (
        "---\nuid: c0c0c0c7\ntitle: fixture action\nsubsystem_hub:\n- a0a0a0a2\n---\n\n# action\n"
    ),
    # archive semantics: neither record is on the current surface, so neither counts
    "vault/files/c0c0c0c8.md": (
        "---\nuid: c0c0c0c8\ntype: tool\ntitle: archived tool\nstate: archived\nsubsystem_hub:\n- a0a0a0a1\n---\n\n# old\n"
    ),
    "vault/capsules/tropo-old-fixture.capsule.md": (
        "---\nuid: c0c0c0c9\ntype: capsule-definition\ntitle: \"old fixture capsule\"\nstatus: superseded\n"
        "version: '0.9'\nsubsystem_hub:\n- a0a0a0a1\n---\n\n# superseded\n"
    ),
    # source precedence: the SAME entity (uid, type, title) from two sources. The
    # agents/ copy is collected FIRST, the vault/session-agents/ copy outranks it.
    "agents/fixture/sa-copy.md": (
        "---\nuid: c0c0c0ca\ntype: session-agent\ntitle: fixture session agent\nsubsystem_hub:\n- a0a0a0a1\n---\n\n# copy\n"
    ),
    "vault/session-agents/c0c0c0ca.md": (
        "---\nuid: c0c0c0ca\ntype: session-agent\ntitle: fixture session agent\nsubsystem_hub:\n- a0a0a0a2\n---\n\n# sa\n"
    ),
    MAP_REL.as_posix(): "---\nuid: f0f0f0f1\ntitle: \"Fixture Map\"\n---\n\n# Fixture Map\n\nOne sentence.\n",
    # f01513370a02 item 4: the Map renderer refuses when the Review is missing at its stable path.
    # This one has no Appendix A rows, so it gives the Map no figures and no fingerprint label:
    # every assertion below tests what it tested before the Review became required.
    "docs/architecture-review/tropo-l1-architecture-review.md": (
        "---\nuid: f0f0f0f2\ntitle: \"Fixture Review\"\n---\n\n# Fixture Review\n\nNo figures.\n"
    ),
    RESOURCES_REL.as_posix(): "---\ntitle: resources\n---\n\n- [The Map](docs/tropo-studio-map.md) — the source.\n",
}

ZERO = {t: 0 for t in render_map.COUNT_TYPES}
EXPECTED_COUNTS = {
    HUB_A: dict(ZERO, **{"tool": 2, "capsule-definition": 1}),
    HUB_B: dict(ZERO, **{"tool": 1, "playbook": 1, "how-to": 1, "session-agent": 1, "action": 1}),
}
EXPECTED_SUBSYSTEMS = [
    {"uid": HUB_A, "title": "Hub Alpha", "home": "agents/", "path": "vault/files/a0a0a0a1.md"},
    {"uid": HUB_B, "title": "Hub Beta", "home": "vault/", "path": "vault/files/a0a0a0a2.md"},
]
EXPECTED_CAPSULES = [
    {
        "uid": "c0c0c0c4",
        "title": "fixture — Capsule Definition",
        "description": "Governs the fixture records.",
        "version": "1.2",
        "hubs": [HUB_A],
        "path": "vault/capsules/tropo-fixture.capsule.md",
    }
]


def make_fixture(parent: Path, name: str = "studio") -> Path:
    studio = parent / name
    for rel, text in FILES.items():
        path = studio / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return studio


def run_main(*args: str) -> "tuple[int, str, str]":
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = render_map.main(list(args))
    return code, out.getvalue(), err.getvalue()


def render(studio: Path, *args: str) -> str:
    code, _out, err = run_main("--vault-path", str(studio), *args)
    if code != 0:
        raise AssertionError(f"render failed ({code}): {err}")
    return (studio / OUTPUT_REL).read_text(encoding="utf-8")


def check_stale(studio: Path) -> "tuple[int, str]":
    code, out, err = run_main("--vault-path", str(studio), "--check-stale")
    return code, out + err


def replace_once(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    count = text.count(old)
    if count != 1:
        raise AssertionError(f"{path.name}: expected exactly one {old!r}, found {count}")
    path.write_text(text.replace(old, new), encoding="utf-8")


def inputs_of(studio: Path) -> "dict[str, str]":
    return dict(
        render_map.fingerprint_inputs(
            studio / MAP_REL, studio / RESOURCES_REL, render_map.build_projection(studio), root=studio
        )
    )


def section(html_text: str, name: str) -> str:
    m = re.search(rf'<section class="map-derived map-{name}"[^>]*>(.*?)</section>', html_text, re.DOTALL)
    if not m:
        raise AssertionError(f"no map-{name} section")
    return m.group(1)


class TheProjectionReadsEveryMetadataFormat(unittest.TestCase):
    """Each contributing format reaches the projection: markdown frontmatter
    (hubs, capsule, playbook, skill, action, session agent), a tool's Python
    docstring, a tool's JSON tropo_metadata, a tool's markdown frontmatter.
    Mutation: drop "collect_vault_tools_records" from SOURCE_COLLECTORS and the
    three tool formats vanish (tool counts 2/1 -> 0/0)."""

    def test_the_projection_is_exactly_the_fixture(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            projection = render_map.build_projection(make_fixture(Path(tmp)))
            self.assertEqual(projection["subsystems"], EXPECTED_SUBSYSTEMS)
            self.assertEqual(projection["counts"], EXPECTED_COUNTS)
            self.assertEqual(projection["capsules"], EXPECTED_CAPSULES)

    def test_moving_a_hub_in_each_format_moves_the_count_and_the_verdict(self) -> None:
        cases = (
            ("python docstring", "vault/tools/tropo-fixture-py.py", HUB_A, HUB_B, "tool"),
            ("json tropo_metadata", "vault/tools/tropo-fixture-json.json", HUB_B, HUB_A, "tool"),
            ("tool markdown", "vault/tools/tropo-fixture-md.md", HUB_A, HUB_B, "tool"),
            ("capsule markdown", "vault/capsules/tropo-fixture.capsule.md", HUB_A, HUB_B, "capsule-definition"),
        )
        for label, rel, source_hub, target_hub, kind in cases:
            with self.subTest(format=label), tempfile.TemporaryDirectory() as tmp:
                studio = make_fixture(Path(tmp))
                before_html = render(studio)
                self.assertEqual(check_stale(studio)[0], 0, label)
                replace_once(studio / rel, source_hub, target_hub)
                counts = render_map.build_projection(studio)["counts"]
                self.assertEqual(counts[source_hub][kind], EXPECTED_COUNTS[source_hub][kind] - 1, label)
                self.assertEqual(counts[target_hub][kind], EXPECTED_COUNTS[target_hub][kind] + 1, label)
                code, said = check_stale(studio)
                self.assertEqual(code, 1, f"{label}: a moved hub must make the render STALE")
                self.assertIn("STALE", said)
                after_html = render(studio)
                self.assertNotEqual(
                    section(before_html, "subsystems"), section(after_html, "subsystems"), label
                )


class TheDefaultRenderNeverReadsTheIndex(unittest.TestCase):
    """An absent, a stale, a garbage and an empty operator index all give the
    same default render bytes and a FRESH verdict, and the render never creates
    or rewrites the index. Mutation: in build_projection, read
    `read_index(root) or governed_records(root)` and the stale index wins."""

    STALE_ROWS = [
        {"uid": HUB_A, "type": "project", "title": "Hub Alpha (stale row)", "member_of": [ROOT_UID],
         "subsystem_home": "boards/", "path": "vault/files/a0a0a0a1.md"},
        {"uid": HUB_B, "type": "project", "title": "Hub Beta", "member_of": [ROOT_UID],
         "path": "vault/files/a0a0a0a2.md"},
        {"uid": "e0e0e0e1", "type": "tool", "title": "ghost tool", "subsystem_hub": [HUB_B]},
        {"uid": "e0e0e0e2", "type": "capsule-definition", "title": "ghost capsule", "subsystem_hub": [HUB_A]},
    ]

    def test_absent_stale_garbage_and_empty_indexes_render_identical_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            studio = make_fixture(Path(tmp))
            index = studio / INDEX_REL
            baseline = render(studio)
            self.assertFalse(index.exists(), "a default render must never create an index")
            states = {
                "stale": "".join(json.dumps(r) + "\n" for r in self.STALE_ROWS),
                "garbage": "not json\n{\"half\": \n",
                "empty": "",
            }
            for state, content in states.items():
                with self.subTest(index=state):
                    index.write_text(content, encoding="utf-8")
                    self.assertEqual(check_stale(studio)[0], 0, f"{state} index made a fresh render STALE")
                    self.assertEqual(render(studio), baseline, f"{state} index changed the default render")
                    self.assertEqual(index.read_text(encoding="utf-8"), content, "the render rewrote the index")

    def test_no_fingerprint_label_names_the_index(self) -> None:
        """Mutation: set PROJECTION_LABEL to INDEX_REL.as_posix() and the
        task's own criterion (no `hub-counts@vault/00-index.jsonl`) fails."""
        with tempfile.TemporaryDirectory() as tmp:
            studio = make_fixture(Path(tmp))
            labels = list(inputs_of(studio))
            self.assertFalse([label for label in labels if "00-index" in label], labels)
            self.assertIn(f"hub-counts@{render_map.PROJECTION_LABEL}", labels)
            self.assertIn(f"subsystems@{render_map.PROJECTION_LABEL}[2]", labels)
            self.assertIn(f"capsules@{render_map.PROJECTION_LABEL}[1]", labels)
            self.assertNotIn("hub-counts@vault/00-index.jsonl", render(studio))


class OneProjectionFeedsTheRenderAndTheFingerprint(unittest.TestCase):
    """The render builds the projection ONCE and hands that very object to the
    fingerprint; --check-stale builds it once from the same sources. Mutation:
    give fingerprint_inputs a second build_projection(...) call in _render and
    the render builds two (calls == 2, and not the same object)."""

    def test_render_and_check_stale_each_build_one_projection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            studio = make_fixture(Path(tmp))
            built: "list[dict]" = []
            real_build = render_map.build_projection

            def spy(root, **mode):
                projection = real_build(root, **mode)
                built.append(projection)
                return projection

            with mock.patch.object(render_map, "build_projection", spy), mock.patch.object(
                render_map, "fingerprint_inputs", wraps=render_map.fingerprint_inputs
            ) as fingerprint:
                render(studio)
                self.assertEqual(len(built), 1, "the render built more than one projection")
                self.assertIs(fingerprint.call_args[0][2], built[0], "the fingerprint hashed another object")
                built.clear()
                self.assertEqual(check_stale(studio)[0], 0)
                self.assertEqual(len(built), 1, "--check-stale built more than one projection")
                self.assertIs(fingerprint.call_args[0][2], built[0])


class ACommittedSourceChangeIsSeen(unittest.TestCase):

    def test_a_capsule_description_edit_changes_the_types_section_and_only_its_label(self) -> None:
        """Mutation: skip the capsules entry in fingerprint_inputs (`if caps:`
        -> `if False:`) and the edit leaves --check-stale FRESH."""
        with tempfile.TemporaryDirectory() as tmp:
            studio = make_fixture(Path(tmp))
            render(studio)
            before = inputs_of(studio)
            replace_once(
                studio / "vault/capsules/tropo-fixture.capsule.md",
                "Governs the fixture records.",
                "Governs the fixture records, edited.",
            )
            after = inputs_of(studio)
            code, said = check_stale(studio)
            self.assertEqual(code, 1, said)
            moved = sorted(label for label in before if before[label] != after.get(label))
            self.assertEqual(moved, [f"capsules@{render_map.PROJECTION_LABEL}[1]"])
            types = section(render(studio), "types")
            self.assertIn("Governs the fixture records, edited.", types)

    def test_adding_and_removing_a_tool_file_is_detected(self) -> None:
        """Raw metadata additions and removals, not paths chosen from an index.
        Mutation: skip the hub-counts entry in fingerprint_inputs and both
        verdicts read FRESH."""
        with tempfile.TemporaryDirectory() as tmp:
            studio = make_fixture(Path(tmp))
            render(studio)
            added = studio / "vault/tools/tropo-fixture-new.py"
            added.write_text(
                FILES["vault/tools/tropo-fixture-py.py"].replace("c0c0c0c1", "c0c0c0cb").replace(
                    "fixture python tool", "fixture added tool"
                ),
                encoding="utf-8",
            )
            self.assertEqual(render_map.build_projection(studio)["counts"][HUB_A]["tool"], 3)
            self.assertEqual(check_stale(studio)[0], 1, "an added tool file must make the render STALE")
            render(studio)
            self.assertEqual(check_stale(studio)[0], 0)
            added.unlink()
            self.assertEqual(render_map.build_projection(studio)["counts"][HUB_A]["tool"], 2)
            self.assertEqual(check_stale(studio)[0], 1, "a removed tool file must make the render STALE")

    def test_moving_a_hub_to_another_file_moves_its_link_and_the_verdict(self) -> None:
        """The box links each hub to its file, so a moved hub file is a changed
        render. Mutations: drop the path from subsystems_fingerprint (no label
        moves, --check-stale FRESH), or drop `rec['path'] = ...` from the
        indexer's collect_vault_files_records (the `vault/files/<uid>.md`
        fallback keeps the old link)."""
        with tempfile.TemporaryDirectory() as tmp:
            studio = make_fixture(Path(tmp))
            render(studio)
            before = inputs_of(studio)
            (studio / "vault/files/a0a0a0a2.md").rename(studio / "vault/files/hub-beta-a0a0a0a2.md")
            paths = [s["path"] for s in render_map.build_projection(studio)["subsystems"] if s["uid"] == HUB_B]
            self.assertEqual(paths, ["vault/files/hub-beta-a0a0a0a2.md"])
            after = inputs_of(studio)
            moved = sorted(label for label in before if before[label] != after.get(label))
            self.assertEqual(moved, [f"subsystems@{render_map.PROJECTION_LABEL}[2]"])
            code, said = check_stale(studio)
            self.assertEqual(code, 1, said)
            self.assertIn('href="../../vault/files/hub-beta-a0a0a0a2.md"', section(render(studio), "subsystems"))

    def test_a_one_character_map_edit_is_stale_and_restoring_it_is_fresh(self) -> None:
        """The existing control, unchanged. Mutation: drop the Map's own entry
        from fingerprint_inputs and the edit reads FRESH."""
        with tempfile.TemporaryDirectory() as tmp:
            studio = make_fixture(Path(tmp))
            render(studio)
            source = studio / MAP_REL
            original = source.read_bytes()
            self.assertEqual(check_stale(studio)[0], 0)
            source.write_bytes(original.replace(b"One sentence.", b"One sentence!"))
            code, said = check_stale(studio)
            self.assertEqual(code, 1)
            self.assertIn("STALE", said)
            source.write_bytes(original)
            code, said = check_stale(studio)
            self.assertEqual(code, 0)
            self.assertIn("FRESH", said)


class TheIndexersPopulationRulesHold(unittest.TestCase):

    def test_archived_and_superseded_records_are_not_counted(self) -> None:
        """Mutation: return the deduped records without partition_records and
        the archived tool counts (Hub Alpha tools 2 -> 3) and the superseded
        capsule renders."""
        with tempfile.TemporaryDirectory() as tmp:
            projection = render_map.build_projection(make_fixture(Path(tmp)))
            self.assertEqual(projection["counts"][HUB_A]["tool"], 2)
            self.assertNotIn("c0c0c0c9", [c["uid"] for c in projection["capsules"]])

    def test_a_same_entity_duplicate_keeps_the_higher_precedence_source(self) -> None:
        """The agents/ copy is collected first; vault/session-agents/ outranks
        it. Mutation: in the indexer's dedupe_by_source_precedence, iterate
        `records` instead of `sorted(records, key=_source_tier)` and the
        agents/ copy wins (Hub Alpha gains it)."""
        with tempfile.TemporaryDirectory() as tmp:
            counts = render_map.build_projection(make_fixture(Path(tmp)))["counts"]
            self.assertEqual(counts[HUB_B]["session-agent"], 1)
            self.assertEqual(counts[HUB_A]["session-agent"], 0)

    def test_a_vault_files_copy_outranks_a_session_agents_copy(self) -> None:
        """vault/files/ is the top tier, and only its path puts it there. The
        copy sits in a slug-named file, so no `vault/files/<uid>.md` fallback
        can stand in for a lost path. Mutation: drop `rec['path'] = ...` from
        the indexer's collect_vault_files_records and the vault/files copy falls
        to the bottom tier, the session-agents copy wins, Hub Alpha loses it."""
        with tempfile.TemporaryDirectory() as tmp:
            studio = make_fixture(Path(tmp))
            (studio / "vault/files/fixture-shared-agent-c0c0c0cc.md").write_text(
                "---\nuid: c0c0c0cc\ntype: session-agent\ntitle: fixture shared agent\n"
                "subsystem_hub:\n- a0a0a0a1\n---\n\n# canonical\n",
                encoding="utf-8",
            )
            (studio / "vault/session-agents/c0c0c0cc.md").write_text(
                "---\nuid: c0c0c0cc\ntype: session-agent\ntitle: fixture shared agent\n"
                "subsystem_hub:\n- a0a0a0a2\n---\n\n# copy\n",
                encoding="utf-8",
            )
            counts = render_map.build_projection(studio)["counts"]
            self.assertEqual(counts[HUB_A]["session-agent"], 1, "the vault/files/ copy must win")
            self.assertEqual(counts[HUB_B]["session-agent"], 1, "only c0c0c0ca, never the dropped copy")

    def test_two_documents_on_one_uid_refuse_rather_than_pick(self) -> None:
        """A different type, and the same type under a different title, are
        both two documents, not one entity seen twice. Mutation: make the
        indexer's collision branch never fire (render exits 0 in both cases),
        or compare type only (the same-type case exits 0)."""
        cases = (
            ("different type", "vault/skills/tropo-collides.md",
             "---\nuid: c0c0c0c1\ntype: how-to\ntitle: a different document\n---\n\n# x\n", "c0c0c0c1"),
            ("same type, different title", "agents/fixture/another-skill.md",
             "---\nuid: c0c0c0c6\ntype: how-to\ntitle: another skill entirely\n---\n\n# y\n", "c0c0c0c6"),
        )
        for label, rel, text, uid in cases:
            with self.subTest(collision=label), tempfile.TemporaryDirectory() as tmp:
                studio = make_fixture(Path(tmp))
                (studio / rel).write_text(text, encoding="utf-8")
                code, _out, err = run_main("--vault-path", str(studio))
                self.assertEqual(code, 1, label)
                self.assertIn("REFUSAL", err)
                self.assertIn(uid, err)
                self.assertFalse((studio / OUTPUT_REL).exists(), "a refused render left an artifact")
                code, said = check_stale(studio)
                self.assertEqual(code, 1)
                self.assertIn("REFUSAL", said)


class TheOverlayIsLabelledLiveAndOutsideTheFingerprint(unittest.TestCase):
    """--overlay adds exactly one labelled section and nothing else: the same
    fingerprint, the same bytes once that section is taken out, and an edit to
    the overlay's own source (the index) never makes the render stale.
    Mutation: drop the live-state caption from overlay_html."""

    def test_the_overlay_adds_only_its_labelled_section(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            studio = make_fixture(Path(tmp))
            (studio / INDEX_REL).write_text(
                json.dumps({"uid": "d0d0d0d1", "type": "project", "status": "active",
                            "title": "Live Project", "path": "vault/files/d0d0d0d1.md"}) + "\n",
                encoding="utf-8",
            )
            default = render(studio)
            overlaid = render(studio, "--overlay")
            live = re.search(r'<section class="this-studio">.*?</section>\n', overlaid, re.DOTALL)
            self.assertIsNotNone(live, "the overlay section is missing")
            self.assertIn("Live Project", live.group(0))
            self.assertIn("live state", live.group(0))
            self.assertIn("not part of the render fingerprint", live.group(0))
            self.assertNotIn('class="this-studio"', default)
            self.assertEqual(overlaid.replace(live.group(0), ""), default)
            (studio / INDEX_REL).write_text("", encoding="utf-8")
            self.assertEqual(check_stale(studio)[0], 0, "the overlay's source is not a render input")


class GenesisMakesTheShippedRenderStale(unittest.TestCase):

    def test_minting_the_studio_identity_makes_the_render_stale_and_names_the_studio(self) -> None:
        """A shipped box carries no identity and no index. Before this task the
        missing index made first boot's --check-stale STALE, and the re-render
        picked up the name genesis had just minted; the projection no longer
        reads the index, so the identity itself must be the input. Mutation:
        drop the studio-identity entry from fingerprint_inputs and the render
        stays FRESH behind the neutral header."""
        with tempfile.TemporaryDirectory() as tmp:
            studio = make_fixture(Path(tmp))
            shipped = render(studio, "--box")
            self.assertIn("This is the Studio Map for this studio.", shipped)
            self.assertEqual(check_stale(studio)[0], 0)
            (studio / ".tropo").mkdir(exist_ok=True)
            (studio / ".tropo" / "studio-identity.md").write_text(
                "---\nentity_name: Fixture Studio\nmint_prefix: f0f0\ncreated: 2026-09-12\n---\n\n# identity\n",
                encoding="utf-8",
            )
            code, said = check_stale(studio)
            self.assertEqual(code, 1, "genesis must make the shipped render STALE")
            self.assertIn("STALE", said)
            self.assertIn("<strong>Fixture Studio</strong>", render(studio))
            self.assertEqual(check_stale(studio)[0], 0)


class NoGitNoAbsolutePath(unittest.TestCase):

    def test_the_render_spawns_no_process(self) -> None:
        """A box with no .git renders: nothing in the projection may shell out
        (git ls-files, git show, a rebuild). Mutation: have governed_records run
        `git --version` and the patched Popen raises."""
        with tempfile.TemporaryDirectory() as tmp:
            studio = make_fixture(Path(tmp))
            self.assertFalse((studio / ".git").exists())
            saved = render_map._INDEXER
            render_map._INDEXER = None  # load the indexer inside the patch too
            try:
                with mock.patch("subprocess.Popen", side_effect=AssertionError("the render spawned a process")):
                    code, _out, err = run_main("--vault-path", str(studio))
            finally:
                if render_map._INDEXER is None:
                    render_map._INDEXER = saved
            self.assertEqual(code, 0, err)

    def test_the_same_tree_at_two_paths_renders_the_same_bytes(self) -> None:
        """Relative paths, stable order. Mutation: store `str(path)` (absolute)
        as a vault/files record's path and the two renders differ."""
        with tempfile.TemporaryDirectory() as tmp:
            first = make_fixture(Path(tmp), "one")
            second = Path(tmp) / "deeper" / "two"
            second.parent.mkdir()
            shutil.copytree(first, second)
            self.assertEqual(render(first), render(second))


class TheCompositionIsTheIndexersOwn(unittest.TestCase):
    """Drift guard. Source 1 (vault/files/) and the source-precedence dedup are
    the indexer's own functions, called by rebuild_index() and by the render
    alike, so neither can drift. What the render still lists itself is the
    collector order after Source 1; it is read back out of rebuild_index() here,
    so the day the indexer gains or reorders a source this fails instead of the
    Map quietly counting a different population."""

    @classmethod
    def setUpClass(cls) -> None:
        tree = ast.parse(INDEXER.read_text(encoding="utf-8"))
        cls.rebuild = next(
            node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "rebuild_index"
        )

    @staticmethod
    def _calls_in(function: ast.FunctionDef) -> "list[str]":
        return [
            name for _l, _c, name in sorted(
                (node.lineno, node.col_offset, node.func.id)
                for node in ast.walk(function)
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            )
        ]

    def _called_names(self) -> "list[str]":
        return self._calls_in(self.rebuild)

    def test_the_collectors_are_rebuild_index_s_own_sequence(self) -> None:
        """Mutation: drop any entry from SOURCE_COLLECTORS.

        Since 49a02bb7cc (talos T81, f01509d2252a) rebuild_index() no longer lists
        sources 2-14 itself: it calls collect_remaining_records(), which owns that
        enumeration (source 1 and the genesis mint stay in rebuild_index). The
        indexer's sequence is therefore rebuild_index's own collector calls with
        that one call replaced, in place, by the collector calls inside it.
        """
        tree = ast.parse(INDEXER.read_text(encoding="utf-8"))
        remaining = next(
            node for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name == "collect_remaining_records"
        )
        pattern = r"collect_\w+_records"
        expanded: "list[str]" = []
        for name in self._called_names():
            if name == "collect_remaining_records":
                expanded += [n for n in self._calls_in(remaining) if re.fullmatch(pattern, n)]
            elif re.fullmatch(pattern, name):
                expanded.append(name)
        calls = expanded
        self.assertIn("collect_remaining_records", self._called_names(),
                      "rebuild_index no longer goes through the seam; re-aim this guard")
        self.assertEqual(tuple(calls), ("collect_vault_files_records",) + render_map.SOURCE_COLLECTORS)

    def test_rebuild_index_dedupes_through_the_shared_function(self) -> None:
        """Mutation: have rebuild_index() call a local dedup instead of
        dedupe_by_source_precedence, and the render's rule is no longer the
        index's."""
        self.assertIn("dedupe_by_source_precedence", self._called_names())
        nested = [
            node.name for node in ast.walk(self.rebuild)
            if isinstance(node, ast.FunctionDef) and node is not self.rebuild
        ]
        self.assertNotIn("_source_tier", nested, "a second copy of the precedence tiers is back inside rebuild_index()")

    def test_the_render_reads_through_the_indexers_source_one_and_dedup(self) -> None:
        """Mutation: in governed_records, skip the dedup call (`deduped =
        records`), or read vault/files/ with a local glob, and the spy sees
        no call."""
        indexer = render_map._indexer()
        with tempfile.TemporaryDirectory() as tmp:
            studio = make_fixture(Path(tmp))
            with mock.patch.object(
                indexer, "collect_vault_files_records", wraps=indexer.collect_vault_files_records
            ) as source_one, mock.patch.object(
                indexer, "dedupe_by_source_precedence", wraps=indexer.dedupe_by_source_precedence
            ) as dedupe:
                render_map.build_projection(studio)
            self.assertEqual(source_one.call_count, 1)
            self.assertEqual(dedupe.call_count, 1)


class AnIndexerThatCannotReadRefuses(unittest.TestCase):
    """The projection reads through the indexer, so the indexer's own failures
    must stop the render loudly, never empty it quietly."""

    def test_a_missing_parser_sibling_refuses_instead_of_rendering_nothing(self) -> None:
        """Measured in review: with tropo-navblock-strip.py gone, process_file
        rejects every vault/files record, the render drew no subsystems, exited
        0, and then checked FRESH against itself. Mutation: drop the
        parse-failure refusal from governed_records and the render exits 0."""
        indexer = render_map._indexer()
        with tempfile.TemporaryDirectory() as tmp:
            studio = make_fixture(Path(tmp))
            good = render(studio)
            no_siblings = Path(tmp) / "no-siblings"
            no_siblings.mkdir()
            with mock.patch.object(indexer, "_TOOLS", no_siblings), mock.patch.object(
                indexer, "_NAVBLOCK_CLEAN_MODULE", None
            ):
                code, _out, err = run_main("--vault-path", str(studio))
                stale_code, said = check_stale(studio)
            self.assertEqual(code, 1, err)
            self.assertIn("REFUSAL", err)
            self.assertIn("did not parse", err)
            self.assertIn("a0a0a0a1.md", err)
            self.assertEqual(stale_code, 1, said)
            self.assertIn("REFUSAL", said)
            self.assertEqual((studio / OUTPUT_REL).read_text(encoding="utf-8"), good, "a refused render wrote output")

    def test_an_indexer_import_failure_refuses_and_names_the_module(self) -> None:
        """Measured in review: with PyYAML unimportable, the indexer's import
        raised out of main() as a traceback. Mutation: drop the `except
        ImportError` in _indexer and ModuleNotFoundError escapes main()."""
        with tempfile.TemporaryDirectory() as tmp:
            studio = make_fixture(Path(tmp))
            render(studio)
            broken = Path(tmp) / "broken-tools"
            broken.mkdir()
            (broken / render_map.INDEXER_FILENAME).write_text(
                "import tropo_f015bd6183c8_absent_dependency\n", encoding="utf-8"
            )
            saved = render_map._INDEXER
            render_map._INDEXER = None
            try:
                with mock.patch.object(render_map, "TOOLS_DIR", broken):
                    code, _out, err = run_main("--vault-path", str(studio))
                    stale_code, said = check_stale(studio)
            finally:
                render_map._INDEXER = saved
            self.assertEqual(code, 1, err)
            self.assertIn("REFUSAL", err)
            self.assertIn("tropo_f015bd6183c8_absent_dependency", err)
            self.assertEqual(stale_code, 1, said)
            self.assertIn("REFUSAL", said)


if __name__ == "__main__":
    unittest.main(verbosity=2)
