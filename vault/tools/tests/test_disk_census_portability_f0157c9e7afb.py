#!/usr/bin/env python3
"""tropo-disk-census.py ships in the box, so it names no maintainer's machine (f0157c9e7afb).

It tested for a folder literally named after the maintainer's Studio path
('-Users-<name>-git-...') and scanned a scratch folder literally named for his uid. The
no-machine-paths gate cannot see the dash-joined form. Both are now derived: the Claude
project folder from this Studio's own root, the scratch folder from the running user.

    PYTHONPATH=.:vault/tools python3 -B vault/tools/tests/test_disk_census_portability_f0157c9e7afb.py
"""
from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent
CENSUS = TOOLS / "tropo-disk-census.py"


def _load():
    spec = importlib.util.spec_from_file_location("census_under_test", CENSUS)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TheCensusNamesNoMaintainerMachine(unittest.TestCase):
    """MUTATION NOTE: put a literal dash-joined home path (a leading '-Users-' followed by
    a name), a scratch path with a fixed numeric uid, or a per-user temp folder literal
    (the macOS /var/folders form, with or without its /private prefix) back into the
    census, and the source test goes red."""

    #: A macOS per-user temp folder: /var/folders/<two characters>/<long per-user id>/T.
    #: The no-machine-paths gate cannot see this form (task filed for after the v1.101 freeze).
    TEMP_LITERAL = r"(?:/private)?/var/folders/[A-Za-z0-9_]{2}/[A-Za-z0-9_+-]{16,}/T\b"

    def test_the_source_carries_no_dash_joined_home_path_or_fixed_uid(self):
        source = CENSUS.read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"-(?:Users|home)-[A-Za-z0-9_.]+-", source), [],
                         "a dash-joined home path is a maintainer's machine")
        self.assertEqual(re.findall(r"/tmp/claude-\d+", source), [],
                         "a fixed uid in the scratch path is a maintainer's machine")
        self.assertEqual(re.findall(self.TEMP_LITERAL, source), [],
                         "a per-user temp folder literal is a maintainer's machine")

    def test_the_temp_pattern_sees_both_forms_of_a_real_literal(self):
        """The pattern's own control: it must match the shape it guards, in both forms."""
        for literal in ("/private/var/folders/ab/0123456789abcdefghij0000gn/T",  # portability:exempt — a made-up example the pattern must catch
                        "/var/folders/ab/0123456789abcdefghij0000gn/T/"):  # portability:exempt — a made-up example the pattern must catch
            self.assertEqual(len(re.findall(self.TEMP_LITERAL, literal)), 1, literal)

    def test_the_temp_folder_is_the_running_users(self):
        """Derived from $TMPDIR; with TMPDIR unset (a launchd job) macOS answers getconf,
        so the night shift scans the same folder an interactive run does."""
        census = _load()
        self.assertEqual(census.user_temp_dir(), os.path.realpath(tempfile.gettempdir()))
        if sys.platform != "darwin":
            return
        env = {k: v for k, v in os.environ.items() if k != "TMPDIR"}
        code = ("import importlib.util as u; s=u.spec_from_file_location('c', %r); "
                "m=u.module_from_spec(s); s.loader.exec_module(m); print(m.user_temp_dir())" % str(CENSUS))
        got = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True,
                             text=True, timeout=60).stdout.strip()
        expected = subprocess.run(["getconf", "DARWIN_USER_TEMP_DIR"], capture_output=True,
                                  text=True, timeout=10).stdout.strip()
        self.assertEqual(got, os.path.realpath(expected),
                         "without TMPDIR the census must still find this user's temp folder, not /tmp")

    def test_the_project_folder_is_derived_from_the_studio_root(self):
        census = _load()
        self.assertEqual(census.claude_project_slug("/srv/a.b/tropo_s"), "-srv-a-b-tropo-s")
        self.assertEqual(census.STUDIO_ROOT, str(TOOLS.parent.parent))
        self.assertEqual(census.claude_project_slug(census.STUDIO_ROOT),
                         re.sub(r"[^A-Za-z0-9-]", "-", str(TOOLS.parent.parent)))

    def test_the_scratch_folder_is_the_running_users(self):
        census = _load()
        if not hasattr(os, "getuid"):
            self.assertIsNone(census.claude_scratch_root())
            return
        self.assertEqual(census.claude_scratch_root(), f"/private/tmp/claude-{os.getuid()}")


if __name__ == "__main__":
    unittest.main()
