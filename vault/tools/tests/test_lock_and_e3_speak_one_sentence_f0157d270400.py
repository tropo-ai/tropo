#!/usr/bin/env python3
"""f0157d270400 — the lock and the validator's E3 say the same sentence, from one function.

On 2026-09-19 two dev-specs locked clean and failed E3 within the minute. The
capsule said committed_substrate is REQUIRED, the lock tool warned that its
absence was "often the honest state", and E3 failed the spec: three readers,
three answers. Both were minted without a capsule_version stamp, so E3 judged
them by the pre-v1.8 contract, and nothing said so at the lock.

Now `spec_lock_validators.dev_spec_lock_findings` is the one source. The
validator calls it for every locked dev-spec; `tropo-lock-dev-spec.py` calls it
on the spec it is about to lock and prints the same lines as a WARN, then
proceeds (warn-safe, deb77758).

The arms:
  - the lock's lines are the validator's lines, character for character, on
    the same spec in the same Studio;
  - the 2026-09-19 shape (no stamp, no substrate) is named at the lock,
    including WHY E3 applies the legacy contract;
  - an unquoted capsule_version is named as the float YAML made it;
  - a complete v1.12 spec prints nothing (the known negative);
  - both readers call the shared function: replace it with a sentinel and the
    sentinel must appear in each reader's output. Inline a private copy of the
    rule in either reader and its arm turns red.

    python3 -m unittest vault.tools.tests.test_lock_and_e3_speak_one_sentence_f0157d270400
"""
from __future__ import annotations

import importlib.util
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]
STUDIO = TOOLS.parents[1]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses resolve through sys.modules
    spec.loader.exec_module(module)
    return module


LOCK = _load("tropo_lock_dev_spec_f0157d270400", TOOLS / "tropo-lock-dev-spec.py")
# The validator's module: the same file tropo-validate.py imports as
# lib.spec_lock_validators, mounted by the lock's own loader. The arms below call
# the VALIDATOR's function (check_dev_spec_locked_required_fields_strict) and the
# LOCK's function (warn_what_e3_will_say) separately, so each reader is proved on
# its own even though they share this module object.
E3 = LOCK._e3_module()
assert Path(E3.__file__).resolve() == (
    STUDIO / ".tropo" / "scripts" / "lib" / "spec_lock_validators.py").resolve()

COMPLETE = {
    "uid": "f0150000aaaa", "type": "dev-spec", "status": "locked",
    "capsule_version": "1.12",
    "committed_substrate": [{"target": "a.py", "change_class": "NEW", "description": "d"}],
    "acceptance_criteria": [{"id": "AC1", "behavior": "b",
                             "verify": {"method": "automated", "command": "c", "evidence": "e"}}],
}


def _spec_text(fm: dict) -> str:
    import yaml
    return "---\n" + yaml.safe_dump(fm, sort_keys=False) + "---\n\n# spec\n"


class TheLockSaysWhatE3WillSay(unittest.TestCase):

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="lock-e3-")
        self.root = Path(self.tmp.name)
        (self.root / "vault" / "files").mkdir(parents=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _write(self, fm: dict) -> Path:
        path = self.root / "vault" / "files" / f"{fm['uid']}.md"
        path.write_text(_spec_text(fm), encoding="utf-8")
        return path

    def _lock_lines(self, path: Path, fm: dict) -> list[str]:
        with redirect_stderr(io.StringIO()):
            return LOCK.warn_what_e3_will_say(path, fm, self.root)

    def test_the_lock_prints_the_validators_lines_verbatim(self) -> None:
        fm = {k: v for k, v in COMPLETE.items() if k != "committed_substrate"}
        path = self._write(fm)
        validator, total, _ = E3.check_dev_spec_locked_required_fields_strict(self.root)
        self.assertEqual(total, 1)
        self.assertTrue(validator, "the fixture must make E3 fail, or this arm proves nothing")
        prefix = "[WARN] locking anyway; the validator will print, verbatim: "
        lock = [line[len(prefix):] for line in self._lock_lines(path, fm)
                if line.startswith(prefix)]
        self.assertEqual(lock, validator)

    def test_the_two_locks_of_2026_09_19_would_have_been_named(self) -> None:
        """No capsule_version and no committed_substrate: the exact shape of both."""
        fm = {k: v for k, v in COMPLETE.items()
              if k not in ("capsule_version", "committed_substrate")}
        lines = self._lock_lines(self._write(fm), fm)
        text = "\n".join(lines)
        self.assertIn("carries no capsule_version", text)
        self.assertIn("pre-v1.8 contract", text)
        for field in ("target_release", "target_stream", "committed_substrate"):
            self.assertIn(field, text)

    def test_an_unquoted_version_is_named_as_the_float_yaml_made_it(self) -> None:
        fm = dict(COMPLETE, capsule_version=1.12)
        lines = self._lock_lines(self._write(fm), fm)
        self.assertTrue(any("as a float" in line for line in lines), lines)

    def test_a_complete_spec_prints_nothing(self) -> None:
        """The known negative: a spec E3 will pass gets no line at the lock."""
        path = self._write(COMPLETE)
        self.assertEqual(E3.check_dev_spec_locked_required_fields_strict(self.root)[0], [])
        self.assertEqual(self._lock_lines(path, COMPLETE), [])

    def test_a_missing_e3_module_warns_and_never_blocks(self) -> None:
        with mock.patch.object(LOCK, "_e3_module", side_effect=ImportError("gone")):
            lines = self._lock_lines(self._write(COMPLETE), COMPLETE)
        self.assertEqual(len(lines), 1)
        self.assertIn("E3 preview unavailable", lines[0])


class BothReadersCallTheOneFunction(unittest.TestCase):
    """Replace the shared function with a sentinel; each reader must print the sentinel."""

    SENTINEL = "[FAIL] sentinel from the shared function"

    def test_the_validator_reads_the_shared_function(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "vault" / "files").mkdir(parents=True)
            (root / "vault" / "files" / "f0150000aaaa.md").write_text(
                _spec_text(COMPLETE), encoding="utf-8")
            with mock.patch.object(E3, "dev_spec_lock_findings",
                                   return_value=[self.SENTINEL]):
                findings, _, _ = E3.check_dev_spec_locked_required_fields_strict(root)
        self.assertEqual(findings, [self.SENTINEL])

    def test_the_lock_reads_the_shared_function(self) -> None:
        e3_for_lock = LOCK._e3_module()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "f0150000aaaa.md"
            path.write_text(_spec_text(COMPLETE), encoding="utf-8")
            with mock.patch.object(e3_for_lock, "dev_spec_lock_findings",
                                   return_value=[self.SENTINEL]), \
                    redirect_stderr(io.StringIO()):
                lines = LOCK.warn_what_e3_will_say(path, COMPLETE, Path(tmp))
        self.assertTrue(any(line.endswith(self.SENTINEL) for line in lines), lines)


if __name__ == "__main__":
    unittest.main()
