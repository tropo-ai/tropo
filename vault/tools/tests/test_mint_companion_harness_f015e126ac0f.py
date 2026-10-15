"""f015e126ac0f phase 2: the box harness recognises a visible mint companion by the same role
rule, through the one registry reader.

Phase 1 cured release Step 10.0. The box's OWN harness, `.tropo/scripts/test-harness-check.py`,
still judged `vault/capsules/templates/person.template.md` by its own `extraction_scope:
argo-private` in check 6's sweep, so it failed the box. Argus A209's ruling (evt 2280): ONE
standard-library module, `vault/tools/lib/mint_registry_rows.py`, holds the registry's JSON load
and every shape check; `template_leg.load_mint_registry` and the box harness both call it, and
the harness loads it, with `lib/mint_companion.py`, BY PATH from the box it judges. The role rule
is Step 10.0's: the registry binds the path AND the file's sha256 equals the row's recorded
`mint_template_sha256`. An unreadable registry is a named refusal, never an exemption.

The harness cannot prove the box's registry byte-current (that needs the capsules' YAML), so a
row binds a path only when the path lies under the mint template home, vault/capsules/templates,
through the one companion_index Step 10.0 uses too (Argus A209's ruling on phase 2's residual):
a box registry edited by hand to bind a real private record at its exact sha256 binds nothing.

    cd vault/tools && python3 -m unittest tests.test_mint_companion_harness_f015e126ac0f -v

WHAT TURNS EACH TEST RED (tests/mutate_mint_companion_harness_f015e126ac0f.py --all):
  the harness ignores the companion index (the old behaviour) -> the bound template fails check
  6 again; a directory exemption -> the decoy and the unbound template pass; the sha check
  dropped -> an edited or tampered template passes; the path check dropped -> the bound bytes
  pass at any path; the symlink checks dropped -> a link at the bound path passes; an unreadable
  registry exempting every template -> a box with no usable registry passes; a registry-load
  failure left unsaid -> check 6 hides why it recognised nothing; template_leg parsing the
  registry itself again -> the rows stop coming from the shared reader; the mint modules loaded
  with bytecode on -> check 6 writes into the box it judges; the home test dropped -> a hand-bound
  private record passes; the home compared without its separator -> a directory named like the
  home passes.
"""
from __future__ import annotations

import ast
import contextlib
import hashlib
import importlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

LIB = TOOLS / "lib"
ROWS_READER = LIB / "mint_registry_rows.py"
CLASSIFIER = LIB / "mint_companion.py"
#: What check 6 loads from a box: the fenced reader, the tool reader, and the two mint modules.
BOX_LIBS = ("governed_path.py", "python_tool_frontmatter.py", "mint_registry_rows.py",
            "mint_companion.py")

harness = builder = ship_verdict = template_leg = None


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def setUpModule():
    """The tools load here, not at import: a release box collects every shipped test module
    in-box (Step 10b), and collecting this one must not run the build's own module code."""
    global harness, builder, ship_verdict, template_leg
    harness = _load("mint_companion_harness_f015e126ac0f_check",
                    ROOT / ".tropo" / "scripts" / "test-harness-check.py")
    builder = _load("mint_companion_harness_f015e126ac0f_builder", TOOLS / "tropo-build-release.py")
    ship_verdict = sys.modules["lib.ship_verdict"]
    template_leg = importlib.import_module("lib.template_leg")


CHECK6 = "no private/reference-only scope leaked into vault/files"
NAMED = "⚠ NOT JUDGED BY ITS OWN SCOPE"
UNRECOGNISED = "⚠ NO MINT COMPANION RECOGNISED"
TEMPLATES = "vault/capsules/templates"
PERSON_TEMPLATE = f"{TEMPLATES}/person.template.md"
PERSON_CAPSULE = "vault/capsules/tropo-person.capsule.md"
REGISTRY = "vault/capsules/mint-registry.json"
#: A real capsule and its companion, copied from this Studio: the fixture's registry binds them.
NOTE = ("vault/capsules/tropo-note.capsule.md", f"{TEMPLATES}/note.template.md")
MISSING = ("mint registry is missing at vault/capsules/mint-registry.json — regenerate it with "
           "`python3 vault/tools/tropo-generate-mint-registry.py`")

