#!/usr/bin/env python3
"""f01540e9c045 (R1(a)): a release board's audience admits records from their FILES, not from this machine's index.

THE DEFECT. `release_board_refresh.Audience` asked `viewer_projection.SqliteGraphSource` (the per-machine
`vault/00-index.sqlite`) whether a record exists and what its `extraction_scope` is. A record this machine's
index lacked read `withheld:unindexed`, so it was a counted placeholder, out of `contributors`, out of the
`anchor` and the `fingerprint`. Two clones at ONE commit with different index states therefore rendered
different bytes for the same board, and the second could not fast-forward over the first (T118 measured: the
11 of 13 dirty files in a clone were release boards; A218 ruled R1(a), evt_b51c083be28ac6fe_00003470).

THE CURE under test: `SourceGraphSource` answers `has_node`, `record` and `vault_root` from the record's own
front matter, and `publication_audience` builds its projection on it. Nothing about WHAT is admitted may change
(admission is a privacy verdict: A218, evt 3478, "keep the admission differential"), only WHERE the answer is read.

WHAT IS PROVED, by outcome:
  * two checkouts at one commit, one with a complete index and one whose index lacks a member, render
    byte-identical pages and sidecars (the claim);
  * for every record in a real fixture Studio, in studio mode and in group mode, the verdict of an audience on
    the new graph equals the verdict of one on the SQLite graph the code used before (the differential);
  * a record the index lacks is admitted from its file; a uid no file carries is still `withheld:unindexed`;
    with no index file at all the page still renders.

WHAT TURNS EACH RED (controls: mutate_board_admission_from_source_f01540e9c045.py): the graph reads the index
again; `extraction_scope` ignored; a missing uid counted as present; the resident-source proof dropped.
"""
import dataclasses
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
import test_release_board_refresh_f015075f4be2 as rb  # noqa: E402  (its fixtures: ReleaseStudio, _authority_studio, ids)

adapter = rb.adapter
from lib import viewer_projection as vp  # noqa: E402

GENESIS = "9e5e0001"


def old_audience(root: Path, definition: dict):
    """The audience built the way the code did BEFORE R1(a): on the per-machine SQLite graph. Independent of the change."""
    new = adapter.publication_audience(root, definition)
    old_projection = vp.ViewerProjection.from_repo_root(root)            # its default graph is the SQLite one
    if new.mode == "studio":
        return adapter.Audience("studio", "studio", new.revision, None, root,
                                _projection=old_projection, _graph=old_projection._graph)
    return dataclasses.replace(new, _graph=old_projection._graph)


def verdicts(audience, uids) -> dict:
    return audience.admit(list(uids))


class LockedPlanStudio:
    """The locked-plan Studio of the existing suite, built once: a plan with frozen members and a placed task."""

    def __init__(self, base: Path, name: str = "studio"):
        s = self.s = rb.ReleaseStudio(base, name)
        ref, digest = s.manifest(rb.PLAN, [rb.SPEC_DONE, rb.SPEC_PASS, rb.MISSING])
        s.write(rb.PLAN, type="release-plan", title="The locked plan", status="locked", state="active",
                release_version="1.103.0", dev_spec_uids=[rb.SPEC_DONE, rb.SPEC_PASS, rb.MISSING], refs=[rb.CONTEXT],
                fan_in_manifest_ref=ref, fan_in_digest=digest, modified="2026-09-30")
        s.write(rb.SPEC_DONE, type="dev-spec", title="Spec whose status says done", status="done",
                state="active", modified="2026-09-28")
        s.write(rb.SPEC_PASS, type="dev-spec", title="Spec with a passing receipt", status="done",
                state="active", dev_spec_activation_uid=rb.ACT, modified="2026-09-28")
        s.passing_receipt(rb.SPEC_PASS)
        s.write(rb.CONTEXT, type="task", title="Context only, never scope", status="active", state="active",
                modified="2026-09-28")
        s.write(rb.PLACED, type="task", title="Placed on the version", status="active", state="active",
                owner="alice", modified="2026-09-28")
        s.roadmap(["1.103.0"], [(rb.PLACED, "1.103.0")])
        s.build_index()
        rb._planted(s.indexed(rb.PLAN) is not None and s.indexed(rb.SPEC_PASS) is not None, "records not indexed")


def copy_studio(source: Path, destination: Path) -> Path:
    shutil.copytree(source, destination, symlinks=True)
    return destination


