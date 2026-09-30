"""f01510831290 (P1) — a single-UID index removal is owned, as the batch removal already is.

Found by talos-t94 in the v1.101 final-suite triage; ruled by argus-a197 (item 1: the same
projection the batch writer uses, not a second rule; item 3: keep the sequential probe as a test;
the pair must include an over-cure control; item 2: a refused index removal says so on stdout with
the recovery for THAT refusal). Built by talos-t95; the control fix and item 2 by talos-t96.

THE DEFECT. `write_uid_removal` did not declare its removal owned, so in a managed Studio each
single removal was judged against a protected floor it never lowered. Removals accumulated against
that stale high-water mark until the shrink guard refused them, and `tropo-recycle.py` then exited 0
with the recycled entry still a live index row (7 of 8 in a 19-row Studio, at v1.100.1 and after).

    cd vault/tools && python3 -m unittest tests.test_owned_single_removal_f01510831290 -v

WHAT TURNS EACH TEST RED:
  SequentialRecycle -> remove `incremental_owned_removal_uids=(plan.uid,)` from write_uid_removal.
  OverCure -> let lossless-owned removal ignore changes to OTHER rows (drop its byte-identical
      condition): an unrelated edit would then ride through the owned path and lower the floor.
  RecoveryByGuard, RefusalOnStdout -> give every refusal the old "run --remove by hand" recovery,
      or send the report to stderr only.

  Added by talos-t97 for argus-a201's gate (R1-R5, 2026-09-28); each has its own mutation:
  OverCure drop / add -> loosen `removed_uids == owned_removal_uids` to `>=`, or delete `issubset`.
  OverCure move / reorder / retype -> restore the surface-blind dict comparison.
  GitBackedRecovery -> drop the commit step (R1), or route the source-inventory refusal back to
      "unrecognised" (R3). RecoveryByGuard no-git shrink -> print the override again (R2).
      RecoveryByGuard source inventory -> let this recycle's commit take the other paths.

  Added by talos-t98 for argus-a202's bounded repair of the re-verification (evt 1702):
  item 1 -> a landed deletion refused as a typo again (the printed steps cannot run twice), or
      the earlier recycle's bin copy left out of its words step; item 2 -> the shrink forecast
      ignored, so a plain --apply that re-refuses comes back (git and no git); item 3 -> a
      non-command or a words step printed under the `recovery` label; item 4 -> git authority
      read from a `.git` at the Studio root again; item 5 -> a blocking path cut at its spaces.

  Added by talos-t98 for argus-a202's last re-verification (evt 1722): item 1 -> the printed
      commit step stops passing its sources as `--landed-deletion` (tropo-commit's own suite
      pins the flag itself); item 2 -> the guard's verdict ignored, never asked, or its override
      replaced by a plain --apply (the archive-surface and surface-move shapes); item 3 -> a
      recovery printed per refusal, or a call's commit step landing only its last recycle;
      item 4 -> a source HEAD never held named in the commit step; item 5 -> the nested
      Studio's final --apply now runs and clears the row.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
STUDIO = TOOLS.parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

FIXTURE_TOOLS = ("tropo-mint-id.py", "tropo-rebuild-index.py", "tropo-archive.py", "tropo-recycle.py",
                 "tropo-generate-relations-header.py", "tropo-navblock-strip.py",
                 "tropo-generate-mint-registry.py")
NOTES = 8


class _ManagedStudio(unittest.TestCase):
    """The probe's studio: MANAGED (it has .tropo/), built as test_governed_autonomy_s2 builds it,
    with its own tool copies, fully rebuilt, then eight notes minted: 19 current rows."""

    #: A governed tool is itself an index row, so a class that needs another tool adds it here
    #: and its Studio has one more row (the git class: tropo-commit.py, 20 rows).
    fixture_tools = FIXTURE_TOOLS

    def setUp(self):
        from lib import template_leg
        self.tmp = Path(tempfile.mkdtemp(prefix="p1-owned-removal-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / "studio"
        (self.root / ".tropo").mkdir(parents=True)
        (self.root / "vault" / "files").mkdir(parents=True)
        (self.root / "vault" / "capsules" / "templates").mkdir(parents=True)
        tools = self.root / "vault" / "tools"
        tools.mkdir()
        for name in self.fixture_tools:
            shutil.copy2(TOOLS / name, tools / name)
        shutil.copytree(TOOLS / "lib", tools / "lib", ignore=shutil.ignore_patterns("__pycache__"))
        for name in ("tropo-note.capsule.md", "tropo-task.capsule.md"):
            shutil.copy2(STUDIO / "vault" / "capsules" / name, self.root / "vault" / "capsules" / name)
        for name in ("note.template.md", "task.template.md"):
            shutil.copy2(STUDIO / "vault" / "capsules" / "templates" / name,
                         self.root / "vault" / "capsules" / "templates" / name)
        (self.root / "vault" / "capsules" / "mint-registry.json").write_bytes(
            template_leg.build_mint_registry_bytes(self.root))
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("GIT_", "TROPO_BOOT_READ_")) and k != "PYTHONPATH"}
        self.env.update(TROPO_TELEMETRY_ROOT=str(self.tmp / "telemetry"), TROPO_ORIGIN="test")
        built = self.run_tool("tropo-rebuild-index.py", "--apply", "--skip-rehydrate", "--vault-path", str(self.root))
        self.assertEqual(built.returncode, 0, built.stderr[-800:])
        self.notes = []
        for _ in range(NOTES):
            minted = self.run_tool("tropo-mint-id.py", "--type", "note", "--author", "p1-fixture")
            self.assertEqual(minted.returncode, 0, minted.stderr[-800:])
            self.notes.append(minted.stdout.strip().splitlines()[0])

    def run_tool(self, name: str, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-B", str(self.root / "vault" / "tools" / name), *args],
                              cwd=self.root, env=self.env, capture_output=True, text=True, timeout=300)

    def current(self) -> list:
        rows = []
        for line in (self.root / "vault" / "00-index.jsonl").read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line)["uid"])
        return rows


class SequentialRecycle(_ManagedStudio):
    """Item 3's probe, kept as a test: eight recycles one at a time, then a full rebuild."""

    def test_every_single_recycle_leaves_the_index_and_the_full_rebuild_still_succeeds(self):
        self.assertEqual(len(self.current()), 19, "the probe's 19-row studio")
        for number, uid in enumerate(self.notes, 1):
            done = self.run_tool("tropo-recycle.py", uid, "--reason", "p1 sequential recycle")
            self.assertEqual(done.returncode, 0, done.stderr[-600:])
            self.assertNotIn("index removal failed", done.stderr, f"recycle {number} refused:\n{done.stderr[-600:]}")
            self.assertNotIn(uid, self.current(), f"recycle {number} left {uid} a live index row")
        rebuilt = self.run_tool("tropo-rebuild-index.py", "--apply", "--skip-rehydrate", "--vault-path", str(self.root))
        self.assertEqual(rebuilt.returncode, 0, "a full rebuild refused after the sequence:\n"
                         + (rebuilt.stdout + rebuilt.stderr)[-800:])