#: A person-like template: its frontmatter states argo-private, the default of what it mints.
PRIVATE_DEFAULT = "extraction_scope: argo-private   # records about people are private by default\n"
WHO = "<!-- REQUIRED: who this person is -->"
PERSON_SCAFFOLD = (
    "---\n"
    "uid: '<<MINT:uid>>'\n"
    "type: person\n"
    'title: "<<MINT:title>>"\n'
    "status: proposed\n"
    + PRIVATE_DEFAULT +
    "created: '<<MINT:date>>'\n"
    "created_by: <<MINT:author>>\n"
    "created_by_activation_uid: <<MINT:activation_uid>>\n"
    "capsule_version: '<<MINT:capsule_version>>'\n"
    "---\n\n# <<MINT:title>>\n\n## Who\n" + WHO + "\n"
)
#: The same template carrying a phrase Step 10 genericises, so the box's bytes differ from the
#: source's after sanitation, as they do for a real companion the sanitiser rewrites.
SANITISED_PERSON = PERSON_SCAFFOLD.replace(WHO, "<!-- REQUIRED: who this person is in the Studio -->")
#: Another private-default template, with bytes of its own.
INTERACTION_SCAFFOLD = PERSON_SCAFFOLD.replace("type: person", "type: interaction")
#: A directory whose name begins with the home's and which is not under it.
HOME_SIBLING = "vault/capsules/templates-evil/interaction.template.md"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def hand_bind(root: Path, *rels: str) -> None:
    """Edit `root`'s mint registry by hand: one more enabled row per path, binding the path at
    the sha256 of its bytes. It still parses; nothing in it is current against the capsules."""
    registry = root / REGISTRY
    value = json.loads(registry.read_text(encoding="utf-8"))
    for rel in rels:
        value["types"].append({
            "type": "hand-bound-" + rel.replace("/", "-"), "mint_mode": "human",
            "mint_template": rel, "mint_template_sha256": sha256((root / rel).read_bytes())})
    registry.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def record(uid: str, type_name: str, scope_lines: str) -> str:
    return f"---\nuid: {uid}\ntype: {type_name}\n{scope_lines}---\n\n# body\n"


def capsule(type_name: str, *, mode: str, template: str, digest: str) -> str:
    # status: locked, as every real minting capsule declares: since the Studio-types draft gate
    # (f015219a69e7 AC1 (c)) a tropo- capsule's mode holds only at locked or active, and a
    # fixture without a status mints nothing and binds no companion (argus-a212's types gate).
    lines = ["---", "uid: 'f015e126c002'", "type: capsule-definition", f"name: {type_name}",
             "version: '1.0'", "status: locked", f"mint_mode: {mode}"]
    if mode != "disabled":
        lines += [f"mint_template: {template}", "mint_template_version: '1.0'",
                  f"mint_template_sha256: '{digest}'", "mint_output_home: vault/files"]
    lines += ["extraction_scope: ship", "---", "", f"# {type_name} - Capsule Definition (fixture)", ""]
    return "\n".join(lines)


def studio(root: Path, *, person: str = PERSON_SCAFFOLD, person_mode: str = "human",
           registry: bool = True) -> None:
    """A tree holding the note capsule and template (real), a person-like capsule and its
    private-default template, and the registry the one generator writes over them."""
    (root / "vault" / "files").mkdir(parents=True, exist_ok=True)
    (root / TEMPLATES).mkdir(parents=True, exist_ok=True)
    for rel in NOTE:
        (root / rel).write_bytes((ROOT / rel).read_bytes())
    (root / PERSON_TEMPLATE).write_text(person, encoding="utf-8")
    (root / PERSON_CAPSULE).write_text(
        capsule("person", mode=person_mode, template=PERSON_TEMPLATE,
                digest=sha256(person.encode("utf-8"))), encoding="utf-8")
    if registry:
        (root / REGISTRY).write_bytes(template_leg.build_mint_registry_bytes(root))


def install_box_libs(root: Path) -> None:
    """Check 6's modules, from this tree into the box (the red-first run has no registry reader
    to copy, so a module this tree lacks is left out, as an older box would leave it out)."""
    lib = root / "vault" / "tools" / "lib"
    lib.mkdir(parents=True, exist_ok=True)
    for name in BOX_LIBS:
        if (LIB / name).is_file():
            shutil.copy2(LIB / name, lib / name)


def check6(root: Path) -> dict:
    results, _stats = harness.run_checks(root)
    found = [r for r in results if r["check"] == CHECK6]
    assert len(found) == 1, "fixture premise: check 6 runs, once, by its name"
    return found[0]


_PARTS = ("LEAKED: ", "NOT-SHIP: ", "UNREADABLE, not clean: ", NAMED, UNRECOGNISED)


def part(detail: str, label: str) -> str:
    """One named part of check 6's detail, or "": a path must be named in the RIGHT part."""
    start = detail.find(label)
    if start < 0:
        return ""
    ends = [detail.find("; " + other, start) for other in _PARTS if other != label]
    ends = [end for end in ends if end > start]
    return detail[start:min(ends)] if ends else detail[start:]