def drop_from_index(root: Path, uid: str) -> None:
    """Make this machine's index lag: the record is in the files and in git, but not in THIS index."""
    with sqlite3.connect(root / "vault" / "00-index.sqlite") as connection:
        connection.execute("DELETE FROM entries WHERE uid = ?", (uid,))
        connection.execute("DELETE FROM edges WHERE src_uid = ? OR dst_uid = ?", (uid, uid))
    rb._planted(sqlite3.connect(root / "vault" / "00-index.sqlite").execute(
        "SELECT 1 FROM entries WHERE uid = ?", (uid,)).fetchone() is None, f"{uid} is still in the index")


class BoardAdmissionFromSource(unittest.TestCase):

    def setUp(self):
        self._tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="board-admission-")))
        self.addCleanup(shutil.rmtree, self._tmp, True)

    # --- the claim ------------------------------------------------------------------------------------------

    def test_two_checkouts_at_one_commit_with_different_indexes_render_identical_bytes(self):
        a = LockedPlanStudio(self._tmp, "a").s
        b_root = copy_studio(a.root, self._tmp / "b")
        drop_from_index(b_root, rb.SPEC_PASS)
        b = rb.ReleaseStudio.__new__(rb.ReleaseStudio)
        b.root = b_root
        rb._planted(a.indexed(rb.SPEC_PASS) is not None and b.indexed(rb.SPEC_PASS) is None,
                    "the two indexes do not differ: this test would prove nothing")
        for studio in (a, b):
            result = adapter.refresh_plans(studio.root, [rb.PLAN], gesture="fixture", force=True)
            rb._planted(result.written == [rb.PLAN], f"{studio.root.name} wrote {result.written}")
            self.assertIn("Spec with a passing receipt", studio.text(rb.PLAN),
                          f"{studio.root.name}: the record the index lacks is missing from the page")
        self.assertEqual(a.text(rb.PLAN), b.text(rb.PLAN), "the page depends on this machine's index")
        self.assertEqual(a.sidecar(rb.PLAN), b.sidecar(rb.PLAN), "the sidecar (fingerprint, anchor) depends on the index")
        self.assertEqual(a.page(rb.PLAN).read_bytes(), b.page(rb.PLAN).read_bytes())

    def test_a_record_the_index_lacks_is_admitted_from_its_file(self):
        s = LockedPlanStudio(self._tmp).s
        drop_from_index(s.root, rb.SPEC_PASS)
        definition = adapter.load_release_definition(s.root)
        self.assertEqual("withheld:unindexed", verdicts(old_audience(s.root, definition), [rb.SPEC_PASS])[rb.SPEC_PASS],
                         "premise: the old graph withholds a record its index lacks")
        self.assertEqual(adapter.ADMITTED,
                         verdicts(adapter.publication_audience(s.root, definition), [rb.SPEC_PASS])[rb.SPEC_PASS])

    def test_a_uid_no_file_carries_is_still_withheld_unindexed(self):
        s = LockedPlanStudio(self._tmp).s
        audience = adapter.publication_audience(s.root, adapter.load_release_definition(s.root))
        self.assertEqual("withheld:unindexed", verdicts(audience, [rb.MISSING])[rb.MISSING])
        self.assertEqual("withheld:unindexed", verdicts(audience, ["0badbeef"])["0badbeef"])

    def test_with_no_index_file_at_all_the_page_still_renders_the_same(self):
        a = LockedPlanStudio(self._tmp, "a").s
        b_root = copy_studio(a.root, self._tmp / "b")
        for leftover in (b_root / "vault").glob("00-index*"):
            leftover.unlink()
        rb._planted(not (b_root / "vault" / "00-index.sqlite").exists(), "the index file is still there")
        b = rb.ReleaseStudio.__new__(rb.ReleaseStudio)
        b.root = b_root
        adapter.refresh_plans(a.root, [rb.PLAN], gesture="fixture", force=True)
        adapter.refresh_plans(b.root, [rb.PLAN], gesture="fixture", force=True)
        self.assertEqual(a.text(rb.PLAN), b.text(rb.PLAN), "a Studio with no index renders a different page")

    # --- the differential: admission is a privacy verdict -----------------------------------------------------

    def _all_uids(self, root: Path) -> list:
        names = [p.stem.rsplit("-", 1)[-1] for p in (root / "vault" / "files").glob("*.md")]
        return sorted(set(names) | {rb.MISSING, "0badbeef"})

    def test_studio_mode_verdicts_equal_the_indexed_graph_for_every_record(self):
        s = LockedPlanStudio(self._tmp).s
        for uid, scope in ((rb.SHARED, "private"), (rb.ASK, "os"), (rb.UNRELATED, "team-reference"),
                           (rb.NARROW, None), (rb.SHIPPED, "ship")):
            s.write(uid, type="task", title=f"scope {scope}", status="active", state="active",
                    extraction_scope=scope, modified="2026-09-28")
        # A genesis-minted record is deliberately unscoped and carries `created_by: genesis-bootstrap`, which
        # resolve_effective_scope reads. The SQLite record never carried created_by, so neither may this one.
        s.write(GENESIS, type="task", title="genesis record", status="active", state="active",
                created_by="genesis-bootstrap", modified="2026-09-28")
        # And one with a READABLE file name: the graph must find it by its uid and report the synthesized path.
        s.path(rb.UNRELATED).rename(s.root / "vault" / "files" / f"a-readable-name-{rb.UNRELATED}.md")
        s.build_index()
        definition = adapter.load_release_definition(s.root)
        new = adapter.publication_audience(s.root, definition)
        rb._planted(new.mode == "studio", f"audience is {new.mode}")
        uids = self._all_uids(s.root)
        rb._planted(len(uids) >= 12, f"only {len(uids)} records to compare")
        self.assertEqual(verdicts(old_audience(s.root, definition), uids), verdicts(new, uids),
                         "the new graph changed an admission verdict in studio mode")

    def test_group_mode_verdicts_equal_the_indexed_graph_for_every_record(self):
        s = rb._authority_studio(self._tmp)
        for uid, scope in ((rb.SHARED, "private"), (rb.ASK, "os"), (rb.UNRELATED, "team-reference"), (rb.PLACED, None)):
            s.write(uid, type="task", title=f"scope {scope}", status="active", state="active",
                    extraction_scope=scope, modified="2026-09-30")
        s.build_index()
        definition = adapter.load_release_definition(s.root)
        new = adapter.publication_audience(s.root, definition)
        rb._planted((new.mode, new.label) == ("group", rb.CREW), f"audience is {new.mode}/{new.label}")
        uids = self._all_uids(s.root)
        old = verdicts(old_audience(s.root, definition), uids)
        got = verdicts(new, uids)
        rb._planted(len({v for v in old.values()}) >= 3, f"the fixture produced only these verdicts: {sorted(set(old.values()))}")
        self.assertEqual(old, got, "the new graph changed an admission verdict in group mode")

    def test_a_nested_vault_manifest_withholds_what_it_withheld_before(self):
        """The resident-source proof (ADR-065): a vault-node manifest in a parent folder keeps its own audience boundary."""
        s = LockedPlanStudio(self._tmp).s
        manifest = s.root / "vault" / ".tropo" / "vault-manifest.md"
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text("---\nuid: 'aaaa0001'\n---\nnested node\n", encoding="utf-8")
        s.build_index()
        definition = adapter.load_release_definition(s.root)
        new = adapter.publication_audience(s.root, definition)
        rb._planted(new.mode == "studio", f"audience is {new.mode}")
        uids = self._all_uids(s.root)
        old = verdicts(old_audience(s.root, definition), uids)
        rb._planted(set(old[u] for u in (rb.PLAN, rb.SPEC_PASS)) == {"withheld:not-resident"},
                    f"the nested manifest did not withhold anything before: {sorted(set(old.values()))}")
        self.assertEqual(old, verdicts(new, uids), "the new graph admitted what the nested manifest withheld")

    def test_a_file_whose_uid_is_not_the_one_it_is_looked_up_by_is_not_that_uids_record(self):
        """The name proposes, the front matter decides: a file named for SPEC_PASS that declares another uid is that
        other record, and SPEC_PASS has none. The index is brought to the state a rebuild leaves (no row for it)."""
        s = LockedPlanStudio(self._tmp).s
        text = s.path(rb.SPEC_PASS).read_text(encoding="utf-8").replace(f"uid: '{rb.SPEC_PASS}'", "uid: '5bec7777'")
        s.path(rb.SPEC_PASS).write_text(text, encoding="utf-8")
        drop_from_index(s.root, rb.SPEC_PASS)
        rb._planted(f"uid: '5bec7777'" in s.path(rb.SPEC_PASS).read_text(encoding="utf-8"), "the file still declares its old uid")
        self.assertFalse(vp.SourceGraphSource(s.root).has_node(rb.SPEC_PASS), "the file was taken for the uid it is named for")
        audience = adapter.publication_audience(s.root, adapter.load_release_definition(s.root))
        self.assertEqual("withheld:unindexed", verdicts(audience, [rb.SPEC_PASS])[rb.SPEC_PASS])

    def test_a_file_whose_front_matter_does_not_parse_is_withheld_not_guessed_unscoped(self):
        s = LockedPlanStudio(self._tmp).s
        s.path(rb.SPEC_PASS).write_text(f"---\nuid: '{rb.SPEC_PASS}'\ntitle: [unclosed\n---\n\nbody\n", encoding="utf-8")
        audience = adapter.publication_audience(s.root, adapter.load_release_definition(s.root))
        self.assertEqual("withheld:unindexed", verdicts(audience, [rb.SPEC_PASS])[rb.SPEC_PASS])

    def test_the_graph_hands_derive_segment_the_same_inputs(self):
        """What derive_segment reads from a record, uid by uid, must equal the index row's (the differential's cause)."""
        s = LockedPlanStudio(self._tmp).s
        s.write(rb.SHARED, type="task", title="a scoped record", status="active", state="active",
                extraction_scope="team-reference", modified="2026-09-28")
        s.path(rb.SHARED).rename(s.root / "vault" / "files" / f"readable-name-{rb.SHARED}.md")
        s.build_index()
        old = vp.SqliteGraphSource(s.root / "vault" / "00-index.sqlite", s.root)
        new = vp.SourceGraphSource(s.root)
        for uid in (rb.PLAN, rb.SPEC_PASS, rb.SHARED, rb.PLACED, rb.CONTEXT):
            with self.subTest(uid=uid):
                self.assertTrue(old.has_node(uid) and new.has_node(uid))
                keep = ("uid", "extraction_scope", "path")
                self.assertEqual({k: old.record(uid).get(k) for k in keep}, {k: new.record(uid).get(k) for k in keep})
        self.assertFalse(new.has_node("0badbeef"))
        self.assertIsNone(new.record("0badbeef"))

    # --- the other homes: found by uid without the index, or answered by it (the real-corpus differential's finds) --------

    def _other_homes(self, studio) -> None:
        """Plant, through the REAL indexer, one record in each kind of home the first real-corpus differential met
        (7,429 uids: 773 lived outside vault/files, and the first graph withheld every one of them)."""
        plant_other_homes(studio)
        rb._planted(studio.indexed(AGENT_MEMORY) is not None and studio.indexed(PLAYBOOK) is not None
                    and studio.indexed(DOC_RECORD) is not None and studio.indexed(NO_UID_LINE) is not None,
                    "the indexer did not pick up the planted records")
        column = {uid: _column_scope(studio.root, uid) for uid in (AGENT_MEMORY, STUDIO_MEMORY, PLAYBOOK, PLAYBOOK_SHIP)}
        # the datum the code mirrors: the column holds the DECLARED scope for a governed-home file (None when none) and
        # the gardener's derived scope for a memory entry. If the indexer ever changes this, this guard says so first.
        rb._planted(column == {AGENT_MEMORY: "argo-private", STUDIO_MEMORY: "argo-reference", PLAYBOOK: None,
                               PLAYBOOK_SHIP: "ship"}, f"the index column holds {column}")

    def test_records_in_the_other_governed_homes_and_memory_homes_answer_exactly_like_the_index(self):
        for standalone in (False, True):
            s = LockedPlanStudio(self._tmp, f"s{int(standalone)}").s
            self._other_homes(s)
            old, new = source_and_index_graphs(s.root)
            old._standalone_read = new._standalone_read = standalone
            uids = [AGENT_MEMORY, STUDIO_MEMORY, PLAYBOOK, PLAYBOOK_SHIP, NO_UID_LINE, DOC_RECORD, rb.PLAN, "0badbeef"]
            segments = set()
            for uid in uids:
                with self.subTest(uid=uid, standalone=standalone):
                    self.assertEqual(old.has_node(uid), new.has_node(uid))
                    self.assertEqual(admission_view(old.record(uid)), admission_view(new.record(uid)))
                    if new._locate(uid)[0] == "found":
                        # exactly what admission reads, nothing more: `created_by` would send a genesis record down
                        # another branch of resolve_effective_scope, and status/state/decay are not in the file
                        self.assertEqual({"uid", "extraction_scope", "path"} | ({"_resident_source"} if standalone else set()),
                                         set(new.record(uid)), "the source record carries more or less than admission reads")
                    if old.has_node(uid):
                        from lib.segment import derive_segment
                        segments.add(derive_segment(new.record(uid), s.root))
                        self.assertEqual(derive_segment(old.record(uid), s.root), derive_segment(new.record(uid), s.root))
            rb._planted(segments >= {"os", "private"}, f"the fixture only produced the segments {segments}")
            located = {uid: new._locate(uid)[0] for uid in uids}
            rb._planted(all(located[u] == "found" for u in (AGENT_MEMORY, STUDIO_MEMORY, PLAYBOOK, PLAYBOOK_SHIP, NO_UID_LINE)),
                        f"these were not read from their files: {located}")

    def test_those_records_are_admitted_from_their_files_in_both_modes_when_the_index_lags(self):
        for label, make in (("studio", lambda: LockedPlanStudio(self._tmp, "plain").s),
                            ("group", lambda: rb._authority_studio(self._tmp))):
            s = make()
            self._other_homes(s)
            definition = adapter.load_release_definition(s.root)
            full = verdicts(old_audience(s.root, definition), [AGENT_MEMORY, STUDIO_MEMORY, PLAYBOOK, PLAYBOOK_SHIP, NO_UID_LINE])
            lagging = copy_studio(s.root, self._tmp / f"lagging-{label}")
            for uid in (AGENT_MEMORY, STUDIO_MEMORY, PLAYBOOK, PLAYBOOK_SHIP, NO_UID_LINE):
                drop_from_index(lagging, uid)
            old_lagging = verdicts(old_audience(lagging, definition), list(full))
            rb._planted(set(old_lagging.values()) == {"withheld:unindexed"}, f"{label}: the lagging index still answered: {old_lagging}")
            rb._planted(len(set(full.values())) >= 1 and "withheld:unindexed" not in full.values(), f"{label}: {full}")
            self.assertEqual(full, verdicts(adapter.publication_audience(lagging, definition), list(full)),
                             f"{label}: a clone whose index lags answers differently from one that is complete")

    def test_a_home_only_a_full_rebuild_reaches_is_still_answered_by_the_index_and_says_so(self):
        """THE LIMIT, pinned: a docs/ record cannot be found by uid without re-implementing the indexer, so the
        index answers for it. A clone whose index lacks it is withheld as `unindexed`, exactly as before this change."""
        s = LockedPlanStudio(self._tmp).s
        self._other_homes(s)
        definition = adapter.load_release_definition(s.root)
        with_index = verdicts(adapter.publication_audience(s.root, definition), [DOC_RECORD])[DOC_RECORD]
        self.assertEqual(adapter.ADMITTED, with_index)
        self.assertEqual(verdicts(old_audience(s.root, definition), [DOC_RECORD]), {DOC_RECORD: with_index})
        lagging = copy_studio(s.root, self._tmp / "lagging")
        drop_from_index(lagging, DOC_RECORD)
        self.assertEqual("withheld:unindexed", verdicts(adapter.publication_audience(lagging, definition), [DOC_RECORD])[DOC_RECORD])
        for leftover in (lagging / "vault").glob("00-index*"):
            leftover.unlink()
        self.assertEqual("withheld:unindexed", verdicts(adapter.publication_audience(lagging, definition), [DOC_RECORD])[DOC_RECORD],
                         "with no index at all a docs record must be withheld, never admitted from nothing")

    def test_a_record_whose_uid_is_all_digits_is_found_by_its_file(self):
        """YAML reads `uid: 12345678` as an integer and `uid: 01234567` as an octal one; the uid is the TEXT. Eight real
        records on this Studio's corpus carry such a uid, and the first version took them for absent."""
        from lib import fast_yaml
        s = LockedPlanStudio(self._tmp).s
        for uid in (DIGITS, OCTAL):
            rb._planted(not isinstance(fast_yaml.safe_load(f"uid: {uid}")["uid"], str),
                        f"YAML reads uid {uid} as text, so this test proves nothing")
            (s.root / "vault" / "files" / f"{uid}.md").write_text(
                f"---\nuid: {uid}\ntype: note\nextraction_scope: ship\nmodified: '2026-09-01'\n---\n\nBody.\n", encoding="utf-8")
        s.build_index()
        rb._planted(s.indexed(DIGITS) is not None and s.indexed(OCTAL) is not None, "the indexer did not pick them up")
        old, new = source_and_index_graphs(s.root)
        for uid in (DIGITS, OCTAL):
            with self.subTest(uid=uid):
                self.assertEqual("found", new._locate(uid)[0], "the record was left to the index")
                self.assertEqual(admission_view(old.record(uid)), admission_view(new.record(uid)))
                self.assertEqual("ship", new.record(uid)["extraction_scope"])

    def test_two_files_that_claim_one_uid_are_withheld_not_picked(self):
        s = LockedPlanStudio(self._tmp).s
        twin = s.root / "vault" / "files" / f"a-second-file-{rb.SPEC_PASS}.md"
        twin.write_text(s.path(rb.SPEC_PASS).read_text(encoding="utf-8"), encoding="utf-8")
        rb._planted(twin.is_file() and s.path(rb.SPEC_PASS).is_file(), "the two files are not both there")
        graph = vp.SourceGraphSource(s.root)
        self.assertFalse(graph.has_node(rb.SPEC_PASS))
        self.assertIsNone(graph.record(rb.SPEC_PASS))
        audience = adapter.publication_audience(s.root, adapter.load_release_definition(s.root))
        self.assertEqual("withheld:unindexed", verdicts(audience, [rb.SPEC_PASS])[rb.SPEC_PASS])