class OverCure(_ManagedStudio):
    """The ruling's over-cure control: a single-UID removal whose plan ALSO changes another row
    is not a lossless owned removal, so it must not lower the floor, and the shrink guard must
    still refuse once the unowned removals cross it."""

    def tampered_removal(self, uid: str, victim: str):
        """The real planner and writer, with one unrelated row edited inside the plan.

        The edit names the removed uid so that EVERY call really changes the victim. A fixed title
        makes the second call's edit a no-op against the row the first call already wrote; that
        removal is then genuinely lossless, and the guard is right to lower the floor (T96 measured
        this: floor 19 held after the first tampered write, and the second edit compared equal)."""
        from lib import index_surfaces as surfaces
        with surfaces.index_write_lock(self.root):
            plan = surfaces.plan_uid_removal(self.root, uid)
            edited = [dict(row, title=f"edited by an unrelated change ({uid})") if row.get("uid") == victim
                      else row for row in plan.current_after]
            self.assertNotEqual(edited, plan.current_after, "the tamper must change a row, or it is no control")
            surfaces.write_uid_removal(plan._replace(current_after=edited))

    def test_an_owned_removal_that_also_edits_another_row_is_still_judged_by_the_guard(self):
        from lib import index_surfaces as surfaces
        victim = self.notes[-1]
        self.tampered_removal(self.notes[0], victim)            # 1 of 19: under the threshold
        with self.assertRaises(surfaces.IndexSurfaceRefusal) as caught:
            self.tampered_removal(self.notes[1], victim)        # 2 of 19 against an unlowered floor
        self.assertIn("shrink", str(caught.exception).lower())

    # ── P1 gate R4 and R5 (argus-a201, 2026-09-28; the lens's attacks A2-A6, A10, A12) ──────────
    # Each tamper is applied to the REAL plan, and each isolates ONE clause of the lossless check:
    # "exactly the owned uid left" (drop), "no row added" (add), and "every other row on the same
    # surface, in order, byte for byte" (move, reorder, retype).

    def tamper_write(self, uid: str, tamper):
        from lib import index_surfaces as surfaces
        with surfaces.index_write_lock(self.root):
            plan = surfaces.plan_uid_removal(self.root, uid)
            changed = tamper(plan)
            # Bytes per surface, not ==: 2.0 == 2 in Python, and a row moved from the end of
            # current to an empty archive leaves the concatenation unchanged; both are R4's collisions.
            def per_surface(p):
                return (surfaces._encode_jsonl_rows(p.current_after), surfaces._encode_jsonl_rows(p.archive_after))
            self.assertNotEqual(per_surface(changed), per_surface(plan),
                                "the tamper must change the plan's bytes, or it is no control")
            surfaces.write_uid_removal(changed)

    def protected(self, surface: str = "00-index.jsonl") -> int:
        meta = json.loads((self.root / ".tropo-studio" / "locks" / "index-surfaces.meta.json")
                          .read_text(encoding="utf-8"))
        return meta["surfaces"][surface]["protected_record_count"]

    def test_a_removal_that_also_drops_another_row_is_refused(self):
        """R5: `removed_uids == owned_removal_uids` alone guards this. 17 of 19 is past the guard."""
        from lib import index_surfaces as surfaces
        other = self.notes[-1]
        with self.assertRaises(surfaces.IndexSurfaceRefusal) as caught:
            self.tamper_write(self.notes[0], lambda plan: plan._replace(
                current_after=[r for r in plan.current_after if r.get("uid") != other]))
        self.assertIn("shrink", str(caught.exception).lower())
        self.assertIn(other, self.current())

    def test_a_removal_that_also_adds_a_row_does_not_lower_the_floor(self):
        """R5: `issubset` alone guards this. The floor must be stale-high for it to matter: a note's
        file is removed out of band and a full rebuild tolerates the 1-row shrink, leaving the floor
        at 19 over 18 rows. An owned removal would lower it; this one adds a row, so it must not."""
        (self.root / "vault" / "files" / f"{self.notes[-1]}.md").unlink()
        built = self.run_tool("tropo-rebuild-index.py", "--apply", "--skip-rehydrate", "--vault-path", str(self.root))
        self.assertEqual(built.returncode, 0, (built.stdout + built.stderr)[-600:])
        self.assertEqual((len(self.current()), self.protected()), (18, 19), "fixture premise: a stale-high floor")

        def add_a_row(plan):
            donor = next(r for r in plan.current_after if r.get("uid") != self.notes[0])
            return plan._replace(current_after=[*plan.current_after, dict(donor, uid="f015f00dcafe")])
        self.tamper_write(self.notes[0], add_a_row)
        self.assertEqual(self.protected(), 19, "a removal that also adds a row lowered the floor as owned")

    def test_a_removal_that_also_moves_another_row_to_the_archive_is_refused(self):
        """R4: a row moved between surfaces left the dict union unchanged and passed as lossless."""
        from lib import index_surfaces as surfaces
        mover = self.notes[-1]

        def move(plan):
            row = next(r for r in plan.current_after if r.get("uid") == mover)
            return plan._replace(current_after=[r for r in plan.current_after if r is not row],
                                 archive_after=[*plan.archive_after, row])
        with self.assertRaises(surfaces.IndexSurfaceRefusal) as caught:
            self.tamper_write(self.notes[0], move)
        self.assertIn("shrink", str(caught.exception).lower())

    def test_a_removal_that_also_reorders_other_rows_is_judged_by_the_guard(self):
        """R4: reordered rows compared equal as a dict union."""
        from lib import index_surfaces as surfaces

        def reorder(plan):
            rows = list(plan.current_after)
            rows[0], rows[1] = rows[1], rows[0]
            return plan._replace(current_after=rows)
        self.tamper_write(self.notes[0], reorder)              # 1 of 19: under the threshold
        self.assertEqual(self.protected(), 19, "a reordering removal lowered the floor as owned")
        with self.assertRaises(surfaces.IndexSurfaceRefusal):
            self.tamper_write(self.notes[1], reorder)          # 2 of 19 against an unlowered floor

    def test_a_removal_that_also_retypes_a_value_is_judged_by_the_guard(self):
        """R4: 2 == 2.0 in Python, so a retyped value compared equal and changed the bytes on disk."""
        victim = self.notes[-1]

        def retype(plan):
            rows = []
            for r in plan.current_after:
                if r.get("uid") == victim:
                    self.assertIsInstance(r.get("schema_version"), int, "fixture premise: an int field")
                    r = dict(r, schema_version=float(r["schema_version"]))
                rows.append(r)
            return plan._replace(current_after=rows)
        self.tamper_write(self.notes[0], retype)
        self.assertEqual(self.protected(), 19, "a retyping removal lowered the floor as owned")

    def test_the_same_two_removals_untampered_both_land(self):
        from lib import index_surfaces as surfaces
        for number, uid in enumerate(self.notes[:2], 1):
            with surfaces.index_write_lock(self.root):
                try:
                    surfaces.write_uid_removal(surfaces.plan_uid_removal(self.root, uid))
                except surfaces.IndexSurfaceRefusal as refusal:   # the P1 defect: fail, don't error
                    self.fail(f"untampered removal {number} refused: {refusal}")
        self.assertFalse(set(self.notes[:2]) & set(self.current()))


