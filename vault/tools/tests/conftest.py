"""pytest isolation for the tool-call log (dev-spec f0159d2e3913 AC4).

Loaded by pytest before any test module in this folder. It points every
telemetry write at a session temp directory and marks the origin `test`, in
os.environ itself, so a test that spawns a Studio tool with a copied
environment can never append to the working Studio's .tropo-studio/tool-log/.
Runs outside pytest are covered by tropo-run-suites.py and git_env.scrubbed_env.
"""
import os
import tempfile

os.environ["TROPO_TELEMETRY_ROOT"] = tempfile.mkdtemp(prefix="tropo-pytest-telemetry-")
os.environ["TROPO_ORIGIN"] = "test"
