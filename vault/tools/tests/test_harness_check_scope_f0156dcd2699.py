"""f0156dcd2699 — the release harness's leak check reads each entry's scope from its closed
frontmatter, never from a 1,500-character window.

Check 6 of `.tropo/scripts/test-harness-check.py` ("no private/reference-only scope leaked into
vault/files") looked for `extraction_scope: <private scope>` in the first 1,500 characters of each
shipped entry. Found by argus-a202's non-author gate of `f0151743324e`; built by talos-t98. On
2026-09-28 the check could not fail on 46 of the 733 private-scope records in Argo's vault/files
(43 state the scope line past that window, three start it just inside and end it past), so had
one reached a box, the check would still have printed "clean". A single-quoted scope never
matched either. Now check 6 loads the box's own fenced reader by path
(`vault/tools/lib/governed_path.frontmatter_text`; the checker itself stays stdlib-only, as check
6b runs the box's own validator), reads each block to its closing fence, reads every key a YAML
reader would take as the scope, and reports what it cannot read as its own failure. And it is an
ALLOWLIST (argus-a202's ruling, evt 1760): every entry must state exactly `ship`, as the build's
own filter does; a recognised private scope is named LEAKED, anything else NOT-SHIP.

    cd vault/tools && python3 -m unittest tests.test_harness_check_scope_f0156dcd2699 -v

WHAT TURNS EACH TEST RED (tests/mutate_harness_check_scope_f0156dcd2699.py --all):
  TheScopeIsReadFromTheClosedBlock -> the 1,500-character window comes back; a single-quoted
      scope goes unread; only the first scope key is read; only the canonical key spelling is
      read; the whole text is searched, so a body mention reads as a scope.
  OnlyShipEntriesPass -> a scope-less entry reads clean; any other word reads clean (the
      denylist restored).
  AnUnreadableBlockIsNeverClean -> an unterminated block, one open at the reader's ceiling, a
      file that cannot be opened, a scope value that is not one word, or (the old rule) an
      entry that does not open with a bare fence reads as clean; the reader is loaded from the
      checker's own Studio instead of the box; a box without the reader passes; a reader
      without the named error is accepted.
  TheCheckWritesNothingIntoTheBox -> loading the box's reader writes its bytecode there.
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("harness_check_f0156dcd2699",
                                               ROOT / ".tropo" / "scripts" / "test-harness-check.py")
harness = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(harness)

CHECK = "no private/reference-only scope leaked into vault/files"
#: One frontmatter row: 330 of them put a scope line past character 24,000.
PAD = "note_{n:04d}: a frontmatter row that pushes the scope line far past any window\n"


def record(uid: str, scope_line: str, *, pad_rows: int = 0, body: str = "# body\n") -> str:
    rows = "".join(PAD.format(n=n) for n in range(pad_rows))
    return f"---\nuid: {uid}\ntype: note\n{rows}{scope_line}---\n\n{body}"


_CATEGORIES = ("LEAKED: ", "NOT-SHIP: ", "UNREADABLE, not clean: ")


def category(result: dict, label: str) -> str:
    """One named part of check 6's detail, or "": an entry must be named in the RIGHT part,
    not merely fail the check some other way."""
    detail = result["detail"]
    start = detail.find(label)
    if start < 0:
        return ""
    ends = [detail.find("; " + other, start) for other in _CATEGORIES if other != label]
    ends = [end for end in ends if end > start]
    return detail[start:min(ends)] if ends else detail[start:]


def leaked(result: dict) -> str:
    return category(result, "LEAKED: ")


def not_ship(result: dict) -> str:
    return category(result, "NOT-SHIP: ")


def unreadable(result: dict) -> str:
    return category(result, "UNREADABLE, not clean: ")


class _Box(unittest.TestCase):
    """A release-shaped root: the box's own fenced reader and tool frontmatter reader, and
    vault/files."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="harness-check-f0156dcd2699-")).resolve()
        self.addCleanup(shutil.rmtree, self.root, True)
        lib = self.root / "vault" / "tools" / "lib"
        lib.mkdir(parents=True)
        shutil.copy2(ROOT / "vault" / "tools" / "lib" / "governed_path.py", lib / "governed_path.py")
        shutil.copy2(ROOT / "vault" / "tools" / "lib" / "python_tool_frontmatter.py",
                     lib / "python_tool_frontmatter.py")
        self.files = self.root / "vault" / "files"
        self.files.mkdir(parents=True)

    def plant(self, name: str, text: str) -> Path:
        path = self.files / name
        path.write_text(text, encoding="utf-8")
        return path

    def plant_at(self, rel: str, text: str) -> Path:
        """A file anywhere in the box, not only vault/files."""
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def check6(self) -> dict:
        results, _stats = harness.run_checks(self.root)
        found = [r for r in results if r["check"] == CHECK]
        self.assertEqual(len(found), 1, "fixture premise: check 6 runs, once, by its name")
        return found[0]


