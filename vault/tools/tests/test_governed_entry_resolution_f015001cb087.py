#!/usr/bin/env python3
"""Task f015001cb087 — the pipeline runtime resolves a uid, not a filename.

THE DEFECT. `read_vault_entry` in 9e7003b1.py was `VAULT_FILES / f"{uid}.md"`
and nothing else, while `<slug>-<uid>.md` is a documented, supported filename
shape in this Studio. That same single-argument function is handed to the
leg-wait as its resolver, so a slug-named attestation produced
`LegRefusal: the leg cites an attestation that does not resolve` — a refusal
that is factually wrong about a file sitting on disk, with no hint that a
rename would clear it. It fired on our own v1.96 and was cleared by renaming
two files by hand. The resolver was never touched, which is why the record
reads as closed and is not.

WHAT ARGUS A179 RULED (2026-09-12), and why these cases are shaped this way:

  · Reuse `lib.governed_path.resolve_governed_path` scoped to `vault/files` —
    do NOT port a second copy of the lock tool's resolver. I proposed exactly
    that and it would have made a THIRD reader of "where does a uid live".
  · Preserve absence as None; translate ambiguity and unsafe resolution into
    the runtime's own actionable refusal.
  · The bounded companions: the three enumerators that passed `path.stem`, and
    `write_vault_entry`, which still wrote bare filenames — so a slug read
    followed by a write creates a DUPLICATE. That one was his catch, not mine,
    and it is the sharpest case in this file.
  · Verify a real leg lookup, slugged run enumeration and read-modify-write;
    include absent, wrong-UID, ambiguous and out-of-home controls.

EVERY CASE RUNS IN A THROWAWAY VAULT. The module-level VAULT_ROOT/VAULT_FILES
are repointed per test and restored, so nothing here reads or writes the real
Studio.
"""
from __future__ import annotations

import importlib.util
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

STUDIO_ROOT = Path(__file__).resolve().parents[3]
TOOLS = STUDIO_ROOT / "vault" / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import release_legs  # noqa: E402

_SPEC = importlib.util.spec_from_file_location(
    "pipeline_runtime_under_test", TOOLS / "9e7003b1.py")
rt = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(rt)

UID = "f015aaaabbbb"
OTHER = "f015ccccdddd"