def _load_recycle():
    import importlib.util
    spec = importlib.util.spec_from_file_location("tropo_recycle_p1", TOOLS / "tropo-recycle.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RecoveryByGuard(unittest.TestCase):
    """Item 2: the recovery differs by guard, and re-running --remove cures neither guard.
    The refusal texts are the real bytes: the shrink one from this file's M1 run, the drift one
    from walk 012 (boards/argus/v1101/first-use-012-proof/before-box.recycle.log)."""

    SHRINK = ("(exit 1) [rebuild --remove] b09b38754d60: REFUSAL: 00-index.jsonl would shrink from "
              "protected baseline 19 to 17 rows (10.5%), meeting or exceeding the configured 10.0% "
              "safety boundary; rerun the full rebuild with --allow-index-shrink, "
              "--shrink-authorization-uid <UID>, and --shrink-evidence-uid <UID> after adjudication; "
              "current, archive, and SQLite remain byte-identical")
    DRIFT = ("(exit 1) [rebuild --remove] 382240403615: REFUSAL: semantic derivation inputs changed "
             "outside the removed projection: STUDIO.md, agents/po/po-activation.md; run a full --apply; "
             "no derived rows written")

    #: argus-a201's gate lens (p1-gate-f01510831290/repro/p1lens/git-seq.log), real bytes.
    INVENTORY = ("(exit 1) [rebuild --remove] 5a388a932eb4: REFUSAL: source inventory incomplete; "
                 "derivation-relevant source inventory is incomplete; blocking paths (land/revert/"
                 "isolate first): vault/files/5a38a0aea267.md [deleted tracked source/input], "
                 "00-crew-brief.md [dirty ordinary source/input]. Land, revert, or isolate unrelated "
                 "paths first; no derived rows written.")
    OWN = ("vault/files/5a388a932eb4.md", "recycle/agent-deletions/2026-09-28/5a388a932eb4.md",
           "recycle/agent-deletions/2026-09-28/recycle.log")
    REBUILD = "python3 vault/tools/tropo-rebuild-index.py"

    def setUp(self):
        self.module = _load_recycle()
        self.recovery = self.module.index_refusal_recovery
        verdict = self.module.ShrinkVerdict
        #: What the guard's own dry run says (argus-a202's re-verification, item 2).
        self.PASSES = verdict(False, "")
        self.REFUSES = verdict(True, "REFUSAL: 00-archive-index.jsonl would shrink from protected baseline "
                                     "2 to 1 rows (50.0%), meeting or exceeding the configured 10.0% safety boundary")
        self.UNKNOWN = verdict(False, "its dry run refused first: REFUSAL: something else", asked=False)

    def test_the_shrink_guard_gets_the_adjudicated_override_after_the_commit_in_git(self):
        guard, steps, notes = self.recovery("b09b38754d60", self.SHRINK, git_backed=True,
                                            commit_paths=self.OWN, shrink_verdict=self.REFUSES)
        self.assertEqual(guard, "shrink guard")
        self.assertEqual(len(steps), 2, steps)
        self.assertTrue(steps[0].startswith("python3 vault/tools/tropo-commit.py"), steps)
        self.assertIn("-- " + " ".join(self.OWN), steps[0])
        self.assertIn("--apply --allow-index-shrink --shrink-authorization-uid <UID> "
                      "--shrink-evidence-uid <UID>", steps[1])
        self.assertNotIn("--remove", " ".join(steps))
        self.assertTrue(any(self.REFUSES.line in n for n in notes), notes)

    def test_a_shrink_refused_removal_gets_a_plain_apply_when_the_guard_passes_it(self):
        """The guard, not the --remove refusal's wording, decides the final step: when its own
        dry run passes a plain --apply, that is the step (item 2)."""
        guard, steps, _notes = self.recovery("b09b38754d60", self.SHRINK, git_backed=True,
                                             commit_paths=self.OWN, shrink_verdict=self.PASSES)
        self.assertEqual(guard, "shrink guard")
        self.assertEqual(steps[-1], f"{self.REBUILD} --apply")

    def test_without_git_the_shrink_guard_prints_no_command_that_cannot_succeed(self):
        """Gate R2: the override is refused forever without git (task f015b4f74b73)."""
        guard, steps, notes = self.recovery("b09b38754d60", self.SHRINK, git_backed=False,
                                            shrink_verdict=self.REFUSES)
        self.assertEqual((guard, steps), ("shrink guard", []))
        self.assertTrue(any("without git" in n and "f015b4f74b73" in n for n in notes), notes)

    def test_the_drift_guard_gets_a_full_rebuild(self):
        guard, steps, notes = self.recovery("382240403615", self.DRIFT, shrink_verdict=self.PASSES)
        self.assertEqual((guard, steps), ("derivation-input guard", [f"{self.REBUILD} --apply"]))
        self.assertEqual(notes, [], "the guard answered, so there is nothing to hedge")

    def test_a_guard_that_cannot_answer_is_said_and_the_apply_is_still_printed(self):
        guard, steps, notes = self.recovery("382240403615", self.DRIFT, shrink_verdict=self.UNKNOWN)
        self.assertEqual((guard, steps), ("derivation-input guard", [f"{self.REBUILD} --apply"]))
        self.assertTrue(any("could not say" in n and "something else" in n and "without git" in n
                            for n in notes), notes)

    def test_in_git_the_drift_guard_commits_the_recycle_first(self):
        """Gate R1: the recycle's own deletion blocks every rebuild until it is committed."""
        guard, steps, _notes = self.recovery("382240403615", self.DRIFT, git_backed=True,
                                             commit_paths=self.OWN, shrink_verdict=self.PASSES)
        self.assertEqual(guard, "derivation-input guard")
        self.assertEqual(steps[1:], [f"{self.REBUILD} --apply"])
        self.assertTrue(steps[0].startswith("python3 vault/tools/tropo-commit.py"), steps)

    def test_the_commit_step_passes_its_sources_as_landed_deletions(self):
        """Item 1: the step asks tropo-commit for the relaxation by name, for its sources only."""
        _guard, steps, _notes = self.recovery("382240403615", self.DRIFT, git_backed=True,
                                              commit_paths=self.OWN, landed=self.OWN[:1],
                                              shrink_verdict=self.PASSES)
        self.assertIn(f"--landed-deletion {self.OWN[0]} -- ", steps[0])
        self.assertEqual(steps[0].count("--landed-deletion"), 1, steps[0])

    def test_the_source_inventory_guard_is_known_and_commits_only_its_own_paths(self):
        """Gate R3, and the shared-tree rule: the paths the refusal names that are not this
        recycle's become a land-or-revert step, never part of this recycle's commit."""
        guard, steps, notes = self.recovery("5a388a932eb4", self.INVENTORY, git_backed=True,
                                            commit_paths=self.OWN)
        self.assertEqual(guard, "source-inventory guard")
        self.assertEqual(len(steps), 3, steps)
        self.assertIn("vault/files/5a38a0aea267.md", steps[0])
        self.assertIn("00-crew-brief.md", steps[0])
        self.assertTrue(steps[0].startswith("land or revert"), steps[0])
        self.assertNotIn("00-crew-brief.md", steps[1])
        self.assertNotIn("5a38a0aea267", steps[1])
        self.assertIn("-- " + " ".join(self.OWN), steps[1])
        self.assertEqual(steps[2], f"{self.REBUILD} --apply")
        self.assertNotIn("--remove", " ".join(steps))
        self.assertTrue(any("never commit them" in n for n in notes), notes)

    def test_the_blocking_paths_are_read_from_the_refusal_in_order(self):
        self.assertEqual(self.module._blocking_paths(self.INVENTORY),
                         ["vault/files/5a38a0aea267.md", "00-crew-brief.md"])

    def test_an_unrecognised_refusal_says_so_and_names_a_retry(self):
        guard, steps, _notes = self.recovery("abcd0001", "(exit 1) something new")
        self.assertEqual(guard, "unrecognised refusal")
        self.assertIn("--remove abcd0001", steps[-1])

    # ── The P1 re-verifications (argus-a202, evt 1702, then evt 1722) ────────────────────────────

    def test_past_the_shrink_guard_git_prints_the_override_not_a_plain_apply(self):
        """Item 2, git: when the guard's own dry run refuses a plain --apply, the final step is
        the adjudicated override the rebuild names, never the --apply that re-refuses."""
        guard, steps, notes = self.recovery("382240403615", self.DRIFT, git_backed=True,
                                            commit_paths=self.OWN, shrink_verdict=self.REFUSES)
        self.assertEqual(guard, "derivation-input guard")
        self.assertTrue(steps[0].startswith("python3 vault/tools/tropo-commit.py"), steps)
        self.assertNotIn(f"{self.REBUILD} --apply", steps, "a plain --apply that re-refuses")
        self.assertIn(f"{self.REBUILD} --apply --allow-index-shrink", steps[-1])
        self.assertTrue(any("asked by its own dry run" in n and "2 to 1 rows" in n for n in notes), notes)

    def test_past_the_shrink_guard_without_git_prints_no_apply_and_a_true_note(self):
        """Item 2, no git: no --apply that cannot succeed, and a note that is true (restoring one
        recycled file from the bin DOES clear the other rows, so 'stays live until cured' was not)."""
        guard, steps, notes = self.recovery("382240403615", self.DRIFT, git_backed=False,
                                            shrink_verdict=self.REFUSES)
        self.assertEqual((guard, steps), ("derivation-input guard", []))
        self.assertTrue(any("f015b4f74b73" in n and "restored from recycle/agent-deletions" in n
                            and "2 to 1 rows" in n for n in notes), notes)

    def test_a_blocking_path_with_spaces_is_kept_whole(self):
        """Item 5: Argo tracks 210 paths with spaces; a cut path is a step that fails."""
        spaced = "02-outbox/David - 2 short papers/a b.md"
        refusal = self.INVENTORY.replace("00-crew-brief.md", spaced)
        self.assertEqual(self.module._blocking_paths(refusal), ["vault/files/5a38a0aea267.md", spaced])
        _guard, steps, _notes = self.recovery("5a388a932eb4", refusal, git_backed=True, commit_paths=self.OWN,
                                              shrink_verdict=self.PASSES)
        self.assertIn(f"'{spaced}'", steps[0])


class RefusalOnStdout(_ManagedStudio):
    """Item 2 end to end, through the real CLI: the walk-012 shape (a Studio file appears after
    the last full rebuild) refuses the index removal after the soft-delete. The partial result
    is on stdout with its recovery, and running that recovery clears the row. The exit code is
    unchanged (0) until the lock_transaction and tropo-folder caller fixes land."""

    def test_a_refused_removal_prints_its_recovery_and_the_recovery_recovers(self):
        (self.root / "STUDIO.md").write_text("# Studio\n", encoding="utf-8")
        uid = self.notes[0]
        done = self.run_tool("tropo-recycle.py", uid, "--reason", "p1 item 2")
        self.assertEqual(done.returncode, 0, "exit code is unchanged until the caller fixes land")
        self.assertIn(uid, self.current(), "fixture premise: the removal was refused")
        self.assertIn(f"INDEX REMOVAL REFUSED {uid}", done.stdout, done.stdout + done.stderr)
        self.assertIn("refused by: derivation-input guard", done.stdout)
        recovery = [line for line in done.stdout.splitlines() if line.strip().startswith("recovery:")]
        self.assertEqual(len(recovery), 1, done.stdout)
        command = recovery[0].split("recovery:", 1)[1].split()
        self.assertEqual(command, ["python3", "vault/tools/tropo-rebuild-index.py", "--apply"])
        # Run exactly what was printed; --skip-rehydrate is this fixture's, as in setUp's build.
        recovered = self.run_tool("tropo-rebuild-index.py", *command[2:], "--skip-rehydrate")
        self.assertEqual(recovered.returncode, 0, (recovered.stdout + recovered.stderr)[-800:])
        self.assertNotIn(uid, self.current(), "the printed recovery did not clear the row")


class NoGitPastTheShrinkGuard(_ManagedStudio):
    """Items 2 and 3 end to end without git (the lens's drift_multi): two removals refused by
    the drift guard in the 19-row Studio add up to 10.5%, past the guard. The second recycle
    prints no command at all, not a --apply that re-refuses, and not a non-command under the
    recovery label; and its note is TRUE: restoring one recycled file clears the other row."""

    def test_refused_rows_past_the_guard_print_no_apply_and_the_note_is_true(self):
        (self.root / "STUDIO.md").write_text("# Studio\n", encoding="utf-8")   # every --remove refuses
        first, second = self.notes[0], self.notes[1]
        self.run_tool("tropo-recycle.py", first, "--reason", "p1 item 2, first")
        done = self.run_tool("tropo-recycle.py", second, "--reason", "p1 item 2, second")
        self.assertTrue({first, second} <= set(self.current()), "fixture premise: both removals refused")
        lines = [line.strip() for line in done.stdout.splitlines()]
        self.assertEqual([line for line in lines if line.startswith("recovery")], [], done.stdout)
        self.assertIn("no recovery command this tool can print: see the note", lines, done.stdout)
        self.assertTrue(any("restored from recycle/agent-deletions" in line for line in lines), done.stdout)
        # The note's way out, done: restore the first file from the bin, and a full rebuild lands.
        copy = next((self.root / "recycle" / "agent-deletions").glob(f"*/{first}.md"))
        shutil.copy2(copy, self.root / "vault" / "files" / f"{first}.md")
        rebuilt = self.run_tool("tropo-rebuild-index.py", "--apply", "--skip-rehydrate", "--vault-path", str(self.root))
        self.assertEqual(rebuilt.returncode, 0, (rebuilt.stdout + rebuilt.stderr)[-800:])
        self.assertNotIn(second, self.current(), "restoring one file did not clear the other row")

    # ── The last re-verification (argus-a202, evt 1722): shapes the re-modelled forecast missed ──

    def assert_the_guard_refuses_a_plain_apply(self, surface: str):
        """The premise, read from the guard itself: a plain full --apply refuses on `surface`, so
        a printed plain --apply would have re-refused."""
        plain = self.run_tool("tropo-rebuild-index.py", "--apply", "--skip-rehydrate", "--vault-path", str(self.root))
        self.assertEqual(plain.returncode, 1, (plain.stdout + plain.stderr)[-800:])
        self.assertIn(f"{surface} would shrink from protected baseline", plain.stderr)

    def assert_no_command_and_the_guards_own_line(self, done, surface: str):
        lines = [line.strip() for line in done.stdout.splitlines()]
        self.assertEqual([line for line in lines if line.startswith("recovery")], [], done.stdout)
        self.assertEqual(lines.count("no recovery command this tool can print: see the note"), 1, done.stdout)
        self.assertTrue(any("asked by its own dry run" in line and f"{surface} would shrink" in line
                            for line in lines), done.stdout)

    def test_an_archived_recycle_past_the_archive_guard_prints_no_apply(self):
        """Archived entries live on the archive surface, which the forecast never read: a small
        archive drops past the guard where the current surface does not move at all."""
        for uid in self.notes[:3]:
            archived = self.run_tool("tropo-archive.py", uid, "--reason", "p1 archive shape")
            self.assertEqual(archived.returncode, 0, archived.stderr[-600:])
        (self.root / "STUDIO.md").write_text("# Studio\n", encoding="utf-8")   # every --remove refuses
        done = self.run_tool("tropo-recycle.py", self.notes[0], "--reason", "p1 archived recycle")
        self.assertIn(f"INDEX REMOVAL REFUSED {self.notes[0]}", done.stdout, done.stdout + done.stderr)
        self.assert_no_command_and_the_guards_own_line(done, "00-archive-index.jsonl")
        self.assert_the_guard_refuses_a_plain_apply("00-archive-index.jsonl")

    def test_an_archive_move_plus_a_recycle_prints_no_apply(self):
        """A move between surfaces counts as a drop to the guard; the forecast counted only rows
        whose file is gone."""
        archived = self.run_tool("tropo-archive.py", self.notes[0], "--reason", "p1 archive move")
        self.assertEqual(archived.returncode, 0, archived.stderr[-600:])
        (self.root / "STUDIO.md").write_text("# Studio\n", encoding="utf-8")
        done = self.run_tool("tropo-recycle.py", self.notes[1], "--reason", "p1 move plus recycle")
        self.assertIn(f"INDEX REMOVAL REFUSED {self.notes[1]}", done.stdout, done.stdout + done.stderr)
        self.assert_no_command_and_the_guards_own_line(done, "00-index.jsonl")
        self.assert_the_guard_refuses_a_plain_apply("00-index.jsonl")

    def test_one_call_with_two_refusals_prints_one_recovery_after_both(self):
        """Item 3: a recovery printed per refusal went stale at the next recycle; the first block
        here would have printed an --apply (1 row of 19) that the second made impossible."""
        (self.root / "STUDIO.md").write_text("# Studio\n", encoding="utf-8")
        first, second = self.notes[0], self.notes[1]
        done = self.run_tool("tropo-recycle.py", first, second, "--reason", "p1 item 3, one call")
        lines = [line.strip() for line in done.stdout.splitlines()]
        headers = [n for n, line in enumerate(lines) if line.startswith("INDEX REMOVAL REFUSED")]
        self.assertEqual(len(headers), 2, done.stdout)
        said = [n for n, line in enumerate(lines)
                if line.startswith(("recovery", "by-hand", "no recovery command", "note:"))]
        self.assertTrue(said and min(said) > max(headers), "a recovery was printed before the last refusal:\n"
                        + done.stdout)
        self.assertEqual(lines.count("no recovery command this tool can print: see the note"), 1, done.stdout)
        self.assertEqual([line for line in lines if line.startswith("recovery")], [], done.stdout)
        self.assertIn("RECOVERY for 2 refused index removals", done.stdout)


#: The derived files Argo's .gitignore keeps out of git, so the fixture repo is Argo-shaped.
ARGO_SHAPED_GITIGNORE = """vault/00-index.jsonl
vault/00-index.jsonl.bak-*
vault/00-archive-index.jsonl
vault/00-project-tree.jsonl
vault/00-index-*.jsonl
vault/00-index.sqlite*
.tropo-studio/locks/
.tropo-studio/shards/
.tropo-studio/telemetry/
"""


class GitBackedRecovery(_ManagedStudio):
    """Gate R1 and R3, end to end, in a git-backed Studio (Argo's shape). Every printed step is
    run exactly as printed; the one addition is --skip-rehydrate on a rebuild, which is this
    fixture's, as in setUp's own build. A step that is not a command (land or revert another
    path) is done the way its words say, and the test says so where it does it.

    Before R1 the printed `--apply` refused on the recycle's own uncommitted deletion
    ("[deleted tracked source/input]"), and the row stayed live (argus-a201, gitcases2.py)."""

    fixture_tools = FIXTURE_TOOLS + ("tropo-commit.py",)

    def setUp(self):
        super().setUp()
        (self.root / ".gitignore").write_text(ARGO_SHAPED_GITIGNORE, encoding="utf-8")
        self.git("init", "-q")
        self.git("config", "user.email", "p1-fixture@example.invalid")
        self.git("config", "user.name", "p1 fixture")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "fixture")

    def git(self, *args: str) -> str:
        done = subprocess.run(["git", *args], cwd=self.root, env=self.env, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, f"git {' '.join(args)}: {done.stderr}")
        return done.stdout

    def printed_steps(self, stdout: str, label: str = "recovery") -> list:
        """The printed steps under one label: `recovery` (commands only, runnable as printed)
        or `by-hand` (words). Both are numbered in one order when there is more than one."""
        steps = []
        for line in stdout.splitlines():
            text = line.strip()
            if text.startswith(label + ":") or text.startswith(label + " step "):
                steps.append(text.split(":", 1)[1].strip())
        return steps

    def run_printed(self, step: str) -> subprocess.CompletedProcess:
        import shlex
        argv = shlex.split(step)
        self.assertEqual(argv[0], "python3", f"not a command step: {step}")
        if argv[1].endswith("tropo-rebuild-index.py"):
            argv.append("--skip-rehydrate")
        return subprocess.run([sys.executable, "-B", *argv[1:]], cwd=self.root, env=self.env,
                              capture_output=True, text=True, timeout=300)

    def test_a_drift_refusal_in_git_is_cleared_by_its_printed_steps(self):
        (self.root / "STUDIO.md").write_text("# Studio\n", encoding="utf-8")
        self.git("add", "STUDIO.md")
        self.git("commit", "-q", "-m", "a committed Studio change after the last build")
        uid = self.notes[0]
        done = self.run_tool("tropo-recycle.py", uid, "--reason", "p1 gate R1")
        self.assertIn(uid, self.current(), "fixture premise: the removal was refused")
        self.assertIn("refused by: derivation-input guard", done.stdout, done.stdout + done.stderr)
        steps = self.printed_steps(done.stdout)
        self.assertEqual(len(steps), 2, done.stdout)
        self.assertTrue(steps[0].startswith("python3 vault/tools/tropo-commit.py"), steps)
        for number, step in enumerate(steps, 1):
            ran = self.run_printed(step)
            self.assertEqual(ran.returncode, 0, f"printed step {number} failed: {step}\n"
                             + (ran.stdout + ran.stderr)[-800:])
        self.assertNotIn(uid, self.current(), "the printed steps did not clear the row")
        self.assertEqual(self.git("status", "--porcelain", "--", "vault/files", "recycle"), "",
                         "the recycle is not fully landed")

    def test_a_source_inventory_refusal_in_git_is_known_and_cleared(self):
        first, second = self.notes[0], self.notes[1]
        landed = self.run_tool("tropo-recycle.py", first, "--reason", "p1 gate R3, first")
        self.assertNotIn(first, self.current(), "fixture premise: the first recycle lands")
        self.assertNotIn("INDEX REMOVAL REFUSED", landed.stdout)
        done = self.run_tool("tropo-recycle.py", second, "--reason", "p1 gate R3, second")
        self.assertIn(second, self.current(), "fixture premise: the second removal was refused")
        self.assertIn("refused by: source-inventory guard", done.stdout, done.stdout + done.stderr)
        # The words step prints as by-hand; the recovery label carries the two commands only.
        by_hand, steps = self.printed_steps(done.stdout, "by-hand"), self.printed_steps(done.stdout)
        self.assertEqual((len(by_hand), len(steps)), (1, 2), done.stdout)
        self.assertTrue(by_hand[0].startswith("land or revert"), by_hand[0])
        self.assertIn(f"vault/files/{first}.md", by_hand[0])
        self.assertNotIn(f"{first}.md", steps[0], "this recycle's commit took another recycle's path")
        # The words step is this operator's own earlier recycle: land it the way its words say,
        # every path it names (its bin copy and log included), and nothing else.
        named = by_hand[0].split(": ", 1)[1].split(", ")
        self.git("add", "-A", "--", *named)
        self.git("commit", "-q", "-m", "land the first recycle", "--", *named)
        for number, step in enumerate(steps, 2):
            ran = self.run_printed(step)
            self.assertEqual(ran.returncode, 0, f"printed step {number} failed: {step}\n"
                             + (ran.stdout + ran.stderr)[-800:])
        self.assertFalse({first, second} & set(self.current()), "the printed steps did not clear both rows")
        self.assertEqual(self.git("status", "--porcelain", "--", "vault/files", "recycle"), "",
                         "a recycle is not fully landed: the words step named the source only")

    # ── The P1 re-verification's bounded repair (argus-a202, evt 1702: five items) ──────────────

    def test_the_printed_steps_can_run_twice(self):
        """Item 1: re-running the printed recovery after the commit landed (a later step failed,
        or another commit swept the deletion) must not stop at step 1 on 'a typo?'."""
        (self.root / "STUDIO.md").write_text("# Studio\n", encoding="utf-8")
        self.git("add", "STUDIO.md")
        self.git("commit", "-q", "-m", "a committed Studio change after the last build")
        uid = self.notes[0]
        done = self.run_tool("tropo-recycle.py", uid, "--reason", "p1 re-verify item 1")
        steps = self.printed_steps(done.stdout)
        self.assertEqual(len(steps), 2, done.stdout)
        for attempt in (1, 2):
            for number, step in enumerate(steps, 1):
                ran = self.run_printed(step)
                self.assertEqual(ran.returncode, 0, f"pass {attempt}, printed step {number} failed: {step}\n"
                                 + (ran.stdout + ran.stderr)[-800:])
        self.assertIn("already landed", ran.stdout + self.run_printed(steps[0]).stdout)
        self.assertNotIn(uid, self.current())

    def test_another_recycles_bin_copy_and_log_are_named_with_its_source(self):
        """Item 1: landing only the earlier recycle's source left its bin copy untracked."""
        first, second = self.notes[0], self.notes[1]
        self.run_tool("tropo-recycle.py", first, "--reason", "p1 re-verify, first")
        done = self.run_tool("tropo-recycle.py", second, "--reason", "p1 re-verify, second")
        by_hand = self.printed_steps(done.stdout, "by-hand")
        self.assertEqual(len(by_hand), 1, done.stdout)
        bins = sorted((self.root / "recycle" / "agent-deletions").glob(f"*/{first}.md"))
        self.assertEqual(len(bins), 1, "fixture premise: the first recycle's bin copy")
        copy = bins[0].relative_to(self.root).as_posix()
        self.assertIn(copy, by_hand[0])
        # The day's log holds both recycles' lines: it lands with THIS recycle's commit when it
        # is the same log, and in the words step when it is another day's.
        log = str(Path(copy).parent / "recycle.log")
        self.assertTrue(log in by_hand[0] or log in self.printed_steps(done.stdout)[0], done.stdout)

    # ── The last re-verification (argus-a202, evt 1722) ─────────────────────────────────────────

    def commit_drift(self):
        (self.root / "STUDIO.md").write_text("# Studio\n", encoding="utf-8")
        self.git("add", "STUDIO.md")
        self.git("commit", "-q", "-m", "a committed Studio change after the last build")

    def assert_the_override_ends_it(self, done, surface: str):
        by_hand = self.printed_steps(done.stdout, "by-hand")
        self.assertTrue(by_hand and by_hand[-1].startswith("adjudicate the shrink"), done.stdout)
        self.assertNotIn("python3 vault/tools/tropo-rebuild-index.py --apply", self.printed_steps(done.stdout),
                         "a plain --apply the guard refuses:\n" + done.stdout)
        self.assertTrue(any("asked by its own dry run" in line and f"{surface} would shrink" in line
                            for line in done.stdout.splitlines()), done.stdout)

    def assert_a_plain_apply_is_refused_after_landing(self, surface: str):
        plain = self.run_printed("python3 vault/tools/tropo-rebuild-index.py --apply")
        self.assertEqual(plain.returncode, 1, (plain.stdout + plain.stderr)[-800:])
        self.assertIn(f"{surface} would shrink from protected baseline", plain.stderr)

    def test_two_archived_recycles_end_in_the_guards_override_not_a_plain_apply(self):
        """The lens's shape: two archived-entry recycles in git (archive 3, then 2). The forecast
        read the current surface only and printed a plain --apply that re-refused."""
        for uid in self.notes[:3]:
            archived = self.run_tool("tropo-archive.py", uid, "--reason", "p1 archive shape")
            self.assertEqual(archived.returncode, 0, archived.stderr[-600:])
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "archive three")
        first, second = self.notes[0], self.notes[1]
        self.run_tool("tropo-recycle.py", first, "--reason", "p1 archived, first")
        done = self.run_tool("tropo-recycle.py", second, "--reason", "p1 archived, second")
        self.assertIn(f"INDEX REMOVAL REFUSED {second}", done.stdout, done.stdout + done.stderr)
        self.assert_the_override_ends_it(done, "00-archive-index.jsonl")
        # Land both recycles as the steps say (the words step's paths, then the printed commit),
        # and the guard refuses a plain --apply exactly as its dry run said it would.
        named = self.printed_steps(done.stdout, "by-hand")[0].split(": ", 1)[1].split(", ")
        self.git("add", "-A", "--", *named)
        self.git("commit", "-q", "-m", "land the first recycle", "--", *named)
        commit = self.run_printed(self.printed_steps(done.stdout)[0])
        self.assertEqual(commit.returncode, 0, (commit.stdout + commit.stderr)[-800:])
        self.assert_a_plain_apply_is_refused_after_landing("00-archive-index.jsonl")

    def test_a_committed_archive_move_plus_a_recycle_ends_in_the_guards_override(self):
        archived = self.run_tool("tropo-archive.py", self.notes[0], "--reason", "p1 archive move")
        self.assertEqual(archived.returncode, 0, archived.stderr[-600:])
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "archive move")
        self.commit_drift()
        done = self.run_tool("tropo-recycle.py", self.notes[1], "--reason", "p1 move plus recycle")
        self.assertIn(f"INDEX REMOVAL REFUSED {self.notes[1]}", done.stdout, done.stdout + done.stderr)
        self.assert_the_override_ends_it(done, "00-index.jsonl")
        commit = self.run_printed(self.printed_steps(done.stdout)[0])
        self.assertEqual(commit.returncode, 0, (commit.stdout + commit.stderr)[-800:])
        self.assert_a_plain_apply_is_refused_after_landing("00-index.jsonl")

    def test_one_call_lands_every_recycle_it_made_in_one_commit_step(self):
        """Item 3 in git: one call, two refusals, one recovery. Its commit step lands BOTH of the
        call's recycles, each source as a landed deletion, and it runs as printed."""
        self.commit_drift()
        first, second = self.notes[0], self.notes[1]
        done = self.run_tool("tropo-recycle.py", first, second, "--reason", "p1 item 3, one call, git")
        self.assertEqual(done.stdout.count("INDEX REMOVAL REFUSED"), 2, done.stdout)
        commits = [step for step in self.printed_steps(done.stdout) if "tropo-commit.py" in step]
        self.assertEqual(len(commits), 1, done.stdout)
        for uid in (first, second):
            self.assertIn(f"--landed-deletion vault/files/{uid}.md", commits[0])
        ran = self.run_printed(commits[0])
        self.assertEqual(ran.returncode, 0, (ran.stdout + ran.stderr)[-800:])
        self.assertEqual(self.git("status", "--porcelain", "--", "vault/files", "recycle"), "",
                         "the call's recycles are not all landed")

    def test_a_source_minted_after_the_last_commit_is_left_out_of_the_commit_step(self):
        """Item 4: HEAD never held it, so naming it refused the step on its FIRST run (exit 10)."""
        self.commit_drift()
        minted = self.run_tool("tropo-mint-id.py", "--type", "note", "--author", "p1-fixture")
        self.assertEqual(minted.returncode, 0, minted.stderr[-600:])
        fresh = minted.stdout.strip().splitlines()[0]
        done = self.run_tool("tropo-recycle.py", fresh, "--reason", "p1 item 4, minted then recycled")
        self.assertIn(f"INDEX REMOVAL REFUSED {fresh}", done.stdout, done.stdout + done.stderr)
        steps = self.printed_steps(done.stdout)
        self.assertTrue(steps and "tropo-commit.py" in steps[0], done.stdout)
        self.assertNotIn(f"vault/files/{fresh}.md", steps[0], "a source HEAD never held was named")
        for number, step in enumerate(steps, 1):
            ran = self.run_printed(step)
            self.assertEqual(ran.returncode, 0, f"printed step {number} failed on its first run: {step}\n"
                             + (ran.stdout + ran.stderr)[-800:])
        self.assertNotIn(fresh, self.current(), "the printed steps did not clear the row")

    def test_a_studio_nested_in_a_repository_is_git_backed_and_its_commit_step_lands(self):
        """Item 4: git authority decided as tropo-rebuild-index decides it (rev-parse HEAD), not by a
        .git at the Studio root. The printed commit step runs from the Studio root and lands the
        recycle in the OUTER repository (tropo-commit resolves a relative path from the current
        directory; T98 first gave it a repository prefix, and a probe measured studio/studio/...).

        Then the printed final step runs too, and it clears the row. In a nested Studio a plain
        full --apply SUCCEEDS; what refuses there is every --remove (it lists every committed input
        as '[staged change]', which is why the removal below is refused at all) and, past the
        threshold, the adjudicated override (argus-a202's re-verification, item 5; f015114fab2e).
        This docstring said until then that every rebuild refused, and so asserted no final step."""
        outer = self.tmp / "outer"
        outer.mkdir()
        shutil.move(str(self.root / ".git"), str(outer / ".git"))
        shutil.move(str(self.root), str(outer / "studio"))
        self.root = outer / "studio"
        for args in (("add", "-A"), ("commit", "-q", "-m", "nest the Studio")):
            subprocess.run(["git", "-C", str(outer), *args], env=self.env, capture_output=True)
        self.assertFalse((self.root / ".git").exists(), "fixture premise: no .git at the Studio root")
        self.assertTrue(_load_recycle()._git_backed(self.root))
        uid = self.notes[0]
        done = self.run_tool("tropo-recycle.py", uid, "--reason", "p1 item 4, nested")
        self.assertIn(f"INDEX REMOVAL REFUSED {uid}", done.stdout, "fixture premise, see the docstring")
        commit = [step for step in self.printed_steps(done.stdout) if "tropo-commit.py" in step]
        self.assertEqual(len(commit), 1, "a nested Studio got the no-git recovery:\n" + done.stdout)
        ran = self.run_printed(commit[0])
        self.assertEqual(ran.returncode, 0, (ran.stdout + ran.stderr)[-800:])
        status = subprocess.run(["git", "-C", str(outer), "status", "--porcelain", "--", "studio/vault/files",
                                 "studio/recycle"], env=self.env, capture_output=True, text=True)
        self.assertEqual(status.stdout, "", "the recycle did not land in the outer repository")
        final = self.printed_steps(done.stdout)[-1]
        self.assertEqual(final, "python3 vault/tools/tropo-rebuild-index.py --apply", done.stdout)
        ran = self.run_printed(final)
        self.assertEqual(ran.returncode, 0, (ran.stdout + ran.stderr)[-800:])
        self.assertNotIn(uid, self.current(), "the printed final step did not clear the row")


if __name__ == "__main__":
    unittest.main()
