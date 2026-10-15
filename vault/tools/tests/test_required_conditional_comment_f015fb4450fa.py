#!/usr/bin/env python3
"""f015fb4450fa item 1 (Argus A215's job 4 for Talos T115): a Studio capsule's check names
an unwritten State Machine.

The capsule-definition template's State Machine comment reads
`<!-- REQUIRED for instance-type: ... -->`. The finder, lib/template_leg's
find_required_placeholders, matched only `<!-- REQUIRED: ... -->`, so tropo-check-one.py
passed a filled, locked Studio capsule whose states were never written (Orpheus O45's
reproduction; the same capsule with only Governance Rules put back to its comment FAILED).
The cure is in the finder, never in the template's words: the conditional form
`REQUIRED for <kind>:` is a required placeholder in a capsule whose own frontmatter
declares `capsule_kind: <kind>`, and in no other record. A `meta` or `convention` capsule
carries the same comment (the template is one file) and is left alone.

Every paired scenario runs the REAL tools in a scratch Studio, with the helpers of
test_studio_authored_types_f015219a69e7.py imported, not copied: the front door
(`tropo-mint-id.py --type capsule-definition`) scaffolds the draft, the test writes it,
the Studio's principal locks it, the registry is regenerated, and `tropo-check-one.py
<uid>` judges it.

  (a) instance-type, only State Machine left as its comment     named, FAIL
  (b) instance-type, only Governance Rules left as its comment  named, FAIL (the pair's other half)
  (c) meta, only State Machine left as its comment              not named, PASS
  (d) convention, the same                                      not named, PASS
  (e) instance-type, every comment written                      PASS
  and one test for each of the builder's mutants that (a) to (e) cannot see:
  (f) the conditional comment shares its line with text         named
  (g) `REQUIRED for meta:` in a meta capsule                    named; in an instance-type one, not
  (h) a meta capsule that omits State Machine and §Template     PASS (the required-heading use
      is not made to ask a meta capsule for a section it may omit)
  (i) the generic content checks count the markers as the finder reads them (library level:
      no tool prints this count for the capsule-definition leg)

CONTROLS. `python3 -B vault/tools/tests/test_required_conditional_comment_f015fb4450fa.py
--control <name>` copies the tools, the capsules and `.tropo/scripts` to a temporary
tree (the imported helper's own _copy_tree, plus this file), proves the named classes
green there UNMUTATED, applies the control's edit (its anchor asserted to occur exactly
once), and runs them again. It exits 1 (CAUGHT) only when they go red BY ASSERTION and
the failure text names the mechanism the edit removes; MISSED or VOID exits 0. The real
files are never edited, and their sha256 is re-read afterwards. `--list-controls` names
them.

Run with PYTHONPATH unset.
"""
from __future__ import annotations

import re
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

# The scratch-Studio helpers, the clean environment and the copy-tree for controls are the
# Studio-authored-types suite's own (its module sets the telemetry isolation and sys.path).
import test_studio_authored_types_f015219a69e7 as base  # noqa: E402

template_leg = base.template_leg
TOOLS = base.TOOLS
ROOT = base.ROOT
quoted = base.quoted
as_assertion = base.as_assertion

TYPE_NAME = "widget"
CAPSULE_REL = "vault/capsules/acme-labs-widget.capsule.md"
#: The template's own words, read by the test only to say which comment survived.
STATE_MACHINE_WORDS = "states, legal transitions, and the single legal BIRTH value"
GOVERNANCE_WORDS = "numbered, binding"
#: A REQUIRED comment in either form, as the fixture writer finds one to fill.
ANY_REQUIRED_COMMENT = re.compile(r"<!--\s*REQUIRED[^\n]*?-->")
WRITTEN = "Written in full."


