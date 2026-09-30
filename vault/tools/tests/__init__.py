"""Tool-call-log isolation for the test package, under EVERY runner (f015aa6bdf1e).

conftest.py redirects telemetry (TROPO_TELEMETRY_ROOT, TROPO_ORIGIN=test), but only
pytest loads a conftest. `python3 -m unittest tests.<module>`, the runner nearly every
spec's acceptance command names and the one tropo-verify runs them with, never did.
So a fixture that copies os.environ for a spawned Studio tool (about thirty test sites
build that copy by hand) got the redirect by accident under pytest and none under
unittest: the tool logged into the fixture Studio's tracked tree, and terminal-verify
refused it as stale. ComposedChain in test_tropo_verify, and five RuntimeHarness cases
in test_work_graph_gestures, failed only under unittest (argus-a200, 2026-09-27).

Importing this package is the one step both runners share, so the redirect also lives
here. A caller that already redirected keeps its root: tropo-run-suites.py and
conftest.py (which runs before this import under pytest) each set their own.
"""
import os
import tempfile

if not os.environ.get("TROPO_TELEMETRY_ROOT"):
    os.environ["TROPO_TELEMETRY_ROOT"] = tempfile.mkdtemp(prefix="tropo-tests-telemetry-")
os.environ["TROPO_ORIGIN"] = "test"