class TheScopeIsReadFromTheClosedBlock(_Box):

    def test_a_clean_box_passes(self):
        self.plant("aa000001.md", record("aa000001", "extraction_scope: ship\n"))
        self.plant("aa000002.md", record("aa000002", "extraction_scope: ship\n", pad_rows=330))
        result = self.check6()
        self.assertTrue(result["ok"], result)
        self.assertIn("2 entries, each read to its closing fence", result["detail"])

    def test_a_private_scope_deep_in_the_frontmatter_fails_by_name(self):
        """The one the 1,500-character window could not fail on."""
        deep = self.plant("aa000003.md", record("aa000003", "extraction_scope: argo-private\n",
                                                pad_rows=330))
        text = deep.read_text(encoding="utf-8")
        self.assertGreater(text.index("extraction_scope:"), 24000,
                           "fixture premise: the scope line sits past character 24,000")
        result = self.check6()
        self.assertFalse(result["ok"], result)
        self.assertIn("aa000003.md", leaked(result))

    def test_a_private_scope_near_the_top_fails_too(self):
        self.plant("aa000004.md", record("aa000004", "extraction_scope: reference-only\n"))
        result = self.check6()
        self.assertFalse(result["ok"], result)
        self.assertIn("aa000004.md", leaked(result))

    def test_quoted_and_commented_scopes_are_read(self):
        self.plant("aa000005.md", record("aa000005", "extraction_scope: 'argo-private'\n"))
        self.plant("aa000006.md", record("aa000006", 'extraction_scope: "reference-only"  # held\n'))
        result = self.check6()
        self.assertFalse(result["ok"], result)
        for name in ("aa000005.md", "aa000006.md"):
            self.assertIn(name, leaked(result))

    def test_a_second_scope_line_that_is_private_fails(self):
        """A YAML reader keeps the last of two keys; the check reads every one."""
        self.plant("aa000011.md", record("aa000011",
                                         "extraction_scope: ship\nextraction_scope: argo-private\n"))
        result = self.check6()
        self.assertFalse(result["ok"], result)
        self.assertIn("aa000011.md", leaked(result))

    def test_a_reference_scope_is_a_leak(self):
        """`argo-reference` is the live spelling of reference-only; the build ships a
        vault/files record only when its scope is `ship` (sa.skeptic 224, finding 1)."""
        self.plant("aa000022.md", record("aa000022", "extraction_scope: argo-reference\n"))
        result = self.check6()
        self.assertFalse(result["ok"], result)
        self.assertIn("aa000022.md", leaked(result))

    def test_a_private_word_inside_an_unreadable_value_is_a_leak(self):
        self.plant("aa000023.md", record("aa000023", "extraction_scope: !!str argo-private\n"))
        result = self.check6()
        self.assertFalse(result["ok"], result)
        self.assertIn("aa000023.md", leaked(result))

    def test_a_scope_key_spelled_another_way_is_read(self):
        """YAML takes `extraction_scope : x` and `"extraction_scope": x` as the same key."""
        self.plant("aa000017.md", record("aa000017", "extraction_scope : argo-private\n"))
        self.plant("aa000018.md", record("aa000018", '"extraction_scope": argo-private\n'))
        result = self.check6()
        self.assertFalse(result["ok"], result)
        for name in ("aa000017.md", "aa000018.md"):
            self.assertIn(name, leaked(result))

    def test_a_body_mention_is_not_a_scope(self):
        """A record that DISCUSSES a private scope in its body is not private (a text scan
        counts d5fea934, d95d75e5 and ee485471, whose bodies quote one, among Argo's private
        records)."""
        self.plant("aa000007.md", record("aa000007", "extraction_scope: ship\n",
                                         body="extraction_scope: argo-private\nis what a private record says.\n"))
        result = self.check6()
        self.assertTrue(result["ok"], result)