class GovernedEntryResolution(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="uid-resolve-")).resolve()
        self.files = self.root / "vault" / "files"
        self.files.mkdir(parents=True)
        self._saved = (rt.VAULT_ROOT, rt.VAULT_FILES)
        rt.VAULT_ROOT, rt.VAULT_FILES = self.root, self.files
        self.addCleanup(self._restore)

    def _restore(self):
        rt.VAULT_ROOT, rt.VAULT_FILES = self._saved
        shutil.rmtree(self.root, ignore_errors=True)

    def entry(self, filename: str, uid: str = UID, **fm) -> Path:
        lines = [f"uid: {uid}", "type: note"]
        lines += [f"{k}: {v}" for k, v in fm.items()]
        path = self.files / filename
        path.write_text("---\n" + "\n".join(lines) + "\n---\nbody\n")
        return path

    # -- the shapes that must resolve -------------------------------------

    def test_a_slug_named_entry_resolves_by_its_uid(self):
        """The defect itself, at its smallest."""
        path = self.entry("some-readable-slug-" + UID + ".md")
        got = rt.read_vault_entry(UID)
        self.assertIsNotNone(got, "a slug-named governed entry did not resolve")
        self.assertEqual(got["path"], path)
        self.assertEqual(got["frontmatter"]["uid"], UID)

    def test_a_bare_named_entry_still_resolves(self):
        """The regression control. 40+ call sites depend on this path."""
        path = self.entry(UID + ".md")
        self.assertEqual(rt.read_vault_entry(UID)["path"], path)

    # -- Argus's three verifications --------------------------------------

    def test_a_real_leg_lookup_settles_on_a_slug_named_attestation(self):
        """The exact production shape that refused on v1.96.

        `resolve_leg` is handed `read_vault_entry` as its resolver, so this
        drives the real library function rather than asserting on the resolver
        in isolation. Before the fix the attestation "does not resolve" and the
        leg is unsettled; after it, the leg settles as attested.
        """
        run_uid = "f0150000abcd"
        self.entry("v196-doc-leg-attestation-" + UID + ".md",
                   type="leg-attestation", leg="doc",
                   release_pipeline_run_uid=run_uid, status="complete",
                   attester="talos-t71",
                   #: letters, not "0"*40 — YAML parses forty zeros as the
                   #: integer 0 and the field silently vanishes.
                   tested_commit_sha="a1b2c3d4" * 5,
                   rationale="the doc leg settled on a slug-named attestation")
        state = release_legs.resolve_leg(
            "doc", run_uid, {"attestation_uid": UID}, rt.read_vault_entry)
        self.assertTrue(
            state.settled,
            f"the doc leg did not settle on a slug-named attestation: "
            f"{getattr(state, 'detail', state)}")

    def test_a_slug_named_run_is_visible_to_the_activation_enumerator(self):
        """The bigger half of the defect, and nobody had named it.

        The enumerators walk `VAULT_FILES.glob("*.md")` and called
        `read_vault_entry(path.stem)`. The stem of a slug-named file is not a
        uid, so those walks skipped every slug-named record SILENTLY — a
        slug-named pipeline-run was invisible to `_find_run_for_activation`
        entirely, which is a missing run rather than a confusing refusal.
        """
        activation = "f0159999eeee"
        self.entry("dev-run-for-something-" + UID + ".md",
                   type="pipeline-run", substrate_authored_by=activation)
        found = rt._find_run_for_activation(activation)
        self.assertIsNotNone(
            found, "a slug-named pipeline-run was invisible to the enumerator")
        self.assertEqual(found["frontmatter"]["uid"], UID)

    def test_read_modify_write_does_not_create_a_duplicate(self):
        """ARGUS'S CATCH, and the case that matters most in this file.

        Making the READ slug-aware without touching the WRITE creates a worse
        bug than the one it fixes: the read resolves the slug file, the caller
        updates frontmatter, and the write lands in a NEW bare `<uid>.md`. Two
        files, one uid, diverging from that moment — and the next read is
        ambiguous and refuses, which is a self-inflicted version of the very
        failure this task exists to remove.
        """
        slug = self.entry("keeps-its-name-" + UID + ".md")
        got = rt.read_vault_entry(UID)
        written = rt.write_vault_entry(
            UID, dict(got["frontmatter"], status="updated"), got["body"])

        self.assertEqual(written, slug, "the update did not go back to the "
                                        "file the read came from")
        self.assertEqual(
            sorted(p.name for p in self.files.glob("*.md")),
            [slug.name],
            "a second file was created for a uid that already had one")
        self.assertIn("status: updated", slug.read_text())

    def test_creation_still_writes_a_bare_filename(self):
        """The other half of the write rule: a uid with no file yet is a
        CREATION, and the minters and native creation path expect `<uid>.md`.
        Reusing a resolved path must not change that."""
        written = rt.write_vault_entry(OTHER, {"uid": OTHER, "type": "note"}, "b\n")
        self.assertEqual(written.name, f"{OTHER}.md")

    # -- Argus's four controls --------------------------------------------

    def test_absent_is_none_and_not_an_error(self):
        """Callers read None as "no such record" and have never had to catch
        anything. That contract is preserved deliberately."""
        self.assertIsNone(rt.read_vault_entry("f015ffff0000"))

    def test_a_file_whose_frontmatter_declares_a_different_uid_does_not_match(self):
        """WRONG-UID control. The filename is a label; the frontmatter is the
        claim. A file called `<something>-<uid>.md` that declares a different
        uid inside must not answer for the uid in its name — otherwise a rename
        becomes a way to impersonate a record."""
        #: A decoy NAMED for UID that declares OTHER inside, beside a
        #: properly named file for OTHER. The resolver must read the claim,
        #: not the label.
        self.entry("looks-like-" + UID + ".md", uid=OTHER)
        self.entry(OTHER + ".md", uid=OTHER)
        self.assertIsNone(
            rt.read_vault_entry(UID),
            "a file was matched on its FILENAME while its frontmatter "
            "declared another uid")
        #: and the real one still answers, from the file actually named for it
        got = rt.read_vault_entry(OTHER)
        self.assertIsNotNone(got)
        self.assertEqual(got["path"].name, OTHER + ".md")

    def test_two_files_claiming_one_uid_refuse_rather_than_guess(self):
        """AMBIGUOUS control. Zero is a miss; more than one is not a miss, and
        picking either would make the answer depend on glob order."""
        self.entry("first-copy-" + UID + ".md")
        self.entry("second-copy-" + UID + ".md")
        with self.assertRaises(rt.ContractError) as caught:
            rt.read_vault_entry(UID)
        message = str(caught.exception)
        self.assertIn(UID, message)
        self.assertIn("NEXT", message, "an ambiguity refusal must say what to do")
        self.assertIn("recycle", message, "and must not tell anyone to delete")

    def test_a_key_that_is_not_a_uid_is_a_miss_not_a_traversal(self):
        """OUT-OF-HOME control.

        A uid identifies; it is never a path fragment. These must never become
        filenames, and — because the historical answer to a junk key was None —
        they must not crash a caller either.
        """
        for junk in ("../../etc/passwd", "not-a-uid!!", "", "a" * 300,
                     "vault/files/" + UID):
            with self.subTest(key=junk):
                self.assertIsNone(rt.read_vault_entry(junk))

    def test_the_resolver_is_the_shared_helper_and_not_a_local_copy(self):
        """Argus's ruling, asserted structurally.

        "Reuse `lib.governed_path.resolve_governed_path` ... Do not copy
        another fallback." A future edit that re-implements a glob here would
        recreate the third reader this fix exists to avoid, and would pass
        every behavioural case above while doing it. So the call is asserted.
        """
        source = (TOOLS / "9e7003b1.py").read_text()
        head = source[source.index("def read_vault_entry("):]
        head = head[:head.index("\ndef ", 10)]
        self.assertIn("resolve_governed_path", head,
                      "read_vault_entry no longer calls the shared resolver")
        self.assertNotIn(
            'glob(f"*-{uid}', head,
            "a local glob fallback reappeared beside the shared resolver")


if __name__ == "__main__":
    unittest.main()
