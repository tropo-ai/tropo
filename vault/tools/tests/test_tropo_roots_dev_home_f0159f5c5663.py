#!/usr/bin/env python3
"""Every clone of one Studio resolves the same release home (task f0159f5c5663).

The defect was not that a folder was missing -- it was that the answer changed
with the checkout's depth. A primary Studio sits at ``<studios_home>/<studio>``;
a per-agent clone sits one level deeper at ``<studios_home>/.crew/<slug>``. Two
fixed parent hops therefore gave two different release homes on one machine:
every v1.94 build ran from a ``.crew/<slug>`` clone and landed one directory
level below the releases home the primary checkout resolves, so the founder's
tools saw no v1.94 at all.

These tests assert agreement across BOTH depths and carry a removal control:
strip the ``.crew`` hop and the two depths must disagree again. A test that
stays green when the mechanism it names is removed proves nothing.
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from lib import tropo_roots  # noqa: E402


def _plant_studio(path: Path) -> Path:
    """Create the two marker directories resolve_studio_root looks for."""
    (path / ".tropo").mkdir(parents=True, exist_ok=True)
    (path / "vault").mkdir(parents=True, exist_ok=True)
    (path / ".tropo-studio").mkdir(parents=True, exist_ok=True)
    return path


class DevHomeAcrossCloneDepths(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name).resolve()
        self.dev_home = root / "dev"
        self.studios_home = self.dev_home / "tropo-studios"
        # one level deep: the founder's primary checkout
        self.primary = _plant_studio(self.studios_home / "argo-os")
        # two levels deep: a per-agent clone, one-agent-one-clone v1.2.0
        self.crew = _plant_studio(self.studios_home / ".crew" / "talos")

    # --- the fix -----------------------------------------------------------

    def test_primary_and_crew_clone_resolve_the_same_dev_home(self) -> None:
        """The whole task, in one assertion -- and with no configuration."""
        primary, primary_src = tropo_roots.resolve_dev_home(self.primary, env={})
        crew, crew_src = tropo_roots.resolve_dev_home(self.crew, env={})

        self.assertEqual(primary, crew, "two clones of one Studio disagree")
        self.assertEqual(primary, self.dev_home)
        self.assertEqual([primary_src, crew_src], ["derived", "derived"])

    def test_studios_home_agrees_across_depths(self) -> None:
        self.assertEqual(
            tropo_roots.resolve_studios_home(self.primary),
            tropo_roots.resolve_studios_home(self.crew),
        )
        self.assertEqual(
            tropo_roots.resolve_studios_home(self.crew), self.studios_home
        )

    # --- the removal control ----------------------------------------------

    def test_control_without_the_crew_hop_the_depths_disagree(self) -> None:
        """Remove the mechanism; the defect must come back.

        If this test can be made to pass with the .crew hop stripped, then the
        assertions above are measuring something other than the fix.
        """
        def depth_derivation_only(studio_root):
            return Path(studio_root).expanduser().resolve().parent

        original = tropo_roots.resolve_studios_home
        tropo_roots.resolve_studios_home = depth_derivation_only
        try:
            primary, _ = tropo_roots.resolve_dev_home(self.primary, env={})
            crew, _ = tropo_roots.resolve_dev_home(self.crew, env={})
        finally:
            tropo_roots.resolve_studios_home = original

        self.assertNotEqual(
            primary, crew,
            "control failed: the depths agree even without the .crew hop, so "
            "the fix is not what the other tests are measuring",
        )
        self.assertEqual(crew, self.studios_home)  # the v1.94 wrong answer

    # --- precedence --------------------------------------------------------

    def test_declaration_file_wins_over_derivation(self) -> None:
        declared = Path(self.tmp.name).resolve() / "elsewhere"
        (self.crew / ".tropo-studio" / tropo_roots.DEV_HOME_DECLARATION).write_text(
            json.dumps({"dev_home": str(declared)}), encoding="utf-8"
        )
        resolved, source = tropo_roots.resolve_dev_home(self.crew, env={})
        self.assertEqual(resolved, declared)
        self.assertEqual(source, "declaration")

    def test_env_var_wins_over_declaration(self) -> None:
        declared = Path(self.tmp.name).resolve() / "from-file"
        override = Path(self.tmp.name).resolve() / "from-env"
        (self.crew / ".tropo-studio" / tropo_roots.DEV_HOME_DECLARATION).write_text(
            json.dumps({"dev_home": str(declared)}), encoding="utf-8"
        )
        resolved, source = tropo_roots.resolve_dev_home(
            self.crew, env={tropo_roots.DEV_HOME_ENV_VAR: str(override)}
        )
        self.assertEqual(resolved, override)
        self.assertEqual(source, "env")

    def test_blank_env_var_does_not_shadow_the_declaration(self) -> None:
        declared = Path(self.tmp.name).resolve() / "from-file"
        (self.crew / ".tropo-studio" / tropo_roots.DEV_HOME_DECLARATION).write_text(
            json.dumps({"dev_home": str(declared)}), encoding="utf-8"
        )
        resolved, source = tropo_roots.resolve_dev_home(
            self.crew, env={tropo_roots.DEV_HOME_ENV_VAR: "   "}
        )
        self.assertEqual(resolved, declared)
        self.assertEqual(source, "declaration")

    # --- warn-safe degradation --------------------------------------------

    def test_malformed_declaration_warns_and_degrades(self) -> None:
        """Import-time resolution must not raise on one bad JSON file."""
        (self.crew / ".tropo-studio" / tropo_roots.DEV_HOME_DECLARATION).write_text(
            "{not json at all", encoding="utf-8"
        )
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            resolved, source = tropo_roots.resolve_dev_home(self.crew, env={})

        self.assertEqual(resolved, self.dev_home)
        self.assertEqual(source, "derived")
        self.assertIn("malformed", stderr.getvalue())
        self.assertIn(tropo_roots.DEV_HOME_ENV_VAR, stderr.getvalue())

    def test_declaration_missing_the_key_degrades_the_same_way(self) -> None:
        (self.crew / ".tropo-studio" / tropo_roots.DEV_HOME_DECLARATION).write_text(
            json.dumps({"wrong_key": "/tmp/nope"}), encoding="utf-8"
        )
        with contextlib.redirect_stderr(io.StringIO()):
            resolved, source = tropo_roots.resolve_dev_home(self.crew, env={})
        self.assertEqual(resolved, self.dev_home)
        self.assertEqual(source, "derived")

    # --- observability -----------------------------------------------------

    def test_module_exposes_which_rule_won(self) -> None:
        """A resolution nobody can observe is the shape this task closes."""
        self.assertIn(
            tropo_roots.DEV_HOME_SOURCE, {"env", "declaration", "derived"}
        )
        self.assertEqual(
            tropo_roots.RELEASES_DIR, tropo_roots.DEV_HOME / "tropo-releases"
        )
        self.assertEqual(
            tropo_roots.STAGED_CLONE_DIR,
            tropo_roots.DEV_HOME / "tropo-staged-clone",
        )


if __name__ == "__main__":
    unittest.main()
