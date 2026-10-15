#!/usr/bin/env python3
"""L1 f015e7123ab1, one edge the builder's tests do not reach (Talos T107's first-hand pass over 8799f2ddd).

`render_projection_from_sidecar` writes the scope a sidecar declares back into the projection, bare when it is a plain
token and `_yaml_str`-quoted when it is anything else. Control L18 (the quoting branch replaced by the bare value)
survived all 34 of the builder's tests: a sidecar declaring a scope with YAML syntax in it would be re-rendered into
frontmatter that no longer parses, and the whole record would drop out of the index.
"""
from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

SPEC = importlib.util.spec_from_file_location("tropo_import_walker_declared_scope_edges", TOOLS / "tropo-import-walker.py")
WALKER = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
sys.modules[SPEC.name] = WALKER
SPEC.loader.exec_module(WALKER)


def _frontmatter(text: str) -> dict:
    return yaml.safe_load(text[4:text.find("\n---", 4)])


class DeclaredScopeIsQuotedWhenItIsNotAToken(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()

    def _sidecar(self, scope_line: str) -> Path:
        d = self.root / ".tropo-studio"
        d.mkdir(exist_ok=True)
        sidecar = d / "note.md.tropo.md"
        sidecar.write_text(
            "---\n"
            'uid: "91c800000010"\n'
            "type: external-artifact-sidecar\n"
            'title: "note.md"\n'
            'source_filename: "note.md"\n'
            f"{scope_line}"
            "---\n\nbody\n"
        )
        (self.root / "note.md").write_text("hello\n")
        return sidecar

    def test_a_declared_scope_holding_yaml_syntax_survives_the_rerender_as_the_same_string(self):
        for declared in ("team a: b # c", "- starts with a dash", "has [brackets] and {braces}"):
            with self.subTest(declared=declared):
                sidecar = self._sidecar('extraction_scope: "%s"\n' % declared)
                text = WALKER.render_projection_from_sidecar(sidecar, self.root / "note.md", None, None)
                self.assertEqual(_frontmatter(text)["extraction_scope"], declared)

    def test_a_plain_token_is_still_written_bare(self):
        sidecar = self._sidecar("extraction_scope: team-a.v2\n")
        text = WALKER.render_projection_from_sidecar(sidecar, self.root / "note.md", None, None)
        self.assertIn("\nextraction_scope: team-a.v2\n", text)
        self.assertEqual(_frontmatter(text)["extraction_scope"], "team-a.v2")


if __name__ == "__main__":
    unittest.main()