class OnlyShipEntriesPass(_Box):
    """The allowlist, argus-a202's ruling (evt 1760): the build ships a vault/files entry
    only at scope `ship`, so every entry in a box must state exactly that."""

    def test_a_scope_less_entry_fails_as_not_ship(self):
        """The index backfills a scope-less vault/files record as argo-reference (2,113 in
        Argo on 2026-09-28), which never ships: in a box it is a leak of some kind."""
        self.plant("aa000025.md", record("aa000025", ""))
        result = self.check6()
        self.assertFalse(result["ok"], result)
        self.assertIn("aa000025.md", not_ship(result))
        self.assertIn("states no extraction_scope", not_ship(result))

    def test_another_scope_fails_as_not_ship(self):
        """Any word but ship, a spelling not yet invented included, fails by name."""
        self.plant("aa000026.md", record("aa000026", "extraction_scope: external\n"))
        self.plant("aa000027.md", record("aa000027", "extraction_scope: argo-internal-2\n"))
        result = self.check6()
        self.assertFalse(result["ok"], result)
        for name in ("aa000026.md", "aa000027.md"):
            self.assertIn(name, not_ship(result))

    def test_ship_then_another_scope_fails(self):
        """YAML keeps the last of two keys; every key must say ship."""
        self.plant("aa000028.md", record("aa000028",
                                         "extraction_scope: ship\nextraction_scope: external\n"))
        result = self.check6()
        self.assertFalse(result["ok"], result)
        self.assertIn("aa000028.md", not_ship(result))


