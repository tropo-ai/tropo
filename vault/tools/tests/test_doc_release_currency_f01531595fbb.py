"""v1.102 documentation release currency (dev-spec f01531595fbb) — the criterion tests.

Run from vault/tools:
    python3 -m unittest tests.test_doc_release_currency_f01531595fbb -v
Each controlled criterion names a mutation in tests/mutate_doc_release_currency_f01531595fbb.py
that must turn its test red BY ASSERTION.

The fields and the age window are defined in the kb-article capsule (section 2 and its
frontmatter). These tests read the tree they live in (TREE), so a mutation the harness applies
to its throwaway copy of a tool or capsule is what the test sees.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]          # vault/tools
TREE = TOOLS.parents[1]                               # the Studio root this copy lives in
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, TOOLS / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


V = _load("tropo_validate_doc_currency", "tropo-validate.py")
R = _load("tropo_render_map_doc_currency", "tropo-render-studio-map.py")

KB_CAPSULE = TREE / "vault/capsules/tropo-kb-article.capsule.md"
HOWTO_CAPSULE = TREE / "vault/capsules/tropo-how-to.capsule.md"
MAP = TREE / "docs/tropo-studio-map.md"
#: The Architecture Review at its stable path (dev-spec f01513370a02): no edition number, kept across
#: editions. v6 is the first edition there; its `supersedes` names the v5 record this spec stamped.
REVIEW = TREE / "docs/architecture-review/tropo-l1-architecture-review.md"


def write_review(studio: "Studio") -> None:
    """f01513370a02 item 4: the Map renderer refuses when the Review is missing at its stable path.
    This one has no Appendix A rows, so it gives the Map no figures and no fingerprint label: a
    fixture that renders the Map tests what it tested before the Review became required."""
    studio.write(REVIEW.relative_to(TREE).as_posix(), "---\nuid: 'dddd4444'\ntitle: \"Review\"\n---\n\n# Review\n")


def stamp(release: str, at: str = "2026-09-14", by: str = "orpheus-o40") -> dict:
    return {"verified_against_release": f"'{release}'", "verified_at": f"'{at}'", "verified_by": by}


def doc_text(uid: str, type_: str = "kb-article", scope: str = "ship", state: str | None = None,
             fields: dict | None = None) -> str:
    lines = ["---", f"uid: '{uid}'", f"type: {type_}", f"extraction_scope: {scope}"]
    if state:
        lines.append(f"state: {state}")
    for key, value in (fields or {}).items():
        lines.append(f"{key}: {value}")
    lines += ["---", "", f"# {uid}", ""]
    return "\n".join(lines)


class Studio:
    """A throwaway Studio: .tropo/version.md, the tree's REAL kb-article capsule (so a capsule
    mutation reaches every test), and whatever documents a test writes."""

    def __init__(self, version: str = "v1.101.0", capsule_text: str | None = None):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / ".tropo").mkdir()
        (self.root / ".tropo/version.md").write_text(version + "\n", encoding="utf-8")
        (self.root / "vault/capsules").mkdir(parents=True)
        text = capsule_text if capsule_text is not None else KB_CAPSULE.read_text(encoding="utf-8")
        (self.root / "vault/capsules/tropo-kb-article.capsule.md").write_text(text, encoding="utf-8")

    def write(self, rel: str, text: str) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def close(self) -> None:
        self._tmp.cleanup()


def warn_lines(lines: list[str]) -> list[str]:
    return [line for line in lines if line.startswith("[WARN]")]


def tee_counts(printed: str) -> tuple[int, int, int]:
    """(pass, fail, warn) exactly as tropo-validate.py's own classifier counts printed lines. The
    validator's exit code is 1 iff that fail count is non-zero (main: validator_status)."""
    tee = V._EnumerableTee(io.StringIO())
    tee.write(printed)
    return tee.counts()


def run_section(root: Path, customer_mode: bool = False) -> tuple[str, int]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        returned = V.run_documentation_release_currency_section(root, customer_mode)
    return buf.getvalue(), returned


def frontmatter_of(path: Path) -> str:
    return R._split_frontmatter(path.read_text(encoding="utf-8"))[0]