def written(scaffold: str, *, keep: tuple = (), kind: str = "instance-type", lock: bool = True,
            bodies: dict | None = None, drop: tuple = ()) -> str:
    """The front door's scaffold, written: every REQUIRED comment (either form) replaced by
    prose except those under a heading named in `keep`; `capsule_kind` set to `kind`; the
    principal's lock recorded; each section in `bodies` given that body; each section in
    `drop` removed, heading and all."""
    lines, heading = [], None
    for line in scaffold.splitlines(keepends=True):
        if line.startswith("#"):
            heading = line.lstrip("#").strip()
        if heading not in keep:
            line = ANY_REQUIRED_COMMENT.sub(WRITTEN, line)
        lines.append(line)
    text = "".join(lines)
    text = base.replace_line(text, r"^capsule_kind: instance-type\b[^\n]*$", f"capsule_kind: {kind}")
    if lock:
        text = base.replace_line(text, r"^status: draft\b[^\n]*$",
                                 f"status: locked\nlocked_by: {base.PRINCIPAL}\nlocked_at: '{base.LOCKED_AT}'")
    for title, body in (bodies or {}).items():
        text, count = re.subn(rf"(^## {re.escape(title)}\n).*?(?=^## )",
                              lambda m: m.group(1) + body + "\n\n", text, count=1, flags=re.M | re.S)
        assert count == 1, f"no section {title!r} in the scaffold"
    for title in drop:
        text, count = re.subn(rf"^## {re.escape(title)}\n.*?(?=^## )", "", text, count=1, flags=re.M | re.S)
        assert count == 1, f"no section {title!r} in the scaffold"
    return text


def incomplete_lines(output: str) -> list:
    return [line for line in output.splitlines() if "INCOMPLETE" in line]