class _Box(unittest.TestCase):
    """A release-shaped box: check 6's four modules from this tree, vault/files with one ship
    entry, the note and person capsules and their templates, and the registry over them."""

    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix="mint-companion-harness-f015e126ac0f-")).resolve()
        self.addCleanup(shutil.rmtree, self.work, True)
        self.root = self.work / "box"
        studio(self.root)
        install_box_libs(self.root)
        self.plant("vault/files/f015e126e001.md",
                   record("f015e126e001", "note", "extraction_scope: ship\n"))

    def plant(self, rel: str, data) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, bytes):
            path.write_bytes(data)
        else:
            path.write_text(data, encoding="utf-8")
        return path

    def check6(self) -> dict:
        return check6(self.root)

    def sweep(self) -> dict:
        return harness.private_scope_sweep(self.root, harness._box_fenced_reader(self.root)[0])

    def assert_fails_by_name(self, rel: str, where: str = "LEAKED: ") -> dict:
        """Check 6 fails, names `rel` where it belongs, and never names it a companion."""
        result = self.check6()
        self.assertFalse(result["ok"], result)
        self.assertIn(rel, part(result["detail"], where), result["detail"])
        self.assertNotIn(rel, part(result["detail"], NAMED), f"{rel} is never named a companion")
        return result


class ABoundCompanionPasses(_Box):
    """The bound, sha-matching private-default template is not judged by its own scope, and
    check 6 names it, with every other companion, in its detail."""

    def test_a_bound_sha_matching_private_default_template_passes_and_is_named(self):
        result = self.check6()
        self.assertTrue(result["ok"], result)
        named = part(result["detail"], NAMED)
        self.assertIn(f"{NAMED}, 2 visible mint companion(s), each bound by the box's mint "
                      f"registry at its recorded sha256", named)
        self.assertTrue(named.endswith(f": {NOTE[1]}, {PERSON_TEMPLATE}"), named)
        self.assertNotIn(UNRECOGNISED, result["detail"])
        # The clean wording is kept; a companion is named, not counted as examined.
        self.assertTrue(result["detail"].startswith(
            "clean (1 entries, each read to its closing fence; 2 governed records elsewhere in "
            "the box, none argo-private)"), result["detail"])
        self.assertEqual(self.sweep().get("companions"), [NOTE[1], PERSON_TEMPLATE])

    def test_a_companion_beside_a_leak_is_named_and_the_leak_still_fails(self):
        """The verdict logic is unchanged: a private record elsewhere fails check 6, and the
        companion is still named, apart from the leak."""
        leak = "vault/skills/f015e126e002.md"
        self.plant(leak, record("f015e126e002", "person", "extraction_scope: argo-private\n"))
        result = self.assert_fails_by_name(leak)
        self.assertNotIn(PERSON_TEMPLATE, part(result["detail"], "LEAKED: "))
        self.assertIn(PERSON_TEMPLATE, part(result["detail"], NAMED))


class EverythingElseFailsCheck6AsBefore(_Box):
    """Paired negatives: each still fails check 6 by name, and none is named a companion."""

    def test_a_private_person_record_at_a_template_like_path_fails(self):
        decoy = f"{TEMPLATES}/decoy.template.md"
        self.plant(decoy, record("f015e126e003", "person", "extraction_scope: argo-private\n"))
        self.assert_fails_by_name(decoy)

    def test_an_unbound_template_in_the_templates_directory_fails(self):
        orphan = f"{TEMPLATES}/orphan.template.md"
        self.plant(orphan, PERSON_SCAFFOLD.replace("type: person", "type: orphan"))
        self.assert_fails_by_name(orphan)

    def test_a_bound_template_edited_so_its_sha_differs_fails(self):
        template = self.root / PERSON_TEMPLATE
        template.write_bytes(template.read_bytes() + b"\nEdited after the registry recorded its hash.\n")
        self.assert_fails_by_name(PERSON_TEMPLATE)

    def test_the_bound_bytes_at_another_path_fail(self):
        same = (self.root / PERSON_TEMPLATE).read_bytes()
        elsewhere = (f"{TEMPLATES}/person-copy.template.md", "vault/skills/f015e126e004.md")
        for rel in elsewhere:
            self.plant(rel, same)
        for rel in elsewhere:
            self.assert_fails_by_name(rel)

    def test_a_symlink_at_the_bound_path_to_a_private_record_with_its_bytes_fails(self):
        """The link's target lies outside the box, so only the link itself can be judged."""
        template = self.root / PERSON_TEMPLATE
        target = self.work / "outside" / "f015e126e005.md"
        target.parent.mkdir()
        target.write_bytes(template.read_bytes())
        template.unlink()
        template.symlink_to(target)
        self.assertTrue(template.is_file(), "fixture premise: the bound path reads the bytes")
        self.assert_fails_by_name(PERSON_TEMPLATE)

    def test_a_symlinked_directory_above_the_bound_path_fails(self):
        templates = self.root / TEMPLATES
        moved = self.root / "vault" / "capsules" / "templates-elsewhere"
        templates.rename(moved)
        templates.symlink_to(moved, target_is_directory=True)
        self.assertTrue((self.root / PERSON_TEMPLATE).is_file(),
                        "fixture premise: the bound path still reaches the bytes")
        result = self.assert_fails_by_name("vault/capsules/templates-elsewhere/person.template.md")
        self.assertNotIn(PERSON_TEMPLATE, part(result["detail"], NAMED))

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads a mode-000 file")
    def test_an_unreadable_bound_template_fails_as_unreadable(self):
        template = self.root / PERSON_TEMPLATE
        os.chmod(template, 0)
        self.addCleanup(os.chmod, template, 0o644)
        self.assertFalse(os.access(template, os.R_OK), "fixture premise: the file cannot be read")
        result = self.assert_fails_by_name(PERSON_TEMPLATE, "UNREADABLE, not clean: ")
        self.assertIn(f"{PERSON_TEMPLATE} (cannot be read (PermissionError))", result["detail"])