class CapsuleDeclares(unittest.TestCase):
    """AC1 — one definition, one window."""

    def test_window_declared_once(self):
        fm = frontmatter_of(KB_CAPSULE)
        self.assertEqual(len(re.findall(r"^verification_window_releases:", fm, re.MULTILINE)), 1,
                         "the kb-article capsule must declare the window exactly once")
        self.assertEqual(V.doc_currency_window(TREE), (3, None))
        body = KB_CAPSULE.read_text(encoding="utf-8")
        for field in V.DOC_CURRENCY_FIELDS:
            self.assertIn(f"| `{field}` |", body, f"section 2 must define {field}")
        howto = HOWTO_CAPSULE.read_text(encoding="utf-8")
        self.assertIn("4cb20382", howto, "the how-to capsule must point to the kb-article definition")
        self.assertNotIn("verification_window_releases", howto, "no second copy of the window")

    def test_missing_window_warns_and_does_not_default(self):
        text = re.sub(r"^verification_window_releases:.*\n", "", KB_CAPSULE.read_text(encoding="utf-8"),
                      flags=re.MULTILINE)
        studio = Studio(capsule_text=text)
        try:
            studio.write("vault/files/a.md", doc_text("a", fields=stamp("1.98.0")))
            studio.write("vault/files/b.md", doc_text("b", fields=stamp("1.101.0")))
            lines, counts = V.check_documentation_release_currency(studio.root)
            warns = warn_lines(lines)
            self.assertEqual(len(warns), 1, f"one WARN for a missing window, not one per stamped guide: {warns}")
            self.assertIn("declares no verification_window_releases", warns[0])
            self.assertEqual(counts["unjudged"], 2, "without a window a valid stamp is counted, not judged")
            self.assertEqual(counts["within"] + counts["older"], 0)
        finally:
            studio.close()

    def test_window_line_may_carry_a_comment(self):
        text = re.sub(r"^verification_window_releases:.*$", "verification_window_releases: 3   # minor releases",
                      KB_CAPSULE.read_text(encoding="utf-8"), flags=re.MULTILINE)
        studio = Studio(capsule_text=text)
        try:
            self.assertEqual(V.doc_currency_window(studio.root), (3, None))
        finally:
            studio.close()


