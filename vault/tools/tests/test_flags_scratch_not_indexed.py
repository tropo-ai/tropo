"""Scratch copies under .tropo/flags are not read as this Studio's records.

Test copies of a Studio left there stopped an upgrade's index rebuild, once with
a duplicate identifier and once as uncommitted inputs.
"""
from pathlib import Path
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from lib.project_inbox import _tool


class FlagsScratch(unittest.TestCase):
    def test_records_under_flags_are_not_this_studios(self):
        rebuild = _tool("tropo-rebuild-index")
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        record = "---\nuid: f01512345678\ntype: note\n---\n"
        for relative in (".tropo/kept.md", ".tropo/flags/walk/.tropo/copy.md",
                         ".tropo/flags/walk/agents/tropo/copy.md", ".tropo/flags/loose.md",
                         ".tropo/playbooks/flags/kept.md"):
            (root / relative).parent.mkdir(parents=True, exist_ok=True)
            (root / relative).write_text(record)
        admitted, skipped = rebuild._tropo_kernel_sources(root)
        self.assertEqual(sorted(p.relative_to(root).as_posix() for p in admitted),
                         [".tropo/kept.md", ".tropo/playbooks/flags/kept.md"])
        self.assertEqual(skipped, [])


if __name__ == "__main__":
    unittest.main()