class StateMachineIsNamed(unittest.TestCase):
    """One scratch Studio for the class: the front door scaffolds `widget` once; each test
    writes its own variant of that capsule from the pristine scaffold, regenerates the
    registry (the capsule's bytes changed), and asks the real check-one."""

    @classmethod
    def setUpClass(cls):
        studio = base.Studio("f015fb4450fa", with_tools=True)
        cls.addClassCleanup(studio.close)
        steps = [("the registry", studio.generate), ("the index", studio.rebuild_index),
                 ("the entity name", lambda: studio.mint("--set-entity-name", "Acme Labs"))]
        for label, step in steps:
            done = step()
            if done.returncode != 0:
                raise RuntimeError(f"{label} refused:" + quoted(done.stdout + done.stderr))
        door = studio.mint("--type", "capsule-definition", "--title", TYPE_NAME, "--author", base.AUTHOR)
        if door.returncode != 0:
            raise RuntimeError("the front door refused:" + quoted(door.stderr))
        cls.studio = studio
        cls.uid = base.minted_uid(door)
        cls.capsule = studio.root / CAPSULE_REL
        cls.scaffold = cls.capsule.read_text(encoding="utf-8")
        if f"<!-- REQUIRED for instance-type: {STATE_MACHINE_WORDS}" not in cls.scaffold:
            raise RuntimeError("the front door's scaffold no longer carries the State Machine comment this "
                               "suite is about:" + quoted(cls.scaffold, 4000))

    def check(self, text: str):
        """Write the variant, regenerate the registry, and run the real check-one on it."""
        self.capsule.write_text(text, encoding="utf-8")
        generated = self.studio.generate()
        self.assertEqual(generated.returncode, 0, "the registry refused the variant:" + quoted(generated.stderr))
        return self.studio.check_one(self.uid)

    @as_assertion
    def test_a_instance_type_with_only_its_state_machine_unwritten_is_named_and_fails(self):
        done = self.check(written(self.scaffold, keep=("State Machine",)))
        named = [line for line in incomplete_lines(done.stdout) if STATE_MACHINE_WORDS in line]
        self.assertEqual((done.returncode, len(named)), (1, 1),
                         "check-one did not name the State Machine left as its REQUIRED comment in an "
                         "instance-type capsule (exit, lines naming it):" + quoted(done.stdout + done.stderr))

    @as_assertion
    def test_b_instance_type_with_only_its_governance_rules_unwritten_is_named_and_fails(self):
        done = self.check(written(self.scaffold, keep=("Governance Rules",)))
        named = [line for line in incomplete_lines(done.stdout) if GOVERNANCE_WORDS in line]
        self.assertEqual((done.returncode, len(named)), (1, 1),
                         "check-one did not name the Governance Rules left as its REQUIRED comment "
                         "(exit, lines naming it):" + quoted(done.stdout + done.stderr))
        self.assertEqual([line for line in done.stdout.splitlines() if STATE_MACHINE_WORDS in line], [],
                         "check-one named a State Machine that was written:" + quoted(done.stdout))

    def assert_not_named(self, kind: str):
        done = self.check(written(self.scaffold, keep=("State Machine",), kind=kind))
        self.assertEqual([line for line in done.stdout.splitlines() if STATE_MACHINE_WORDS in line], [],
                         f"check-one named the State Machine of a {kind} capsule, whose kind the conditional "
                         "comment does not bind:" + quoted(done.stdout))
        self.assertEqual(incomplete_lines(done.stdout), [], f"check-one names a placeholder in a {kind} capsule "
                         "whose only unwritten comment is the conditional one:" + quoted(done.stdout))
        return done

    @as_assertion
    def test_c_meta_capsule_carrying_the_conditional_comment_is_not_named(self):
        done = self.assert_not_named("meta")
        self.assertEqual(done.returncode, 0, "a meta capsule carrying only the conditional comment does not "
                         "pass:" + quoted(done.stdout + done.stderr))

    @as_assertion
    def test_d_convention_capsule_carrying_the_conditional_comment_is_not_named(self):
        # Not asserted: the exit. On main, before and after this change, a convention capsule
        # written from this scaffold fails INVALID-ENUM, because the scaffold's enum hint
        # (`# one of: instance-type | meta | convention — see ...`) is read with its trailing
        # words as the third value. A neighbouring defect, reported to Talos T115, not cured here.
        self.assert_not_named("convention")

    @as_assertion
    def test_e_a_fully_written_instance_type_capsule_passes(self):
        done = self.check(written(self.scaffold))
        self.assertEqual((done.returncode, incomplete_lines(done.stdout)), (0, []),
                         "a fully written instance-type capsule does not pass:" + quoted(done.stdout + done.stderr))
        self.assertNotIn("SKIP", done.stdout)

    @as_assertion
    def test_f_a_conditional_comment_that_shares_its_line_is_named(self):
        body = "States: open, then closed. <!-- REQUIRED for instance-type: the single legal BIRTH value -->"
        done = self.check(written(self.scaffold, bodies={"State Machine": body}))
        named = [line for line in incomplete_lines(done.stdout) if "the single legal BIRTH value" in line]
        self.assertEqual((done.returncode, len(named)), (1, 1),
                         "check-one did not name a conditional comment that shares its line with prose "
                         "(exit, lines naming it):" + quoted(done.stdout + done.stderr))

    META_ONLY = "1. Binding.\n<!-- REQUIRED for meta: why this meta capsule names no states -->"

    @as_assertion
    def test_g1_a_comment_for_meta_binds_a_meta_capsule(self):
        done = self.check(written(self.scaffold, kind="meta", bodies={"Governance Rules": self.META_ONLY}))
        named = [line for line in incomplete_lines(done.stdout) if "why this meta capsule names no states" in line]
        self.assertEqual((done.returncode, len(named)), (1, 1),
                         "check-one did not name a REQUIRED for meta comment in a meta capsule (exit, lines "
                         "naming it):" + quoted(done.stdout + done.stderr))

    @as_assertion
    def test_g2_a_comment_for_meta_does_not_bind_an_instance_type_capsule(self):
        done = self.check(written(self.scaffold, bodies={"Governance Rules": self.META_ONLY}))
        self.assertEqual((done.returncode, incomplete_lines(done.stdout)), (0, []),
                         "check-one named a REQUIRED for meta comment in an instance-type capsule:"
                         + quoted(done.stdout + done.stderr))

    @as_assertion
    def test_h_a_meta_capsule_that_omits_its_state_machine_and_template_passes(self):
        done = self.check(written(self.scaffold, kind="meta", drop=("State Machine", "§Template")))
        self.assertEqual((done.returncode, [line for line in done.stdout.splitlines() if "MISSING-SECTION" in line]),
                         (0, []),
                         "check-one asked a meta capsule for a section it may omit (capsule of capsules: meta "
                         "and convention kinds may omit State Machine and §Template):"
                         + quoted(done.stdout + done.stderr))


class GenericContentChecksCountTheConditionalForm(unittest.TestCase):
    """(i) Library level, because no tool prints this count for the capsule-definition leg
    (the eligibility report reads it for disabled types only). The generic content checks
    report the placeholders the finder sees in a leg's scaffold and the markers it does not
    see; both must be read by one rule, or the second goes negative."""

    @as_assertion
    def test_i_the_capsule_definition_legs_markers_are_counted_as_the_finder_reads_them(self):
        leg = template_leg.load_verifier_template(ROOT, "capsule-definition")
        checks = template_leg.generic_content_checks(leg)
        # The scaffold declares capsule_kind instance-type, so every REQUIRED comment in it binds.
        markers = len(ANY_REQUIRED_COMMENT.findall(leg.scaffold))
        counted = (any(STATE_MACHINE_WORDS in text for text in checks.placeholders), checks.unseen_markers)
        self.assertEqual(counted, (True, markers - len(checks.placeholders)),
                         "the generic content checks do not count the conditional markers as the finder reads "
                         f"them (State Machine seen, unseen_markers): {counted}, with {markers} REQUIRED "
                         f"comment(s) in the scaffold and {len(checks.placeholders)} seen: "
                         f"{list(checks.placeholders)}")