class ARegistryOrModuleItCannotUseRecognisesNothing(_Box):
    """Nothing is a companion, the bound template fails check 6 by its own scope, and the
    detail names why, quoting the reason, with no machine path in it (the detail ships)."""

    def recognises_nothing_because(self, *reasons: str) -> str:
        result = self.assert_fails_by_name(PERSON_TEMPLATE)
        said = part(result["detail"], UNRECOGNISED)
        self.assertTrue(said, f"check 6 says why it recognised no companion: {result['detail']}")
        for reason in reasons:
            self.assertIn(reason, said)
        self.assertTrue(said.endswith(", so every template was judged by its own scope"), said)
        self.assertNotIn(str(self.work), result["detail"], "the detail ships: no machine path")
        self.assertEqual(self.sweep().get("companions"), [])
        return said

    def test_a_missing_registry_recognises_nothing_and_says_so(self):
        (self.root / REGISTRY).unlink()
        self.recognises_nothing_because("the box's mint registry could not be read "
                                        f"(MintRegistryError: {MISSING})")

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads a mode-000 file")
    def test_an_unreadable_registry_recognises_nothing_and_says_so(self):
        registry = self.root / REGISTRY
        os.chmod(registry, 0)
        self.addCleanup(os.chmod, registry, 0o644)
        self.recognises_nothing_because(
            "mint registry at vault/capsules/mint-registry.json is unreadable: ",
            "Permission denied", "<box>/vault/capsules/mint-registry.json")

    def test_a_registry_that_is_not_json_recognises_nothing_and_says_so(self):
        (self.root / REGISTRY).write_text("{not json", encoding="utf-8")
        self.recognises_nothing_because(
            "mint registry at vault/capsules/mint-registry.json is unreadable: Expecting property name")

    def test_a_registry_of_another_schema_recognises_nothing_and_says_so(self):
        (self.root / REGISTRY).write_text('{"schema_version": 1, "types": []}', encoding="utf-8")
        self.recognises_nothing_because("has an unsupported schema_version")

    def test_a_box_without_the_registry_reader_recognises_nothing_and_says_so(self):
        (self.root / "vault" / "tools" / "lib" / "mint_registry_rows.py").unlink(missing_ok=True)
        self.recognises_nothing_because(
            "the box's mint registry reader (vault/tools/lib/mint_registry_rows.py) is absent")

    def test_a_box_without_the_classifier_recognises_nothing_and_says_so(self):
        (self.root / "vault" / "tools" / "lib" / "mint_companion.py").unlink()
        self.recognises_nothing_because(
            "the box's mint companion classifier (vault/tools/lib/mint_companion.py) is absent")

    def test_a_registry_reader_that_fails_to_load_is_named(self):
        self.plant("vault/tools/lib/mint_registry_rows.py", "import a_module_no_box_ships\n")
        self.recognises_nothing_because("mint_registry_rows.py) is present and failed to load "
                                        "(ModuleNotFoundError")

    def test_a_classifier_without_its_rule_is_named(self):
        self.plant("vault/tools/lib/mint_companion.py", "def companion_index(rows):\n    return {}\n")
        self.recognises_nothing_because(
            "mint_companion.py) is present and loads, but has no is_visible_mint_companion")