class ValidatorSource(unittest.TestCase):
    """AC2 — source mode warns once per document that is not current."""

    def test_unverified_document_warns(self):
        studio = Studio()
        try:
            stamped = studio.write("vault/files/a.md", doc_text("a", fields=stamp("1.98.0")))
            studio.write("vault/files/b.md", doc_text("b"))
            lines, counts = V.check_documentation_release_currency(studio.root)
            warns = warn_lines(lines)
            self.assertEqual(len(warns), 1, lines)
            self.assertIn("vault/files/b.md", warns[0])
            self.assertIn("not verified against a release", warns[0])
            self.assertEqual((counts["within"], counts["unverified"]), (1, 1))
            # Strip the stamp from the current document: exactly one more warning.
            stamped.write_text(doc_text("a"), encoding="utf-8")
            lines_after, _ = V.check_documentation_release_currency(studio.root)
            self.assertEqual(len(warn_lines(lines_after)), len(warns) + 1)
        finally:
            studio.close()

    def test_each_not_current_state_warns_with_its_reason(self):
        studio = Studio()
        try:
            studio.write("vault/files/partial.md", doc_text("p", fields={"verified_against_release": "'1.98.0'"}))
            studio.write("vault/files/unreadable.md", doc_text("u", fields=stamp("latest")))
            studio.write("vault/files/ahead.md", doc_text("h", fields=stamp("1.102.0")))
            studio.write("vault/files/older.md", doc_text("o", fields=stamp("1.90.0")))
            studio.write("vault/files/major-ahead.md", doc_text("m", fields=stamp("2.0.0")))
            lines, counts = V.check_documentation_release_currency(studio.root)
            text = "\n".join(lines)
            self.assertIn("partial.md — partial verification record (missing: verified_at, verified_by)", text)
            self.assertIn("unreadable.md — unreadable verified_against_release 'latest'", text)
            self.assertIn("ahead.md — verified against v1.102.0", text)
            self.assertIn("major-ahead.md — verified against v2.0.0", text)
            self.assertIn("11 minor releases behind v1.101.0 (window 3)", text)
            self.assertEqual((counts["partial"], counts["unreadable"], counts["ahead"], counts["older"]),
                             (1, 1, 2, 1))
            self.assertEqual(len(warn_lines(lines)), 5)
        finally:
            studio.close()

    def test_an_empty_field_never_reads_the_next_line(self):
        studio = Studio()
        try:
            studio.write("vault/files/e.md", "\n".join([
                "---", "uid: 'e'", "type: kb-article", "verified_against_release: '1.101.0'",
                "verified_at: '2026-09-27'", "verified_by:", "extraction_scope: ship", "---", "", "# e", ""]))
            lines, counts = V.check_documentation_release_currency(studio.root)
        finally:
            studio.close()
        self.assertEqual(counts["partial"], 1, "an empty verified_by is a partial record, not 'extraction_scope: ship'")
        self.assertIn("missing: verified_by", "\n".join(lines))

    def test_an_undecodable_version_file_warns_once_and_the_section_still_runs(self):
        studio = Studio()
        try:
            (studio.root / ".tropo/version.md").write_bytes(b"\xff\xfe not a version\n")
            studio.write("vault/files/a.md", doc_text("a"))
            lines, counts = V.check_documentation_release_currency(studio.root)
        finally:
            studio.close()
        self.assertEqual(counts["unverified"], 1)
        self.assertEqual(sum(".tropo/version.md" in l for l in warn_lines(lines)), 1)

    def test_population_is_shipped_active_kb_article_and_how_to(self):
        studio = Studio()
        try:
            studio.write("vault/files/kb.md", doc_text("kb"))
            studio.write("vault/skills/skill.md", doc_text("sk", type_="how-to"))
            studio.write("docs/sub/deep.md", doc_text("dp"))
            studio.write("vault/files/internal.md", doc_text("in", scope="argo-reference"))
            studio.write("vault/files/retired.md", doc_text("rt", state="inactive"))
            studio.write("vault/files/note.md", doc_text("nt", type_="note"))
            source = {p.relative_to(studio.root).as_posix() for p in V.doc_currency_population(studio.root)}
            self.assertEqual(source, {"vault/files/kb.md", "vault/skills/skill.md", "docs/sub/deep.md"})
            customer = {p.relative_to(studio.root).as_posix()
                        for p in V.doc_currency_population(studio.root, customer_mode=True)}
            self.assertEqual(customer, source | {"vault/files/internal.md"})
        finally:
            studio.close()

    def test_a_persistent_read_error_warns_and_counts(self):
        """Review 208: a file that cannot be read must never vanish. Its type is unknowable, so it
        is counted unreadable with a WARN naming it, and the section's total includes it."""
        studio = Studio()
        original = V._doc_currency_read
        try:
            studio.write("vault/files/readable.md", doc_text("r", fields=stamp("1.101.0")))
            denied = studio.write("vault/files/denied.md", doc_text("d", fields=stamp("1.101.0")))

            def read(path: Path) -> str:
                if Path(path) == denied:
                    raise PermissionError("forced for review 208")
                return original(path)

            V._doc_currency_read = read
            lines, counts = V.check_documentation_release_currency(studio.root)
        finally:
            V._doc_currency_read = original
            studio.close()
        self.assertEqual((counts["total"], counts["within"], counts["unreadable"]), (2, 1, 1),
                         "the unreadable file is counted, not dropped")
        warns = warn_lines(lines)
        self.assertEqual(len(warns), 1, warns)
        self.assertIn("vault/files/denied.md — unreadable file (PermissionError): unavailable", warns[0])

    def test_an_unlistable_folder_warns(self):
        """Review 210: pathlib's glob swallows a PermissionError on a directory, so a folder that
        cannot be listed made every document in it vanish. It must be named, in both modes."""
        studio = Studio()
        original = V._doc_currency_scandir
        try:
            studio.write("vault/files/a.md", doc_text("a", fields=stamp("1.101.0")))
            studio.write("docs/guide.md", doc_text("g", fields=stamp("1.101.0")))
            blocked = studio.root / "docs"

            def scandir(path):
                if Path(path) == blocked:
                    raise PermissionError("forced for review 210")
                return original(path)

            V._doc_currency_scandir = scandir
            lines, counts = V.check_documentation_release_currency(studio.root)
            _c_lines, customer = V.check_documentation_release_currency(studio.root, customer_mode=True)
        finally:
            V._doc_currency_scandir = original
            studio.close()
        self.assertEqual((counts["total"], counts["within"], counts["unlistable"]), (1, 1, 1),
                         "the folder is counted as a folder, never as documents")
        self.assertEqual(warn_lines(lines),
                         ["[WARN] documentation release currency: docs/ could not be listed (PermissionError); "
                          "every document under it is unavailable and was not counted"])
        self.assertIsNotNone(customer["summary_warn"], "customer mode must warn even when every counted document is current")
        self.assertIn("1 folder(s) could not be listed", customer["summary_warn"])

    def test_a_dangling_symlink_is_counted(self):
        studio = Studio()
        try:
            studio.write("vault/files/a.md", doc_text("a", fields=stamp("1.101.0")))
            (studio.root / "vault/files/gone.md").symlink_to(studio.root / "vault/files/nowhere.md")
            lines, counts = V.check_documentation_release_currency(studio.root)
        finally:
            studio.close()
        self.assertEqual((counts["total"], counts["unreadable"]), (2, 1))
        self.assertEqual(len(warn_lines(lines)), 1, lines)
        self.assertIn("vault/files/gone.md — unreadable file (broken symlink): unavailable", warn_lines(lines)[0])

    def test_lister_matches_glob_on_a_readable_tree(self):
        """The lister that replaced vault.glob must yield exactly what glob yields when nothing is
        blocked: dot-names, case, a directory named *.md, nested folders, a symlinked folder."""
        studio = Studio()
        try:
            for rel in ("vault/files/a.md", "vault/files/.hidden.md", "vault/files/B.MD", "vault/files/x.txt",
                        "vault/skills/s.md", "docs/top.md", "docs/sub/y.md", "docs/sub/deeper/z.md",
                        "docs/.dot/w.md"):
                studio.write(rel, doc_text(rel.replace("/", "-")))
            (studio.root / "vault/files/folder.md").mkdir()
            (studio.root / "docs/linked").symlink_to(studio.root / "docs/sub", target_is_directory=True)
            for pattern in V.DOC_CURRENCY_GLOBS:
                with self.subTest(pattern=pattern):
                    found, unlistable = V.doc_currency_list(studio.root, pattern)
                    self.assertEqual(found, sorted(studio.root.glob(pattern)))
                    self.assertEqual(unlistable, [])
        finally:
            studio.close()

