"""f015aa6bdf1e — every runner gets the tool-call-log redirect, not only pytest.

conftest.py is loaded by pytest alone; `python3 -m unittest tests.<module>` (the runner the
acceptance commands name) never loads it. tests/__init__.py now carries the redirect too,
because importing the package is the one step both runners share.

    cd vault/tools && python3 -m unittest tests.test_tests_package_redirect_f015aa6bdf1e -v

Control: tests/mutate_tests_package_redirect_f015aa6bdf1e.py --all (empties the package's
redirect; under unittest, with the caller's TROPO_* scrubbed, this test must fail by assertion).
"""
from __future__ import annotations

import os
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
STUDIO = TOOLS.parents[1]


class TheTestPackageRedirectsTelemetry(unittest.TestCase):

    def test_origin_is_test(self):
        self.assertEqual(os.environ.get("TROPO_ORIGIN"), "test")

    def test_the_log_root_is_outside_the_studio(self):
        root = os.environ.get("TROPO_TELEMETRY_ROOT")
        self.assertTrue(root, "no TROPO_TELEMETRY_ROOT: a spawned Studio tool would log into the Studio")
        resolved = Path(root).resolve()
        self.assertNotEqual(resolved, STUDIO.resolve())
        self.assertNotIn(STUDIO.resolve(), resolved.parents,
                         f"telemetry root {resolved} is inside the Studio tree {STUDIO}")


if __name__ == "__main__":
    unittest.main()