class ARowBindsOnlyInTheMintTemplateHome(_Box):
    """Argus A209's ruling on phase 2's residual. The harness has no byte-current proof, so a
    box registry edited by hand could bind ANY file at its exact sha256 and so exempt it. A row
    binds a path only when the path lies under the mint template home. Not a directory
    exemption: a file in the home that no row binds, or whose bytes differ, fails as before
    (EverythingElseFailsCheck6AsBefore). The census of vault/files consults no companion, so a
    row never exempted an entry there (the last test pins that); the sweep covers the rest."""

    RECORD = "vault/skills/f015e126e020.md"
    #: A real private person record, at a path outside the home.
    PRIVATE_PERSON = record("f015e126e020", "person", "extraction_scope: argo-private\n")

    def assert_the_rows_were_read(self, result: dict) -> None:
        self.assertNotIn(UNRECOGNISED, result["detail"],
                         "fixture premise: check 6 read the hand-edited registry")

    def test_a_row_binding_a_private_person_record_outside_the_home_fails_check6(self):
        self.plant(self.RECORD, self.PRIVATE_PERSON)
        hand_bind(self.root, self.RECORD)
        result = self.assert_fails_by_name(self.RECORD)
        self.assert_the_rows_were_read(result)
        self.assertEqual(self.sweep().get("companions"), [NOTE[1], PERSON_TEMPLATE])

    def test_a_row_binding_a_file_in_a_directory_named_like_the_home_fails_check6(self):
        """`vault/capsules/templates-evil/` begins with the home's name and is not under it."""
        self.plant(HOME_SIBLING, INTERACTION_SCAFFOLD)
        hand_bind(self.root, HOME_SIBLING)
        result = self.assert_fails_by_name(HOME_SIBLING)
        self.assert_the_rows_were_read(result)
        self.assertEqual(self.sweep().get("companions"), [NOTE[1], PERSON_TEMPLATE])

    def test_a_row_binding_a_template_inside_the_home_still_passes(self):
        """The paired positive: the same hand-edited row, a path in the home."""
        inside = f"{TEMPLATES}/interaction.template.md"
        self.plant(inside, INTERACTION_SCAFFOLD)
        hand_bind(self.root, inside)
        result = self.check6()
        self.assertTrue(result["ok"], result)
        self.assert_the_rows_were_read(result)
        self.assertTrue(part(result["detail"], NAMED).endswith(
            f": {inside}, {NOTE[1]}, {PERSON_TEMPLATE}"), result["detail"])

    def test_a_row_never_exempted_a_vault_files_entry(self):
        """Green before this cure and after it: check 6's census of vault/files reads every
        entry's own scope and consults no companion."""
        entry = "vault/files/f015e126e022.md"
        self.plant(entry, record("f015e126e022", "person", "extraction_scope: argo-private\n"))
        hand_bind(self.root, entry)
        result = self.assert_fails_by_name("f015e126e022.md")
        self.assert_the_rows_were_read(result)