class RealTreeSmoke(unittest.TestCase):
    """Not an acceptance criterion: the section runs on the Studio this copy lives in and its
    counts add up. Reads the real documents, so the mutation harness does not run it."""

    def test_real_tree_runs_and_counts_add_up(self):
        lines, counts = V.check_documentation_release_currency(TREE)
        states = ("within", "older", "ahead", "unverified", "partial", "unreadable", "unjudged")
        self.assertGreater(counts["total"], 0)
        self.assertEqual(counts["total"], sum(counts[s] for s in states))
        self.assertEqual(len(warn_lines(lines)), counts["total"] - counts["within"])
        for pattern in V.DOC_CURRENCY_GLOBS:
            with self.subTest(pattern=pattern):
                found, unlistable = V.doc_currency_list(TREE, pattern)
                self.assertEqual(found, sorted(TREE.glob(pattern)), "the lister and glob agree on the real tree")
                self.assertEqual(unlistable, [])


class WindowArithmetic(unittest.TestCase):
    """AC3 — the window's edge, patches, majors, and the YAML float trap."""

    def classify(self, release: str, studio: tuple = (1, 101, 0), window: int = 3) -> str:
        fm = "\n".join(f"{k}: {v}" for k, v in stamp(release).items())
        return V.doc_currency_classify(fm, studio, window)[0]

    def test_boundary_pair(self):
        self.assertEqual(self.classify("1.98.0"), "within", "distance 3 is inside a window of 3")
        self.assertEqual(self.classify("1.97.0"), "older", "distance 4 is outside a window of 3")

    def test_patch_releases_do_not_count(self):
        self.assertEqual(self.classify("1.98.5"), "within")
        self.assertEqual(self.classify("1.98.0", studio=(1, 101, 3)), "within")
        self.assertEqual(V.doc_currency_releases_behind((1, 101, 9), (1, 98, 0)), 3)

    def test_different_major(self):
        self.assertEqual(self.classify("1.99.0", studio=(2, 1, 0)), "older")
        self.assertEqual(self.classify("2.0.0"), "ahead")

    def test_unquoted_float_is_unreadable_not_one_point_one(self):
        fm = "verified_against_release: 1.10\nverified_at: '2026-09-14'\nverified_by: orpheus-o40"
        self.assertEqual(V.get_scalar(fm, "verified_against_release"), "1.10")
        self.assertEqual(V.doc_currency_classify(fm, (1, 101, 0), 3)[0], "unreadable")
        self.assertIsNone(V.doc_currency_parse_release("1.10"))


class MalformedRecord(unittest.TestCase):
    """Review 208: a complete record with a malformed date or name is not a verification. The
    validator reads it unreadable; the Map labels it not verified and prints no as-of claim."""

    BAD_DATES = ("not-a-date", "2026-13-40", "2026-9-5", "09/05/2026", "[]")
    BAD_NAMES = ("[]", "{}", "[orpheus-o40]", "-", "#", "'", "42")

    def fm(self, at: str = "2026-09-14", by: str = "orpheus-o40") -> str:
        return (f"verified_against_release: '1.101.0'\nverified_at: '{at}'\n"
                f"verified_by: {by if by in ('[]', '{}') else repr(by)}")

    def test_malformed_date_is_unreadable(self):
        for at in self.BAD_DATES:
            with self.subTest(at=at):
                state, detail = V.doc_currency_classify(self.fm(at=at), (1, 101, 0), 3)
                self.assertEqual(state, "unreadable", detail)
                self.assertIn("verified_at", detail)
        self.assertEqual(V.doc_currency_classify(self.fm(), (1, 101, 0), 3)[0], "within",
                         "a real date and name stay within the window")

    def test_malformed_name_is_unreadable(self):
        for by in self.BAD_NAMES:
            with self.subTest(by=by):
                state, detail = V.doc_currency_classify(self.fm(by=by), (1, 101, 0), 3)
                self.assertEqual(state, "unreadable", detail)
                self.assertIn("verified_by", detail)

    def test_real_names_in_any_script_read(self):
        """The mirror (f01518b9a6e7): a check that can go red on a legitimate name is a false
        red, and a false red gets overridden. A real name in any script or punctuation must read:
        the rule judges shape, never how a person writes their name (Metis G147, 208)."""
        for by in ("orpheus-o40", "Mike Maziarz", "metis-g121", "José García", "O'Brien",
                   "Mike (founder)", "李明"):
            with self.subTest(by=by):
                self.assertEqual(V.doc_currency_classify(self.fm(by=by), (1, 101, 0), 3)[0], "within")

    def test_renderer_labels_malformed_record_not_verified(self):
        studio = Studio()
        try:
            for i, (at, by) in enumerate([("not-a-date", "orpheus-o40"), ("2026-09-14", "[]")]):
                fields = {"verified_against_release": "'1.101.0'", "verified_at": f"'{at}'", "verified_by": by}
                path = studio.write(f"vault/files/m{i}.md", doc_text(f"m{i}", fields=fields))
                with self.subTest(at=at, by=by):
                    self.assertFalse(R.verification_record(path)["verified"])
                    self.assertEqual(R.map_verification_html(frontmatter_of(path)), "",
                                     "no as-of claim from a malformed record")
            good = studio.write("vault/files/good.md", doc_text("g", fields=stamp("1.101.0")))
            self.assertTrue(R.verification_record(good)["verified"])
        finally:
            studio.close()


