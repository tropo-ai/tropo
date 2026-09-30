"""f0156dcd2699 — the build refuses a private record wherever it would pack it, and its Step 10
strip refuses a frontmatter block that states extraction_scope twice.

argus-a203's gate of the check-6 rebuild (What to Do 5 and 8). The published v1.101.0 box
carried two argo-private records, `vault/tools/tests/fixtures/d445af8b_verify/7b921d17.md` and
`a0521adf.md`: the build copies vault/tools wholesale, the index enumerates it one level deep,
so a nested record's own scope never withheld it, and the harness read vault/files only. Every
file a box receives passes `copy_file`, so each packed governed record's scope is read AT
SOURCE there, and Step 10 refuses `argo-private` by name before it rewrites anything. Its reader
is YAML's, independent of the harness's line reader. And the strip, which erases
`extraction_scope: argo-reference` lines, now refuses a block with two scope keys: the index
ships the first, YAML reads the last, and erasing the second would hand the harness `ship`.

    cd vault/tools && python3 -m unittest tests.test_build_scope_refusal_f0156dcd2699 -v

WHAT TURNS EACH TEST RED (tests/mutate_harness_check_scope_f0156dcd2699.py --all):
  ThePackedScopeIsReadAtSource -> copy_file stops noting scopes; Step 10 stops calling the
      refusal; only the first scope key is read; an unterminated block reads as no record; a
      removed copy is still counted; the unarmed build stays silent.
  TheStripRefusesTwoScopeKeys -> the two-key refusal is removed, so the strip erases the second
      key again.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

builder = ship_verdict = None


def setUpModule():
    """The builder loads here, not at import: a release box collects every shipped test module
    in-box (Step 10b), and collecting this one must not run the build's own module code."""
    global builder, ship_verdict
    spec = importlib.util.spec_from_file_location("build_scope_refusal_f0156dcd2699",
                                                  TOOLS / "tropo-build-release.py")
    builder = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = builder
    spec.loader.exec_module(builder)
    ship_verdict = sys.modules["lib.ship_verdict"]

FIXTURE = "vault/tools/tests/fixtures/d445af8b_verify/pp000001.md"


def record(uid: str, scope_lines: str, *, body: str = "# body\n") -> str:
    return f"---\nuid: {uid}\ntype: note\n{scope_lines}---\n\n{body}"