class _Built(unittest.TestCase):
    """A source tree, a box, and the real verdict gate armed over them, as
    test_mint_companion_f015e126ac0f arms it. No named allowance is set."""

    KEPT = ("SHIP_RESOLVER", "SHIP_CENSUS", "PACKED_SCOPES", "DRY_RUN", "PACKED_PRIVATE_ALLOWED",
            "PACKED_PRIVATE_ALLOWANCE", "PACKED_COMPANIONS", "_COMPANION_INDEXES")

    def setUp(self):
        for name in self.KEPT:
            self.addCleanup(setattr, builder, name, getattr(builder, name))
        builder.DRY_RUN = False
        builder.PACKED_PRIVATE_ALLOWED, builder.PACKED_PRIVATE_ALLOWANCE = frozenset(), ""
        self.work = Path(tempfile.mkdtemp(prefix="mint-companion-built-f015e126ac0f-")).resolve()
        self.addCleanup(shutil.rmtree, self.work, True)
        self.source, self.box = self.work / "source", self.work / "box"
        self.box.mkdir()

    def arm(self):
        resolver = ship_verdict.ShipVerdictResolver.from_sources(manifest_rows=[
            ("vault/capsules/", ship_verdict.SHIP_AS_IS, None),
            ("vault/files/", ship_verdict.SHIP_AS_IS, None),
            ("vault/skills/", ship_verdict.SHIP_AS_IS, None),
        ])
        with contextlib.redirect_stdout(io.StringIO()):
            builder.init_ship_verdicts(self.source, resolver=resolver)

    def ship(self, *rels: str) -> None:
        for rel in rels:
            builder.copy_file(str(self.source / rel), str(self.box / rel),
                              source_tree=str(self.source))
            self.assertTrue((self.box / rel).is_file(), f"fixture premise: the gate ships {rel}")

    def sanitised_box(self) -> bytes:
        """Pack the person template that Step 10 rewrites, run Step 10 whole, and return the
        box's template bytes: Step 10.0 first, on the source bytes, then the rewrite, the box
        capsule's re-pin and the box registry's regeneration."""
        studio(self.source, person=SANITISED_PERSON)
        self.arm()
        self.ship(*NOTE, PERSON_CAPSULE, PERSON_TEMPLATE, REGISTRY)
        (self.box / "vault" / "files").mkdir(parents=True, exist_ok=True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            try:
                builder.step_10_sanitize_argo_identity(str(self.box))
            except SystemExit as stop:
                self.fail(f"fixture premise: Step 10 completes (exit {stop.code}):\n{out.getvalue()}")
        boxed = (self.box / PERSON_TEMPLATE).read_bytes()
        self.assertNotEqual(boxed, (self.source / PERSON_TEMPLATE).read_bytes(),
                            "fixture premise: the sanitiser rewrote the box's template")
        rows = template_leg.load_mint_registry(self.box)
        self.assertEqual(next(row for row in rows if row["type"] == "person")["mint_template_sha256"],
                         sha256(boxed), "fixture premise: Step 10 re-pinned the box's registry")
        install_box_libs(self.box)
        return boxed


class TheSanitisedBoxIsJudgedByItsOwnRegistry(_Built):
    """Step 10 runs Step 10.0 on the source bytes, then rewrites some companions, re-pins each
    changed one in the BOX capsule and regenerates the BOX registry, so at harness time the
    box's registry describes the box's bytes."""

    def test_a_template_the_sanitiser_rewrote_and_re_pinned_is_recognised(self):
        self.sanitised_box()
        result = check6(self.box)
        self.assertTrue(result["ok"], result)
        self.assertIn(PERSON_TEMPLATE, part(result["detail"], NAMED))

    def test_a_template_tampered_after_the_pin_is_not_recognised(self):
        boxed = self.sanitised_box()
        (self.box / PERSON_TEMPLATE).write_bytes(boxed + b"\nTampered after Step 10 pinned it.\n")
        result = check6(self.box)
        self.assertFalse(result["ok"], result)
        self.assertIn(PERSON_TEMPLATE, part(result["detail"], "LEAKED: "), result["detail"])
        self.assertNotIn(PERSON_TEMPLATE, part(result["detail"], NAMED))
        self.assertIn(NOTE[1], part(result["detail"], NAMED), "the untouched companion is still named")


class TheHarnessAndTheBuilderAgree(_Built):

    def test_the_harness_recognises_what_step_10_0_recognises(self):
        """Over one packed box: two bound templates, a decoy at a template-like path, an unbound
        template, and the bound bytes at another path. The builder judges the source tree with
        its registry; the harness judges the box with the box's registry, which is the same."""
        studio(self.source)
        decoy, orphan, copy = (f"{TEMPLATES}/decoy.template.md", f"{TEMPLATES}/orphan.template.md",
                               "vault/skills/f015e126e010.md")
        (self.source / decoy).write_text(
            record("f015e126e011", "person", "extraction_scope: argo-private\n"), encoding="utf-8")
        (self.source / orphan).write_text(PERSON_SCAFFOLD.replace("type: person", "type: orphan"),
                                          encoding="utf-8")
        (self.source / copy).parent.mkdir(parents=True)
        (self.source / copy).write_bytes((self.source / PERSON_TEMPLATE).read_bytes())
        self.arm()
        self.ship(*NOTE, PERSON_CAPSULE, PERSON_TEMPLATE, REGISTRY, decoy, orphan, copy)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), \
                self.assertRaises(SystemExit):
            builder.refuse_private_records_packed(str(self.box))   # the three others refuse it
        box = os.path.realpath(self.box)
        built = sorted(os.path.relpath(os.path.realpath(dst), box).replace(os.sep, "/")
                       for dst in builder.PACKED_COMPANIONS)
        self.assertEqual(built, [NOTE[1], PERSON_TEMPLATE],
                         "fixture premise: Step 10.0 recognises the two bound templates")
        install_box_libs(self.box)
        swept = harness.private_scope_sweep(self.box, harness._box_fenced_reader(self.box)[0])
        self.assertEqual(swept.get("companions", []), built)
        self.assertEqual(sorted(path for path, _scope in swept["private"]), sorted([copy, decoy, orphan]))

    def test_both_bind_only_in_the_home_through_one_companion_index(self):
        """One registry edited by hand to bind a private record and a file beside the home, each
        at its exact sha256, read on BOTH sides through the one reader with no byte-current
        proof (the builder's template_leg has its proof taken out here; the harness never had
        one). Step 10.0 and check 6 recognise the same two templates, through the one
        companion_index, and neither exempts either bound file."""
        studio(self.source)
        private = "vault/skills/f015e126e021.md"
        (self.source / private).parent.mkdir(parents=True)
        (self.source / private).write_text(
            record("f015e126e021", "person", "extraction_scope: argo-private\n"), encoding="utf-8")
        (self.source / HOME_SIBLING).parent.mkdir(parents=True)
        (self.source / HOME_SIBLING).write_text(INTERACTION_SCAFFOLD, encoding="utf-8")
        hand_bind(self.source, private, HOME_SIBLING)
        real = builder._load_vault_lib

        def load(name, file_name):
            module = real(name, file_name)
            if file_name == "template_leg.py":
                module.load_mint_registry = (
                    lambda root: module._registry_rows.read_registry(root)[0])
            return module

        self.arm()
        with patch.object(builder, "_load_vault_lib", load):
            self.ship(*NOTE, PERSON_CAPSULE, PERSON_TEMPLATE, REGISTRY, private, HOME_SIBLING)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            try:
                builder.refuse_private_records_packed(str(self.box))
            except SystemExit:
                pass
        self.assertNotIn("NO MINT COMPANION RECOGNISED", out.getvalue(),
                         "fixture premise: Step 10.0 read the hand-edited rows")
        box = os.path.realpath(self.box)
        built = sorted(os.path.relpath(os.path.realpath(dst), box).replace(os.sep, "/")
                       for dst in builder.PACKED_COMPANIONS)
        self.assertEqual(built, [NOTE[1], PERSON_TEMPLATE], out.getvalue())
        self.assertIn("Build REFUSED", out.getvalue())
        install_box_libs(self.box)
        swept = harness.private_scope_sweep(self.box, harness._box_fenced_reader(self.box)[0])
        self.assertEqual(swept.get("no_companion"), "", "fixture premise: check 6 read the rows")
        self.assertEqual(swept.get("companions", []), built)
        self.assertEqual(sorted(path for path, _scope in swept["private"]),
                         sorted([HOME_SIBLING, private]))


