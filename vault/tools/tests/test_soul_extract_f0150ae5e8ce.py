#!/usr/bin/env python3
"""f0150ae5e8ce: Step 2.0 reported a soul LOADED after reading a few hundred
characters, because `extract_section` ended a `§` section at ANY `§` heading
and a soul letter numbers its own sections `## §0` to `## §7+`.

A MindBridge boot printed `soul: LOADED` over 167 of 12,353 characters. In
this Studio, Cosmo's entry returned 390 of about 9,200. The step whose whole
job is to say what loaded went green over a hole.

EVERY check below is a plain function used twice: against the real code, where
it must pass, and again under a MUTATION of the mechanism it names, where it
must FAIL. A check that stays green with its mechanism removed proves nothing
(this studio's own rule). The mutations are named where they are used.

The fixtures reach the defect: `test_the_old_rule_reproduces_the_defect`
shows the unpatched rule returns a few characters of the same entry, so a green
result here is not a fixture that could never have been truncated.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import boot_identity as bi  # noqa: E402
from lib import run_journal as rj  # noqa: E402

CLI = TOOLS / "tropo-boot-identity.py"
SOUL_TITLES = bi.SOUL_TITLES

# ---------------------------------------------------------------------------
# Fixtures: the shapes that exist in the wild
# ---------------------------------------------------------------------------

WRAPPER = "The soul letter below is the one this agent reads first."


def _letter(sections: int = 4, per: int = 120) -> str:
    """A soul letter that numbers its OWN sections, as Cosmo's does."""
    parts = []
    names = ["Who You Are", "Purpose", "What I Require From You", "How We Work",
             "Where We Live", "What I Commit To", "To Be Authored", "Closing"]
    for n in range(sections):
        parts.append("## §{} — {}\n\n{}".format(n, names[n], ("Paragraph %d. " % n) * (per // 12)))
    return "\n\n".join(parts)


def mindbridge_entry(letter: str) -> str:
    """The reported shape: a wrapper `## §Soul`, then the letter's own
    `## §Soul`, then the letter's numbered sections, then the entry's own
    `## §Boot-Extension` and `## §Status-Notes`."""
    return (
        "---\nuid: aaaa0001\nagent: sage\n---\n\n# Sage\n\n"
        "## §Charter\n\nCharter text that is not the soul.\n\n"
        "## §Soul\n\n" + WRAPPER + "\n\n"
        "## §Soul\n\nThe letter opens here.\n\n" + letter + "\n\n"
        "## §Boot-Extension\n\nBOOT-EXTENSION BODY, not part of the soul.\n\n"
        "## §Status-Notes\n\nSTATUS BODY, not part of the soul.\n"
    )


def argus_entry(soul_body: str) -> str:
    """The shape the old rule exists to protect: one `## §Soul`, a `#` heading
    INSIDE it, and no numbered `§` sections."""
    return (
        "---\nuid: aaaa0002\nagent: argus\n---\n\n"
        "## §Charter\n\nCharter text.\n\n"
        "## §Soul\n\n# This Is Who We Are\n\n" + soul_body + "\n\n"
        "## §Boot-Extension\n\nBOOT BODY.\n\n"
        "## §Status-Notes\n\nSTATUS BODY.\n"
    )


def intent_record() -> str:
    """A work record, NOT a unified entry: `## §Intent` ends at `## §Thesis`,
    and work_view reads it that way."""
    return (
        "---\nuid: bbbb0001\ntype: project\n---\n\n"
        "## §Intent\n\nINTENT BODY.\n\n"
        "## §Thesis\n\nTHESIS BODY.\n\n"
        "## §Streams\n\nSTREAMS BODY.\n"
    )


# ---------------------------------------------------------------------------
# The checks. Plain functions: raise AssertionError when the claim is false.
# ---------------------------------------------------------------------------


def check_letter_numbered_by_section_signs_is_whole(extract):
    letter = _letter()
    heading, body = extract(mindbridge_entry(letter), SOUL_TITLES)
    assert heading.strip() == "## §Soul", heading
    for n in range(4):
        assert "## §{} —".format(n) in body, "letter section §{} was cut off".format(n)
    assert body.rstrip().endswith(letter.rstrip()[-40:]), "the letter's tail is missing"
    assert "BOOT-EXTENSION BODY" not in body, "ran past the entry's own next section"
    assert "STATUS BODY" not in body, "ran past the entry's own next section"
    assert len(body) >= len(letter), (len(body), len(letter))


def check_wrapper_and_letter_are_joined(extract):
    heading, body = extract(mindbridge_entry(_letter()), SOUL_TITLES)
    assert body.startswith(WRAPPER), "the wrapper section was dropped"
    assert "The letter opens here." in body, "the letter section was dropped"


def check_argus_shape_is_whole(extract):
    soul = "\n\n".join("Argus paragraph %d. " % i * 8 for i in range(40))
    heading, body = extract(argus_entry(soul), SOUL_TITLES)
    assert "# This Is Who We Are" in body
    assert body.rstrip().endswith(soul.rstrip()[-40:]), "the soul's tail is missing"
    assert "BOOT BODY" not in body and "STATUS BODY" not in body
    assert len(body) > len(soul), (len(body), len(soul))


def check_other_section_sign_sections_keep_their_boundary(extract):
    _, intent = extract(intent_record(), ("intent",))
    assert intent == "INTENT BODY.", repr(intent)
    _, thesis = extract(intent_record(), ("thesis",))
    assert thesis == "THESIS BODY.", repr(thesis)


class _OnlyContains(object):
    """A stand-in for UNIFIED_ENTRY_SECTIONS that applies the new rule to the
    named titles only."""

    def __init__(self, *names):
        self.names = set(names)

    def __contains__(self, item):
        return item in self.names


OLD_RULE = lambda heading_text: heading_text.strip().startswith("§")  # noqa: E731


class LetterSectionsStayInsideTheSoul(unittest.TestCase):
    """MUTATIONS (verdict flips), each proven below by the test that applies it:

    * `_is_entry_section_heading` replaced by the old any-`§` rule: the letter
      is cut at its own `## §0`; the Argus shape stays green both ways.
    * `UNIFIED_ENTRY_SECTIONS` without "soul": the wrapper/letter join and the
      terminator both stop applying.
    * `UNIFIED_ENTRY_SECTIONS` widened to "intent": a work record's `## §Intent`
      runs on through its `## §Thesis`.
    """

    def test_a_letter_numbered_by_its_own_section_signs_is_returned_whole(self):
        check_letter_numbered_by_section_signs_is_whole(bi.extract_section)

    def test_duplicate_soul_headings_are_joined_wrapper_then_letter(self):
        check_wrapper_and_letter_are_joined(bi.extract_section)

    def test_the_argus_shape_stays_whole(self):
        check_argus_shape_is_whole(bi.extract_section)

    def test_other_section_sign_sections_keep_their_old_boundary(self):
        check_other_section_sign_sections_keep_their_boundary(bi.extract_section)

    def test_the_old_rule_reproduces_the_defect(self):
        """The fixture reaches the defect: with the old rule patched back in,
        the same entry yields a few characters of a ~500-character letter."""
        with mock.patch.object(bi, "_is_entry_section_heading", OLD_RULE):
            _, body = bi.extract_section(mindbridge_entry(_letter()), SOUL_TITLES)
        self.assertLess(len(body), 100, body)
        self.assertNotIn("## §3 —", body)

    # -- the controls: remove the mechanism, the verdict must flip ----------

    def test_control_old_terminator_makes_the_letter_check_fail(self):
        with mock.patch.object(bi, "_is_entry_section_heading", OLD_RULE):
            with self.assertRaises(AssertionError):
                check_letter_numbered_by_section_signs_is_whole(bi.extract_section)

    def test_control_the_argus_check_passes_with_the_mechanism_either_way(self):
        """Why the old rule exists: it must stay green under the old rule too,
        or the control above would be indicting the wrong thing."""
        with mock.patch.object(bi, "_is_entry_section_heading", OLD_RULE):
            check_argus_shape_is_whole(bi.extract_section)
        check_argus_shape_is_whole(bi.extract_section)

    def test_control_without_soul_in_the_set_the_join_check_fails(self):
        mutated = frozenset(bi.UNIFIED_ENTRY_SECTIONS - {"soul"})
        with mock.patch.object(bi, "UNIFIED_ENTRY_SECTIONS", mutated):
            with self.assertRaises(AssertionError):
                check_wrapper_and_letter_are_joined(bi.extract_section)

    def test_control_applying_the_rule_to_intent_breaks_the_work_record_check(self):
        with mock.patch.object(bi, "UNIFIED_ENTRY_SECTIONS", _OnlyContains("intent")):
            with self.assertRaises(AssertionError):
                check_other_section_sign_sections_keep_their_boundary(bi.extract_section)


# ---------------------------------------------------------------------------
# Real substrate. Skipped with a reason when the file is not in this checkout.
# ---------------------------------------------------------------------------

_SECTION_RE = re.compile(r"^##\s+§\s*(.*?)\s*$")


def independent_soul_slice(text: str):
    """The soul as a person reading the file would take it, WITHOUT the
    product's extractor: every line from a `## §Soul` heading to the next
    heading that opens one of the entry's own sections."""
    own = {"who you are now", "charter", "soul", "boot-extension", "status-notes", "lineage"}
    lines = text.splitlines()
    out, inside = [], False
    for line in lines:
        m = _SECTION_RE.match(line)
        if m:
            title = bi._norm_title("§" + m.group(1))
            if title == "soul":
                inside = True
                continue
            if title in own:
                inside = False
        if inside:
            out.append(line)
    return "\n".join(out).strip()


class RealEntries(unittest.TestCase):
    def test_cosmos_soul_is_whole_and_was_390_characters(self):
        entry = ROOT / "vault" / "agents" / "f94e5b32.md"
        if not entry.is_file():
            self.skipTest("vault/agents/f94e5b32.md is not in this checkout")
        text = entry.read_text(encoding="utf-8")
        expected = independent_soul_slice(text)
        _, body = bi.extract_section(text, SOUL_TITLES)
        self.assertEqual(expected, body.strip())
        self.assertGreater(len(body), 5000)
        self.assertIn("§7+", body)
        with mock.patch.object(bi, "_is_entry_section_heading", OLD_RULE):
            _, old_body = bi.extract_section(text, SOUL_TITLES)
        self.assertLess(len(old_body), 1000, "the old rule no longer reproduces the real defect")

    def test_every_real_unified_entry_matches_an_independent_reading(self):
        """The product's own path over every real record, against a reading that
        shares none of its code. Entries with a single `## §Soul` only: the
        join is proven on the fixture, this is the population check."""
        entries = sorted((ROOT / "vault" / "agents").glob("*.md"))
        checked = 0
        for path in entries:
            text = path.read_text(encoding="utf-8")
            if len(re.findall(r"(?m)^##\s+§\s*Soul\s*$", text)) != 1:
                continue
            with self.subTest(entry=path.name):
                found = bi.extract_section(text, ("soul",))
                self.assertIsNotNone(found)
                self.assertEqual(independent_soul_slice(text), found[1].strip())
                checked += 1
        if checked == 0:
            self.skipTest("no unified entry with a single `## §Soul` in this checkout")

    def test_boot_extension_reads_are_unchanged_for_every_entry(self):
        """boot_reads.py takes the declared boot reads from `§Boot-Extension`.
        The change must not move a single character of any entry's."""
        for path in sorted((ROOT / "vault" / "agents").glob("*.md")):
            text = path.read_text(encoding="utf-8")
            with self.subTest(entry=path.name):
                new = bi.extract_section(text, ("boot-extension",))
                with mock.patch.object(bi, "_is_entry_section_heading", OLD_RULE):
                    old = bi.extract_section(text, ("boot-extension",))
                self.assertEqual(old, new)


# ---------------------------------------------------------------------------
# The floor: a short soul is reported as short, loudly, and audit names it.
# ---------------------------------------------------------------------------

SHORT_SOUL = "I am a stub."
FULL_SOUL = ("This agent exists to read the primary source. " * 20).strip()


def make_shape_a_studio(tmp: Path, soul: str, with_boot_extension: bool = True) -> Path:
    root = tmp / "studio"
    for d in ("agents/sage", "vault/agents", "playbook-runs/agent-activation-sage-1-2026-10-03"):
        (root / d).mkdir(parents=True)
    (root / "agents" / "sage" / "sage-activation.md").write_text(
        "---\nagent: sage\nagent_uid: cccc0001\n---\n\n# Sage\n", encoding="utf-8"
    )
    entry = "---\nuid: cccc0001\nagent: sage\n---\n\n## §Charter\n\nCharter.\n\n## §Soul\n\n" + soul + "\n"
    if with_boot_extension:
        entry += "\n## §Boot-Extension\n\nBoot extension body.\n"
    entry += "\n## §Status-Notes\n\nStatus.\n"
    (root / "vault" / "agents" / "cccc0001.md").write_text(entry, encoding="utf-8")
    return root


def run_cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(CLI), *args], capture_output=True, text=True)


def journal_for(root: Path) -> Path:
    return root / "playbook-runs" / "agent-activation-sage-1-2026-10-03" / "run.jsonl"


def check_short_soul_is_reported_and_audited(root: Path):
    res = bi.resolve_soul(root, "sage")
    assert res.status == bi.STATUS_SHORT, res.status
    assert res.loaded, "a short soul must still load: a missing soul never halts a boot"
    journal = journal_for(root)
    journal.write_text(json.dumps({"event": "run_created", "agent": "sage"}) + "\n", encoding="utf-8")
    soul = run_cli("--vault-root", str(root), "soul", "--agent", "sage", "--run-journal", str(journal))
    assert soul.returncode == 0, soul.stderr
    assert "LOADED BUT SHORT" in soul.stdout, soul.stdout
    assert "may be truncated" in soul.stdout, soul.stdout
    with journal.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"event": "milestone_fired", "milestone": "Context Loaded"}) + "\n")
    audit = run_cli("--vault-root", str(root), "audit", "--run-journal", str(journal))
    assert audit.returncode == 0, audit.stderr
    assert "resolved_short" in audit.stdout, audit.stdout
    assert any("resolved_short" in f for f in rj.audit(journal).findings), "audit did not name it"