# --- records outside vault/files, planted for the other-homes tests ---------------------------------------------------
PLAYBOOK, PLAYBOOK_SHIP = "b00c0001", "b00c0002"
AGENT_MEMORY, STUDIO_MEMORY = "3e30a001", "3e30a002"
DOC_RECORD, NO_UID_LINE = "d0c50001", "5a5a0001"
DIGITS, OCTAL = "12345678", "01234567"            # uids YAML reads as numbers


def plant_other_homes(studio) -> None:
    """One record in each kind of home, then the REAL indexer over the fixture Studio."""
    def put(relative: str, uid: str, **fields) -> None:
        path = studio.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(rb._front(uid, **fields), encoding="utf-8")
    put(f"vault/playbooks/{PLAYBOOK}.md", PLAYBOOK, title="A playbook that declares no scope", status="published",
        version="1.0", modified="2026-09-01")
    put(f"vault/playbooks/{PLAYBOOK_SHIP}.md", PLAYBOOK_SHIP, title="A playbook that ships", status="published",
        version="1.0", extraction_scope="ship", modified="2026-09-01")
    put(f"agents/talos/.tropo-capsule/memory/entries/{AGENT_MEMORY}.md", AGENT_MEMORY, type="memory", title="An agent pin",
        owner="talos", status="active", state="active", modified="2026-09-01")
    put(f".tropo-studio/memory/entries/{STUDIO_MEMORY}.md", STUDIO_MEMORY, type="memory", title="A studio pin",
        owner="talos", status="active", state="active", modified="2026-09-01")
    put("docs/limit-case.md", DOC_RECORD, type="kb-article", title="A docs record", extraction_scope="ship",
        modified="2026-09-01")
    # a governed file that carries NO `uid:` line is indexed under its file name's uid (process_file's rule)
    (studio.root / "vault" / "files" / f"{NO_UID_LINE}.md").write_text(
        "---\ntitle: A record with no uid line\ntype: note\nmodified: '2026-09-01'\n---\n\nBody.\n", encoding="utf-8")
    studio.build_index()


def _column_scope(root: Path, uid: str):
    with sqlite3.connect(root / "vault" / "00-index.sqlite") as connection:
        row = connection.execute("SELECT extraction_scope FROM entries WHERE uid = ?", (uid,)).fetchone()
    return row[0] if row else "NO ROW"


def source_and_index_graphs(root: Path):
    index = root / "vault" / "00-index.sqlite"
    return vp.SqliteGraphSource(index, root), vp.SourceGraphSource(root, fallback=vp.SqliteGraphSource(index, root))


def admission_view(record):
    """What admission reads from a record, and nothing else: the keys the source graph is bound to equal."""
    return None if record is None else {k: record.get(k) for k in ("uid", "extraction_scope", "path", "_resident_source")}


if __name__ == "__main__":
    unittest.main()