class TheOneReader(unittest.TestCase):
    """lib/mint_registry_rows is the one reader: template_leg calls it, its refusals keep
    template_leg's texts, and it runs on the standard library alone."""

    def setUp(self):
        self.assertTrue(ROWS_READER.is_file(),
                        "lib/mint_registry_rows.py, the one mint registry reader, is missing")
        self.reader = importlib.import_module("lib.mint_registry_rows")

    def test_template_leg_returns_the_rows_the_shared_reader_reads(self):
        """Over this Studio's real registry, in both ways template_leg is loaded: as
        lib.template_leg, and by path as the release builder loads it."""
        rows, raw = self.reader.read_registry(ROOT)
        self.assertGreater(len(rows), 0, "fixture premise: this Studio's registry has rows")
        self.assertEqual(raw, (ROOT / REGISTRY).read_bytes())
        self.assertEqual(template_leg.load_mint_registry(ROOT), rows)
        by_path = builder._load_vault_lib("mint_companion_harness_f015e126ac0f_template_leg",
                                          "template_leg.py")
        self.assertEqual(by_path.load_mint_registry(ROOT), rows)

    def test_template_leg_calls_the_shared_reader(self):
        """The rows and the refusal both come from read_registry: a load_mint_registry that
        parses the registry itself returns the file's rows, not these."""
        rows, raw = self.reader.read_registry(ROOT)
        marked = [dict(row, read_by="the shared reader") for row in rows]
        with patch.object(self.reader, "read_registry", return_value=(marked, raw)):
            self.assertEqual(template_leg.load_mint_registry(ROOT), marked)
        refusal = self.reader.MintRegistryError("a refusal only the shared reader raises")
        with patch.object(self.reader, "read_registry", side_effect=refusal), \
                self.assertRaises(template_leg.TemplateLegError) as raised:
            template_leg.load_mint_registry(ROOT)
        self.assertEqual(str(raised.exception), "a refusal only the shared reader raises")

    def test_the_public_names_are_the_shared_readers(self):
        self.assertIs(template_leg.MINT_REGISTRY_REL, self.reader.MINT_REGISTRY_REL)
        self.assertIs(template_leg.MINT_MODES, self.reader.MINT_MODES)
        self.assertEqual(template_leg.MINT_REGISTRY_SCHEMA_VERSION,
                         self.reader.MINT_REGISTRY_SCHEMA_VERSION)
        self.assertEqual(template_leg.MINT_REGISTRY_REL.as_posix(), REGISTRY)

    #: (what the registry is, its bytes or a maker, the refusal's text or its start). The texts
    #: are the ones template_leg.load_mint_registry raised at 82fd6d990, before the shared reader.
    REFUSALS = (
        ("missing", None, MISSING),
        ("a directory", "directory", MISSING),
        ("a symlink", "symlink", MISSING),
        ("not JSON", b"{not json",
         "mint registry at vault/capsules/mint-registry.json is unreadable: Expecting property name"),
        ("not UTF-8", b"\xff",
         "mint registry at vault/capsules/mint-registry.json is unreadable: 'utf-8' codec can't decode"),
        ("a list", b"[]",
         "mint registry at vault/capsules/mint-registry.json has an unsupported schema_version"),
        ("schema 1", b'{"schema_version": 1, "types": []}',
         "mint registry at vault/capsules/mint-registry.json has an unsupported schema_version"),
        ("no types", b'{"schema_version": 2}',
         "mint registry at vault/capsules/mint-registry.json has no types list"),
        ("a row without a type", b'{"schema_version": 2, "types": [{"mint_mode": "human"}]}',
         "mint registry at vault/capsules/mint-registry.json has a malformed type row"),
        ("a type twice, before a bad mode", b'{"schema_version": 2, "types": [{"type": "a", '
         b'"mint_mode": "human"}, {"type": "a", "mint_mode": "sometimes"}]}',
         "mint registry has duplicate type 'a'"),
        ("a bad mode", b'{"schema_version": 2, "types": [{"type": "a", "mint_mode": "sometimes"}]}',
         "mint registry type 'a' has invalid mint_mode"),
    )

    def test_every_refusal_keeps_its_text_and_order(self):
        for name, data, text in self.REFUSALS:
            with self.subTest(registry=name):
                work = Path(tempfile.mkdtemp(prefix="mint-registry-rows-f015e126ac0f-")).resolve()
                self.addCleanup(shutil.rmtree, work, True)
                path = work / REGISTRY
                path.parent.mkdir(parents=True)
                if data == "directory":
                    path.mkdir()
                elif data == "symlink":
                    real = work / "elsewhere.json"
                    real.write_bytes(b'{"schema_version": 2, "types": []}')
                    path.symlink_to(real)
                elif data is not None:
                    path.write_bytes(data)
                with self.assertRaises(template_leg.TemplateLegError) as leg:
                    template_leg.load_mint_registry(work)
                with self.assertRaises(self.reader.MintRegistryError) as shared:
                    self.reader.read_registry(work)
                self.assertTrue(str(leg.exception).startswith(text), str(leg.exception))
                self.assertEqual(str(shared.exception), str(leg.exception))

    def test_the_byte_current_proof_stays_in_template_leg(self):
        """A registry stale by another capsule is well-formed: the shared reader returns its
        rows, and template_leg refuses it as stale."""
        work = Path(tempfile.mkdtemp(prefix="mint-registry-rows-stale-f015e126ac0f-")).resolve()
        self.addCleanup(shutil.rmtree, work, True)
        studio(work)
        note = work / NOTE[0]
        note.write_bytes(note.read_bytes() + b"\nA line the registry predates.\n")
        rows, _raw = self.reader.read_registry(work)
        self.assertIn("person", [row["type"] for row in rows])
        with self.assertRaises(template_leg.TemplateLegError) as stale:
            template_leg.load_mint_registry(work)
        self.assertEqual(str(stale.exception), "mint registry at vault/capsules/mint-registry.json "
                                               "is stale; regenerate it before listing or minting")