class ExitInvariance(unittest.TestCase):
    """AC4 — the section never prints a fail-class line, so it can never change the exit code."""

    def test_main_exit_rule_is_the_one_these_tests_rely_on(self):
        source = (TOOLS / "tropo-validate.py").read_text(encoding="utf-8")
        self.assertIn("validator_status = 0 if d_fail == 0 else 1", source)

    def test_forced_exception_keeps_exit(self):
        studio = Studio()
        original = V.check_documentation_release_currency

        def boom(*_args, **_kwargs):
            raise RuntimeError("forced for AC4")

        V.check_documentation_release_currency = boom
        try:
            printed, returned = run_section(studio.root)
        finally:
            V.check_documentation_release_currency = original
            studio.close()
        _pass, fail, warn = tee_counts(printed)
        self.assertEqual(fail, 0, "an exception inside the section must not print a fail-class line")
        self.assertEqual((warn, returned), (1, 1))
        self.assertIn("could not run: RuntimeError: forced for AC4", printed)
        self.assertIn("population unavailable", printed)

    def test_warnings_keep_exit(self):
        studio = Studio()
        try:
            for i in range(3):
                studio.write(f"vault/files/d{i}.md", doc_text(f"d{i}"))
            printed, returned = run_section(studio.root)
        finally:
            studio.close()
        _pass, fail, warn = tee_counts(printed)
        self.assertEqual(fail, 0)
        self.assertEqual((warn, returned), (3, 3))


class MainRunsTheSection(unittest.TestCase):
    """AC2/AC5 through the real entry point: tropo-validate.py's main() runs the section in source
    and --customer mode, and the section contributes no fail-class line. Unwiring the call in
    main() (mutation section-unwired) must turn this red."""

    def run_validator(self, root: Path, *flags: str) -> list[str]:
        done = subprocess.run([sys.executable, str(TOOLS / "tropo-validate.py"), "--vault-path", str(root),
                               "--no-emit", *flags], capture_output=True, text=True, timeout=600)
        out = done.stdout.splitlines()
        start = [i for i, l in enumerate(out) if l.startswith("--- Documentation Release Currency")]
        self.assertEqual(len(start), 1, "main() must print the section exactly once")
        section = []
        for line in out[start[0] + 1:]:
            if line.startswith("--- "):
                break
            section.append(line.strip())
        return section

    def test_source_and_customer_modes(self):
        studio = Studio()
        try:
            studio.write("vault/files/a.md", doc_text("a"))
            source = self.run_validator(studio.root)
            customer = self.run_validator(studio.root, "--customer")
        finally:
            studio.close()
        for section in (source, customer):
            self.assertTrue(section and section[0].startswith("[INFO] documentation release currency: 1 shipped"))
            self.assertFalse([l for l in section if l.startswith(("[FAIL]", "[ERROR]"))])
        self.assertEqual([l for l in source if l.startswith("[WARN]")],
                         ["[WARN] vault/files/a.md — not verified against a release"])
        self.assertEqual(len([l for l in customer if l.startswith("[WARN]")]), 1, "customer mode: one summary WARN")


class ValidatorCustomer(unittest.TestCase):
    """AC5 — customer and release mode: INFO per document, at most one WARN."""

    def test_all_current_yields_no_warn(self):
        studio = Studio()
        try:
            studio.write("vault/files/a.md", doc_text("a", fields=stamp("1.101.0")))
            studio.write("vault/skills/s.md", doc_text("s", type_="how-to", fields=stamp("1.99.0")))
            lines, counts = V.check_documentation_release_currency(studio.root, customer_mode=True)
            printed, returned = run_section(studio.root, customer_mode=True)
        finally:
            studio.close()
        self.assertIsNone(counts["summary_warn"])
        self.assertEqual(warn_lines(lines), [])
        self.assertEqual(tee_counts(printed)[2], 0)
        self.assertEqual(returned, 0)

    def test_not_current_yields_one_summary_warn_above_the_cap(self):
        studio = Studio()
        try:
            for i in range(25):
                studio.write(f"vault/files/d{i:02d}.md", doc_text(f"d{i:02d}"))
            lines, counts = V.check_documentation_release_currency(studio.root, customer_mode=True)
            printed, returned = run_section(studio.root, customer_mode=True)
        finally:
            studio.close()
        self.assertTrue(all(line.startswith("[INFO]") for line in lines))
        self.assertIn("25 of 25 shipped documents", counts["summary_warn"])
        self.assertEqual(tee_counts(printed)[2], 1, "exactly one WARN, printed where the cap cannot hide it")
        self.assertEqual(tee_counts(printed)[1], 0)
        self.assertEqual(returned, 1)


