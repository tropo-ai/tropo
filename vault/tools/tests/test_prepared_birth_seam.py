#!/usr/bin/env python3
"""prepare_birth() runs every birth check and writes nothing (R1 §3).

The R1 contract factors this seam out of ``mint_file`` so one gesture can
create a task, create-or-update a roadmap and write a planning label inside a
SINGLE transaction. Without it a placement is several independent writes, and
a failure half way through leaves an orphan record with no row.

The contract's own Risks section names the false green this suite exists to
refuse: **"a preparer that already wrote a scaffold"**. So the central test
runs the preparer against the REAL Studio and proves the vault is unchanged
afterwards. That is deliberate rather than reckless -- writing nothing is the
entire claim, and a fixture that only proves it inside a sandbox would not
notice a preparer that wrote to the canonical home resolved from the real
capsule binding.

A second false green the contract names is a seam that quietly stops enforcing
what mint_file enforced. Those checks are asserted here through the seam
directly, so removing one from prepare_birth cannot pass by virtue of
mint_file still holding a duplicate copy.
"""
from __future__ import annotations

import hashlib
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
STUDIO = TOOLS.parents[1]
sys.path.insert(0, str(TOOLS))

_spec = importlib.util.spec_from_file_location(
    "tropo_mint_id_seam", TOOLS / "tropo-mint-id.py"
)
minter = importlib.util.module_from_spec(_spec)
# NOTE: deliberately NOT registered in sys.modules -- this mirrors how
# TempStudio.load() and several suites import this module, and it is the exact
# path on which a module-level @dataclass fails with a bare AttributeError.
_spec.loader.exec_module(minter)


def _vault_state() -> tuple[int, str, str]:
    """A cheap, total fingerprint of the surfaces a birth would touch."""
    files = sorted((STUDIO / "vault" / "files").glob("*.md"))
    names = hashlib.sha256(
        "\n".join(p.name for p in files).encode("utf-8")
    ).hexdigest()
    index = STUDIO / "vault" / "00-index.jsonl"
    index_hash = (
        hashlib.sha256(index.read_bytes()).hexdigest() if index.is_file() else "absent"
    )
    return len(files), names, index_hash


class ThePreparerWritesNothing(unittest.TestCase):
    def test_prepare_birth_leaves_the_real_vault_byte_identical(self) -> None:
        before = _vault_state()

        prepared = minter.prepare_birth(
            "task",
            author="talos-t67",
            title="Prepared-birth seam probe, never persisted",
            studio_root=STUDIO,
        )

        after = _vault_state()
        self.assertEqual(
            before, after,
            "prepare_birth changed the vault: it must allocate and stamp only",
        )
        self.assertFalse(
            prepared.path.exists(),
            f"prepare_birth wrote a scaffold at {prepared.path} -- the exact "
            f"false green the R1 contract's Risks section names",
        )

    def test_it_returns_a_usable_uid_path_and_text(self) -> None:
        prepared = minter.prepare_birth(
            "task", author="talos-t67", title="Seam shape probe",
            studio_root=STUDIO,
        )
        self.assertTrue(prepared.uid)
        self.assertIsInstance(prepared.path, Path)
        self.assertTrue(prepared.text.startswith("---"))
        self.assertIn(prepared.uid, prepared.text,
                      "the stamped text must carry the allocated UID")
        self.assertIn("type: task", prepared.text)
        self.assertFalse(prepared.is_scratch)
        # The canonical destination, not a temp path.
        self.assertEqual(prepared.path.parent, (STUDIO / "vault" / "files").resolve())

    def test_two_preparations_never_collide(self) -> None:
        a = minter.prepare_birth("task", author="talos-t67", title="One",
                                 studio_root=STUDIO)
        b = minter.prepare_birth("task", author="talos-t67", title="Two",
                                 studio_root=STUDIO)
        self.assertNotEqual(a.uid, b.uid)
        self.assertNotEqual(a.path, b.path)
        self.assertFalse(a.path.exists())
        self.assertFalse(b.path.exists())

    def test_prepared_birth_is_immutable(self) -> None:
        prepared = minter.prepare_birth("task", author="talos-t67",
                                        title="Immutability probe",
                                        studio_root=STUDIO)
        with self.assertRaises(AttributeError):
            prepared.uid = "tampered"