def _is_standard_library(name: str) -> bool:
    if name == "__future__" or name in sys.builtin_module_names:
        return True
    known = getattr(sys, "stdlib_module_names", None)   # Python 3.10 and later
    if known is not None:
        return name in known
    spec = importlib.util.find_spec(name)
    origin = getattr(spec, "origin", None)
    if origin in ("built-in", "frozen"):
        return True
    stdlib = os.path.realpath(sysconfig.get_paths()["stdlib"])
    return bool(origin) and "site-packages" not in origin and \
        os.path.realpath(origin).startswith(stdlib + os.sep)


class BothModulesRunOnTheStandardLibraryAlone(unittest.TestCase):
    """The box harness loads both from a stranger's box, on the standard library alone."""

    def setUp(self):
        self.assertTrue(ROWS_READER.is_file(),
                        "lib/mint_registry_rows.py, the one mint registry reader, is missing")

    def test_their_imports_are_the_standard_librarys(self):
        for path in (ROWS_READER, CLASSIFIER):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            imported = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imported |= {alias.name.split(".")[0] for alias in node.names}
                elif isinstance(node, ast.ImportFrom):
                    self.assertEqual(node.level, 0, f"{path.name} makes a relative import")
                    imported.add(node.module.split(".")[0])
            self.assertFalse(imported & {"yaml", "lib"}, f"{path.name} imports {imported}")
            for name in sorted(imported):
                self.assertTrue(_is_standard_library(name),
                                f"{path.name} imports {name!r}, which is not standard library")

    def test_both_load_and_read_this_studios_registry_in_isolated_mode(self):
        """`-I -S`: no site-packages, no user site, no PYTHONPATH, no Studio lib on the path."""
        probe = ("import importlib.util, sys\n"
                 "def load(name, path):\n"
                 "    spec = importlib.util.spec_from_file_location(name, path)\n"
                 "    module = importlib.util.module_from_spec(spec)\n"
                 "    spec.loader.exec_module(module)\n"
                 "    return module\n"
                 "reader, classifier = load('rows', sys.argv[1]), load('mc', sys.argv[2])\n"
                 "rows, raw = reader.read_registry(sys.argv[3])\n"
                 "print(len(classifier.companion_index(rows)), 'bound')\n")
        enabled = sum(1 for row in template_leg.load_mint_registry(ROOT) if row["mint_mode"] != "disabled")
        done = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", probe, str(ROWS_READER),
                               str(CLASSIFIER), str(ROOT)],
                              cwd=tempfile.gettempdir(), capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, f"{enabled} bound"), done.stderr)


class TheCheckWritesNothingIntoTheBox(_Box):

    def test_loading_the_mint_modules_leaves_no_bytecode(self):
        """As for the box's two readers (test_harness_check_scope_f0156dcd2699): bytecode
        writing is turned on and the cache prefix cleared, and the box is unchanged after."""
        lib = self.root / "vault" / "tools" / "lib"
        self.assertTrue((lib / "mint_registry_rows.py").is_file() and (lib / "mint_companion.py").is_file(),
                        "fixture premise: the box carries both mint modules")
        for name, value in (("dont_write_bytecode", False), ("pycache_prefix", None)):
            self.addCleanup(setattr, sys, name, getattr(sys, name))
            setattr(sys, name, value)
        before = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*"))
        self.assertTrue(self.check6()["ok"])
        after = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*"))
        self.assertEqual(after, before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