class MapLabels(unittest.TestCase):
    """AC6 — the Map labels links to shipped guides, and only those."""

    def setUp(self):
        # Governed uid shapes: the real render path reads these through the indexer, which
        # refuses a record whose uid is not one.
        self.studio = Studio()
        self.studio.write("vault/files/a.md", doc_text("aaaa1111", fields=stamp("1.98.0")))
        self.studio.write("vault/skills/s.md", doc_text("bbbb2222", type_="how-to"))
        self.studio.write("vault/capsules/tropo-x.capsule.md",
                          "---\nuid: 'cccc3333'\ntype: capsule-definition\n---\n\n# x\n")
        R._DOC_CURRENCY_ROOT = self.studio.root

    def tearDown(self):
        R._DOC_CURRENCY_ROOT = None
        self.studio.close()

    def render(self) -> str:
        md = ("A [stamped article](../vault/files/a.md), an [unstamped skill](../vault/skills/s.md) "
              "and a [capsule](../vault/capsules/tropo-x.capsule.md).")
        return R.render_body(md, "docs", "boards/po")

    def test_stamped_and_unstamped_labels(self):
        out = self.render()
        none_spans = re.findall(r'<span class="doc-currency doc-currency--none"[^>]*>([^<]*)</span>', out)
        verified_spans = re.findall(r'<span class="doc-currency" title="([^"]*)">([^<]*)</span>', out)
        self.assertEqual(none_spans, ["not verified against a release"])
        self.assertEqual(verified_spans, [("verified 2026-09-14 by orpheus-o40", "verified against v1.98.0")])
        after_capsule = out.split(">capsule</a>", 1)[1]
        self.assertNotIn("doc-currency", after_capsule, "a capsule link carries no label")

    def test_map_verification_line_reads_the_three_fields(self):
        fm = "verified_at: '2026-09-05'\nverified_against_release: '1.93.0'\nverified_by: metis-g121"
        self.assertIn("verified against v1.93.0 on 2026-09-05 by metis-g121", R.map_verification_html(fm))
        self.assertEqual(R.map_verification_html("as_of: '2026-09-05'\nas_of_release: '1.95.0'"), "",
                         "the retired keys make no claim")

    def test_rootless_render_labels_nothing(self):
        R._DOC_CURRENCY_ROOT = None
        self.assertNotIn("doc-currency", self.render())

    def test_the_real_render_path_labels_body_and_resources_and_prints_the_as_of_line(self):
        R._DOC_CURRENCY_ROOT = None
        source = self.studio.write(
            "docs/tropo-studio-map.md",
            "---\ntitle: \"Map\"\nverified_at: '2026-09-05'\nverified_against_release: '1.93.0'\n"
            "verified_by: metis-g121\n---\n\n# Map\n\nSee [A](../vault/files/a.md) and [S](../vault/skills/s.md).\n")
        self.studio.write("vault/templates/root-docs/studio-map-resources.md",
                          "---\ntitle: Resources\n---\n\n- [A guide](vault/files/a.md) — why it helps\n")
        write_review(self.studio)
        out = R.render(source, root=self.studio.root)
        self.assertIsNone(R._DOC_CURRENCY_ROOT, "render() leaves no label root behind")
        self.assertEqual(len(re.findall(r'<span class="doc-currency" title=', out)), 2,
                         "the stamped guide is labelled in the body and in the Resources section")
        self.assertEqual(len(re.findall(r'class="doc-currency doc-currency--none"', out)), 1)
        self.assertIn("verified against v1.93.0 on 2026-09-05 by metis-g121", out)
        rows = R.doc_currency_rows(self.studio.root, source,
                                   self.studio.root / "vault/templates/root-docs/studio-map-resources.md")
        self.assertEqual(sorted(r["path"] for r in rows[1:]), ["vault/files/a.md", "vault/skills/s.md"],
                         "every labelled target is a fingerprint row")

    def test_a_code_label_link_is_labelled_and_fingerprinted_alike(self):
        source = self.studio.write(
            "docs/tropo-studio-map.md",
            "---\ntitle: \"Map\"\n---\n\nSee [`a`](../vault/files/a.md) and `[b](../vault/files/b.md)`.\n")
        rows = R.doc_currency_rows(self.studio.root, source, None)
        self.assertEqual([r["path"] for r in rows[1:]], ["vault/files/a.md"])
        self.assertEqual(self.render_text("See [`a`](../vault/files/a.md) and `[b](../vault/files/b.md)`.")
                         .count('class="doc-currency"'), 1)

    def render_text(self, md: str) -> str:
        return R.render_body(md, "docs", "boards/po")


