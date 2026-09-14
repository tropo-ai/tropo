#!/usr/bin/env python3
"""First mint names a usable cure only for an absent required current index."""
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))

from test_identity_layer_v194 import ROOT, _FlagFixture, template_leg


class FirstMintMissingIndex(unittest.TestCase):
    def test_cli_refusal_repair_and_other_index_failures(self):
        cure = "python3 vault/tools/tropo-rebuild-index.py --apply --vault-path ."
        for damage in ("missing-current", "missing-archive", "corrupt-current"):
            with self.subTest(damage=damage):
                fixture = _FlagFixture()
                self.addCleanup(fixture.close)
                root = fixture.root
                for relative in (
                    ".tropo/boot-config.md",
                    "vault/capsules/tropo-document.capsule.md",
                    "vault/capsules/templates/document.template.md",
                ):
                    shutil.copy2(ROOT / relative, root / relative)
                (root / template_leg.MINT_REGISTRY_REL).write_bytes(
                    template_leg.build_mint_registry_bytes(root))
                env = dict(os.environ)
                env.pop("TROPO_ACTIVATION_UID", None)
                env["TROPO_MINT_STUDIO_ROOT"] = str(root)

                def run(command):
                    return subprocess.run(command, cwd=root, env=env,
                                          text=True, capture_output=True)

                def snapshot():
                    paths = list((root / "vault/files").glob("*.md"))
                    paths.extend((root / "vault").glob("00-*"))
                    paths.append(root / ".tropo-studio/dirty-counter.json")
                    return {p.relative_to(root).as_posix(): p.read_bytes()
                            for p in paths if p.is_file()}

                current = root / "vault/00-index.jsonl"
                if damage == "missing-current":
                    # Restore the fixture to first-day state; production genesis
                    # and the printed rebuild command must do the real work.
                    for path in (root / "vault").glob("00-*"):
                        if path.is_file():
                            path.unlink()
                    (root / ".tropo/studio-identity.md").unlink()
                    genesis = run([sys.executable, "vault/tools/tropo-mint-id.py",
                                   "--kind", "studio"])
                    self.assertEqual(genesis.returncode, 0, genesis.stderr)
                elif damage == "missing-archive":
                    (root / "vault/00-archive-index.jsonl").unlink()
                else:
                    current.write_text("{invalid JSON}\n")
                command = [sys.executable, "vault/tools/tropo-mint-id.py",
                           "--type", "document", "--author", "stranger",
                           "--title", "Stranger first note"]
                before = snapshot()
                refused = run(command)
                self.assertEqual(refused.returncode, 1, refused.stderr)
                self.assertEqual(refused.stdout, "")
                self.assertIn("canonical source and all derived surfaces remain unchanged",
                              refused.stderr)
                self.assertEqual(snapshot(), before)
                if damage != "missing-current":
                    self.assertNotIn(cure, refused.stderr)
                    self.assertNotIn("This Studio has no index yet", refused.stderr)
                    continue

                original = (
                    "ERROR: mint transaction refused; canonical source and all derived "
                    "surfaces remain unchanged: [rebuild --batch] REFUSAL: required "
                    f"current + archive union surface {current} is missing; "
                    "no derived rows written"
                )
                self.assertEqual(refused.stderr.splitlines()[0], original)
                self.assertIn("Then re-run your mint.", refused.stderr)
                printed = next(line.removeprefix("This Studio has no index yet. Run: ")
                               for line in refused.stderr.splitlines()
                               if line.startswith("This Studio has no index yet. Run: "))
                self.assertEqual(printed, cure)
                repaired = run(shlex.split(printed))
                self.assertEqual(repaired.returncode, 0, repaired.stdout + repaired.stderr)
                minted = run(command)
                self.assertEqual(minted.returncode, 0, minted.stdout + minted.stderr)
                uid = minted.stdout.strip()
                rows = [json.loads(line) for line in current.read_text().splitlines()
                        if line.strip()]
                row = next(row for row in rows if row.get("uid") == uid)
                path = root / row["path"]
                self.assertTrue(path.is_file())
                fm = template_leg._frontmatter_mapping(path.read_text(), path)
                self.assertEqual(fm["uid"], uid)
                self.assertEqual(fm["type"], "document")
                self.assertEqual(row["type"], "document")
                self.assertEqual(fm["title"], "Stranger first note")
                self.assertEqual(row["title"], "Stranger first note")
                self.assertNotIn(cure, minted.stderr)


if __name__ == "__main__":
    unittest.main()