# ------------------------------------------------------------------ controls ---

LEG = "lib/template_leg.py"

#: The control the brief names, then the builder's own mutants: each a partial regression a
#: hand would make, applied to lib/template_leg.py in a temporary copy.
CONTROLS = {
    # The finder put back: the old pattern only.
    "finder-put-back": dict(
        edits=[(LEG, "    return _required_placeholder_texts(scannable, instance_text)\n",
                "    return [m.group(1) for m in REQUIRED_PLACEHOLDER_RE.finditer(scannable)]\n")],
        classes=["StateMachineIsNamed"],
        phrases=["check-one did not name the State Machine left as its REQUIRED comment"]),
    # M1: the conditional form accepted for every capsule kind.
    "every-kind": dict(
        edits=[(LEG, ' for m in conditional if m.group("kind") == kind]\n', " for m in conditional]\n")],
        classes=["StateMachineIsNamed"],
        phrases=["check-one named the State Machine of a meta capsule",
                 "check-one named the State Machine of a convention capsule"]),
    # M2: accepted only when the comment is on its own line.
    "own-line-only": dict(
        edits=[(LEG, '    r"<!--\\s*REQUIRED for (?P<kind>[a-z-]+):\\s*(?P<text>.*?)\\s*-->")\n',
                '    r"^[ \\t]*<!--\\s*REQUIRED for (?P<kind>[a-z-]+):\\s*(?P<text>.*?)\\s*-->[ \\t]*$", re.MULTILINE)\n')],
        classes=["StateMachineIsNamed"],
        phrases=["check-one did not name a conditional comment that shares its line"]),
    # M3: the kind read from the wrong key.
    "wrong-key": dict(
        edits=[(LEG, 'kind = _frontmatter_mapping(text, Path("record")).get("capsule_kind")\n',
                'kind = _frontmatter_mapping(text, Path("record")).get("kind")\n')],
        classes=["StateMachineIsNamed"],
        phrases=["check-one did not name the State Machine left as its REQUIRED comment"]),
    # M4: meta accepted and convention not.
    "meta-yes-convention-no": dict(
        edits=[(LEG, ' for m in conditional if m.group("kind") == kind]\n',
                ' for m in conditional if m.group("kind") == kind or kind == "meta"]\n')],
        classes=["StateMachineIsNamed"],
        phrases=["check-one named the State Machine of a meta capsule"]),
    # M5: the heading-required use switched to the conditional form, kind-blind (the inverse of the
    # brief's "left on the old pattern", which is this build's design: see the report).
    "heading-use-kind-blind": dict(
        edits=[(LEG, "                if REQUIRED_PLACEHOLDER_RE.search(chunk)\n                and not MINT_TOKEN_RE",
                "                if (REQUIRED_PLACEHOLDER_RE.search(chunk) or CONDITIONAL_REQUIRED_PLACEHOLDER_RE.search(chunk))\n"
                "                and not MINT_TOKEN_RE")],
        classes=["StateMachineIsNamed"],
        phrases=["check-one asked a meta capsule for a section it may omit"]),
    # M6: the literal `for instance-type` hard-coded, so another condition is silently ignored.
    "literal-instance-type": dict(
        edits=[(LEG, '    r"<!--\\s*REQUIRED for (?P<kind>[a-z-]+):',
                '    r"<!--\\s*REQUIRED for (?P<kind>instance-type):')],
        classes=["StateMachineIsNamed"],
        phrases=["check-one did not name a REQUIRED for meta comment in a meta capsule"]),
    # M7: the finder names the kind, not the comment's words.
    "names-the-kind": dict(
        edits=[(LEG, 'found += [(m.start(), m.group("text"))', 'found += [(m.start(), m.group(1))')],
        classes=["StateMachineIsNamed"],
        phrases=["check-one did not name the State Machine left as its REQUIRED comment"]),
    # M8: the unseen-marker count left on the old pattern.
    "unseen-on-old-pattern": dict(
        edits=[(LEG, "        unseen_markers=len(_required_placeholder_texts(leg.scaffold, leg.scaffold)) - len(seen),\n",
                "        unseen_markers=len(REQUIRED_PLACEHOLDER_RE.findall(leg.scaffold)) - len(seen),\n")],
        classes=["GenericContentChecksCountTheConditionalForm"],
        phrases=["the generic content checks do not count the conditional markers as the finder reads them"]),
}