class FingerprintCovers(unittest.TestCase):
    """AC7 — a changed stamp turns --check-stale STALE with the Map's body unchanged."""

    def test_verified_at_change_goes_stale(self):
        studio = Studio()
        try:
            doc = studio.write("vault/files/a.md", doc_text("a", fields=stamp("1.98.0")))
            write_review(studio)
            source = studio.write(
                "docs/tropo-studio-map.md",
                "---\ntitle: \"Map\"\nverified_at: '2026-09-05'\nverified_against_release: '1.93.0'\n"
                "verified_by: metis-g121\n---\n\n# Map\n\nSee [A](../vault/files/a.md).\n")
            rendered = studio.root / "rendered.html"

            def seal():
                composite = R.composite_fingerprint(R.fingerprint_inputs(source, None, None, root=studio.root))
                rendered.write_text(f"<!-- tropo:render-fingerprint:{composite} -->\n", encoding="utf-8")

            seal()
            self.assertFalse(R.check_staleness(rendered, source, None, None, studio.root)[0])
            body_before = R.body_sha256(source)
            doc.write_text(doc.read_text(encoding="utf-8").replace("2026-09-14", "2026-09-15"), encoding="utf-8")
            self.assertTrue(R.check_staleness(rendered, source, None, None, studio.root)[0],
                            "a linked guide's changed stamp must read STALE")
            seal()
            source.write_text(source.read_text(encoding="utf-8").replace("2026-09-05", "2026-09-06"),
                              encoding="utf-8")
            self.assertEqual(R.body_sha256(source), body_before, "the Map's body did not change")
            self.assertTrue(R.check_staleness(rendered, source, None, None, studio.root)[0],
                            "the Map's own changed stamp must read STALE")
        finally:
            studio.close()


class MapMigration(unittest.TestCase):
    """AC8 — the Map carries the new fields at its cited tree's version; its body is untouched."""

    def test_map_fields_migrated_and_body_pinned(self):
        fm = frontmatter_of(MAP)
        self.assertEqual(R._fm_scalar(fm, "verified_at"), "2026-09-05")
        self.assertEqual(R._fm_scalar(fm, "verified_against_release"), "1.93.0")
        self.assertEqual(R._fm_scalar(fm, "verified_by"), "metis-g121")
        self.assertIsNone(re.search(r"^as_of:", fm, re.MULTILINE))
        self.assertIsNone(re.search(r"^as_of_release:", fm, re.MULTILINE))
        digest = (TREE / ".tropo/boot-digest.md")
        if digest.is_file():
            pin = re.search(r"path: docs/tropo-studio-map\.md\n\s+body_sha256: ([0-9a-f]{64})",
                            digest.read_text(encoding="utf-8"))
            self.assertIsNotNone(pin, "the boot digest pins the Map's body")
            self.assertEqual(R.body_sha256(MAP), pin.group(1), "the Map's body must match its boot-digest pin")