class AnUnreadableBlockIsNeverClean(_Box):

    def test_an_unterminated_block_fails_as_unreadable(self):
        self.plant("aa000008.md", "---\nuid: aa000008\ntype: note\nextraction_scope: ship\n")
        result = self.check6()
        self.assertFalse(result["ok"], result)
        self.assertIn("aa000008.md", unreadable(result))

    def test_an_entry_without_frontmatter_fails_as_unreadable(self):
        """vault/files is the governed store: an entry with no block has no scope to read,
        which is not the same as a scope that is not private."""
        self.plant("aa000015.md", "# a governed record that lost its frontmatter\n")
        result = self.check6()
        self.assertFalse(result["ok"], result)
        self.assertIn("aa000015.md", unreadable(result))

    def test_a_byte_order_mark_before_the_fence_fails_as_unreadable(self):
        """The fenced reader finds no block behind a BOM; a private record wearing one must
        not read as scope-free."""
        path = self.files / "aa000016.md"
        path.write_bytes(b"\xef\xbb\xbf" + record("aa000016", "extraction_scope: argo-private\n").encode())
        result = self.check6()
        self.assertFalse(result["ok"], result)
        self.assertIn("aa000016.md", unreadable(result))

    def test_a_scope_value_that_is_not_one_word_fails_as_unreadable(self):
        """A YAML reader reads each of these as a scope; this check reads one word, so it must
        fail them rather than read "not private" (a private word inside one is a leak, above)."""
        self.plant("aa000019.md", record("aa000019", "extraction_scope: !!str ship\n"))
        self.plant("aa000020.md", record("aa000020", "extraction_scope:\n  argo-private\n"))
        self.plant("aa000021.md", record("aa000021", "extraction_scope: &scope ship\n"))
        result = self.check6()
        self.assertFalse(result["ok"], result)
        for name in ("aa000019.md", "aa000020.md", "aa000021.md"):
            self.assertIn(name, unreadable(result))

    def test_a_block_open_at_the_ceiling_fails_as_unreadable(self):
        rows = 1 + (1 << 20) // len(PAD.format(n=0))
        self.plant("aa000009.md", record("aa000009", "extraction_scope: ship\n", pad_rows=rows))
        self.assertGreater((self.files / "aa000009.md").stat().st_size, 1 << 20,
                           "fixture premise: the closing fence lies past the reader's ceiling")
        result = self.check6()
        self.assertFalse(result["ok"], result)
        self.assertIn("aa000009.md", unreadable(result))

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads a mode-000 file")
    def test_a_file_that_cannot_be_read_is_unreadable(self):
        """Asserted on the census check 6 reports from, not through run_checks: check 4 opens
        every file first and raises on this one (fail-closed, pre-existing; recorded on
        f0153fa0e38d)."""
        locked = self.plant("aa000012.md", record("aa000012", "extraction_scope: argo-private\n"))
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o644)
        census = harness.private_scope_census(self.files, harness._box_fenced_reader(self.root)[0])
        self.assertEqual([name for name, _why in census["unreadable"]], ["aa000012.md"])
        self.assertIn("cannot be read", census["unreadable"][0][1])

    def test_a_box_without_the_reader_cannot_pass(self):
        self.plant("aa000010.md", record("aa000010", "extraction_scope: ship\n"))
        (self.root / "vault" / "tools" / "lib" / "governed_path.py").unlink()
        result = self.check6()
        self.assertFalse(result["ok"], result)
        self.assertIn("is absent — cannot verify", result["detail"])

    def test_a_reader_without_the_named_error_cannot_pass(self):
        """A box whose reader predates the fence is not the reader check 6 names. The stub
        is the dangerous shape: a WINDOWED reader with no named error, which would read a
        deep private scope as clean if it were accepted (sa.skeptic 224, finding 4)."""
        self.plant("aa000013.md", record("aa000013", "extraction_scope: argo-private\n",
                                         pad_rows=330))
        lib = self.root / "vault" / "tools" / "lib" / "governed_path.py"
        lib.write_text(
            "def frontmatter_text(path):\n"
            "    head = path.read_text(encoding='utf-8')[:1500]\n"
            "    end = head.find('\\n---', 3)\n"
            "    return head[4:end] if head.startswith('---') and end > 0 else head[4:]\n"
            "class FrontmatterTooLong:\n    pass\n", encoding="utf-8")
        result = self.check6()
        self.assertFalse(result["ok"], result)
        self.assertIn("predates the fenced reader", result["detail"])

    def test_a_reader_that_fails_to_load_is_named(self):
        """The three reader states read differently: absent, failed to load (the exception
        class named), and predating the fence (sa.skeptic 224, finding 2)."""
        self.plant("aa000024.md", record("aa000024", "extraction_scope: ship\n"))
        lib = self.root / "vault" / "tools" / "lib" / "governed_path.py"
        lib.write_text("import a_module_no_box_ships\n", encoding="utf-8")
        result = self.check6()
        self.assertFalse(result["ok"], result)
        self.assertIn("failed to load (ModuleNotFoundError", result["detail"])

    def test_the_box_reader_loads_with_the_standard_library_alone(self):
        """Check 6 loads the box's governed_path.py into the checker, which is stdlib-only by
        design, so that module must load with NOTHING but the standard library: isolated
        mode, no site-packages, no Studio lib on the path. A `from lib import ...` added to
        it would pass every governed_path test and fail every release's check 6."""
        probe = ("import importlib.util, sys\n"
                 "spec = importlib.util.spec_from_file_location('gp', sys.argv[1])\n"
                 "module = importlib.util.module_from_spec(spec)\n"
                 "spec.loader.exec_module(module)\n"
                 "assert issubclass(module.FrontmatterTooLong, Exception)\n"
                 "print('loaded')\n")
        done = subprocess.run(
            [sys.executable, "-I", "-S", "-B", "-c", probe,
             str(ROOT / "vault" / "tools" / "lib" / "governed_path.py")],
            cwd=str(self.root), capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "loaded"), done.stderr)