class _Build(unittest.TestCase):
    """A source tree, a box, and the real verdict gate armed over them: vault/tools and
    vault/templates ship wholesale, as the build's folder rules ship them."""

    def setUp(self):
        for name in ("SHIP_RESOLVER", "SHIP_CENSUS", "PACKED_SCOPES", "DRY_RUN",
                     "PACKED_PRIVATE_ALLOWED", "PACKED_PRIVATE_ALLOWANCE"):
            self.addCleanup(setattr, builder, name, getattr(builder, name))
        builder.DRY_RUN = False
        builder.PACKED_PRIVATE_ALLOWED, builder.PACKED_PRIVATE_ALLOWANCE = frozenset(), ""
        work = Path(tempfile.mkdtemp(prefix="build-scope-f0156dcd2699-")).resolve()
        self.addCleanup(shutil.rmtree, work, True)
        self.source, self.box = work / "source", work / "box"
        self.source.mkdir()
        self.box.mkdir()

    def arm(self):
        resolver = ship_verdict.ShipVerdictResolver.from_sources(manifest_rows=[
            ("vault/tools/", ship_verdict.SHIP_AS_IS, None),
            ("vault/templates/", ship_verdict.SHIP_AS_IS, None),
            ("vault/files/", ship_verdict.SHIP_AS_IS, None),
            (".tropo/", ship_verdict.SHIP_AS_IS, None),
        ])
        with contextlib.redirect_stdout(io.StringIO()):
            builder.init_ship_verdicts(self.source, resolver=resolver)

    def pack(self, rel: str, text: str) -> Path:
        """Write `rel` in the source tree and copy it into the box through copy_file."""
        src = self.source / rel
        src.parent.mkdir(parents=True, exist_ok=True)
        src.write_text(text, encoding="utf-8")
        dst = self.box / rel
        builder.copy_file(str(src), str(dst), source_tree=str(self.source))
        self.assertTrue(dst.is_file(), f"fixture premise: the gate ships {rel}")
        return dst

    def refuse(self):
        """(exit code or None, what the step printed)."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            try:
                builder.refuse_private_records_packed(str(self.box))
            except SystemExit as stop:
                return stop.code, out.getvalue()
        return None, out.getvalue()


class ThePackedScopeIsReadAtSource(_Build):

    def test_a_private_fixture_under_vault_tools_refuses_the_build_by_name(self):
        """The v1.101.0 leak's own shape: a nested fixture, shipped by a folder rule."""
        self.arm()
        self.pack(FIXTURE, record("pp000001", "extraction_scope: argo-private\n"))
        code, out = self.refuse()
        self.assertEqual(code, 1, out)
        self.assertIn(f"{FIXTURE} (source {FIXTURE}: extraction_scope argo-private)", out)

    def test_step_10_runs_the_refusal_before_it_rewrites_anything(self):
        """The release build and the candidate box both reach it through Step 10, so a
        packed private record stops the build there. A dry run keeps Step 10 off the mint
        registry, so without the refusal the step would complete."""
        self.arm()
        builder.DRY_RUN = True
        self.pack(FIXTURE, record("pp000001", "extraction_scope: argo-private\n"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as stop:
            builder.step_10_sanitize_argo_identity(str(self.box))
        self.assertEqual(stop.exception.code, 1)
        self.assertIn("Step 10.0", out.getvalue())
        self.assertNotIn("Step 10 — Sanitize", out.getvalue())

    def test_ship_records_and_prose_pass(self):
        self.arm()
        self.pack("vault/files/pp000002.md", record("pp000002", "extraction_scope: ship\n"))
        self.pack("vault/tools/tests/fixtures/README.md",
                  "# fixtures\n\nextraction_scope: argo-private\nis what a private record says.\n")
        code, out = self.refuse()
        self.assertIsNone(code, out)
        self.assertIn("no argo-private record packed (1 governed record(s) read at source", out)

    def test_ship_then_private_refuses(self):
        """YAML keeps the last of two keys; the index keeps the first and selects it."""
        self.arm()
        self.pack("vault/files/pp000003.md", record(
            "pp000003", "extraction_scope: ship\nextraction_scope: argo-private\n"))
        code, out = self.refuse()
        self.assertEqual(code, 1, out)
        self.assertIn("vault/files/pp000003.md", out)

    def test_private_then_ship_refuses(self):
        """Every key is read, not YAML's last alone: a reader rewritten to `yaml.safe_load`
        would keep only `ship` here and pack the record (sa.skeptic 225, R7)."""
        self.arm()
        self.pack(FIXTURE, record("pp000012",
                                  "extraction_scope: argo-private\nextraction_scope: ship\n"))
        code, out = self.refuse()
        self.assertEqual(code, 1, out)
        self.assertIn(FIXTURE, out)

    def test_a_dry_run_judges_what_it_would_pack(self):
        """A dry run copies nothing, so every copy it records is absent from the box; it must
        still judge them, or `--dry-run` reports a clean box it never read (sa.skeptic 225, R1)."""
        self.arm()
        builder.DRY_RUN = True
        src = self.source / FIXTURE
        src.parent.mkdir(parents=True)
        src.write_text(record("pp000013", "extraction_scope: argo-private\n"), encoding="utf-8")
        builder.copy_file(str(src), str(self.box / FIXTURE), dry_run=True,
                          source_tree=str(self.source))
        self.assertFalse((self.box / FIXTURE).exists(), "fixture premise: a dry run copies nothing")
        code, out = self.refuse()
        self.assertEqual(code, 1, out)
        self.assertIn(FIXTURE, out)

    def test_a_copy_recorded_outside_this_box_refuses(self):
        """A recorded copy this step cannot judge is refused by name, never dropped and never
        only warned (argus-a203's round 2, R2-7)."""
        self.arm()
        elsewhere = self.box.parent / "elsewhere"
        src = self.source / FIXTURE
        src.parent.mkdir(parents=True)
        src.write_text(record("pp000014", "extraction_scope: ship\n"), encoding="utf-8")
        builder.copy_file(str(src), str(elsewhere / FIXTURE), source_tree=str(self.source))
        code, out = self.refuse()
        self.assertEqual(code, 1, out)
        self.assertIn("recorded outside", out)

    def test_the_box_reached_through_a_symlink_is_the_same_box(self):
        """/tmp and /private/tmp are one directory on macOS: a copy into the box, judged from a
        path that reaches the box through a link, is inside it, and is judged (R2-7)."""
        self.arm()
        self.pack(FIXTURE, record("pp000015", "extraction_scope: argo-private\n"))
        alias = self.box.parent / "box-alias"
        alias.symlink_to(self.box, target_is_directory=True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as stop:
            builder.refuse_private_records_packed(str(alias))
        self.assertIn(FIXTURE, out.getvalue())
        self.assertNotIn("recorded outside", out.getvalue())
        self.assertEqual(stop.exception.code, 1)

    def test_the_refusal_carries_the_release_folders_stop_shape(self):
        """R2-3: check, file and cure, so tropo-release-folder.py writes release-stop.json."""
        self.arm()
        self.pack(FIXTURE, record("pp000016", "extraction_scope: argo-private\n"))
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), \
                self.assertRaises(SystemExit) as stop:
            builder.refuse_private_records_packed(str(self.box))
        self.assertEqual((getattr(stop.exception, "check", None), getattr(stop.exception, "file", None)),
                         ("no-private-record-packed", FIXTURE), "a bare exit carries no stop shape")
        self.assertTrue(getattr(stop.exception, "cure", None))

    def test_the_named_allowance_passes_its_paths_loud_and_nothing_else(self):
        """R2-1: a path the release folder names passes, printed every run; any other private
        record still refuses; a named path this build did not pack is said too."""
        self.arm()
        allowed = "vault/tools/tests/fixtures/d445af8b_verify/7b921d17.md"
        self.pack(allowed, record("7b921d17", "extraction_scope: argo-private\n"))
        builder.PACKED_PRIVATE_ALLOWED = frozenset({allowed, "vault/tools/tests/fixtures/gone.md"})
        builder.PACKED_PRIVATE_ALLOWANCE = "a fixture allowance"
        code, out = self.refuse()
        self.assertIsNone(code, out)
        self.assertIn(f"ALLOWED BY NAME, argo-private and packed: {allowed} — a fixture allowance", out)
        self.assertIn("lists vault/tools/tests/fixtures/gone.md, and this build did not pack it", out)
        self.pack(FIXTURE, record("pp000017", "extraction_scope: argo-private\n"))
        code, out = self.refuse()
        self.assertEqual(code, 1, out)
        self.assertIn(FIXTURE, out)

    def test_a_tools_docstring_frontmatter_is_read(self):
        """R2-2: vault/tools/*.py keep their frontmatter in the module docstring, and
        tropo-build-candidate-box.py's said argo-private and shipped in v1.101.0."""
        self.arm()
        tool = "vault/tools/tropo-fixture-tool.py"
        self.pack(tool, '#!/usr/bin/env python3\n"""\n---\nuid: pp000018\ntype: tool\n'
                        'extraction_scope: argo-private\n---\n\nA fixture tool.\n"""\nX = 1\n')
        self.pack("vault/tools/tropo-shipped-tool.py",
                  '"""\n---\nuid: pp000019\ntype: tool\nextraction_scope: ship\n---\n"""\n')
        self.pack("vault/tools/lib/plain.py", '"""A module with no frontmatter."""\n'
                                              'S = "extraction_scope: argo-private"\n')
        code, out = self.refuse()
        self.assertEqual(code, 1, out)
        self.assertIn(tool, out)
        self.assertNotIn("tropo-shipped-tool.py", out.split("REFUSED")[-1])
        self.assertNotIn("plain.py", out)

    #: Every fence shape the one reader (lib/python_tool_frontmatter) reads, each a private
    #: tool: lens A of the round-2 re-gate (sa.skeptic 229).
    TOOL_SHAPES = {
        "vault/tools/tropo-one-line.py": '#!/usr/bin/env python3\n"""---\nuid: pp000031\ntype: tool\n'
                                         'extraction_scope: argo-private\n---\n"""\n',
        "vault/tools/tropo-coding-line.py": '#!/usr/bin/env python3\n\n# -*- coding: utf-8 -*-\n"""\n---\n'
                                            'uid: pp000032\ntype: tool\nextraction_scope: argo-private\n---\n"""\n',
        "vault/tools/tropo-u-prefix.py": 'u"""\n---\nuid: pp000033\ntype: tool\nextraction_scope: argo-private\n'
                                         '---\n"""\n',
        "vault/tools/tropo-single-quotes.py": "'''\n---\nuid: pp000034\ntype: tool\n"
                                              "extraction_scope: argo-private\n---\n'''\n",
        "vault/tools/tropo-bom.py": chr(0xFEFF) + '"""\n---\nuid: pp000035\ntype: tool\n'
                                    'extraction_scope: argo-private\n---\n"""\n',
    }

    def test_every_tool_docstring_shape_is_read_through_the_one_reader(self):
        self.arm()
        for rel, text in self.TOOL_SHAPES.items():
            self.pack(rel, text)
        self.pack("vault/tools/tropo-unclosed.py",
                  '"""\n---\nuid: pp000036\ntype: tool\nextraction_scope: ship\n\nNo closing fence.\n"""\n')
        code, out = self.refuse()
        self.assertEqual(code, 1, out)
        for rel in self.TOOL_SHAPES:
            # Read as argo-private, not merely refused as unreadable: a parser that missed the
            # shape would still be caught by the unclosed-fence guard, and would hide which.
            self.assertRegex(out, re.escape(rel) + r" \(source [^\n]*: extraction_scope argo-private\)", rel)
        self.assertIn("vault/tools/tropo-unclosed.py", out)
        self.assertIn("never closes", out)

    def test_an_allowance_is_its_exact_paths_not_their_names(self):
        """Lens B of the round-2 re-gate: a private record whose NAME matches an allowed path,
        packed anywhere else, refuses like any other."""
        self.arm()
        builder.PACKED_PRIVATE_ALLOWED = frozenset({"vault/tools/tests/fixtures/d445af8b_verify/7b921d17.md"})
        builder.PACKED_PRIVATE_ALLOWANCE = "a fixture allowance"
        self.pack("vault/templates/7b921d17.md", record("7b921d17", "extraction_scope: argo-private\n"))
        code, out = self.refuse()
        self.assertEqual(code, 1, out)
        self.assertIn("vault/templates/7b921d17.md", out)
        self.assertNotIn("ALLOWED BY NAME, argo-private and packed: vault/templates", out)

    def test_a_loose_fence_does_not_hide_a_record(self):
        """R2-4: a byte-order mark before the opening fence, or blanks after a fence."""
        self.arm()
        shapes = {"vault/templates/pp000020.md": chr(0xFEFF) + record("pp000020", "extraction_scope: argo-private\n"),
                  "vault/templates/pp000021.md": record("pp000021", "extraction_scope: argo-private\n").replace(
                      "---\n", "--- \n", 1)}
        for rel, text in shapes.items():
            self.pack(rel, text)
        code, out = self.refuse()
        self.assertEqual(code, 1, out)
        for rel in shapes:
            self.assertIn(rel, out)

    def test_a_symlink_is_judged_by_what_it_points_at(self):
        """R2-5: a source named anything, linking to a private record, packs that record."""
        self.arm()
        target = self.source / "vault" / "templates" / "private-target.md"
        target.parent.mkdir(parents=True)
        target.write_text(record("pp000022", "extraction_scope: argo-private\n"), encoding="utf-8")
        link = self.source / "vault" / "tools" / "tests" / "fixtures" / "innocent.txt"
        link.parent.mkdir(parents=True)
        link.symlink_to(target)
        dst = self.box / "vault" / "tools" / "tests" / "fixtures" / "innocent.txt"
        builder.copy_file(str(link), str(dst), source_tree=str(self.source))
        self.assertTrue(dst.is_file(), "fixture premise: the gate ships the link's bytes")
        code, out = self.refuse()
        self.assertEqual(code, 1, out)
        self.assertIn("vault/tools/tests/fixtures/innocent.txt", out)

    def test_a_merge_key_carrying_the_scope_is_followed(self):
        """R2-6: `<<: *a`, where the anchored mapping states the scope."""
        self.arm()
        self.pack(FIXTURE, record("pp000023", "_base: &b\n  extraction_scope: argo-private\n<<: *b\n"))
        code, out = self.refuse()
        self.assertEqual(code, 1, out)
        self.assertIn(FIXTURE, out)

    def test_each_hand_mutation_the_lens_found_is_pinned(self):
        """R2-8, the builder's half: a scope in a non-scalar value, a .markdown record, a
        record under a dot-directory, a block that is not YAML (the line-reader fallback),
        and a copy the build GENERATED (verdict-exempt) each refuse by name."""
        self.arm()
        cases = {"vault/templates/pp000024.md": record("pp000024", "extraction_scope: [argo-private]\n"),
                 "vault/templates/pp000025.markdown": record("pp000025", "extraction_scope: argo-private\n"),
                 ".tropo/playbooks/pp000026.md": record("pp000026", "extraction_scope: argo-private\n"),
                 "vault/templates/pp000027.md": record("pp000027", "note: {unclosed\n"
                                                                   "extraction_scope: argo-private\n")}
        for rel, text in cases.items():
            self.pack(rel, text)
        generated = self.source / "vault" / "templates" / "pp000028.md"
        generated.write_text(record("pp000028", "extraction_scope: argo-private\n"), encoding="utf-8")
        builder.copy_file(str(generated), str(self.box / "vault/templates/pp000028.md"),
                          verdict_exempt="a fixture's generated copy", source_tree=str(self.source))
        code, out = self.refuse()
        self.assertEqual(code, 1, out)
        for rel in [*cases, "vault/templates/pp000028.md"]:
            self.assertIn(rel, out)

    def test_every_key_spelling_yaml_reads_is_read(self):
        """The exotic spellings the harness's line reader misses after a `ship` line (the
        real-box lens's note): an escaped key, an explicit key, a tagged key. YAML reads each
        as extraction_scope, and so does the build."""
        self.arm()
        spellings = {"pp000004": '"extraction\\x5fscope": argo-private\n',
                     "pp000005": "? extraction_scope\n: argo-private\n",
                     "pp000006": "!!str extraction_scope: argo-private\n"}
        for uid, line in spellings.items():
            self.pack(f"vault/templates/{uid}.md", record(uid, "extraction_scope: ship\n" + line))
        code, out = self.refuse()
        self.assertEqual(code, 1, out)
        for uid in spellings:
            self.assertIn(f"vault/templates/{uid}.md", out)

    def test_an_unterminated_private_record_refuses(self):
        self.arm()
        self.pack(FIXTURE, "---\nuid: pp000007\nextraction_scope: argo-private\n# fence lost\n")
        code, out = self.refuse()
        self.assertEqual(code, 1, out)
        self.assertIn(FIXTURE, out)

    def test_a_block_open_at_the_reader_ceiling_refuses_as_unreadable(self):
        self.arm()
        rows = "".join(f"note_{n:05d}: a row that keeps the block open\n"
                       for n in range(1 + (1 << 20) // 40))
        self.pack(FIXTURE, f"---\nuid: pp000008\n{rows}extraction_scope: ship\n---\n")
        code, out = self.refuse()
        self.assertEqual(code, 1, out)
        self.assertIn("frontmatter still open at the reader's ceiling", out)

    def test_reference_use_outside_vault_files_warns_by_name_and_ships(self):
        """argus-a203's ruling: argo-reference outside vault/files marks reference use."""
        self.arm()
        self.pack("vault/templates/pp000009.md",
                  record("pp000009", "extraction_scope: argo-reference\n"))
        code, out = self.refuse()
        self.assertIsNone(code, out)
        self.assertIn("⚠ argo-reference outside vault/files, shipping as reference use: "
                      "vault/templates/pp000009.md", out)

    def test_a_record_removed_before_step_10_does_not_ship_and_is_not_counted(self):
        self.arm()
        self.pack(FIXTURE, record("pp000001", "extraction_scope: argo-private\n")).unlink()
        code, out = self.refuse()
        self.assertIsNone(code, out)
        self.assertIn("(0 governed record(s) read at source", out)

    def test_an_unarmed_build_says_the_refusal_did_not_run(self):
        """A gate that cannot run says so: without the verdict gate nothing was recorded."""
        builder.PACKED_SCOPES = None
        code, out = self.refuse()
        self.assertIsNone(code, out)
        self.assertIn("NOT RUN", out)


class TheReleaseFolderSide(unittest.TestCase):
    """tropo-release-folder.py's half of round 2: the one named allowance (R2-1) and a
    builder stop recorded in release-stop.json (R2-3)."""

    def setUp(self):
        spec = importlib.util.spec_from_file_location("release_folder_f0156dcd2699",
                                                      TOOLS / "tropo-release-folder.py")
        self.rf = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = self.rf
        spec.loader.exec_module(self.rf)
        self.work = Path(tempfile.mkdtemp(prefix="release-folder-f0156dcd2699-")).resolve()
        self.addCleanup(shutil.rmtree, self.work, True)

    def shipped(self, plans) -> Path:
        """A repository whose HEAD carries these shipped release plans, and only these."""
        import subprocess
        root = self.work / "studio"
        files = root / "vault" / "files"
        if files.is_dir():
            shutil.rmtree(files)
        files.mkdir(parents=True)
        for uid, version, commit in plans:
            (files / f"{uid}.md").write_text(
                f"---\nuid: {uid}\ntype: release-plan\nrelease_version: \"{version}\"\n"
                f"status: done\nrelease_commit: {commit}\n---\n", encoding="utf-8")
        if not plans:   # a commit needs something in it; a note is no release plan
            (files / "note.md").write_text("---\nuid: f0150000n001\ntype: note\n---\n", encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        run = lambda *args: subprocess.run(["git", "-C", str(root), *args], env=env, check=True,
                                           capture_output=True, text=True)
        if not (root / ".git").exists():
            run("init", "-q")
        run("add", "-A")
        run("-c", "user.name=F", "-c", "user.email=f@x.invalid", "-c", "commit.gpgsign=false",
            "commit", "-q", "-m", "plans")
        return root / ".git"

    def allowance(self, repo, commit, allowance):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            result = self.rf.shipped_private_allowance(repo, commit, allowance)
        return result, out.getvalue()

    def test_the_named_allowance_is_its_paths_at_one_commit(self):
        """Exactly what v1.101.0 shipped labelled argo-private, at exactly its release commit
        (R2-1): the two private fixtures, and the mislabelled tool R2-2 made visible."""
        allowance = self.rf.SHIPPED_PRIVATE_ALLOWANCE
        self.assertEqual(allowance["release_commit"], "ac488d4f16cac5f9d00a400860c47a03ecbc6be0")
        self.assertEqual(sorted(allowance["paths"]), [
            "vault/tools/tests/fixtures/d445af8b_verify/7b921d17.md",
            "vault/tools/tests/fixtures/d445af8b_verify/a0521adf.md",
            "vault/tools/tropo-build-candidate-box.py"])

    def test_the_allowance_applies_only_while_its_commit_is_the_last_shipped(self):
        """Applied, and said, for a build of exactly its commit while that commit is the last
        shipped release; nothing and silence for any other commit; expired, and said, once a
        newer release ships (R2-1)."""
        allowance = {"release_commit": "a" * 40, "version": "1.9.0",
                     "paths": ("p/one.md", "p/two.md"), "why": "a fixture allowance"}
        repo = self.shipped([("f0150000p109", "1.9.0", "a" * 40)])
        (paths, reason), out = self.allowance(repo, "a" * 40, allowance)
        self.assertEqual(paths, frozenset({"p/one.md", "p/two.md"}))
        self.assertIn("a fixture allowance", reason)
        self.assertIn("named allowance APPLIED", out)

        (paths, reason), out = self.allowance(repo, "b" * 40, allowance)
        self.assertEqual((paths, reason, out), (frozenset(), "", ""))

        repo = self.shipped([("f0150000p109", "1.9.0", "a" * 40), ("f0150000p110", "1.10.0", "b" * 40)])
        (paths, reason), out = self.allowance(repo, "a" * 40, allowance)
        self.assertEqual((paths, reason), (frozenset(), ""))
        self.assertIn("named allowance EXPIRED: v1.10.0", out)

    def test_an_unresolvable_last_shipped_release_allows_nothing(self):
        """Lens B of the round-2 re-gate: when nothing shipped can be resolved, the allowance's
        own commit gets no paths, and says so."""
        allowance = {"release_commit": "a" * 40, "version": "1.9.0",
                     "paths": ("p/one.md",), "why": "a fixture allowance"}
        repo = self.shipped([])
        (paths, reason), out = self.allowance(repo, "a" * 40, allowance)
        self.assertEqual((paths, reason), (frozenset(), ""))
        self.assertIn("named allowance NOT APPLIED", out)

    def test_the_commit_is_compared_whole_not_by_prefix(self):
        """Lens B of the round-2 re-gate: a commit sharing the release commit's 7-hex prefix is
        another commit, and gets nothing, silently."""
        allowance = {"release_commit": "a" * 40, "version": "1.9.0",
                     "paths": ("p/one.md",), "why": "a fixture allowance"}
        repo = self.shipped([("f0150000p109", "1.9.0", "a" * 40)])
        (paths, reason), out = self.allowance(repo, "a" * 7 + "b" * 33, allowance)
        self.assertEqual((paths, reason, out), (frozenset(), "", ""))

    def test_a_builder_stop_is_recorded_like_the_folders_own(self):
        """R2-3: the builder's refusal is a SystemExit carrying check, file and cure; raised
        inside the assembly, before step 4 makes the folder, it is still written to
        release-stop.json, and the folder holds that one outcome."""
        releases = self.work / "releases"
        stale = releases / "v9.9.9"
        stale.mkdir(parents=True)
        (stale / "tropo-os-v9.9.9.zip").write_bytes(b"an earlier run's zip")

        class BuilderStop(SystemExit):
            def __init__(self):
                self.check, self.file, self.cure = "no-private-record-packed", "p/private.md", "c"
                super().__init__(1)

        def refuses(*_args, **_kwargs):
            raise BuilderStop()

        out = io.StringIO()
        with patch.object(self.rf, "assemble", refuses), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stop:
            self.rf.main(["--commit", "c" * 40, "--version", "9.9.9", "--repo", str(self.work),
                          "--releases", str(releases), "--no-suite-evidence", "--reason", "fixture"])
        self.assertEqual(stop.exception.code, 1)
        self.assertIn("stops: 1", out.getvalue())
        self.assertEqual(sorted(p.name for p in stale.iterdir()), ["release-stop.json"])
        written = json.loads((stale / "release-stop.json").read_text(encoding="utf-8"))
        self.assertEqual((written["check"], written["file"]), ("no-private-record-packed", "p/private.md"))


class TheStripRefusesTwoScopeKeys(unittest.TestCase):
    """Step 10's strip, on a box carrying the real list and task capsules so the mint
    registry pins resolve (the same box test_release_scope_sanitation builds)."""

    def setUp(self):
        for name in ("SHIP_RESOLVER", "SHIP_CENSUS", "PACKED_SCOPES", "DRY_RUN"):
            self.addCleanup(setattr, builder, name, getattr(builder, name))
        builder.DRY_RUN = False
        builder.PACKED_SCOPES = None
        leg = builder._load_vault_lib("build_scope_refusal_template_leg", "template_leg.py")
        self.box = Path(tempfile.mkdtemp(prefix="build-strip-f0156dcd2699-")).resolve()
        self.addCleanup(shutil.rmtree, self.box, True)
        (self.box / "vault/files").mkdir(parents=True)
        (self.box / "vault/capsules/templates").mkdir(parents=True)
        for name in ("list", "task"):
            for rel in (f"vault/capsules/tropo-{name}.capsule.md",
                        f"vault/capsules/templates/{name}.template.md"):
                (self.box / rel).write_bytes((ROOT / rel).read_bytes())
        (self.box / "vault/capsules/mint-registry.json").write_bytes(
            leg.build_mint_registry_bytes(self.box))

    def sanitize(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            try:
                builder.step_10_sanitize_argo_identity(str(self.box))
            except SystemExit as stop:
                return stop.code, out.getvalue()
        return None, out.getvalue()

    def test_ship_then_reference_refuses_instead_of_erasing_the_second_key(self):
        """In vault/files and outside it: the strip walks the whole box, and a refusal kept
        to vault/files would erase the key everywhere else (sa.skeptic 225, R4)."""
        text = record("pp000010", "extraction_scope: ship\nextraction_scope: argo-reference\n")
        paths = [self.box / "vault/files/pp000010.md", self.box / "vault/templates/pp000010.md"]
        for path in paths:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        code, out = self.sanitize()
        self.assertEqual(code, 1, out)
        self.assertIn("more than once", out)
        for path in paths:
            self.assertIn(path.relative_to(self.box).as_posix(), out)
            self.assertEqual(path.read_text(encoding="utf-8"), text, f"the strip erased a key in {path}")

    def test_one_reference_key_is_still_stripped(self):
        """The control's other half: the strip keeps doing its job on a single key."""
        path = self.box / "vault/templates/pp000011.md"
        path.parent.mkdir(parents=True)
        path.write_text(record("pp000011", "extraction_scope: argo-reference\n"), encoding="utf-8")
        code, out = self.sanitize()
        self.assertIsNone(code, out)
        self.assertNotIn("extraction_scope", path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