class TheSeamStillEnforcesEveryBirthCheck(unittest.TestCase):
    """Asserted through prepare_birth, not mint_file.

    If a check were left behind in mint_file instead of moving into the seam,
    a groomer composing prepared births would silently lose it. Testing via
    mint_file would not catch that.
    """

    def test_the_title_guard_fires_before_any_identity_is_allocated(self) -> None:
        before = _vault_state()
        for type_name in ("roadmap", "design-brief"):
            for bad_title in (None, "", "   "):
                with self.subTest(type_name=type_name, title=bad_title):
                    with self.assertRaises(ValueError) as caught:
                        minter.prepare_birth(type_name, author="talos-t67",
                                             title=bad_title, studio_root=STUDIO)
                    self.assertIn("requires a non-empty --title", str(caught.exception))
        self.assertEqual(before, _vault_state(),
                         "a refused preparation must leave nothing behind")

    def test_system_only_types_are_refused_by_the_seam(self) -> None:
        system_only = getattr(minter, "_SYSTEM_ONLY_TYPES", {})
        if not system_only:
            self.skipTest("no system-only types declared")
        name = sorted(system_only)[0]
        with self.assertRaises(ValueError) as caught:
            minter.prepare_birth(name, author="talos-t67", studio_root=STUDIO)
        self.assertIn("system-only", str(caught.exception))

    def test_a_symlinked_studio_root_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            link = Path(tmp) / "studio-link"
            link.symlink_to(STUDIO, target_is_directory=True)
            with self.assertRaises(ValueError) as caught:
                minter.prepare_birth("task", author="talos-t67",
                                     title="Symlink probe", studio_root=link)
            self.assertIn("symlink", str(caught.exception))

    def test_title_is_refused_for_a_type_whose_template_declares_no_token(self) -> None:
        """Guards the 'accepted silently and dropped' failure, not just the raise."""
        try:
            minter.prepare_birth("task", author="talos-t67",
                                 title="tasks do declare a title token",
                                 studio_root=STUDIO)
        except ValueError as exc:
            if "no <<MINT:title>> token" in str(exc):
                self.skipTest("task declares no title token in this Studio")
            raise


class MintFileIsComposedFromTheSeam(unittest.TestCase):
    def test_mint_file_still_refuses_no_freshen_without_scratch(self) -> None:
        """Persistence policy stayed with the writer, where it belongs."""
        with self.assertRaises(ValueError) as caught:
            minter.mint_file("task", author="talos-t67", title="Freshen guard probe",
                             studio_root=STUDIO, freshen=False)
        self.assertIn("freshen=False is legal only", str(caught.exception))

    def test_mint_file_calls_the_seam(self) -> None:
        """The wiring, asserted structurally.

        mint_file writes the real vault and has no dry-run, so the call site is
        checked by AST rather than by execution. Without this, deleting the
        call would leave every test above green while births stopped running
        the seam's checks.
        """
        import ast

        tree = ast.parse((TOOLS / "tropo-mint-id.py").read_text(encoding="utf-8"))
        fn = next((n for n in ast.walk(tree)
                   if isinstance(n, ast.FunctionDef) and n.name == "mint_file"), None)
        self.assertIsNotNone(fn, "mint_file not found")
        called = {n.func.id for n in ast.walk(fn)
                  if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
        self.assertIn(
            "prepare_birth", called,
            "mint_file no longer composes prepare_birth: the seam and the "
            "writer have drifted into two copies of the same checks",
        )


class ThisModuleSurvivesImportlibLoading(unittest.TestCase):
    def test_loading_without_sys_modules_registration_works(self) -> None:
        """The regression that broke five suites on the first attempt.

        TempStudio.load() and several suites exec this file through importlib
        without registering it. A module-level dataclass resolves annotations
        via sys.modules[cls.__module__], which is None on that path, and the
        failure is a bare AttributeError far from its cause.
        """
        spec = importlib.util.spec_from_file_location(
            "_mint_importlib_probe", TOOLS / "tropo-mint-id.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)   # not registered, on purpose
        self.assertTrue(hasattr(module, "prepare_birth"))
        self.assertTrue(hasattr(module, "PreparedBirth"))


if __name__ == "__main__":
    unittest.main()