class TheAllowlistComparisonIsExact(_Box):
    """argus-a203's gate, What to Do 9 (the tests-and-controls lens): startswith, substring,
    membership-in-a-string, casefold and last-key-only regressions each kept the 23 tests
    green. Each comparison is pinned here by the words that tell them apart."""

    def test_words_that_contain_ship_fail_as_not_ship(self):
        """`ship-private` and `shipyard` pass a startswith; `do-not-ship` a substring test;
        `Ship` a casefold; `hip` a membership test against the string "ship"."""
        words = {"aa000031.md": "ship-private", "aa000032.md": "shipyard",
                 "aa000033.md": "do-not-ship", "aa000034.md": "Ship", "aa000035.md": "hip"}
        for name, word in words.items():
            self.plant(name, record(name[:-3], f"extraction_scope: {word}\n"))
        result = self.check6()
        self.assertFalse(result["ok"], result)
        for name in words:
            self.assertIn(name, not_ship(result), f"{words[name]!r} must not read as ship")

    def test_a_private_key_before_ship_fails(self):
        """YAML keeps the LAST of two keys, and the check reads every one: a private scope
        first and `ship` last is private, not ship."""
        self.plant("aa000036.md", record("aa000036",
                                         "extraction_scope: argo-private\nextraction_scope: ship\n"))
        result = self.check6()
        self.assertFalse(result["ok"], result)
        self.assertIn("aa000036.md", leaked(result))

    def test_a_value_continued_on_the_next_line_is_unreadable(self):
        """YAML folds an indented next line into the value: `ship` over `  later` states
        `ship later`, and `ship` over `  argo-private` states `ship argo-private`. Neither
        is the one word `ship`, so neither is clean."""
        self.plant("aa000037.md", record("aa000037", "extraction_scope: ship\n  later\n"))
        self.plant("aa000038.md", record("aa000038", "extraction_scope: ship\n\n  argo-private\n"))
        result = self.check6()
        self.assertFalse(result["ok"], result)
        for name in ("aa000037.md", "aa000038.md"):
            self.assertIn(name, unreadable(result))

    def test_an_indented_comment_after_the_scope_does_not_continue_it(self):
        """The control's other half: a comment line folds into nothing, so `ship` stays
        `ship`. Without it, a continuation rule that reads every indented line would pass
        the test above while failing records a YAML reader reads as ship."""
        self.plant("aa000039.md", record("aa000039", "extraction_scope: ship\n  # held for v2\n"))
        result = self.check6()
        self.assertTrue(result["ok"], result)


class TheWholeBoxIsSwept(_Box):
    """argus-a203's gate, What to Do 6: v1.101.0 shipped two argo-private records from
    vault/tools/tests/fixtures/, which the vault/files allowlist never reads. Check 6 now also
    fails argo-private by path wherever a governed record sits in the box."""

    FIXTURE = "vault/tools/tests/fixtures/d445af8b_verify/aa0000a1.md"

    def test_a_private_fixture_under_vault_tools_fails_by_path(self):
        self.plant_at(self.FIXTURE, record("aa0000a1", "extraction_scope: argo-private\n"))
        result = self.check6()
        self.assertFalse(result["ok"], result)
        self.assertIn(self.FIXTURE, leaked(result))

    def test_a_private_record_fails_in_every_other_home(self):
        """The homes the tests-and-controls lens planted into on the v1.101.0 box, where the
        allowlist alone read clean, 12 of 12."""
        homes = ("vault/files/archive", "vault/skills", "vault/playbooks", "vault/capsules",
                 "vault/agents", "vault/session-agents", "vault/actions", "vault/templates",
                 ".tropo/playbooks", "docs", "agents/tropo")
        for n, home in enumerate(homes):
            self.plant_at(f"{home}/ab{n:06d}.md",
                          record(f"ab{n:06d}", "extraction_scope: argo-private\n", pad_rows=40))
        result = self.check6()
        self.assertFalse(result["ok"], result)
        # The detail names five per category, so all eleven are read off the sweep itself.
        sweep = harness.private_scope_sweep(self.root, harness._box_fenced_reader(self.root)[0])
        self.assertEqual(sorted(path for path, _scope in sweep["private"]),
                         sorted(f"{home}/ab{n:06d}.md" for n, home in enumerate(homes)))

    def test_ship_then_private_outside_vault_files_fails(self):
        self.plant_at("vault/skills/aa0000a2.md", record(
            "aa0000a2", "extraction_scope: ship\nextraction_scope: argo-private\n"))
        result = self.check6()
        self.assertFalse(result["ok"], result)
        self.assertIn("vault/skills/aa0000a2.md", leaked(result))

    def test_an_unterminated_private_record_fails(self):
        """A truncated record has no closed block; the sweep reads what it has rather than
        treating a private record that lost its fence as not a record."""
        self.plant_at("vault/templates/aa0000a3.md",
                      "---\nuid: aa0000a3\nextraction_scope: argo-private\n# no fence\n")
        result = self.check6()
        self.assertFalse(result["ok"], result)
        self.assertIn("vault/templates/aa0000a3.md", leaked(result))

    def test_a_scope_value_it_cannot_read_fails_outside_vault_files_too(self):
        """Each of these states argo-private to a YAML reader, in a shape this check does not
        parse: a value on the next line, `ship` continued by one, an alias, a folded scalar.
        The build refuses all four; the second instrument must not read them clean
        (sa.skeptic 225, C1 C2 C3 C10)."""
        shapes = {"aa0000c1": "extraction_scope:\n  argo-private\n",
                  "aa0000c2": "extraction_scope: ship\n  argo-private\n",
                  "aa0000c3": "_a: &a argo-private\nextraction_scope: *a\n",
                  "aa0000c4": "extraction_scope: >\n  argo-private\n"}
        for uid, lines in shapes.items():
            self.plant_at(f"vault/templates/{uid}.md", record(uid, lines))
        result = self.check6()
        self.assertFalse(result["ok"], result)
        failed = leaked(result) + unreadable(result)
        for uid in shapes:
            self.assertIn(f"vault/templates/{uid}.md", failed)

    def test_a_suffix_the_allowlist_does_not_glob_is_swept(self):
        """vault/files/*.md is case-sensitive; an entry named .MD was never examined."""
        self.plant("aa0000a4.MD", record("aa0000a4", "extraction_scope: argo-private\n"))
        result = self.check6()
        self.assertFalse(result["ok"], result)
        self.assertIn("vault/files/aa0000a4.MD", leaked(result))

    def test_reference_use_and_prose_outside_vault_files_pass(self):
        """Outside vault/files a record may ship at any scope but argo-private (argus-a203:
        argo-reference there marks reference use), and a file with no frontmatter is not a
        record, whatever its prose quotes."""
        self.plant("aa0000a5.md", record("aa0000a5", "extraction_scope: ship\n"))
        self.plant_at("vault/templates/aa0000a6.md",
                      record("aa0000a6", "extraction_scope: argo-reference\n"))
        self.plant_at("vault/tools/tests/fixtures/README.md",
                      "# fixtures\n\nextraction_scope: argo-private\nis what a private record says.\n")
        result = self.check6()
        self.assertTrue(result["ok"], result)
        self.assertIn("1 governed records elsewhere in the box, none argo-private",
                      result["detail"])