class MigrationProof(unittest.TestCase):
    """AC9 — one tagged commit added verification fields to exactly the Map and Review v5.

    The commit is history: it stamped v5 at the path v5 had then. Since v6 moved the Review to its
    stable path (dev-spec f01513370a02), each stamped file is named by the uid it carried in that
    commit, and the Review's is the record the shipped Review at the stable path supersedes."""

    EVIDENCE = TREE / "agents/orpheus/.tropo-capsule/workspace/o40/doc-currency-stamp-evidence.json"

    def git(self, *args: str) -> str:
        return subprocess.run(["git", *args], cwd=TREE, capture_output=True, text=True, check=True).stdout

    def setUp(self):
        # A source-Studio proof: a customer box carries neither the git history nor Orpheus's
        # workspace, so there it is skipped, not errored.
        inside = subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], cwd=TREE,
                                capture_output=True, text=True)
        if inside.returncode != 0 or inside.stdout.strip() != "true" or not self.EVIDENCE.is_file():
            self.skipTest("not a source Studio with git history and the migration evidence")

    def test_the_tagged_migration_commit(self):
        # HEAD's own ancestry, not --all: a leftover branch ref or a rebased copy elsewhere in the
        # clone must not be counted. A revert of the migration also carries the tag and turns this
        # red, which is right: AC8 would be red too.
        commits = self.git("log", "HEAD", "--format=%H", "--grep=\\[doc-currency-migration\\]").split()
        self.assertEqual(len(commits), 1, f"exactly one commit tagged [doc-currency-migration] in HEAD's history: {commits}")
        diff = self.git("show", "--format=", "--unified=0", commits[0])
        added: dict[str, dict[str, str]] = {}
        current = None
        for line in diff.splitlines():
            if line.startswith("+++ b/"):
                current = line[6:]
            elif current and re.match(r"^\+(verified_against_release|verified_at|verified_by):", line):
                key, value = line[1:].split(":", 1)
                added.setdefault(current, {})[key] = R._fm_scalar(f"{key}:{value}", key)
        map_uid = R._fm_scalar(frontmatter_of(MAP), "uid")
        v5_uid = R._fm_scalar(frontmatter_of(REVIEW), "supersedes")
        self.assertTrue(map_uid, "the Map carries no uid")
        self.assertTrue(v5_uid, f"{REVIEW.relative_to(TREE)} names no record it supersedes")
        by_uid = {R._fm_scalar(R._split_frontmatter(self.git("show", f"{commits[0]}:{path}"))[0], "uid"): fields
                  for path, fields in added.items()}
        self.assertEqual(len(by_uid), len(added), f"two stamped files carry one uid: {sorted(added)}")
        self.assertEqual(set(by_uid), {map_uid, v5_uid}, f"the stamped files were {sorted(added)}")
        cited = {map_uid: "d8ad25d0c", v5_uid: "51803f445"}
        for uid, commit in cited.items():
            tree_version = self.git("show", f"{commit}:.tropo/version.md").split()[0].lstrip("v")
            self.assertEqual(by_uid[uid]["verified_against_release"], tree_version, uid)
        evidence = json.loads(self.EVIDENCE.read_text(encoding="utf-8"))
        self.assertEqual(evidence["result"]["eligible_for_stamp"], [],
                         "the census yielded no eligible stamps, so none may appear in the migration")


class ReadersAgree(unittest.TestCase):
    """Not an acceptance criterion: the validator and the renderer each read these fields, and
    two readers of one fact must agree on every shape a hand can write."""

    def test_same_value_from_both_readers(self):
        samples = [
            "verified_against_release: '1.98.0'",
            'verified_against_release: "1.98.0"',
            "verified_against_release: 1.98.0",
            "verified_against_release: 1.10",
            "verified_against_release: '1.98.0'   # checked by hand",
            "verified_by: \"orpheus-o40 # not a comment\"",
            "verified_by: orpheus-o40 # a comment",
            "verified_at:",
            "verified_by:\nextraction_scope: ship",
            "verified_by:   \nverified_at: '2026-09-27'",
            "type: kb-article\r",
        ]
        for fm in samples:
            key = fm.split(":", 1)[0]
            with self.subTest(fm=fm):
                self.assertEqual(V.doc_currency_scalar(fm, key), R._fm_scalar(fm, key))
        self.assertEqual(R._fm_scalar("verified_by:\nextraction_scope: ship", "verified_by"), "",
                         "an empty field is empty; it never reads the next line")

    def test_an_undecodable_byte_reads_alike(self):
        """Review 210: one stray byte in a stamped guide's body. The validator read it as current;
        the renderer, decoding strictly, returned no record and the Map printed no label."""
        studio = Studio()
        try:
            path = studio.write("vault/files/a.md", doc_text("a", fields=stamp("1.101.0")))
            path.write_bytes(path.read_bytes() + b"caf\xe9 \xff\n")
            _lines, counts = V.check_documentation_release_currency(studio.root)
            record = R.verification_record(path)
        finally:
            studio.close()
        self.assertEqual(counts["within"], 1)
        self.assertIsNotNone(record, "the renderer must read the file the validator read")
        self.assertTrue(record["verified"])

    def test_both_readers_judge_a_record_verified_alike(self):
        """The validator's 'judgeable' and the renderer's 'verified' are one rule, read twice."""
        records = [("1.98.0", "2026-09-14", "orpheus-o40"), ("1.98.0", "not-a-date", "orpheus-o40"),
                   ("1.98.0", "2026-02-30", "orpheus-o40"), ("1.98.0", "2026-09-14", "[]"),
                   ("1.98.0", "2026-09-14", "Mike Maziarz"), ("1.98.0", "2026-09-14", "José García"),
                   ("1.98.0", "2026-09-14", "Mike (founder)"), ("1.98.0", "2026-09-14", "42"),
                   ("1.10", "2026-09-14", "orpheus-o40"),
                   ("v1.98.0", "2026-09-14", "metis-g121")]
        for release, at, by in records:
            fm = f"verified_against_release: '{release}'\nverified_at: '{at}'\nverified_by: '{by}'"
            with self.subTest(record=(release, at, by)):
                validator_ok = V.doc_currency_classify(fm, (1, 101, 0), 3)[0] not in ("unreadable", "partial")
                self.assertEqual(validator_ok, R.verification_complete(release, at, by))


if __name__ == "__main__":
    unittest.main()