def _copy_tree(dest: Path) -> Path:
    tools = base._copy_tree(dest)   # the tools, lib, capsules, .tropo/scripts and the imported suite
    shutil.copy2(Path(__file__).resolve(), tools / "tests" / Path(__file__).name)
    return tools


def _run_classes(tools: Path, classes) -> tuple:
    done = subprocess.run([sys.executable, "-B", str(tools / "tests" / Path(__file__).name), *classes, "-v"],
                          cwd=str(tools.parents[1]), capture_output=True, text=True,
                          env=base.clean_env(), timeout=3600)
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def run_control(name: str) -> int:
    spec = CONTROLS[name]
    originals = {rel: base._sha(TOOLS / rel) for rel, _old, _new in spec["edits"]}
    tmp = Path(tempfile.mkdtemp(prefix=f"f015fb4450fa-control-{name}-"))

    def _terminate(signum, _frame):
        raise SystemExit(128 + signum)

    previous = signal.signal(signal.SIGTERM, _terminate)
    try:
        tools = _copy_tree(tmp)
        rc, out = _run_classes(tools, spec["classes"])
        if rc != 0 or not re.search(r"^OK", out, re.MULTILINE):
            print(out[-4000:])
            print(f"CONTROL VOID {name}: {spec['classes']} is not green unmutated (exit {rc})")
            return 0
        ran = re.search(r"^Ran (\d+) test", out, re.MULTILINE)
        print(f"baseline: {', '.join(spec['classes'])} green unmutated, ran {ran.group(1) if ran else '?'}")
        for rel, old, new in spec["edits"]:
            target = tools / rel
            text = target.read_text(encoding="utf-8")
            hits = text.count(old)
            if hits != 1:
                print(f"CONTROL VOID {name}: the anchor is found {hits} times in {rel}, not once")
                return 0
            mutated = text.replace(old, new, 1)
            target.write_text(mutated, encoding="utf-8")
            if target.read_text(encoding="utf-8") != mutated or mutated == text:
                print(f"CONTROL VOID {name}: {rel} does not hold the mutation")
                return 0
            print(f"CONTROL APPLIED {name}: {rel}: {old.strip()[:120]!r} -> {new.strip()[:120]!r}")
        rc, out = _run_classes(tools, spec["classes"])
        print(out[-6000:])
        if rc == 0:
            print(f"MISSED {name}: {spec['classes']} stayed green with the mechanism removed")
            return 0
        failures = re.findall(r"^FAIL: (\S+)", out, re.MULTILINE)
        errors = re.findall(r"^ERROR: (\S+)", out, re.MULTILINE)
        if errors or not failures:
            print(f"CONTROL VOID {name}: red by error, not by assertion ({len(errors)} error(s))")
            return 0
        missing = [phrase for phrase in spec["phrases"] if phrase not in out]
        if missing:
            print(f"CONTROL VOID {name}: red, but not for the intended reason; missing {missing}")
            return 0
        print(f"CAUGHT {name}: {len(failures)} assertion failure(s): {', '.join(failures)}")
        for phrase in spec["phrases"]:
            said = next(line for line in out.splitlines() if phrase in line)
            print(f"  asserted: {said.strip()[:300]}")
        return 1
    finally:
        signal.signal(signal.SIGTERM, previous)
        shutil.rmtree(tmp, ignore_errors=True)
        for rel, digest in originals.items():
            now = base._sha(TOOLS / rel)
            print(f"original {rel}: {'untouched' if now == digest else 'CHANGED (restore it from git)'} "
                  f"(sha256 {now[:16]})")


if __name__ == "__main__":
    if "--list-controls" in sys.argv:
        for key, spec in CONTROLS.items():
            print(f"{key}: {', '.join(sorted({rel for rel, _o, _n in spec['edits']}))} -> {', '.join(spec['classes'])}")
        sys.exit(0)
    if "--control" in sys.argv:
        at = sys.argv.index("--control")
        name = sys.argv[at + 1] if len(sys.argv) > at + 1 else ""
        if name not in CONTROLS:
            print(f"unknown control {name!r}; known: {', '.join(CONTROLS)}")
            sys.exit(2)
        sys.exit(run_control(name))
    unittest.main(verbosity=2)