class RoundTwoShapes(_Box):
    """argus-a203's round 2 on f0156dcd2699: the shapes the sweep read as "not a record" or as
    clean, each of which the build's own reader now refuses too."""

    def test_a_tools_docstring_frontmatter_is_swept(self):
        """R2-2: vault/tools/*.py keep their frontmatter in the module docstring;
        tropo-build-candidate-box.py's said argo-private and shipped in v1.101.0."""
        self.plant_at("vault/tools/tropo-fixture-tool.py",
                      '#!/usr/bin/env python3\n"""\n---\nuid: aa0000d1\ntype: tool\n'
                      'extraction_scope: argo-private\n---\n\nA fixture tool.\n"""\n')
        self.plant_at("vault/tools/tropo-shipped-tool.py",
                      '"""\n---\nuid: aa0000d2\ntype: tool\nextraction_scope: ship\n---\n"""\n')
        self.plant_at("vault/tools/lib/plain.py",
                      '"""No frontmatter."""\nS = "extraction_scope: argo-private"\n')
        result = self.check6()
        self.assertFalse(result["ok"], result)
        self.assertIn("vault/tools/tropo-fixture-tool.py", leaked(result))
        self.assertNotIn("tropo-shipped-tool.py", result["detail"])
        self.assertNotIn("plain.py", result["detail"])

    #: Every fence shape the one reader (lib/python_tool_frontmatter) reads, each a private
    #: tool: lens A of the round-2 re-gate found a parser that needed the quotes alone on
    #: line 1 read 105 of the box's 114 tool frontmatters.
    TOOL_SHAPES = {
        "vault/tools/tropo-one-line.py": '#!/usr/bin/env python3\n"""---\nuid: aa0000e1\ntype: tool\n'
                                         'extraction_scope: argo-private\n---\n"""\n',
        "vault/tools/tropo-coding-line.py": '#!/usr/bin/env python3\n\n# -*- coding: utf-8 -*-\n"""\n---\n'
                                            'uid: aa0000e2\ntype: tool\nextraction_scope: argo-private\n---\n"""\n',
        "vault/tools/tropo-u-prefix.py": 'u"""\n---\nuid: aa0000e3\ntype: tool\nextraction_scope: argo-private\n'
                                         '---\n"""\n',
        "vault/tools/tropo-single-quotes.py": "'''\n---\nuid: aa0000e4\ntype: tool\n"
                                              "extraction_scope: argo-private\n---\n'''\n",
        "vault/tools/tropo-bom.py": chr(0xFEFF) + '"""\n---\nuid: aa0000e5\ntype: tool\n'
                                    'extraction_scope: argo-private\n---\n"""\n',
    }

    def test_every_tool_docstring_shape_is_swept_through_the_boxs_reader(self):
        for rel, text in self.TOOL_SHAPES.items():
            self.plant_at(rel, text)
        self.plant_at("vault/tools/tropo-unclosed.py",
                      '"""\n---\nuid: aa0000e6\ntype: tool\nextraction_scope: ship\n\nNo closing fence.\n"""\n')
        result = self.check6()
        self.assertFalse(result["ok"], result)
        for rel in self.TOOL_SHAPES:
            self.assertIn(rel, leaked(result), rel)
        self.assertIn("vault/tools/tropo-unclosed.py", unreadable(result))
        self.assertIn("never closes", unreadable(result))

    def test_a_box_without_its_tool_reader_cannot_be_verified(self):
        self.plant_at("vault/tools/tropo-shipped-tool.py",
                      '"""\n---\nuid: aa0000e7\ntype: tool\nextraction_scope: ship\n---\n"""\n')
        (self.root / "vault" / "tools" / "lib" / "python_tool_frontmatter.py").unlink()
        result = self.check6()
        self.assertFalse(result["ok"], result)
        self.assertIn("tool frontmatter reader (vault/tools/lib/python_tool_frontmatter.py) is absent",
                      result["detail"])
        self.assertIn("cannot verify", result["detail"])

    def test_a_loose_fence_outside_vault_files_is_a_record(self):
        """R2-4: a byte-order mark before the opening fence, blanks after either fence."""
        self.plant_at("vault/templates/aa0000d3.md",
                      chr(0xFEFF) + record("aa0000d3", "extraction_scope: argo-private\n"))
        self.plant_at("vault/templates/aa0000d4.md",
                      record("aa0000d4", "extraction_scope: argo-private\n").replace("---\n", "--- \n", 1))
        result = self.check6()
        self.assertFalse(result["ok"], result)
        for name in ("vault/templates/aa0000d3.md", "vault/templates/aa0000d4.md"):
            self.assertIn(name, leaked(result))

    def test_a_merge_key_is_never_clean(self):
        """R2-6: `<<: *a` can carry the scope from another mapping, which this check does not
        follow, so a block with one is unreadable, in vault/files and outside it."""
        lines = "_base: &b\n  extraction_scope: argo-private\n<<: *b\n"
        self.plant("aa0000d5.md", record("aa0000d5", "extraction_scope: ship\n" + lines))
        self.plant_at("vault/templates/aa0000d6.md", record("aa0000d6", lines))
        result = self.check6()
        self.assertFalse(result["ok"], result)
        self.assertIn("aa0000d5.md", unreadable(result))
        self.assertIn("vault/templates/aa0000d6.md", unreadable(result))

    def test_each_hand_mutation_the_lens_found_is_pinned(self):
        """R2-8, the sweep's half: a scope in a non-scalar value, a .markdown record and a
        block still open at the reader's ceiling, each outside vault/files."""
        rows = 1 + (1 << 20) // len(PAD.format(n=0))
        self.plant_at("vault/templates/aa0000d7.md", record("aa0000d7", "extraction_scope: [argo-private]\n"))
        self.plant_at("vault/templates/aa0000d8.markdown", record("aa0000d8", "extraction_scope: argo-private\n"))
        self.plant_at("vault/templates/aa0000d9.md", record("aa0000d9", "extraction_scope: ship\n", pad_rows=rows))
        result = self.check6()
        self.assertFalse(result["ok"], result)
        self.assertIn("vault/templates/aa0000d7.md", leaked(result))
        self.assertIn("vault/templates/aa0000d8.markdown", leaked(result))
        self.assertIn("vault/templates/aa0000d9.md", unreadable(result))

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads a mode-000 file")
    def test_an_unopenable_file_outside_vault_files_is_unreadable(self):
        """R2-8: the sweep never skips a file it cannot open. Asserted on the sweep itself,
        since another check may open every file first."""
        locked = self.plant_at("vault/templates/aa0000da.md",
                               record("aa0000da", "extraction_scope: argo-private\n"))
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o644)
        sweep = harness.private_scope_sweep(self.root, harness._box_fenced_reader(self.root)[0])
        self.assertEqual([path for path, _why in sweep["unreadable"]], ["vault/templates/aa0000da.md"])

    def test_a_genesis_shaped_record_with_an_unreadable_scope_is_unreadable(self):
        """R2-8: the exemption is for a record that states NO scope; one whose scope this check
        cannot read is unreadable first."""
        self.plant("aa0000db.md", record("aa0000db", "created_by: genesis-bootstrap\ntype: project\n"
                                                     "slug: 01-studio-inbox\nextraction_scope:\n  later\n"))
        result = self.check6()
        self.assertFalse(result["ok"], result)
        self.assertIn("aa0000db.md", unreadable(result))