class ShortSoulFloor(unittest.TestCase):
    """MUTATION (verdict flips): set `lib/boot_identity.SOUL_MIN_CHARS` to 0 and
    `test_control_without_a_floor_a_short_soul_reports_resolved` shows the
    short-soul check failing: the stub is reported `resolved` again, and audit
    stays silent."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_a_short_soul_reports_resolved_short_and_audit_names_it(self):
        check_short_soul_is_reported_and_audited(make_shape_a_studio(self.tmp, SHORT_SOUL))

    def test_a_full_soul_is_still_plain_resolved_with_no_warning(self):
        root = make_shape_a_studio(self.tmp, FULL_SOUL)
        self.assertGreaterEqual(len(FULL_SOUL), bi.SOUL_MIN_CHARS)
        self.assertEqual(bi.STATUS_RESOLVED, bi.resolve_soul(root, "sage").status)
        out = run_cli("--vault-root", str(root), "soul", "--agent", "sage", "--no-journal").stdout
        self.assertIn("soul: LOADED —", out)
        self.assertNotIn("may be truncated", out)

    def test_a_redirect_stub_is_followed_and_is_not_short(self):
        """Talos's shape: a three-line `§Soul` stub pointing at a large
        `§Boot-Extension`. The soul is the extension, so no floor warning."""
        stub = "Soul is authored inline in §Boot-Extension. There is no separate soul file."
        text_ext = ("Inline soul text. " * 60)
        root = make_shape_a_studio(self.tmp, stub)
        entry = root / "vault" / "agents" / "cccc0001.md"
        entry.write_text(entry.read_text(encoding="utf-8").replace(
            "Boot extension body.", text_ext), encoding="utf-8")
        res = bi.resolve_soul(root, "sage")
        self.assertEqual(bi.STATUS_RESOLVED, res.status)
        self.assertIn("redirect", res.section or "")

    def test_a_stub_with_nothing_to_redirect_to_is_short(self):
        stub = "Soul is authored inline in §Boot-Extension. There is no separate soul file."
        root = make_shape_a_studio(self.tmp, stub, with_boot_extension=False)
        self.assertEqual(bi.STATUS_SHORT, bi.resolve_soul(root, "sage").status)

    def test_control_without_a_floor_a_short_soul_reports_resolved(self):
        root = make_shape_a_studio(self.tmp, SHORT_SOUL)
        with mock.patch.object(bi, "SOUL_MIN_CHARS", 0):
            with self.assertRaises(AssertionError):
                check_short_soul_is_reported_and_audited(root)

    def test_other_dispositions_are_not_newly_flagged_by_audit(self):
        """Scope guard: the audit still judges only the status it was taught
        about, so `not_resolved` and `resolved_placeholder` read as before."""
        journal = journal_for(make_shape_a_studio(self.tmp, FULL_SOUL))
        for status in (bi.STATUS_NOT_RESOLVED, bi.STATUS_PLACEHOLDER, bi.STATUS_RESOLVED):
            journal.write_text(json.dumps({"event": "run_created"}) + "\n", encoding="utf-8")
            rj.append_step_disposition(journal, "2.0", status, {}, "t")
            with journal.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"event": "milestone_fired", "milestone": "Context Loaded"}) + "\n")
            with self.subTest(status=status):
                self.assertEqual([], rj.audit(journal).findings)


if __name__ == "__main__":
    unittest.main()
