#!/usr/bin/env python3
"""The ordinary upgrade never writes the Studio's root CLAUDE.md or AGENTS.md.

The root files carry text the owner wrote around the shipped text, so the lift-and-replace
apply (tropo-apply-image.py, ea09fc6e) keeps both in its Studio-state exclusion
(lib/package_state_exclusions.py, A163_IDENTITY_REASONS). Any change to the root files' guidance
is a separate, owner-approved step. This file pins the floor that step must not break: a full
apply, with the image shipping its own copies and the prior manifest listing both, leaves both
roots byte-identical. That covers CRLF endings, a missing final newline and a missing
frontmatter, which a text-mode rewrite would silently normalise.

WHAT TURNS EACH TEST RED:
  FullApplyLeavesRootsByteIdentical -> drop CLAUDE.md or AGENTS.md from the exclusion
        (the control below does it with a patch and proves the overwrite is seen), or let
        apply rewrite the files in text mode.
  TheFreezeIsRootExact -> widen the exclusion to basenames, so a nested CLAUDE.md stops
        updating.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

ROOTS = ("CLAUDE.md", "AGENTS.md")

SHIPPED = {
    "CLAUDE.md": "---\nsubsystem_hub:\n  - 0000\n---\n\n# Tropo Studio\n\nShipped concierge text.\n",
    "AGENTS.md": "---\ntier: os\n---\n# Tropo-OS Governed Folder\n\nShipped governance text.\n",
}
NEW_IMAGE = {
    "CLAUDE.md": "---\nsubsystem_hub:\n  - 0000\n---\n\n# Tropo Studio\n\nNEWER vendor text.\n",
    "AGENTS.md": "---\ntier: os\n---\n# Tropo-OS Governed Folder\n\nNEWER vendor governance.\n",
}

OWNER_ABOVE = "## Owner notes (top)\n\nOur own rule. café — “quoted”.\n\n"
OWNER_BELOW = "\n## Owner notes (bottom)\n\nTrailing spaces kept:   \n\tA tab-indented owner line.\nLast owner line.\n"


def owner_copy(shipped: str, variant: str) -> bytes:
    """The shipped root file as an owner left it: text above and below, in one line-ending shape."""
    frontmatter, body = "", shipped
    if shipped.startswith("---\n") and variant != "no-frontmatter":
        cut = shipped.index("\n---\n", 3) + len("\n---\n")
        frontmatter, body = shipped[:cut], shipped[cut:]
    elif variant == "no-frontmatter":
        body = shipped.split("\n---\n", 1)[1]
    text = frontmatter + OWNER_ABOVE + body + OWNER_BELOW
    if variant.endswith("nofinal"):
        text = text.rstrip("\n")
    if variant.startswith("crlf"):
        text = text.replace("\n", "\r\n")
    return text.encode("utf-8")


VARIANTS = ("lf", "crlf", "lf-nofinal", "crlf-nofinal", "no-frontmatter")


def _load_applier():
    spec = importlib.util.spec_from_file_location("tropo_apply_image_roots", TOOLS / "tropo-apply-image.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _manifest(path: Path, files: dict, version: str) -> Path:
    payload = {"schema": "tropo.image-manifest/v1", "version": version, "file_count": len(files),
               "files": {rel: {"sha256": hashlib.sha256(text.encode()).hexdigest(),
                               "bytes": len(text.encode())} for rel, text in files.items()}}
    path.write_text(json.dumps(payload, indent=1, sort_keys=True), encoding="utf-8")
    return path


def _studio_and_image(root: Path, variant: str):
    studio = root / "studio"
    studio.mkdir()
    for name in ROOTS:
        (studio / name).write_bytes(owner_copy(SHIPPED[name], variant))
    (studio / "docs").mkdir()
    (studio / "docs" / "CLAUDE.md").write_text("old nested\n", encoding="utf-8")
    image_files = dict(NEW_IMAGE, **{"vault/tools/tool.py": "x = 1\n", "docs/CLAUDE.md": "new nested\n"})
    image = root / "image"
    for rel, text in image_files.items():
        (image / rel).parent.mkdir(parents=True, exist_ok=True)
        (image / rel).write_bytes(text.encode("utf-8"))
    _manifest(image / "tropo-image-manifest.json", image_files, "9.9.0")
    prior = _manifest(root / "prior-manifest.json",
                      dict(SHIPPED, **{"vault/tools/tool.py": "x = 0\n", "docs/CLAUDE.md": "old nested\n"}),
                      "9.8.0")
    return studio, image, prior


class FullApplyLeavesRootsByteIdentical(unittest.TestCase):

    def test_every_owner_shape_survives_a_full_apply(self):
        applier = _load_applier()
        for variant in VARIANTS:
            with self.subTest(variant=variant), tempfile.TemporaryDirectory(prefix="roots-") as tmp:
                studio, image, prior = _studio_and_image(Path(tmp).resolve(), variant)
                before = {name: (studio / name).read_bytes() for name in ROOTS}
                plan = applier.plan(image_dir=image, studio_dir=studio, prior_manifest=prior)
                self.assertEqual("full", plan["mode"])
                for name in ROOTS:
                    self.assertIn(name, plan["skip"])
                    self.assertNotIn(name, plan["replace"])
                    self.assertNotIn(name, plan["delete"])
                receipt = applier.apply(image_dir=image, studio_dir=studio, prior_manifest=prior)
                self.assertEqual("success", receipt["outcome"])
                for name in ROOTS:
                    self.assertEqual(before[name], (studio / name).read_bytes(),
                                     f"{name} ({variant}) changed in a full apply")
                # The apply itself did run: the ordinary OS files were replaced.
                self.assertEqual(b"x = 1\n", (studio / "vault/tools/tool.py").read_bytes())

    def test_the_variants_really_differ_in_the_bytes_that_matter(self):
        """A fixture that normalised its own endings would make the test above vacuous."""
        crlf = owner_copy(SHIPPED["CLAUDE.md"], "crlf")
        nofinal = owner_copy(SHIPPED["CLAUDE.md"], "lf-nofinal")
        bare = owner_copy(SHIPPED["CLAUDE.md"], "no-frontmatter")
        self.assertIn(b"\r\n", crlf)
        self.assertNotIn(b"\n", crlf.replace(b"\r\n", b""))
        self.assertFalse(nofinal.endswith(b"\n"))
        self.assertFalse(bare.startswith(b"---"))

    def test_control_without_the_exclusion_the_owner_text_is_lost(self):
        """The control: with CLAUDE.md removed from the exclusion, the same apply overwrites it,
        so the test above can see the harm it guards against."""
        applier = _load_applier()
        psx = applier.package_state_exclusions
        real = psx.is_studio_state

        def without_claude(path):
            return False if psx._normalise(path) == "CLAUDE.md" else real(path)

        with tempfile.TemporaryDirectory(prefix="roots-control-") as tmp:
            studio, image, prior = _studio_and_image(Path(tmp).resolve(), "crlf")
            before = (studio / "CLAUDE.md").read_bytes()
            with mock.patch.object(psx, "is_studio_state", without_claude):
                applier.apply(image_dir=image, studio_dir=studio, prior_manifest=prior)
            self.assertNotEqual(before, (studio / "CLAUDE.md").read_bytes())
            self.assertEqual(before, (studio / "vault" / "updates" / "backups").joinpath(
                next(p.name for p in (studio / "vault" / "updates" / "backups").iterdir()),
                "CLAUDE.md").read_bytes())


class TheFreezeIsRootExact(unittest.TestCase):

    def test_a_nested_claude_md_still_updates(self):
        applier = _load_applier()
        with tempfile.TemporaryDirectory(prefix="roots-nested-") as tmp:
            studio, image, prior = _studio_and_image(Path(tmp).resolve(), "lf")
            applier.apply(image_dir=image, studio_dir=studio, prior_manifest=prior)
            self.assertEqual(b"new nested\n", (studio / "docs" / "CLAUDE.md").read_bytes())


if __name__ == "__main__":
    unittest.main(verbosity=2)