class TheGenesisPairOfABootedStudioPasses(_Box):
    """argus-a203's gate, What to Do 6: genesis writes two records into a booted Studio's
    vault/files with no scope, by design, and a downloader can always run L1. They are made
    here by the real producer, `_mint_genesis_pair`, so a change to what genesis writes
    reaches this test instead of a copy of it."""

    def mint_genesis(self):
        spec = importlib.util.spec_from_file_location(
            "rebuild_index_f0156dcd2699", ROOT / "vault" / "tools" / "tropo-rebuild-index.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        sys.path.insert(0, str(ROOT / "vault" / "tools"))
        self.addCleanup(sys.path.remove, str(ROOT / "vault" / "tools"))
        spec.loader.exec_module(module)
        made = module._mint_genesis_pair(self.root)
        self.assertEqual(len(made), 2, "fixture premise: genesis mints its pair")
        return sorted(p.name for p in self.files.glob("*.md"))

    def test_the_genesis_pair_passes_and_is_named(self):
        self.plant("aa0000b1.md", record("aa0000b1", "extraction_scope: ship\n"))
        self.mint_genesis()
        result = self.check6()
        self.assertTrue(result["ok"], result)
        self.assertIn("2 genesis record(s) of a booted Studio", result["detail"])

    def test_a_scope_less_record_that_is_not_genesis_still_fails(self):
        """The exemption is the pair's whole shape, not the author stamp alone and not every
        field but one: each near-miss below lacks exactly one field of a genesis shape
        (sa.skeptic 225, R3)."""
        self.mint_genesis()
        near = {"aa0000b2": "created_by: genesis-bootstrap\n",
                "aa0000b3": "created_by: genesis-bootstrap\ntype: project\n",
                "aa0000b4": "created_by: genesis-bootstrap\ntype: entity\n",
                "aa0000b5": "type: project\nslug: 01-studio-inbox\n"}
        for uid, lines in near.items():
            self.plant(f"{uid}.md", record(uid, lines))
        result = self.check6()
        self.assertFalse(result["ok"], result)
        # Read off the census: the detail names five per category, and the genesis pair
        # joins NOT-SHIP whenever its exemption is broken.
        census = harness.private_scope_census(self.files, harness._box_fenced_reader(self.root)[0])
        named = {name for name, _what in census["not_ship"]}
        for uid in near:
            self.assertIn(f"{uid}.md", named)

    def test_a_genesis_shaped_record_that_states_a_scope_is_read_as_one(self):
        """Only a record that states no scope is exempt; a stated scope is read as usual."""
        names = self.mint_genesis()
        entity = self.files / names[0]
        entity.write_text(entity.read_text(encoding="utf-8").replace(
            "schema_version: 2\n", "schema_version: 2\nextraction_scope: argo-private\n", 1),
            encoding="utf-8")
        result = self.check6()
        self.assertFalse(result["ok"], result)
        self.assertIn(names[0], leaked(result))


class TheCheckWritesNothingIntoTheBox(_Box):

    def test_loading_the_reader_leaves_no_bytecode(self):
        """An observer must not change what it judges. The box's reader is loaded with
        bytecode writing off, even in an interpreter that writes it next to the source. Two
        things hide that interpreter and the test undoes both: -B (the harness and most
        runners pass it), and a `sys.pycache_prefix` (macOS's system Python 3.9 sends every
        cache to a per-user caches folder outside the box, where a python.org or Homebrew
        build writes `__pycache__` into the box)."""
        self.plant("aa000014.md", record("aa000014", "extraction_scope: ship\n"))
        for name, value in (("dont_write_bytecode", False), ("pycache_prefix", None)):
            self.addCleanup(setattr, sys, name, getattr(sys, name))
            setattr(sys, name, value)
        before = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*"))
        self.assertTrue(self.check6()["ok"])
        after = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*"))
        self.assertEqual(after, before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
